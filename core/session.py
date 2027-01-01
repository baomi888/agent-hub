from __future__ import annotations

"""SQLite 多会话管理。

设计：
  三张表：
    conversations  —— 会话元数据（归属 / 标题 / 绑定知识库 / 创建时间）
    messages       —— 消息历史（role / content / 时间）
    feedbacks      —— 消息赞踩

  所有 SQL 用参数化查询防注入；窗口截断：加载历史时只取最近
  MAX_HISTORY_TURNS 轮（默认 30 轮 = 60 条消息），避免长会话爆 token。

归属隔离（多用户改造 P1）
------------------------
**每一个函数都把 owner 作为第一个参数**，没有默认值。

这是刻意的：宁可让漏改的调用点抛 TypeError，也不要让它悄悄查到别人的数据。
如果给 owner 一个默认 None 再在 SQL 里写 `WHERE owner_id = ?`，漏传的场景
会退化成"查不到"（看起来正常）；写成必需参数，漏传直接启动失败。

老数据的 owner_id 是 NULL，`owner_id = ?` 对 NULL 永远不成立，
所以改造前的历史会话对任何账号都不可见——这是"默认拒绝"，
由 tools/migrate_owner.py 明确指派后才归某个真人所有。
"""

import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Literal

from core import config, tag_taxonomy

MAX_HISTORY_TURNS = 30  # 每个会话最多保留的对话轮数（1 轮 = user + assistant 两条）

# messages.status 的三个取值（见 _init_db 里 status 列的迁移注释）
MSG_STATUS_DONE = "done"
MSG_STATUS_STREAMING = "streaming"
MSG_STATUS_INTERRUPTED = "interrupted"


# ---------- 数据库路径 ----------
def _db_path() -> str:
    """SQLite 文件路径（放在 PERSIST_DIR 同级）。

    纯计算、不做 IO：目录创建挪到 `_conn()` 建连前做。`_conn()` 每次查询都要取路径，
    此前顺带一次 `os.makedirs(exist_ok=True)`，等于每条 SQL 前都白做一次系统调用。
    测试 monkeypatch 本函数到临时目录时，建目录仍会跟着新路径走。
    """
    # 库路径覆盖：给"起真进程但用独立库"的场景用（tools/dashboard_e2e.py）。
    # 这是**测试缝**，不是配置项：默认不设，行为与只返回 PROJECT_ROOT 时完全一致。
    # 有它才能在没有生产库副本的机器上跑端到端，且不可能污染真实数据。
    override = os.getenv("AGENT_HUB_DB")
    if override:
        return override
    return os.path.join(config.PROJECT_ROOT, "data", "sessions.db")


# ---------- 连接管理 ----------
# 每次操作都新建 sqlite 连接，等于每次重开文件 + 重设 WAL；一次问答会开 6~7 个，
# 累计几毫秒、还都在请求线程里。改成按线程复用：连接只建一次、pragma 只设一次。
# 路径参与判断是因为测试会 monkeypatch _db_path 到临时目录——路径一变必须换连接，
# 否则会继续读写上一个库。
_LOCAL = threading.local()


def _conn() -> sqlite3.Connection:
    """取当前线程复用的 SQLite 连接（路径变了就重建）。"""
    path = _db_path()
    conn = getattr(_LOCAL, "conn", None)
    if conn is not None and getattr(_LOCAL, "path", None) == path:
        return conn
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    os.makedirs(
        os.path.dirname(path), exist_ok=True
    )  # 建连前确保目录存在（路径可能被测试改到临时目录）
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row  # 让 cursor 返回 dict-like 对象
    conn.execute("PRAGMA journal_mode=WAL")  # 写前日志，提升并发读性能
    conn.execute("PRAGMA synchronous=NORMAL")  # WAL 下不必每次 fsync，写更快
    conn.execute("PRAGMA busy_timeout=5000")  # 撞上并发写时等待而不是立刻报错
    _LOCAL.conn = conn
    _LOCAL.path = path
    return conn


@contextmanager
def _get_conn() -> None:
    """获取当前线程复用的 SQLite 连接（context manager）。"""
    conn = _conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _add_missing_columns(conn, table: str, columns: dict[str, str]) -> None:
    """给已存在的表补列（幂等）。

    为什么需要：`CREATE TABLE IF NOT EXISTS` 对老库一行都不生效，新加的列
    在老库上根本不存在 —— 之后任何一条用到它的查询都会在运行期报
    `no such column`，而且是"本地新库全绿、线上老库全崩"这种最难查的形态。

    键是列名、值是列定义（`"INTEGER NOT NULL DEFAULT 0"`）。以后加字段往调用方的
    字典里加一行就行，不用写迁移脚本、也不用记住上线时要手动 ALTER。
    """
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    for col, ddl in columns.items():
        if col not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


# kb_posts 的增量列。放模块级是为了让 kb_board 也能直接用同一份定义
# —— 两处各抄一份，迟早抄漏一个。
#
#   root_id / reply_to_id  2026-11-13 楼中楼
#   title / cat / solved / tags   2026-11-14 论坛中心
#     · cat 非空才进论坛列表。库内留言（cat 为空）仍然只出现在库详情页的留言板里
#       —— 自动把「说一句」的留言搬进论坛，标题只能靠截正文猜，板块也只能靠猜，
#       那是把垃圾往首页搬，不是聚合。
#     · solved 只对顶层帖有意义，回复上永远是 0。
#   status 系列              2026-11-14 先发后审
#     · status 空串 = 正常，'removed' = 已下架。**不回填历史行**：
#       NOT NULL DEFAULT '' 让老数据天然就是正常态，回填反而多一次全表写。
#     · 用空串而不是 'live'：判断点只有一处（是不是 removed），
#       多一个值就多一个"忘了它也等于正常"的机会。
#     · reviewed_* 记"管理员看过了"。不记的话待审队列永远翻出同一条，
#       管理员每次打开都要重新判一遍已经判过的东西。
#     · appeal_* 是作者申诉。有它才谈得上"下架可以争一句"，
#       否则下架就是单向的，作者只会觉得东西被吞了。
_KB_POST_ADD_COLUMNS: dict[str, str] = {
    "root_id": "INTEGER NOT NULL DEFAULT 0",
    "reply_to_id": "INTEGER NOT NULL DEFAULT 0",
    "title": "TEXT NOT NULL DEFAULT ''",
    "cat": "TEXT NOT NULL DEFAULT ''",
    "solved": "INTEGER NOT NULL DEFAULT 0",
    "tags": "TEXT NOT NULL DEFAULT ''",
    "status": "TEXT NOT NULL DEFAULT ''",
    "removed_reason": "TEXT NOT NULL DEFAULT ''",
    "removed_by": "TEXT NOT NULL DEFAULT ''",
    "removed_at": "INTEGER NOT NULL DEFAULT 0",
    "reviewed_at": "INTEGER NOT NULL DEFAULT 0",
    "reviewed_by": "TEXT NOT NULL DEFAULT ''",
    "appeal_at": "INTEGER NOT NULL DEFAULT 0",
    "appeal_note": "TEXT NOT NULL DEFAULT ''",
    "report_n": "INTEGER NOT NULL DEFAULT 0",
    # 配图：逗号分隔的 16 位内容哈希（空串 = 没有图）。存哈希而不是路径，
    # 因为文件按内容命名 —— 同一张课本照片被 20 个人发，磁盘上只留一份。
    # 不用 JSON 存数组：分隔符是 ASCII、hash 里不会出现，parse 永远有结果，
    # 而且空串天然就是"无图"，不用区分 "[]" 和 "" 两种空。
    "images": "TEXT NOT NULL DEFAULT ''",
    # Versioned forum document. Empty means a legacy plain-text post.
    "article": "TEXT NOT NULL DEFAULT ''",
}


def _init_db() -> None:
    """首次运行时创建表（幂等）。

    新建库直接带 owner_id；老库靠后面的 ALTER 补列。
    两种路径得到同一套结构，省得迁移脚本和建表语句各写一遍。
    """
    with _get_conn() as conn:
        # 令牌吊销名单：JWT 是无状态的，退出登录 / 强制下线只能靠这份黑名单。
        # 只存 jti + 过期时间，过期行由 core/token_store.py 顺手清掉，
        # 所以这张表不会无限长。
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS revoked_tokens (
                jti TEXT PRIMARY KEY,
                exp INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_revoked_exp ON revoked_tokens(exp);

            -- 已删除账号的墓碑。
            -- 为什么光删 users 行不够：current_user_id 里查不到人时按「代数 0」处理
            -- （为兼容测试里的临时 uid），旧 cookie 照样能过鉴权、继续建会话写 usage。
            -- 2026-11-13 实测就是这个后果：删了 8 个测试号，留下的旧令牌还在活动，
            -- 产生 7 个孤儿会话 + 60 条孤儿 usage。
            -- 所以删号必须留痕，鉴权入口看到墓碑直接 401。
            -- 顺带当审计用：看板要解释「注册用户为什么掉了」，靠的就是这张表。
            CREATE TABLE IF NOT EXISTS deleted_users (
                uid        TEXT PRIMARY KEY,
                username   TEXT NOT NULL DEFAULT '',
                deleted_at INTEGER NOT NULL,
                reason     TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_deleted_at ON deleted_users(deleted_at);

            -- 公开知识库留言板（论坛式留言）。
            -- 只跟 kb_id 关联，不参与检索：删库/重建索引不该顺手抹掉别人说过的话，
            -- 所以它既不进 kb_files.json，也不在 Chroma 里。
            -- 软删（deleted_at 非空）而不是 DELETE：删帖这件事要能回溯
            -- —— 用户投诉"我的留言被删了"时，得说得清是谁、什么时候删的。
            -- root_id / reply_to_id 支撑「楼中楼」（2026-11-13）：
            --   root_id = 0        → 这条是楼主帖（顶层）
            --   root_id = 顶层帖 id → 这条是挂在某楼下的回复，**只有两级**
            --   reply_to_id        → 具体回复的是谁（楼中楼里回复别人时 != root_id，
            --                        前端据此显示「回复 @某某」）
            -- 为什么封两级而不是无限树：Discuz 的楼中楼、微博、YouTube 都是两级。
            -- 手机屏幕缩进三次就没宽度了，而"回复某条回复"的真实需求只是点名，
            -- 一句 @ 就能表达，不需要再缩一层。
            CREATE TABLE IF NOT EXISTS kb_posts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                kb_id       TEXT NOT NULL,
                user_id     TEXT NOT NULL,
                body        TEXT NOT NULL,
                created_at  INTEGER NOT NULL,
                deleted_at  INTEGER,
                deleted_by  TEXT,
                root_id     INTEGER NOT NULL DEFAULT 0,
                reply_to_id INTEGER NOT NULL DEFAULT 0,
                title       TEXT NOT NULL DEFAULT '',
                cat         TEXT NOT NULL DEFAULT '',
                solved      INTEGER NOT NULL DEFAULT 0,
                article     TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_kbpost_kb ON kb_posts(kb_id, id DESC);
            CREATE INDEX IF NOT EXISTS idx_kbpost_user ON kb_posts(user_id, created_at);
        """)
        # 老库补列要**在建索引之前**：`CREATE TABLE IF NOT EXISTS` 对已存在的
        # kb_posts 一行都不生效，先建 `root_id` 上的索引会报 no such column。
        _add_missing_columns(conn, "kb_posts", _KB_POST_ADD_COLUMNS)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_kbpost_root ON kb_posts(kb_id, root_id, id)"
        )
        # 论坛列表：按板块取顶层帖。同样必须等 `cat` 补完列再建，否则老库上
        # 这条语句会先于 ALTER 执行、报 no such column。
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_kbpost_forum ON kb_posts(root_id, cat, id DESC)"
        )
        # 知识库浏览量：一个人对同一个库只留一行（口径是"多少人看过"，
        # 不是"被打开过多少次"，理由见 core/kb_views.py 顶部）
        conn.execute(
            "CREATE TABLE IF NOT EXISTS kb_views ("
            " kb_id TEXT NOT NULL, uid TEXT NOT NULL, at INTEGER NOT NULL,"
            " PRIMARY KEY (kb_id, uid))"
        )
        # 收藏：一个人一个库一条。与浏览分表 —— 浏览是无意识的（点进去就算），
        # 收藏是有意识的清单，读法完全不同（见 core/kb_favs.py）
        conn.execute(
            "CREATE TABLE IF NOT EXISTS kb_favorites ("
            " kb_id TEXT NOT NULL, uid TEXT NOT NULL, at INTEGER NOT NULL,"
            " PRIMARY KEY (kb_id, uid))"
        )
    with _get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id          TEXT PRIMARY KEY,
                owner_id    TEXT,
                title       TEXT NOT NULL,
                kb_id       TEXT,
                created_at  INTEGER NOT NULL,
                updated_at  INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_conv_updated ON conversations(updated_at DESC);

            CREATE TABLE IF NOT EXISTS messages (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                role            TEXT NOT NULL CHECK(role IN ('system','user','assistant')),
                content         TEXT NOT NULL,
                refs            TEXT,
                web_sources     TEXT NOT NULL DEFAULT '[]',
                created_at      INTEGER NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, id);

            CREATE TABLE IF NOT EXISTS feedbacks (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                message_id      INTEGER,
                rating          TEXT NOT NULL CHECK(rating IN ('up','down')),
                comment         TEXT,
                created_at      INTEGER NOT NULL
            );
            -- 一条消息只保留最后一次反馈（点赞再点踩就是改，不是追加）
            CREATE UNIQUE INDEX IF NOT EXISTS idx_fb_msg
                ON feedbacks(conversation_id, message_id)
                WHERE message_id IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_fb_conv ON feedbacks(conversation_id);

            -- 用户画像标签（方案 C · B 块）：沉淀"这个用户关心什么"，
            -- 供后续 C2 聚合 / D 检索偏置使用。weight 随命中次数累加。
            CREATE TABLE IF NOT EXISTS user_tags (
                owner_id    TEXT NOT NULL,
                tag         TEXT NOT NULL,
                weight      REAL NOT NULL DEFAULT 1.0,
                updated_at  INTEGER NOT NULL,
                PRIMARY KEY (owner_id, tag)
            );
            CREATE INDEX IF NOT EXISTS idx_usertag_owner ON user_tags(owner_id);

            -- 用户画像快照（方案 C · C2 块）：由 worker 定时聚合 user_tags 生成，
            -- 供前端展示「用户兴趣画像」与 D 块检索偏置读取。零 LLM 调用。
            CREATE TABLE IF NOT EXISTS user_profiles (
                owner_id    TEXT PRIMARY KEY,
                top_tags   TEXT NOT NULL,        -- JSON: [{"tag":..., "weight":...}, ...] 权重降序
                weight_sum REAL NOT NULL DEFAULT 0,
                tag_count  INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL
            );

            -- ========== Prompt 自进化（GEPA 式 · issue #12）==========
            -- ⑤ 存储层：每条提示词快照一行。version=0 是内置基线（不落库），
            -- 所以这里从 1 开始；同一 path 内 version 唯一。
            CREATE TABLE IF NOT EXISTS prompt_variants (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                path        TEXT NOT NULL,          -- 'agent' | 'rag_note_low' | 'rag_note_medium'
                version     INTEGER NOT NULL,
                parent_id   INTEGER,                -- 变异来源（基线用 NULL）
                diff_json   TEXT,                   -- 结构化 diff（可读可审计）
                prompt_text TEXT NOT NULL,          -- 全量快照：retired 也能一键回退
                metrics_json TEXT,                  -- {M1..M6, gate:{...}, pareto:bool}
                status      TEXT NOT NULL DEFAULT 'candidate',
                created_by  TEXT NOT NULL,          -- 'evolve:<run_id>' | 'manual:<uid>'
                created_at  INTEGER NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS ux_prompt_variant
                ON prompt_variants(path, version);
            CREATE INDEX IF NOT EXISTS idx_prompt_variant_status
                ON prompt_variants(path, status, id DESC);

            -- ③ 评估层明细：每条 case 的判分都留档，指标能复盘到样本。
            -- variant_id=0 表示内置基线（基线每次回放也存一份，否则"相对谁下降"不可查）。
            CREATE TABLE IF NOT EXISTS prompt_evals (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                path               TEXT NOT NULL,
                variant_id         INTEGER NOT NULL DEFAULT 0,
                replay_set_version INTEGER NOT NULL,
                per_case_json      TEXT NOT NULL,
                summary_json       TEXT NOT NULL,
                elapsed_ms         INTEGER NOT NULL DEFAULT 0,
                created_at         INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_prompt_eval
                ON prompt_evals(path, variant_id, replay_set_version);

            -- 回放集版本表 + 明细。只增不改：要改就升版本，老版本的样本原样留着，
            -- 这样两轮指标永远能对上"当时那批题"。
            CREATE TABLE IF NOT EXISTS prompt_replay_sets (
                path       TEXT NOT NULL,
                version    INTEGER NOT NULL,
                seed       INTEGER NOT NULL,
                size       INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                note       TEXT,
                PRIMARY KEY (path, version)
            );
            CREATE TABLE IF NOT EXISTS prompt_replay_items (
                path        TEXT NOT NULL,
                set_version INTEGER NOT NULL,
                case_key    TEXT NOT NULL,
                question    TEXT NOT NULL,          -- 已脱敏
                gold        TEXT,
                tags        TEXT,                   -- 失败模式标签（逗号分隔）
                source      TEXT NOT NULL,          -- 'down' | 'up'
                meta_json   TEXT,
                created_at  INTEGER NOT NULL,
                PRIMARY KEY (path, set_version, case_key)
            );

            -- 用户**亲手勾选**的兴趣标签（与 user_tags 分工不同）：
            --   user_tags  = 权重事实（对话自动抽的 + 手选的，都只是权重，分不出谁是谁）
            --   user_tag_picks = "他明确声明过什么"，只用于前端回显"我选过哪些"，
            --                    以及让"取消勾选"能被记住（user_tags 里那条不删，
            --                    因为它可能同时是聊出来的证据）。
            -- 加这张表而不是给 user_tags 加 source 列：主键是 (owner_id, tag)，
            -- 同一个标签两种来源在物理上就只能存一行。
            CREATE TABLE IF NOT EXISTS user_tag_picks (
                owner_id   TEXT NOT NULL,
                tag        TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                PRIMARY KEY (owner_id, tag)
            );
            CREATE INDEX IF NOT EXISTS idx_tagpick_owner ON user_tag_picks(owner_id);
        """)

        # 迁移：老库补 refs 列（已存在则忽略）
        try:
            conn.execute("ALTER TABLE messages ADD COLUMN refs TEXT")
        except Exception:
            pass

        # 迁移（审计 A1）：老库补 truncated 列。
        # 1 = 这条回答因 max_tokens / 上下文上限被截断（上游 finish_reason=length）。
        # 为什么要落库而不是只在 SSE 里提示一下：这是唯一能回答
        # 「我们有多少回答其实是残缺的」的数据。塞进 refs 会污染来源引用，
        # 另建表又不值得——一个 BOOLEAN 语义的整数列，成本一行。
        try:
            conn.execute("ALTER TABLE messages ADD COLUMN truncated INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass

        # 迁移：联网来源随 assistant 消息落库。只存在 SSE/前端内存时，刷新会话后
        # 正文 [Wn] 会失去目标，来源卡也整块消失。
        try:
            conn.execute(
                "ALTER TABLE messages ADD COLUMN web_sources TEXT NOT NULL DEFAULT '[]'"
            )
        except Exception:
            pass

        # 迁移（2026-11-19 回答被吞修复）：老库补 status 列。
        #   done        正常结束（老数据全是 done）
        #   streaming   流式进行中：正文还在写，历史组装必须跳过它（半截话不是上下文）
        #   interrupted 生成到一半断了（断连 / 用户停止 / 进程重启），正文是半截
        # 为什么需要它：assistant 消息原来是**流结束后才 INSERT**，客户端一断开
        # event_generator 就被取消，那句 add_message 永远走不到——回答凭空消失，
        # 刷新也没有。改成"流开始就 INSERT 空壳、边流边 UPDATE"之后，必须有一列
        # 告诉下游"这条不全"，否则半截回答会被当成完整答案喂给下一轮。
        try:
            conn.execute("ALTER TABLE messages ADD COLUMN status TEXT NOT NULL DEFAULT 'done'")
        except Exception:
            pass

        # ★ 2026-12-02：消息附件落库（用户反馈「之前对话发的图片后面显示不了了」）。
        #
        # 根因：messages 表压根没有附件字段 —— 图片只在请求时被视觉模型看了一遍，
        # 从来没写进消息记录。所以退出再进、换设备，图必然消失。**不是显示坏了，
        # 是从一开始就没存。**
        #
        # 存什么：只存**元数据 JSON**（文件名 / 类型 / 大小 / 索引），正文文件还在
        # uploads 目录里，不搬。前端按索引去 GET 缩略图。
        # 为什么用 '[]' 默认值而不是 NULL：读的地方统一 json.loads，不用到处判空。
        try:
            conn.execute(
                "ALTER TABLE messages ADD COLUMN attachments TEXT NOT NULL DEFAULT '[]'"
            )
        except Exception:
            pass

        # 进程重启会把内存里的流式连接一起带走，那些 status='streaming' 的行
        # 再也不会有人来 UPDATE，会永远卡在"生成中"。启动时统一改判为 interrupted。
        #
        # 为什么不加"只动足够老的行"的时间窗（我第一版就是这么写的，是个洞）：
        # 前端会**整条跳过** streaming 行（另一台设备正在写的那条不能拿来渲染）。
        # 于是"进程 5 分钟前死了 → 重启 → created_at 不够老 → 没收割 → 前端永远跳过"
        # 这一串下来，那条回答就是永久消失——正是这次要消灭的现象，只是换了条路。
        # 现在启动即收割：本进程刚起来，还没写任何一行，库里所有 streaming 都是死行。
        #
        # 代价（仅多 worker 滚动重启时）：另一个 worker 正在写的行会被提前标成
        # interrupted，直到它下一次 flush（≤4 秒）覆盖回 streaming。单进程部署无此问题；
        # 真要多 worker，判据应改成"行上记 pid + 检查该 pid 是否还活着"，而不是时间窗。
        try:
            conn.execute("UPDATE messages SET status='interrupted' WHERE status='streaming'")
        except Exception:
            pass

        # 迁移：老库补 owner_id 列。旧行留 NULL = 谁都不属于，默认不可见
        try:
            conn.execute("ALTER TABLE conversations ADD COLUMN owner_id TEXT")
        except Exception:
            pass
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_conv_owner ON conversations(owner_id, updated_at DESC)"
        )

        # 迁移（2026-11-26 会话置顶）：老库补 pinned 列，默认 0 = 未置顶。
        # 用统一助手而不是裸 ALTER：`CREATE TABLE IF NOT EXISTS` 对老库不生效，
        # 新库又已经在建表时带列，两条路径都会走到这里，必须幂等。
        _add_missing_columns(conn, "conversations", {"pinned": "INTEGER NOT NULL DEFAULT 0"})
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_conv_pin "
            "ON conversations(owner_id, pinned DESC, updated_at DESC)"
        )

        # 迁移（P0-2 上下文压缩）：老库补三个字段。
        #   compressed_summary     当前压缩块（含 [COMPRESSED-n] 分段标记）
        #   compressed_summary_prev 上一版压缩块（L1 安全阀回退用；方案文档指出
        #                           单 TEXT 字段无法回退，故显式存一份）
        #   compressed_upto        已压缩到的 message id；build 时以此过滤原文，
        #                           避免"压缩块 + 原文"重复进上下文
        # v2 追加 compressed_meta：压缩段的结构化元数据（kind/salience/refs/staged，
        #                           报告 §4.2）。文本列保持旧格式不变，旧库该列
        #                           为 NULL 时按默认 meta 处理（kind=其它）。
        for col, decl in (
            ("compressed_summary", "TEXT"),
            ("compressed_summary_prev", "TEXT"),
            ("compressed_upto", "INTEGER"),
            ("compressed_meta", "TEXT"),
            ("first_request", "TEXT"),
        ):
            try:
                conn.execute(f"ALTER TABLE conversations ADD COLUMN {col} {decl}")
            except Exception:
                pass  # 已存在


        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_first_request "
                     "ON conversations(owner_id, first_request)")
        from core.practice_migration import migrate_practice

        migrate_practice(conn)


# 模块加载时自动建表
_init_db()


def _owned(owner: str, sid: str) -> bool:
    """会话 sid 是否属于 owner。老数据 owner_id 为 NULL，一律判 False。"""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM conversations WHERE id = ? AND owner_id = ?", (sid, owner)
        ).fetchone()
        return row is not None


# ==================== 会话 CRUD ====================


def create_conversation(
    owner: str, title: str = "新对话", kb_id: str | None = None, *, request_id: str | None = None
) -> dict:
    """新建会话，返回会话 dict。"""
    sid = uuid.uuid4().hex[:12]  # 短 ID，前端好展示
    now = int(time.time())
    with _get_conn() as conn:
        conn.execute(
            "INSERT INTO conversations (id, owner_id, title, kb_id, created_at, updated_at, first_request) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(owner_id, first_request) DO NOTHING",
            (sid, owner, title, kb_id, now, now, request_id),
        )
        if request_id:
            sid = conn.execute("SELECT id FROM conversations WHERE owner_id=? AND first_request=?",
                               (owner, request_id)).fetchone()[0]
    return get_conversation(owner, sid)


def get_conversation(owner: str, sid: str) -> dict | None:
    """按 id 取会话；不存在**或不属于该用户**都返回 None。

    刻意不区分这两种情况：区分了就等于告诉调用方"这个 id 存在但没权限"，
    那是一条可以用来枚举别人会话 id 的信息。
    """
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT id, title, kb_id, created_at, updated_at, pinned FROM conversations "
            "WHERE id = ? AND owner_id = ?",
            (sid, owner),
        ).fetchone()
        # SQLite 没有布尔类型，取出来是 0/1。API 契约必须是真布尔值，
        # 否则前端 `c.pinned ? ...` 虽然 1 也能用，但 JSON 契约会漂。
        return {**dict(row), "pinned": bool(row["pinned"])} if row else None


def list_conversations(owner: str) -> list[dict]:
    """列出该用户的会话（置顶优先，其次按 updated_at 倒序）。

    老数据 owner_id 为 NULL，不会混进来。SQL 的排序口径就是前端分组的唯一依据
    —— 前端只做「置顶 / 今天 / 昨天 / 近 7 天 / 更早」的分桶，不再二次排序。
    """
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT id, title, kb_id, created_at, updated_at, pinned FROM conversations "
            # 同一秒内连建两条会话时 updated_at 相同，SQLite 不保证并列顺序，
            # 实测会按插入顺序返回 —— 新会话反而排在旧会话下面。rowid 兜底。
            "WHERE owner_id = ? AND (first_request IS NULL OR EXISTS "
            "(SELECT 1 FROM messages WHERE conversation_id=conversations.id)) "
            "ORDER BY pinned DESC, updated_at DESC, rowid DESC",
            (owner,),
        ).fetchall()
        return [{**dict(r), "pinned": bool(r["pinned"])} for r in rows]


def rename_conversation(owner: str, sid: str, title: str) -> bool:
    """重命名会话，返回是否成功。"""
    now = int(time.time())
    with _get_conn() as conn:
        cur = conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
            (title, now, sid, owner),
        )
        return cur.rowcount > 0


def set_pinned(owner: str, sid: str, pinned: bool) -> bool:
    """置顶 / 取消置顶，返回是否命中该用户的会话。

    刻意**不更新 updated_at**：置顶是"我把它钉在墙上"，不是"我刚聊过它"。
    那样会同时污染「今天」分组和最近聊天的排序，置顶一取消就跳回顶部，
    比没有置顶还乱。
    """
    with _get_conn() as conn:
        cur = conn.execute(
            "UPDATE conversations SET pinned = ? WHERE id = ? AND owner_id = ?",
            (1 if pinned else 0, sid, owner),
        )
        return cur.rowcount > 0


def bind_kb(owner: str, sid: str, kb_id: str | None) -> bool:
    """绑定或解绑知识库（kb_id=None 表示解绑），返回是否成功。"""
    now = int(time.time())
    with _get_conn() as conn:
        cur = conn.execute(
            "UPDATE conversations SET kb_id = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
            (kb_id, now, sid, owner),
        )
        return cur.rowcount > 0


def delete_conversation(owner: str, sid: str) -> bool:
    """删除会话及其全部消息，返回是否成功。"""
    with _get_conn() as conn:
        # Make the ownership decision in the first write, before deleting any children.
        cur = conn.execute("DELETE FROM conversations WHERE id = ? AND owner_id = ?", (sid, owner))
        if cur.rowcount == 0:
            return False
        conn.execute("DELETE FROM messages WHERE conversation_id = ?", (sid,))
        conn.execute("DELETE FROM feedbacks WHERE conversation_id = ?", (sid,))
        return True


def claim_orphan_conversations(owner: str) -> int:
    """把改造前遗留的（owner_id 为 NULL 的）会话指派给某个账号。

    必须显式调用（tools/migrate_owner.py），不能自动执行：
    否则第一个注册的人就把别人的历史数据认领走了。返回实际认领条数。
    """
    with _get_conn() as conn:
        cur = conn.execute("UPDATE conversations SET owner_id = ? WHERE owner_id IS NULL", (owner,))
        return cur.rowcount


# ==================== 消息管理 ====================


class NotOwned(Exception):
    """会话不属于当前用户。

    正常流程下 API 层已经用 get_conversation(owner, sid) 验过一次，
    这里再验一遍是"纵深防御"：消息写入比读取更危险，
    宁可多跑一次带索引的 EXISTS（约 0.1ms），也不要把写权限寄托在调用方记得校验。
    """


def add_message(
    owner: str,
    sid: str,
    role: Literal["user", "assistant", "system"],
    content: str,
    refs: str = "",
    truncated: bool = False,
    web_sources: list[dict] | None = None,
    status: str = MSG_STATUS_DONE,
    attachments: list[dict] | None = None,
) -> int:
    """追加一条消息，返回 message id。同时更新会话的 updated_at。

    truncated=True 表示这条回答被长度上限截断了（见 core/session.py 的迁移注释与
    审计报告 A1）。默认 False，所有既有调用方不需要改。

    status: 流式回答的"空壳先行"用它。开始时 `status="streaming"` + 空内容 INSERT，
    边流边用 `update_message_content` 填充；断连时把状态改成 interrupted，
    半截回答留在库里（以前是整条丢弃，用户以为回答被吞了）。
    默认 "done" = 这一行从落库起就是终态，老的调用方语义完全不变。
    """
    if not _owned(owner, sid):
        raise NotOwned(sid)
    now = int(time.time())
    web_sources_json = json.dumps(
        web_sources or [], ensure_ascii=False, separators=(",", ":")
    )
    attachments_json = json.dumps(
        attachments or [], ensure_ascii=False, separators=(",", ":")
    )
    with _get_conn() as conn:
        conn.execute(
            "INSERT INTO messages "
            "(conversation_id, role, content, refs, truncated, web_sources, status, "
            "attachments, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                sid,
                role,
                content,
                refs,
                1 if truncated else 0,
                web_sources_json,
                status,
                attachments_json,
                now,
            ),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, sid),
        )
        # 取自增 id
        row = conn.execute("SELECT last_insert_rowid() AS id").fetchone()
        return row["id"]


def update_message_content(
    owner: str,
    sid: str,
    msg_id: int,
    content: str,
    status: str = MSG_STATUS_DONE,
    refs: str | None = None,
    truncated: bool = False,
    web_sources: list[dict] | None = None,
) -> bool:
    """改写一条已有消息的正文与状态，返回是否命中（流式回答的边流边存）。

    为什么要这条 UPDATE 而不是"流结束后再 INSERT"：SSE 断开（锁屏 / 切网 /
    标签页被丢 / 服务重启）时 event_generator 直接被取消，收尾那句 add_message
    永远走不到，已经生成的一大段回答连带消失。改成先插空壳、再反复 UPDATE，
    断在任何位置都留得住，最多丢最后一次 flush 之后的几个字。

    refs=None 表示"来源引用不变"——refs 只在流结束时才有值，中途 flush 不该清掉它。

    为什么不在一个事务里包住整轮：流式生成几十秒，SQLite 的写锁会堵死其他所有
    写入（包括另一台设备的 user 消息），得不偿失。每次 flush 是独立短事务，
    busy_timeout=5000 足够覆盖冲突窗口。
    """
    if status not in (MSG_STATUS_DONE, MSG_STATUS_STREAMING, MSG_STATUS_INTERRUPTED):
        raise ValueError(f"非法消息状态：{status!r}")
    if not _owned(owner, sid):
        return False
    now = int(time.time())
    sets = ["content=?", "status=?", "truncated=?"]
    vals: list = [content, status, 1 if truncated else 0]
    if refs is not None:
        sets.append("refs=?")
        vals.append(refs)
    if web_sources is not None:
        # web_sources=None 表示"联网来源不变"——中途 flush 不碰它；定稿时整列覆写
        # （cherry-pick 适配 2026-11-19：main 在分支基点后新增了联网来源列）
        sets.append("web_sources=?")
        vals.append(json.dumps(web_sources or [], ensure_ascii=False, separators=(",", ":")))
    with _get_conn() as conn:
        cur = conn.execute(
            f"UPDATE messages SET {', '.join(sets)} WHERE conversation_id=? AND id=?",
            (*vals, sid, int(msg_id)),
        )
        if cur.rowcount > 0:
            conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, sid))
        return cur.rowcount > 0


# ==================== 用户画像标签（方案 C · B 块）====================


def add_user_tags(owner: str, tags: list[str], delta: float = 1.0) -> None:
    """累加用户的画像标签权重（同一标签多次出现 → 权重 +delta）。

    调用方（api/chat.py 后台钩子）只传词表内的标签，这里再兜底一次去重与清洗。
    失败静默：画像只是辅助，绝不能因为写标签失败而把正常问答搞崩。

    ★ 落库前先过 `tag_taxonomy.normalize_tag`：把"CET6 / 六级 / 英语四六级"
      统一成"英语四六级"。**这里只归一、不过滤** —— 词表外的主题词（"数学""英语"）
      原样保留，因为检索偏置那边也会写词表外的主题；硬闸门在抽标签那一侧。
    """
    if not owner or not tags:
        return
    now = int(time.time())
    clean: list[str] = []
    seen: set[str] = set()
    for t in tags:
        t = tag_taxonomy.normalize_tag(t).strip("|").strip()
        if t and t not in seen:
            seen.add(t)
            clean.append(t)
    if not clean:
        return
    try:
        with _get_conn() as conn:
            for t in clean:
                conn.execute(
                    "INSERT INTO user_tags (owner_id, tag, weight, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(owner_id, tag) DO UPDATE SET weight = weight + ?, updated_at = ?",
                    (owner, t, delta, now, delta, now),
                )
    except Exception:
        pass


# 手选标签的权重：一次声明 ≈ 3 次对话证据。
# 太低会被聊天的噪声盖过，太高则用户改主意后旧标签赖着不走。
PICK_WEIGHT = 3.0
# 单次手选上限。汇总文档的建议是"选 1~3 个"，留到 6 是给跨方向的同学余地，
# 再多就变成"全选"，推荐会退化成"什么都有"，等于没选。
MAX_PICKS = 6


def pick_user_tags(owner: str, tags: list[str], weight: float = PICK_WEIGHT) -> list[str]:
    """保存用户**手选**的兴趣标签（覆盖式），返回实际生效的标签名列表。

    两个必须满足的性质：

    1. **幂等**：同一个标签反复提交不会把权重越堆越高。做法是
       `ON CONFLICT DO NOTHING` —— 已存在的标签（不管是手选的还是聊出来的）
       权重一律不动，只补新标签。
    2. **可取消**：这次没选的、上次手选过的，从 picks 表里删掉（前端不再回显），
       但 `user_tags` 里那条记录**保留** —— 它可能同时是"聊出来"的证据，
       删了等于替用户抹掉他真实问过的问题。

    词表外的标签直接丢弃：手选只发生在 30 条定稿清单里
    （前端渲染的就是这份清单，脏值必然来自被改过的请求）。
    """
    if not owner:
        return []
    chosen = tag_taxonomy.filter_known_tags(tags, limit=MAX_PICKS)
    now = int(time.time())
    try:
        with _get_conn() as conn:
            for t in chosen:
                conn.execute(
                    "INSERT INTO user_tags (owner_id, tag, weight, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(owner_id, tag) DO UPDATE SET updated_at = ?",
                    (owner, t, weight, now, now),
                )
            # 覆盖式：先清掉旧的手选记录，再写入本次的
            conn.execute("DELETE FROM user_tag_picks WHERE owner_id = ?", (owner,))
            # created_at 加序号偏移：同一秒内写入的多条 created_at 全等，
            # 排序会退化成按 tag 的字节序，回显顺序就和用户勾选顺序对不上了
            for i, t in enumerate(chosen):
                conn.execute(
                    "INSERT INTO user_tag_picks (owner_id, tag, created_at) VALUES (?, ?, ?)",
                    (owner, t, now + i),
                )
    except Exception:
        return []
    return chosen


def get_user_tag_picks(owner: str) -> list[str]:
    """取用户手选过的标签（前端回显已选状态用）。"""
    if not owner:
        return []
    try:
        with _get_conn() as conn:
            rows = conn.execute(
                "SELECT tag FROM user_tag_picks WHERE owner_id = ? ORDER BY created_at ASC, tag ASC",
                (owner,),
            ).fetchall()
    except Exception:
        return []
    return [r["tag"] for r in rows]


def get_user_tags(owner: str, limit: int = 30) -> list[dict]:
    """取用户画像标签，按权重降序。"""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT tag, weight, updated_at FROM user_tags WHERE owner_id = ? "
            "ORDER BY weight DESC, updated_at DESC LIMIT ?",
            (owner, limit),
        ).fetchall()
    return [dict(r) for r in rows]


# ==================== 用户画像快照（方案 C · C2 块）====================


def get_owners_with_tags(limit: int | None = None) -> list[str]:
    """返回所有沉淀过画像标签的 owner（供 worker 枚举聚合对象）。"""
    with _get_conn() as conn:
        sql = "SELECT DISTINCT owner_id FROM user_tags"
        if limit:
            rows = conn.execute(sql + " LIMIT ?", (int(limit),)).fetchall()
        else:
            rows = conn.execute(sql).fetchall()
    return [r["owner_id"] for r in rows]


def save_user_profile(
    owner: str, top_tags: list[dict], weight_sum: float, tag_count: int, updated_at: int
) -> None:
    """upsert 用户画像快照（C2 聚合结果）。失败静默。"""
    if not owner:
        return
    try:
        import json

        with _get_conn() as conn:
            conn.execute(
                "INSERT INTO user_profiles (owner_id, top_tags, weight_sum, tag_count, updated_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(owner_id) DO UPDATE SET "
                "top_tags=excluded.top_tags, weight_sum=excluded.weight_sum, "
                "tag_count=excluded.tag_count, updated_at=excluded.updated_at",
                (
                    owner,
                    json.dumps(top_tags, ensure_ascii=False),
                    float(weight_sum),
                    int(tag_count),
                    int(updated_at),
                ),
            )
    except Exception:
        pass


def get_user_profile(owner: str) -> dict | None:
    """取用户画像快照；未聚合过返回 None。"""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT owner_id, top_tags, weight_sum, tag_count, updated_at "
            "FROM user_profiles WHERE owner_id = ?",
            (owner,),
        ).fetchone()
    if not row:
        return None
    import json

    return {
        "owner_id": row["owner_id"],
        "top_tags": json.loads(row["top_tags"]),
        "weight_sum": row["weight_sum"],
        "tag_count": row["tag_count"],
        "updated_at": row["updated_at"],
    }


def get_messages(
    owner: str,
    sid: str,
    limit_turns: int = MAX_HISTORY_TURNS,
    include_system: bool = True,
    before_id: int | None = None,
) -> list[dict]:
    """取会话消息历史（按时间正序）。不是自己的会话直接返回空列表。

    归属校验并进查询：JOIN conversations 后按 owner 过滤，一次查询同时完成
    "验归属 + 取消息"，省掉一次独立的 EXISTS。

    Args:
        owner: 会话归属用户 id
        sid: 会话 id
        limit_turns: 最多保留的对话轮数（每轮 = user + assistant），None 表示不限
        include_system: 是否包含 system 消息
        before_id: 只读 `id < before_id` 的消息（不含该条）。用来把"本轮提问
            之后才落库的消息"挡在历史之外 —— 调用方拿本轮 user 消息的 id
            当硬边界，比 `get_messages()[:-1]` 可靠：并发时最后一条可能是
            另一台设备刚发的问题，`[:-1]` 猜不准（见 api/chat.py `_history_before`）

    Returns:
        [{id, role, content, refs, status, created_at}, ...]

        status: done / streaming / interrupted。调用方（历史组装）必须区分：
        streaming 是另一台设备正在生成的行，内容还不完整，不能进上下文；
        interrupted 是断连留下的半截回答，进上下文时要标注，不能装作完整答案。
    """
    cols = (
        "m.id, m.role, m.content, m.refs, m.web_sources, m.status, "
        "m.attachments, m.created_at"
    )
    join = (
        "FROM messages m JOIN conversations c ON m.conversation_id = c.id "
        "WHERE m.conversation_id = ? AND c.owner_id = ?"
    )
    if before_id is not None:
        join += " AND m.id < ?"
        params_tail: tuple = (int(before_id),)
    else:
        params_tail = ()
    with _get_conn() as conn:
        if limit_turns and limit_turns > 0:
            # 只取尾部：长会话全量载入既慢又占内存，而窗口截断只要最近
            # limit_turns 轮。多留 10 行缓冲，避免 Agent 一轮产出多段 assistant
            # 时把窗口起点切掉；倒序取再翻转，等价于"全量后截断"。
            cap = limit_turns * 2 + 10
            rows = conn.execute(
                f"SELECT * FROM (SELECT {cols} {join} ORDER BY m.id DESC LIMIT ?) ORDER BY id ASC",
                (sid, owner, *params_tail, cap),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT {cols} {join} ORDER BY m.id ASC",
                (sid, owner, *params_tail),
            ).fetchall()

    msgs = [dict(r) for r in rows]
    for m in msgs:
        raw = m.get("web_sources")
        try:
            parsed = json.loads(raw or "[]")
        except (TypeError, ValueError):
            parsed = []
        m["web_sources"] = parsed if isinstance(parsed, list) else []
        # 附件同理解析：老行没有这一列的值（迁移后默认 '[]'），一律给空列表，
        # 前端不用判 null。
        try:
            att = json.loads(m.get("attachments") or "[]")
        except (TypeError, ValueError):
            att = []
        m["attachments"] = att if isinstance(att, list) else []
    if not msgs:
        return []

    # 窗口截断：只保留最近 limit_turns 轮
    if limit_turns and limit_turns > 0:
        # 从后往前数，找到最后 limit_turns 个 user 消息的位置
        user_indices = [i for i, m in enumerate(msgs) if m["role"] == "user"]
        if len(user_indices) > limit_turns:
            start = user_indices[-limit_turns]
            msgs = msgs[start:]

    # system 消息保留最靠前的一条（通常是 RAG 系统提示词）
    if not include_system:
        msgs = [m for m in msgs if m["role"] != "system"]

    return msgs


# 卡在 streaming 多久算死人行。一个流最长也就几分钟（长回答 + 思考），
# 90 秒是"肯定已经在写别的了"的下限；真多设备时错判也只是下一帧 flush 覆盖回来。
MSG_STREAM_STALE_SECONDS = 90


def harvest_stale_streaming(
    owner: str, sid: str, older_than_seconds: int = MSG_STREAM_STALE_SECONDS
) -> int:
    """把某个会话里卡死的 `streaming` 行改判成 `interrupted`，返回改了几条。

    为什么要"读时收割"（启动收割已经有一份，见 _init_db）：
    `_init_db` 只在进程启动那一刻跑。如果某个流的收尾被取消（客户端断连正好撞在
    `seal()` 的 await 上），或者 worker 被强杀而主进程没重启，那一行就会永远停在
    `status='streaming'`。而前端对 streaming 行是**整条跳过**的（另一台设备正在写的
    那行不能渲染），于是用户刷新后那一轮解析凭空消失 —— 线上反馈"一开始能看到所有
    解析，重新进去只剩前两三题"就是这条路。

    只在**读历史前**调用，且按会话收窄：不扫全库，不碰别的用户，代价是一条带索引
    的 UPDATE。正文一个字都不动，只改状态（前端看到的是"已停止"，比"看不见"强）。
    """
    if older_than_seconds < 0:
        raise ValueError("older_than_seconds 不能为负")
    if not _owned(owner, sid):
        return 0
    now = int(time.time())
    cutoff = now - int(older_than_seconds)
    with _get_conn() as conn:
        cur = conn.execute(
            "UPDATE messages SET status=? "
            "WHERE conversation_id=? AND status=? AND created_at < ?",
            (MSG_STATUS_INTERRUPTED, sid, MSG_STATUS_STREAMING, cutoff),
        )
        changed = cur.rowcount or 0
        if changed:
            conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, sid))
        return changed


def count_messages_before(owner: str, sid: str, before_id: int) -> int:
    """比 `before_id` 更早的消息条数 —— 分页「加载更早」判断还有没有上一页。

    为什么单独一条查询：`get_messages(before_id=…)` 只回一页，调用方无从知道
    这一页是不是最后一页；拿总数（含后面的）减去本页长度在"有 system 消息 /
    流式中断行"时算不准，直接数 id 更早的那几条最稳。
    """
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM messages m "
            "JOIN conversations c ON m.conversation_id = c.id "
            "WHERE m.conversation_id = ? AND c.owner_id = ? AND m.id < ?",
            (sid, owner, int(before_id)),
        ).fetchone()
        return row["c"]


def count_messages(owner: str, sid: str) -> int:
    """会话消息总数。不是自己的会话返回 0。

    同 get_messages：归属校验并进 JOIN，省一次独立 EXISTS。
    """
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM messages m "
            "JOIN conversations c ON m.conversation_id = c.id "
            "WHERE m.conversation_id = ? AND c.owner_id = ?",
            (sid, owner),
        ).fetchone()
        return row["c"]


def get_message(owner: str, sid: str, msg_id: int) -> dict | None:
    """按 id 取单条消息。不是自己的会话返回 None。"""
    if not _owned(owner, sid):
        return None
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT id, role, content, refs, web_sources, status, created_at FROM messages "
            "WHERE conversation_id = ? AND id = ?",
            (sid, msg_id),
        ).fetchone()
        if not row:
            return None
        out = dict(row)
        try:
            parsed = json.loads(out.get("web_sources") or "[]")
        except (TypeError, ValueError):
            parsed = []
        out["web_sources"] = parsed if isinstance(parsed, list) else []
        return out


def get_messages_by_ids(owner: str, sid: str, ids: list[int]) -> list[dict]:
    """按 message id 批量取消息（**一条 WHERE id IN (...)**，供压缩段回读用）。

    归属校验并进 JOIN：不是自己的会话返回空列表，不区分"不存在"与"无权限"。
    ids 会被去重并限制条数——回读只是上下文增强，不该被一个异常大的 refs
    列表放大成一次全表扫描。
    """
    if not ids:
        return []
    clean: list[int] = []
    for i in ids:
        try:
            v = int(i)
        except (TypeError, ValueError):
            continue
        if v > 0 and v not in clean:
            clean.append(v)
    if not clean:
        return []
    clean = clean[:100]
    placeholders = ",".join("?" * len(clean))
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT m.id, m.role, m.content, m.web_sources, m.status, m.attachments, m.created_at "
            "FROM messages m JOIN conversations c ON m.conversation_id = c.id "
            f"WHERE m.conversation_id = ? AND c.owner_id = ? AND m.id IN ({placeholders}) "
            "ORDER BY m.id ASC",
            (sid, owner, *clean),
        ).fetchall()
    msgs = [dict(r) for r in rows]
    for m in msgs:
        raw = m.get("web_sources")
        try:
            parsed = json.loads(raw or "[]")
        except (TypeError, ValueError):
            parsed = []
        m["web_sources"] = parsed if isinstance(parsed, list) else []
        try:
            att = json.loads(m.get("attachments") or "[]")
        except (TypeError, ValueError):
            att = []
        m["attachments"] = att if isinstance(att, list) else []
    return msgs


def find_turn_ids(owner: str, sid: str, msg_id: int) -> list[int]:
    """找到某条消息所在的完整「一轮对话」包含的所有消息 id。

    规则：
      - 若目标是 user 消息：包含该 user 及其后连续的所有 assistant 消息，直到下一条 user 前。
      - 若目标是 assistant 消息：包含其前最近一条 user 消息，
        以及该 user 与目标之间的所有 assistant。
    这样前端点 user 或 assistant 的删除，都能整轮移除。
    """
    if not _owned(owner, sid):
        return []
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT id, role FROM messages WHERE conversation_id = ? ORDER BY id ASC",
            (sid,),
        ).fetchall()

    msgs = [(r["id"], r["role"]) for r in rows]
    try:
        idx = next(i for i, (mid, _) in enumerate(msgs) if mid == msg_id)
    except StopIteration:
        return []

    role = msgs[idx][1]
    if role == "user":
        start = idx
    else:
        # assistant：向前找最近的 user
        start = next((i for i in range(idx, -1, -1) if msgs[i][1] == "user"), idx)

    ids = [msgs[start][0]]
    for i in range(start + 1, len(msgs)):
        if msgs[i][1] == "user":
            break
        ids.append(msgs[i][0])
    return ids


def owned_message_ids(owner: str, sid: str, msg_ids: list[int]) -> set[int]:
    """这批 id 里，哪些真的属于这个会话 —— 一条 SQL 问完。

    为什么不复用 get_messages_by_ids：那个函数会把查不到的直接跳过，
    调用方分不清"不存在"和"不是我的"，于是批量删除会变成"能删几条删几条"。
    多选删除必须知道缺了谁才能整体拒绝（见 api/sessions.py 的 batch-delete）。
    """
    if not msg_ids:
        return set()
    if not _owned(owner, sid):
        return set()
    ids = list(dict.fromkeys(msg_ids))
    with _get_conn() as conn:
        placeholders = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT id FROM messages WHERE conversation_id = ? AND id IN ({placeholders})",
            (sid, *ids),
        ).fetchall()
    return {int(r["id"]) for r in rows}


def find_turn_ids_bulk(owner: str, sid: str, msg_ids: list[int]) -> list[int]:
    """多选的整轮展开：把每条 id 所在的「一轮」并起来，去重后升序返回。

    和 find_turn_ids 的规则完全一致（user 起点吞掉其后连续的 assistant，
    assistant 向前吃掉最近的 user 及两者之间的 assistant），只是整张消息表
    只扫一遍 —— 选了 40 条还逐条各扫一遍，越选越慢，而多选恰恰是"选很多"。
    """
    if not msg_ids:
        return []
    if not _owned(owner, sid):
        return []
    wanted = set(msg_ids)
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT id, role FROM messages WHERE conversation_id = ? ORDER BY id ASC",
            (sid,),
        ).fetchall()

    turns: list[list[int]] = []
    for r in rows:
        mid, role = int(r["id"]), r["role"]
        if role == "user" or not turns:
            turns.append([mid])
        else:
            turns[-1].append(mid)

    out: list[int] = []
    for turn in turns:
        if wanted.intersection(turn):
            out.extend(turn)
    return out


# ==================== 消息反馈（赞 / 踩）====================


def add_feedback(
    owner: str,
    sid: str,
    msg_id: int | None,
    rating: str,
    comment: str = "",
) -> bool:
    """记录一条消息反馈，同一条消息以最后一次为准（覆盖写）。

    Args:
        owner: 会话归属用户 id（不是自己的会话写不进去）
        sid: 会话 id
        msg_id: messages 表自增 id；None 表示前端还没拿到 id（流式未结束）
        rating: "up" 赞 / "down" 踩
        comment: 可选文字补充（踩的时候前端可以追问）

    Returns:
        是否写入成功
    """
    if rating not in ("up", "down"):
        return False
    if not _owned(owner, sid):
        return False
    now = int(time.time())
    with _get_conn() as conn:
        # 先撤掉这条消息上的旧反馈，再插新的：SQLITE 的 upsert 对
        # 部分唯一索引（message_id IS NOT NULL）支持不好，两步写最稳
        if msg_id is not None:
            conn.execute(
                "DELETE FROM feedbacks WHERE conversation_id = ? AND message_id = ?",
                (sid, msg_id),
            )
        conn.execute(
            "INSERT INTO feedbacks (conversation_id, message_id, rating, comment, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (sid, msg_id, rating, comment or None, now),
        )
        return True


def list_feedbacks(owner: str, sid: str) -> list[dict]:
    """取某会话的全部反馈（供日后复盘/导出用）。不是自己的会话返回空列表。"""
    if not _owned(owner, sid):
        return []
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT id, message_id, rating, comment, created_at FROM feedbacks "
            "WHERE conversation_id = ? ORDER BY id ASC",
            (sid,),
        ).fetchall()
        return [dict(r) for r in rows]


def feedback_stats(owner: str, recent_limit: int = 5) -> dict:
    """当前用户全部会话的赞踩聚合 + 最近几条原始反馈。

    只统计自己的会话（JOIN conversations 按 owner_id 过滤），
    和其它接口一样：别人的数据在这里等于不存在。
    返回 {up, down, total, recent: [{rating, comment, title, sid, created_at}]}。
    """
    with _get_conn() as conn:
        counts = {"up": 0, "down": 0}
        for r in conn.execute(
            "SELECT f.rating AS rating, COUNT(*) AS n FROM feedbacks f "
            "JOIN conversations c ON c.id = f.conversation_id "
            "WHERE c.owner_id = ? GROUP BY f.rating",
            (owner,),
        ).fetchall():
            counts[r["rating"]] = int(r["n"])
        rows = conn.execute(
            "SELECT f.rating AS rating, f.comment AS comment, f.created_at AS created_at, "
            "c.title AS title, c.id AS sid "
            "FROM feedbacks f JOIN conversations c ON c.id = f.conversation_id "
            "WHERE c.owner_id = ? ORDER BY f.id DESC LIMIT ?",
            (owner, max(1, min(int(recent_limit), 20))),
        ).fetchall()
    recent = [
        {
            "rating": r["rating"],
            "comment": r["comment"] or "",
            "title": r["title"],
            "sid": r["sid"],
            "created_at": int(r["created_at"]),
        }
        for r in rows
    ]
    up, down = counts["up"], counts["down"]
    return {"up": up, "down": down, "total": up + down, "recent": recent}


def delete_messages(owner: str, sid: str, msg_ids: list[int]) -> bool:
    """批量删除消息，返回是否实际删到了。同时更新会话 updated_at。"""
    if not msg_ids:
        return False
    if not _owned(owner, sid):
        return False
    now = int(time.time())
    with _get_conn() as conn:
        placeholders = ",".join("?" * len(msg_ids))
        cur = conn.execute(
            f"DELETE FROM messages WHERE conversation_id = ? AND id IN ({placeholders})",
            (sid, *msg_ids),
        )
        # 消息没了，挂在它上面的赞踩也一起走，否则 feedbacks 会攒下悬空的 message_id
        conn.execute(
            f"DELETE FROM feedbacks WHERE conversation_id = ? AND message_id IN ({placeholders})",
            (sid, *msg_ids),
        )
        if cur.rowcount > 0:
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, sid),
            )
        return cur.rowcount > 0
