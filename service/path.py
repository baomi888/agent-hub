"""关卡式学习路径：把学生在知穗里的真实行为折算成 12 个可通关的关卡。

为什么这么做（而不是画一张流程图）：
  申报书 3.4 写「以关卡式学习路径降低入门门槛」，2.8 把「学习路径进度」列为
  三类输出形态之一。如果关卡进度是手工点出来的勾，演示时评委问一句「这一关
  凭什么算过」就答不上；所以每一关的完成条件都绑定到**已有数据表**，
  读的时候现算，不做任何手工打分，也没有后台配置界面。

★ 核心取舍：读时重算，不写时维护。
  「掌握多少词」「连打几天卡」都是聚合量。如果在写路径去维护计数器，
  必然和真实数据漂移（漏加、重复加、跨表对不上），而这类错误只有在演示当天
  才会被发现。因此 overview() 每次现算，**只有「首次达成时间」落库**——
  时间轴和「你哪天真过去了」需要的恰好是那个时间戳，而不是一个会和事实
  对不上的计数。

与 service/checkin.py、service/cet.py 保持同一套约定：
  - 复用 sessions.db，新表懒建、幂等、不在导入期写库；
  - owner 强制隔离，所有查询带 WHERE owner_id = ?；
  - 不做排行榜：路径是给自己看的，不是用来比大小的。

2027-01-02 内容调整：这一屏从「12 关一排」改成**一张课程地图** ——
32 门课按 MIT Course 6-3（2026–27 目录）的学位课程图分成四个分支
（GIR 先修 8 门 / 6-3 核心 10 门 / 系统主干 6 门 / 高级选修收口 8 门），
12 道关卡挂在其中 12 门课上。关卡编号、checks 绑定的数据表与三态判定逻辑
一律未动 —— 变的只是「地图上有哪些课、哪几门课有通关线」。
"""

from __future__ import annotations

import time
from typing import Any

from core import quota
from core import session as store
from service import cet as cet_svc
from service import checkin as checkin_svc
from service import daily as daily_svc

# ==================== 培养方案内容：MIT Course 6-3 ====================
#
# 课程清单照 MIT 目录的 6-3 Degree Chart 整理，四个分支 32 门课：
#   GIR 先修 8 门（数学 / 物理 / 化学 / 生物 / 编程入门）
#   6-3 核心 10 门（编程、软件构建、低级编程、计算结构、计算机数学与算法、系统工程、概率、线代）
#   系统主干 6 门（数据库、操作系统、安全、多核、体系结构、移动感知）
#   高级选修收口 8 门（软件设计、语言工程、机器学习、AI 推理、视觉、图形、NLP、可计算性）
#
# ★ 课程是**内容**，关卡是**数据**。32 门课里只有 12 门挂了通关线（见 _LEVELS 的
#   course 字段），通关条件仍然现算真实数据（见 _metrics）。课程本身不打卡 ——
#   不编进度，也不给没绑定数据的课画一条假进度条。
_CATALOG = "https://catalog.mit.edu/search/?P="
DEGREE_CHART = "https://catalog.mit.edu/degree-charts/computer-science-engineering-course-6-3/"

# 四步学习法：第 3、4 步对每门课都一样，单独拿出来，避免 32 × 2 份重复文案。
_STEP_CHECK = "对照官方材料与评分标准订正。"
_STEP_RETEST = "两天后闭卷复测。"


def _course(
    code: str, title: str, units: int, note: str, read: str, lab: str
) -> dict[str, Any]:
    """一门课：课程号 / 官方课名 / 学分 / 一句话定位 / 四步学习法 / 目录链接。"""
    return {
        "code": code,
        "title": title,
        "units": units,
        "note": note,
        # [J] 是 MIT 的联合科目标记，课程目录按裸课程号检索
        "catalog": _CATALOG + code.split("[")[0],
        "steps": [read, lab, _STEP_CHECK, _STEP_RETEST],
    }


# 分支 → 课程（顺序即学习地图上的顺序：同一分支内由先修到收口）
_COURSES: dict[str, list[dict[str, Any]]] = {
    "ch1": [
        _course(
            "18.01", "Calculus (GIR)", 12, "GIR · 微积分 I",
            "读 18.01 课程页：Calculus I（GIR · 12 units）。", "按课程页的习题安排完成练习。",
        ),
        _course(
            "18.02", "Calculus (GIR)", 12, "GIR · 微积分 II",
            "读 18.02 课程页：Calculus II（GIR · 12 units）。", "按课程页的习题安排完成练习。",
        ),
        _course(
            "8.01", "Physics I (GIR)", 12, "GIR · 经典力学",
            "读 8.01 课程页：Physics I（GIR · 12 units）。", "按课程页的习题安排完成练习。",
        ),
        _course(
            "8.02", "Physics II (GIR)", 12, "GIR · 电磁学",
            "读 8.02 课程页：Physics II（GIR · 12 units）。", "按课程页的习题安排完成练习。",
        ),
        _course(
            "5.111", "Principles of Chemical Science (GIR)", 12, "GIR · 化学",
            "读 5.111 课程页：GIR 化学（12 units）。", "按课程页的习题安排完成练习。",
        ),
        _course(
            "7.012", "Introductory Biology (GIR)", 12, "GIR · 生物",
            "读 7.012 课程页：GIR 生物（12 units）。", "按课程页的习题安排完成练习。",
        ),
        _course(
            "6.100A", "Introduction to Computer Science Programming in Python", 12,
            "Python 编程入门",
            "读 6.100A 课程页：Python 编程（12 units）。", "完成 Python 编程练习。",
        ),
        _course(
            "6.100B", "Introduction to Computational Thinking and Data Science", 6,
            "先修 6.100A",
            "读 6.100B 课程页：先修 6.100A（6 units）。", "完成优化、模拟与统计模型练习。",
        ),
    ],
    "ch2": [
        _course(
            "6.1010", "Fundamentals of Programming", 12, "Institute Laboratory 科目",
            "读 6.1010 课程页：6-3 的 Institute Laboratory 科目（12 units）。",
            "完成 Lab：软件设计、构造与实现。",
        ),
        _course(
            "6.1020", "Software Construction", 15, "每周编程练习 + 小组项目",
            "读 6.1020 课程页（15 units）。", "完成每周编程练习与小组项目。",
        ),
        _course(
            "6.1903", "Introduction to Low-level Programming in C and Assembly", 6,
            "6.100A 之后的 C 与汇编",
            "读 6.1903 课程页：面向 6.100A 之后的 C 与汇编（6 units）。", "完成 C 与汇编练习。",
        ),
        _course(
            "6.1910", "Computation Structures", 12, "REST 科目",
            "读 6.1910 课程页：REST 科目（12 units）。", "用硬件描述语言完成设计。",
        ),
        _course(
            "6.1200[J]", "Mathematics for Computer Science", 12, "REST 科目",
            "读 6.1200[J] 课程页：REST 科目（12 units）。",
            "完成逻辑与证明、图论、递推、计数与离散概率练习。",
        ),
        _course(
            "6.1210", "Introduction to Algorithms", 12, "先修 6.100A 与 6.1200[J]",
            "读 6.1210 课程页：先修 6.100A 与 6.1200[J]（12 units）。",
            "完成算法设计与复杂度分析练习。",
        ),
        _course(
            "6.1220[J]", "Design and Analysis of Algorithms", 12, "与 6.1400[J] 二选一",
            "读 6.1220[J] 课程页：与 6.1400[J] 二选一（12 units）。",
            "完成排序、分治、动态规划、贪心、图与最短路径练习。",
        ),
        _course(
            "6.1800", "Computer Systems Engineering", 12, "CI-M · 与 6.1810、6.5831 三选一",
            "读 6.1800 课程页：CI-M；与 6.1810、6.5831 三选一（12 units）。",
            "完成案例分析与写作练习。",
        ),
        _course(
            "6.3700", "Introduction to Probability", 12,
            "与 6.3800、18.05、18.06、18.C06 五选一",
            "读 6.3700 课程页：与 6.3800、18.05、18.06、18.C06 五选一（12 units）。",
            "完成概率、期望与马尔可夫链练习。",
        ),
        _course(
            "18.06", "Linear Algebra", 12, "线性代数",
            "读 18.06 课程页（12 units）。", "完成矩阵、特征值与奇异值分解练习。",
        ),
    ],
    "ch3": [
        _course(
            "6.5831", "Database Systems", 12, "也用于 6.1800 的三选一",
            "读 6.5831 课程页：也用于 6.1800 的三选一（12 units）。", "完成学期项目与论文。",
        ),
        _course(
            "6.1810", "Operating System Engineering", 12, "xv6 内核 Lab",
            "读 6.1810 课程页（12 units）。", "完成 Lab：扩展 xv6 内核。",
        ),
        _course(
            "6.1600", "Foundations of Computer Security", 12, "系统安全",
            "读 6.1600 课程页（12 units）。", "完成 Lab：构建并攻击安全系统。",
        ),
        _course(
            "6.5081", "Multicore Programming", 12, "多核编程",
            "读 6.5081 课程页（12 units）。", "在多核机器上完成系列编程作业。",
        ),
        _course(
            "6.1920", "Constructive Computer Architecture", 12, "体系结构",
            "读 6.1920 课程页（12 units）。", "完成 HDL 实验与多核设计项目。",
        ),
        _course(
            "6.1820[J]", "Mobile and Sensor Computing", 12, "移动与感知",
            "读 6.1820[J] 课程页（12 units）。", "完成实验与学期项目。",
        ),
    ],
    "ch4": [
        _course(
            "6.1040", "Software Design", 15, "个人项目 + 团队项目",
            "读 6.1040 课程页（15 units）。", "完成个人项目与团队项目。",
        ),
        _course(
            "6.1100", "Computer Language Engineering", 12, "先修 6.1020 与 6.1910",
            "读 6.1100 课程页：先修 6.1020 与 6.1910（12 units）。", "完成多人编译器项目。",
        ),
        _course(
            "6.3900", "Introduction to Machine Learning", 12,
            "先修 6.1000 或 6.1210，与 18.03 或 18.06",
            "读 6.3900 课程页：先修 6.1000 或 6.1210，与 18.03 或 18.06（12 units）。",
            "完成梯度法与神经网络练习。",
        ),
        _course(
            "6.4110", "Representation, Inference, and Reasoning in AI", 12, "约束与推断",
            "读 6.4110 课程页（12 units）。", "完成约束、推断与规划练习。",
        ),
        _course(
            "6.4300", "Introduction to Computer Vision", 12, "CI-M",
            "读 6.4300 课程页：CI-M（12 units）。", "完成图像与视频练习及报告。",
        ),
        _course(
            "6.4400", "Computer Graphics", 12, "先修 6.1010 与 18.06 或 18.C06",
            "读 6.4400 课程页：先修 6.1010 与 18.06 或 18.C06（12 units）。",
            "完成光线追踪与图形管线练习。",
        ),
        _course(
            "6.4610", "Natural Language Processing", 15, "先修 6.3900、6.3700 与 18.06",
            "读 6.4610 课程页：先修 6.3900、6.3700 与 18.06（15 units）。", "完成期末项目。",
        ),
        _course(
            "6.1400[J]", "Computability and Complexity Theory", 12, "与 6.1220[J] 二选一",
            "读 6.1400[J] 课程页：与 6.1220[J] 二选一（12 units）。",
            "完成自动机、图灵机与复杂度练习。",
        ),
    ],
}

# ==================== 关卡定义 ====================
#
# 顺序即通关顺序：前一关没过，后面的关卡一律 locked。
# target 允许写成字符串 —— 表示「目标值本身来自数据」（如测评目标分取用户自己填的 target）。
#
# ★ 关卡挂在上述 32 门课中的 12 门上（course 字段），别的课只作为地图内容出现，
#   不设通关线。每关的 checks 仍绑在真实数据表上（见 _metrics），
#   所以「这一关凭什么算过」是现算出来的真数据，不是手填的勾。
#   关卡顺序 = 先修顺序（后一关的课以前一关为前提）。

_CHAPTERS: list[dict[str, str]] = [
    {"id": "ch1", "name": "GIR 先修", "desc": "18.01、18.02、8.01、8.02、5.111、7.012 与 6.100A/B，8 门全院必修"},
    {
        "id": "ch2",
        "name": "6-3 核心",
        "desc": "6.1010、6.1020、6.1903、6.1910、6.1200、6.1210、6.1220、6.1800、6.3700、18.06，10 门核心",
    },
    {"id": "ch3", "name": "系统主干", "desc": "6.5831、6.1810、6.1600、6.5081、6.1920、6.1820，6 门系统课"},
    {
        "id": "ch4",
        "name": "高级选修收口",
        "desc": "6.1040、6.1100、6.3900、6.4110、6.4300、6.4400、6.4610、6.1400，8 门选修",
    },
]

_LEVELS: list[dict[str, Any]] = [
    {
        "id": "L01",
        "chapter": "ch1",
        "course": "6.100A",
        "name": "6.100A 编程导论",
        "desc": "Python 编程入门：先把这门课的讲义和作业题放进来，建 1 个知识库——资料归自己，回答才有依据。",
        "action": "/",
        "action_label": "去工作台",
        "checks": [{"key": "kb_count", "target": 1, "label": "知识库", "unit": "个"}],
    },
    {
        "id": "L02",
        "chapter": "ch1",
        "course": "6.100B",
        "name": "6.100B 计算思维",
        "desc": "到库里补齐 3 份资料（讲义、习题、笔记都算），缺哪一类就先补哪一类，别攒到最后一周。",
        "action": "/",
        "action_label": "去上传",
        "checks": [{"key": "kb_files", "target": 3, "label": "已入库资料", "unit": "份"}],
    },
    {
        "id": "L03",
        "chapter": "ch1",
        "course": "18.01",
        "name": "18.01 微积分",
        "desc": "带知识库问第一个问题，例如「这套作业第 3 题用哪条定理」：回答要能点回原文出处。",
        "action": "/",
        "action_label": "去提问",
        "checks": [{"key": "ask_count", "target": 1, "label": "已提问", "unit": "次"}],
    },
    {
        "id": "L04",
        "chapter": "ch2",
        "course": "6.1010",
        "name": "6.1010 编程基础",
        "desc": "生成一份课程计划：把每周要读的小节、要写的代码题号和复测日排进每天，别只写「复习编程」。",
        "action": "/cet",
        "action_label": "去生成计划",
        "checks": [{"key": "plan_count", "target": 1, "label": "备考计划", "unit": "份"}],
    },
    {
        "id": "L05",
        "chapter": "ch2",
        "course": "6.1020",
        "name": "6.1020 软件构建",
        "desc": "连续打卡 3 天，每天交一次小改动并写清改了什么、为什么：软件构建靠的是每天都动手。",
        "action": "/checkin",
        "action_label": "去打卡",
        "checks": [{"key": "streak", "target": 3, "label": "连续打卡", "unit": "天"}],
    },
    {
        "id": "L06",
        "chapter": "ch2",
        "course": "6.1200[J]",
        "name": "6.1200 计算机数学",
        "desc": "术语本里掌握 100 个词（命题、归纳、图、同余……），复习过至少一档才算掌握。",
        "action": "/cet",
        "action_label": "去背词",
        "checks": [{"key": "vocab_mastered", "target": 100, "label": "已掌握", "unit": "词"}],
    },
    {
        "id": "L07",
        "chapter": "ch2",
        "course": "6.1210",
        "name": "6.1210 算法导论",
        "desc": "录一次阶段测评分数，先知道自己站在哪：哪一类（排序、图、动态规划）错得最多，比总分有用。",
        "action": "/cet",
        "action_label": "去记分数",
        "checks": [{"key": "score_count", "target": 1, "label": "分数记录", "unit": "条"}],
    },
    {
        "id": "L08",
        "chapter": "ch3",
        "course": "6.1810",
        "name": "6.1810 操作系统工程",
        "desc": "限时做完 10 套 Lab 或往年卷，做完立刻对答案、记下漏掉的那一步：内核 Lab 的本事是改错题改出来的。",
        "action": "/cet",
        "action_label": "去刷真题",
        "checks": [{"key": "real_done", "target": 10, "label": "已完成真题", "unit": "套"}],
    },
    {
        "id": "L09",
        "chapter": "ch3",
        "course": "6.5831",
        "name": "6.5831 数据库系统",
        "desc": "累计稳固掌握 300 个词（复习到第二档以上）：这门课的术语是 B+ 树、WAL、隔离级别、范式这类。",
        "action": "/cet",
        "action_label": "去背词",
        "checks": [{"key": "vocab_solid", "target": 300, "label": "稳固掌握", "unit": "词"}],
    },
    {
        "id": "L10",
        "chapter": "ch3",
        "course": "6.1600",
        "name": "6.1600 计算机安全",
        "desc": "阶段测评的最高分达到你设定的目标线：先把线定下来，再让每次分数去够它。",
        "action": "/cet",
        "action_label": "去记分数",
        "checks": [
            {"key": "best_score", "target": "score_target", "label": "最高分", "unit": "分"},
        ],
    },
    {
        "id": "L11",
        "chapter": "ch4",
        "course": "6.4300",
        "name": "6.4300 视觉与报告（CI-M）",
        "desc": "攒 7 份每日总结：每份说清今天读完哪一节、做完哪一题、明天补哪一处——讲不清楚就是没学会。",
        "action": "/report",
        "action_label": "去看总结",
        "checks": [{"key": "report_count", "target": 7, "label": "每日总结", "unit": "份"}],
    },
    {
        "id": "L12",
        "chapter": "ch4",
        "course": "6.1400[J]",
        "name": "6.1400 理论收口",
        "desc": "走到最后一门课：启用 1 个每日委托并连续打卡 7 天，让它按 6-3 的进度替你排明天的读与做。",
        "action": "/delegate",
        "action_label": "去建委托",
        "checks": [
            {"key": "del_enabled", "target": 1, "label": "启用中的委托", "unit": "个"},
            {"key": "streak", "target": 7, "label": "连续打卡", "unit": "天"},
        ],
    },
]

_TOTAL = len(_LEVELS)
_DEFAULT_SCORE_TARGET = 425


# ==================== 表 ====================

def _ensure_path_tables() -> None:
    """只建一张表：记录每关**首次达成**的时间（幂等）。"""
    with store._get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS path_progress (
                owner_id TEXT NOT NULL,
                node_id  TEXT NOT NULL,
                done_at  INTEGER NOT NULL,
                PRIMARY KEY (owner_id, node_id)
            );
            """
        )


# ==================== 指标采集 ====================

def _kb_counts(uid: str) -> tuple[int, int]:
    """返回 (知识库个数, 已登记资料份数)。

    只读注册表（内存 + data/kb_*.json），**不开 Chroma collection**：
    路径页每打开一次就把所有向量库扫一遍，代价太大，而且会被磁盘 I/O 拖住。
    读不出来时降级成 0 —— 知识库清单坏了不该让整页 500，其余关卡照常算。
    """
    try:
        from kb import pipelines

        kb_ids = pipelines.owned_kb_ids(uid)
        if not kb_ids:
            return 0, 0
        # warmup() 正常在启动时已加载清单；测试进程或未跑 warmup 时补一次（幂等）。
        with pipelines._REGISTRY_LOCK:
            pipelines._load_files()
        files = sum(len(pipelines.get_file_names(uid, kb_id)) for kb_id in kb_ids)
        return len(kb_ids), files
    except Exception:
        return 0, 0


def _metrics(uid: str) -> dict[str, int]:
    """一次把所有关卡的度量值算出来。全靠聚合查询，不读 Chroma、不调模型。"""
    _ensure_path_tables()
    cet_svc._ensure_cet_tables()
    checkin_svc._ensure_checkin_tables()
    daily_svc._ensure_daily_tables()

    kb_count, kb_files = _kb_counts(uid)

    with store._get_conn() as conn:
        ask_count = conn.execute(
            "SELECT COUNT(*) AS n FROM messages m "
            "JOIN conversations c ON c.id = m.conversation_id "
            "WHERE c.owner_id = ? AND m.role = 'user'",
            (uid,),
        ).fetchone()["n"]
        plan_count = conn.execute(
            "SELECT COUNT(*) AS n FROM cet_plans WHERE owner_id = ?", (uid,)
        ).fetchone()["n"]
        # step 0 = 刚入本，未复习过；≥1 才算「过了一档」，≥2 才算稳。
        vocab_mastered = conn.execute(
            "SELECT COUNT(*) AS n FROM vocab_items WHERE owner_id = ? AND step >= 1", (uid,)
        ).fetchone()["n"]
        vocab_solid = conn.execute(
            "SELECT COUNT(*) AS n FROM vocab_items WHERE owner_id = ? AND step >= 2", (uid,)
        ).fetchone()["n"]
        score_rows = conn.execute(
            "SELECT score, target FROM cet_scores WHERE owner_id = ?", (uid,)
        ).fetchall()
        real_done = conn.execute(
            "SELECT COUNT(*) AS n FROM cet_tasks "
            "WHERE owner_id = ? AND module = '真题' AND done = 1",
            (uid,),
        ).fetchone()["n"]
        report_count = conn.execute(
            "SELECT COUNT(*) AS n FROM daily_reports WHERE owner_id = ? AND status = 'ready'",
            (uid,),
        ).fetchone()["n"]
        del_enabled = conn.execute(
            "SELECT COUNT(*) AS n FROM delegations WHERE owner_id = ? AND enabled = 1", (uid,)
        ).fetchone()["n"]

    # 模考目标：取用户自己填过的最高目标，没填过按 425（四六级及格线）兜底。
    score_target = max([int(r["target"] or _DEFAULT_SCORE_TARGET) for r in score_rows] or [_DEFAULT_SCORE_TARGET])
    best_score = max([int(r["score"] or 0) for r in score_rows] or [0])

    return {
        "kb_count": int(kb_count),
        "kb_files": int(kb_files),
        "ask_count": int(ask_count),
        "plan_count": int(plan_count),
        "streak": int(checkin_svc.compute_streak(uid).get("streak") or 0),
        "vocab_mastered": int(vocab_mastered),
        "vocab_solid": int(vocab_solid),
        "score_count": len(score_rows),
        "best_score": best_score,
        "score_target": score_target,
        "real_done": int(real_done),
        "report_count": int(report_count),
        "del_enabled": int(del_enabled),
    }


# ==================== 聚合 ====================

def _resolve_target(raw: Any, m: dict[str, int]) -> int:
    """target 允许是数字或指标名（如 "score_target" 由用户数据决定）。"""
    if isinstance(raw, str):
        return int(m.get(raw) or 0)
    return int(raw)


def _evaluate(spec: dict[str, Any], m: dict[str, int]) -> dict[str, Any]:
    """算一关的完成情况 + 展示文案。"""
    checks: list[dict[str, Any]] = []
    ratio = 1.0
    for c in spec["checks"]:
        target = _resolve_target(c["target"], m)
        value = int(m.get(c["key"]) or 0)
        passed = value >= target if target > 0 else True
        share = 1.0 if target <= 0 else max(0.0, min(1.0, value / target))
        ratio = min(ratio, share)
        checks.append(
            {
                "key": c["key"],
                "label": c["label"],
                "unit": c["unit"],
                "value": value,
                "target": target,
                "passed": passed,
            }
        )

    ok = all(c["passed"] for c in checks)
    # 文案取「第一项未达成」的条件，避免多条件关卡显示成一串数字。
    focus = next((c for c in checks if not c["passed"]), checks[0] if checks else None)
    detail = ""
    if focus:
        detail = f"{focus['label']} {focus['value']} / {focus['target']} {focus['unit']}"
    return {
        "ok": ok,
        "ratio": round(ratio, 4),
        "percent": int(round(ratio * 100)),
        "checks": checks,
        "detail": detail,
    }


def overview(uid: str) -> dict[str, Any]:
    """路径页首屏：四个分支的 32 门课 / 12 关三态 / 总进度 / 当前该做哪一关。"""
    m = _metrics(uid)

    evs = [_evaluate(spec, m) for spec in _LEVELS]
    # 第一个没达成的关卡 = 「当前该做的那一关」（进度条下面那个 CTA）
    first_open = next((i for i, ev in enumerate(evs) if not ev["ok"]), None)

    levels: list[dict[str, Any]] = []
    done_ids: list[str] = []
    for i, (spec, ev) in enumerate(zip(_LEVELS, evs, strict=False)):
        if ev["ok"]:
            status = "done"
            done_ids.append(spec["id"])
        elif i == first_open or ev["percent"] > 0:
            # 已经开始做的关卡不该显示成「未解锁」——那是在说用户没动手，而事实是
            # 他走了 45%，只是还没到线。只有一步没走的关卡才配得上「未解锁」。
            status = "current"
        else:
            status = "locked"
        levels.append(
            {
                "id": spec["id"],
                "chapter": spec["chapter"],
                "course": spec["course"],
                "name": spec["name"],
                "desc": spec["desc"],
                "action": spec["action"],
                "action_label": spec["action_label"],
                "status": status,
                "detail": ev["detail"],
                "percent": ev["percent"],
                "checks": ev["checks"],
                "done_at": None,
            }
        )

    # 只落「首次达成时间」：INSERT OR IGNORE，已存在就不覆盖。
    now = int(time.time())
    if done_ids:
        with store._get_conn() as conn:
            for lid in done_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO path_progress(owner_id, node_id, done_at) VALUES (?, ?, ?)",
                    (uid, lid, now),
                )

    done_at: dict[str, int] = {}
    with store._get_conn() as conn:
        for r in conn.execute(
            "SELECT node_id, done_at FROM path_progress WHERE owner_id = ?", (uid,)
        ).fetchall():
            done_at[r["node_id"]] = int(r["done_at"])
    for lv in levels:
        # 条件可能回退（如连续打卡断掉）：只有仍然达成的关卡才挂时间戳。
        lv["done_at"] = done_at.get(lv["id"]) if lv["status"] == "done" else None

    chapters = []
    for ch in _CHAPTERS:
        lv = [x for x in levels if x["chapter"] == ch["id"]]
        # 课程只带「哪一关挂在它身上」，关卡本身的状态在上面的 levels 里 ——
        # 两边各带一份会让同一门课的进度出现两个可能不一致的来源。
        gate_of = {x["course"]: x["id"] for x in lv}
        chapters.append(
            {
                **ch,
                "levels": lv,
                "done": sum(1 for x in lv if x["status"] == "done"),
                "total": len(lv),
                "courses": [
                    {**c, "gate": gate_of.get(c["code"])} for c in _COURSES[ch["id"]]
                ],
            }
        )

    done = len(done_ids)
    # 指路用「第一个没达成的关卡」，不是「第一个 current」：
    # 顺序上更早的关卡哪怕已有进展，也仍然是该先补的那一关。
    current = levels[first_open] if first_open is not None else None
    return {
        "progress": {
            "done": done,
            "total": _TOTAL,
            "percent": int(round(done / _TOTAL * 100)) if _TOTAL else 0,
        },
        "chapters": chapters,
        "current": current,
        "today": quota.day_key(),
        "metrics": m,
        "course_total": sum(len(v) for v in _COURSES.values()),
        "chart": DEGREE_CHART,
    }
