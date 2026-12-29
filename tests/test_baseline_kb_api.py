"""行为基线（characterization tests）：知识库上传/入库接口。

只直接调用 `api.kb` 里的 async 端点函数（显式传 uid，绕过鉴权依赖），
不启 HTTP 服务、不联网、不调真 LLM：embedding 换确定性假实现，
chroma / 数据目录全部落在临时目录。

钉住的是"入库这条链路的可观测结果"：响应结构、文件记录内容、rebuild 的
retain 语义、校验失败的分支与状态码、以及**中途失败时前面已成功文件的记录
是否保留**（这条最容易在"批量写盘"类优化里被改坏）。
"""

import asyncio
import os
import sys
import tempfile
from io import BytesIO

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.config as config  # noqa: E402

# 必须在 import pipelines / rag_core 之前把落盘位置换到临时目录
_TMP = tempfile.mkdtemp(prefix="baomi_kb_baseline_")
config.PROJECT_ROOT = os.path.join(_TMP, "proj")
config.PERSIST_DIR = os.path.join(_TMP, "proj", "chroma_db")
config.DATA_DIR = os.path.join(_TMP, "proj", "data")
config.DOWNLOAD_DIR = os.path.join(_TMP, "proj", "downloads")
os.makedirs(config.DATA_DIR, exist_ok=True)

import pytest  # noqa: E402
from fastapi import HTTPException, UploadFile  # noqa: E402
from langchain_core.embeddings import DeterministicFakeEmbedding  # noqa: E402

import api.kb as kb_api  # noqa: E402
import kb.pipelines as pipelines  # noqa: E402
import kb.rag_core as rc  # noqa: E402

rc.get_embeddings = lambda: DeterministicFakeEmbedding(size=64)

OWNER = "u_baseline"


def _uf(name: str, text: str) -> UploadFile:
    return UploadFile(filename=name, file=BytesIO(text.encode("utf-8")))


def _no_quota(monkeypatch):
    """配额只跟"能不能上传"有关，跟入库结果无关；这里让它一律放行且不记账。"""
    monkeypatch.setattr(kb_api.quota, "guard", lambda *a, **k: None)
    monkeypatch.setattr(kb_api.quota, "bump_usage", lambda *a, **k: None)
    monkeypatch.setattr(kb_api.quota, "consume", lambda *a, **k: None)


def _upload(kb_id, files, mode="append", chunk_size=500, chunk_overlap=50):
    return asyncio.run(
        kb_api.upload_and_build(kb_id, files, chunk_size, chunk_overlap, mode, OWNER)
    )


# ==================== 上传：响应结构与文件记录 ====================


def test_upload_response_shape_and_records(monkeypatch):
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "基线库")

    out = _upload(kb_id, [_uf("a.txt", "甲" * 300), _uf("b.txt", "乙" * 300)])

    assert set(out) == {"kb_id", "chunks", "files", "warnings"}
    assert out["warnings"] == [], "普通文本文件不该带扫描版提示"
    assert out["kb_id"] == kb_id
    assert out["files"] == ["a.txt", "b.txt"]
    assert out["chunks"] > 0

    recs = pipelines.get_files(OWNER, kb_id)
    assert [r["name"] for r in recs] == ["a.txt", "b.txt"]
    assert all(r["origin"] == "upload" for r in recs)
    assert all(r["chunks"] > 0 for r in recs)
    assert all(isinstance(r["added_at"], int) for r in recs)
    # 原始文件留档：rebuild 要靠它重新分片
    for name in ("a.txt", "b.txt"):
        assert os.path.exists(pipelines.source_path(kb_id, name))


def test_upload_same_name_preserves_both_files(monkeypatch):
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "重名库")
    for text in ("甲版内容", "乙版内容", "乙版内容", "甲版内容"):
        _upload(kb_id, [_uf("讲义.txt", text)])

    pipe = pipelines.get_or_create(OWNER, kb_id)
    assert set(pipelines.get_file_names(OWNER, kb_id)) == {"讲义.txt", "讲义 (2).txt"}
    for name, text in [("讲义.txt", "甲版内容"), ("讲义 (2).txt", "乙版内容")]:
        with open(pipelines.source_path(kb_id, name), encoding="utf-8") as f:
            assert f.read() == text
        assert [c["text"] for c in pipe.get_source_chunks(name)] == [text]


def test_upload_same_batch_and_missing_original(monkeypatch):
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "批内重名")
    name = "课" * 80 + ".txt"
    second = "课" * 76 + " (2).txt"
    third = "课" * 76 + " (3).txt"
    _upload(kb_id, [_uf(name, text) for text in ("甲", "乙", "乙", "丙")])
    assert set(pipelines.get_file_names(OWNER, kb_id)) == {name, second, third}
    os.unlink(pipelines.source_path(kb_id, name))
    _upload(kb_id, [_uf(name, "丙")])
    assert set(pipelines.get_file_names(OWNER, kb_id)) == {name, second, third}
    _upload(kb_id, [_uf(name, "丁")])
    pipe = pipelines.get_or_create(OWNER, kb_id)
    assert pipe.get_source_chunks(name)[0]["text"] == "甲"
    assert pipe.get_source_chunks("课" * 76 + " (4).txt")[0]["text"] == "丁"


def test_async_upload_uses_distinct_names_and_never_overwrites(monkeypatch):
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "异步同名")
    _upload(kb_id, [_uf("A.txt", "甲"), _uf("A (2).txt", "乙")])
    saved = []

    def submit(uid, kid, items, *args):
        saved.extend(items)
        return "job", "run"

    monkeypatch.setattr(kb_api.kb_upload, "submit_upload", submit)
    asyncio.run(kb_api.upload_and_build_async(
        kb_id, [_uf("A.txt", "丙"), _uf("A.txt", "丙")], 500, 50, "append", OWNER
    ))
    assert saved == [(pipelines.source_path(kb_id, "A (3).txt"), "A (3).txt")]
    for name, expected in [("A.txt", "甲"), ("A (2).txt", "乙"), ("A (3).txt", "丙")]:
        with open(pipelines.source_path(kb_id, name), encoding="utf-8") as f:
            assert f.read() == expected


def test_rebuild_name_conflict_keeps_original(monkeypatch):
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "重建保护")
    _upload(kb_id, [_uf("same.txt", "旧内容")])
    with pytest.raises(HTTPException) as exc:
        _upload(kb_id, [_uf("same.txt", "新内容")], mode="rebuild")
    assert exc.value.status_code == 409
    with open(pipelines.source_path(kb_id, "same.txt"), encoding="utf-8") as f:
        assert f.read() == "旧内容"


def test_rebuild_parse_failure_keeps_entire_old_library(monkeypatch):
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "重建失败库")
    _upload(kb_id, [_uf("old.txt", "旧内容")])
    pipe = pipelines.get_or_create(OWNER, kb_id)
    before = pipe.get_source_chunks("old.txt")
    records = pipelines.get_files(OWNER, kb_id)
    with pytest.raises(HTTPException):
        _upload(kb_id, [_uf("new.txt", "新内容"), _uf("empty.txt", "")], mode="rebuild")
    assert pipe.get_source_chunks("old.txt") == before
    assert pipelines.get_files(OWNER, kb_id) == records


def test_upload_rebuild_retains_only_uploaded(monkeypatch):
    """rebuild 模式下，本次没上传的旧记录要一并清掉。"""
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "重建库")

    _upload(kb_id, [_uf("old.txt", "老内容" * 40)])
    _upload(kb_id, [_uf("new.txt", "新内容" * 40)], mode="rebuild")

    assert [r["name"] for r in pipelines.get_files(OWNER, kb_id)] == ["new.txt"]


# ==================== 上传：校验分支 ====================


def test_upload_validation_errors(monkeypatch):
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "校验库")

    with pytest.raises(HTTPException) as e1:
        _upload(kb_id, [])
    assert (e1.value.status_code, e1.value.detail) == (400, "未上传任何文件")

    with pytest.raises(HTTPException) as e2:
        _upload(kb_id, [_uf("a.txt", "内容")], mode="replace")
    assert (e2.value.status_code, e2.value.detail) == (400, "mode 只能是 append 或 rebuild")

    # docx/xlsx/pptx 已在白名单里（走 zip+xml 抽取），这里用一个真不支持的格式
    with pytest.raises(HTTPException) as e3:
        _upload(kb_id, [_uf("a.exe", "内容")])
    assert e3.value.status_code == 400
    assert e3.value.detail.startswith("不支持的文件格式：.exe")

    # 校验失败一个字节都不该落盘
    assert os.listdir(pipelines.ensure_source_dir(kb_id)) == []


def test_upload_not_owner_is_404(monkeypatch):
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "别人库")
    with pytest.raises(HTTPException) as ei:
        asyncio.run(
            kb_api.upload_and_build(kb_id, [_uf("a.txt", "x")], 500, 50, "append", "u_other")
        )
    assert ei.value.status_code == 404


# ==================== 上传：中途失败时已成功文件的记录要保留 ====================


def test_upload_partial_failure_keeps_first_record(monkeypatch):
    """★ 第 2 个文件建索引抛错时，第 1 个文件已经登记进 kb_files.json 的记录必须还在。

    这是"文件记录批量化写盘"类优化最容易改坏的地方：把多次写合并成一次时，
    若把写盘放到循环之外且没有 finally 兜底，异常路径会把第一条记录一起丢掉。
    """
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "半途失败库")

    class _FlakyPipe:
        def __init__(self):
            self.calls = 0

        def build_index(self, *a, **k):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("模拟第二个文件入库失败")
            return 3

    monkeypatch.setattr(kb_api.pipelines, "get_or_create", lambda owner, kid: _FlakyPipe())

    with pytest.raises(HTTPException) as ei:
        _upload(kb_id, [_uf("ok.txt", "第一个" * 40), _uf("bad.txt", "第二个" * 40)])
    assert ei.value.status_code == 500

    assert [r["name"] for r in pipelines.get_files(OWNER, kb_id)] == ["ok.txt"]


# ==================== 同步问答端点 ====================


def test_query_kb_returns_answer_and_refs(monkeypatch):
    """★ 阶段 4 修复后的行为：`/api/kb/{kb_id}/query` 正常返回 {answer, refs}。

    修复前这里必然 500——端点调用的是已在死代码清理中删掉的 `RagPipeline.answer`，
    AttributeError 被端点末尾的 `except Exception` 兜成了 500。
    现在按删除前的实现恢复了该方法，用假 LLM 顶掉真实调用，断言返回结构与 refs 文案。
    """
    _no_quota(monkeypatch)
    kb_id, _ = pipelines.create_kb(OWNER, "问答库")
    _upload(kb_id, [_uf("a.txt", "苞米的种植密度一般每亩 3500 到 4000 株。" * 15)])

    class _Resp:
        content = "每亩 3500 到 4000 株。"

    class _FakeLLM:
        def invoke(self, messages):
            # 与 build_sources 同口径的组装：system + user 两条
            assert isinstance(messages, list) and len(messages) == 2
            return _Resp()

    monkeypatch.setattr(rc, "get_llm", lambda *a, **k: _FakeLLM())

    out = asyncio.run(kb_api.query_kb(kb_id, "苞米种植密度", 3, OWNER))

    assert out["answer"] == "每亩 3500 到 4000 株。"
    assert out["refs"].startswith("**[1]** a.txt ｜ ")
    # 假 embedding 的向量未归一化 → 距离越界、相似度换算不了 → 整段 score 省掉（既有约定）
    assert "score=" not in out["refs"].split("\n")[0]


def test_rename_preserves_files_retrieval_and_reusing_old_name(monkeypatch):
    _no_quota(monkeypatch)
    old = "对话沉淀 · 数据采集期末准备"
    new = "数据采集期末复习资料库"
    kid, _ = pipelines.create_kb(OWNER, old)
    _upload(kid, [_uf("期末笔记.txt", "采集数据后要清洗和去重。" * 20)])
    before = pipelines.get_files(OWNER, kid).copy()
    req = kb_api.CreateKbRequest(name=f" {new} ")
    out = asyncio.run(kb_api.rename_kb(kid, req, OWNER))
    assert out == {"kb_id": kid, "name": new}
    assert pipelines.name_of(kid) == new
    assert pipelines.create_kb(OWNER, new)[0] == kid
    other, _ = pipelines.create_kb(OWNER, old)
    assert other != kid and pipelines.get_files(OWNER, other) == []
    assert pipelines.get_files(OWNER, kid) == before
    hits = pipelines.get_or_create(OWNER, kid).retrieve_with_score("采集数据", 3)
    assert hits and "清洗和去重" in hits[0][0].page_content


def test_kb_rename_errors(monkeypatch):
    kid, _ = pipelines.create_kb(OWNER, "改名测试")
    pipelines.create_kb(OWNER, "已存在")
    for uid, name, status in [
        ("other", "外部修改", 404), (OWNER, " 已存在 ", 409),
        (OWNER, "   ", 400), (OWNER, "a" * 41, 400),
    ]:
        with pytest.raises(HTTPException) as exc:
            asyncio.run(kb_api.rename_kb(kid, kb_api.CreateKbRequest(name=name), uid))
        assert exc.value.status_code == status
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr(pipelines, "_atomic_write_json", fail)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(kb_api.rename_kb(kid, kb_api.CreateKbRequest(name="不能保存"), OWNER))
    assert exc.value.status_code == 503
    assert pipelines.name_of(kid) == "改名测试"


def test_partial_share_cached_retrieval(monkeypatch):
    _no_quota(monkeypatch)
    import core.session
    monkeypatch.setattr(core.session, "get_user_tags", lambda *a, **k: [])
    kid, _ = pipelines.create_kb(OWNER, "分享验证")
    _upload(kid, [_uf("open.txt", "练习资料 ABC123" * 20), _uf("secret.txt", "答案 SECRET987" * 20)])
    from fastapi import HTTPException
    other = "another_student"
    pipelines.set_public(OWNER, kid, True)
    reader = pipelines.get_or_create(other, kid, allow_public=True)

    def sources(pipe):
        return {d.metadata["source"] for d, _ in pipe.retrieve_with_score("SECRET987", 32, other)}

    assert "secret.txt" in sources(reader)
    kb_api._library_state(OWNER, kid, share=kb_api.FileShare(visible=["open.txt"]))
    pipelines._load_public()
    layout = kb_api.LibraryLayout(
        revision=0, folders={"a": ["Exercises", "", "folder"], "b": ["Private", "", "folder"]},
        paths={"open.txt": "a", "secret.txt": "b"}, labels={"secret.txt": "SecretLabel"})
    kb_api._library_state(OWNER, kid, layout=layout)
    detail = asyncio.run(kb_api.get_official_kb(kid, other))
    assert [f["name"] for f in detail["files"]] == ["open.txt"]
    assert detail["files"][0]["trail"] == [{"title": "Exercises", "group": False}]
    assert "Private" not in str(detail) and "SecretLabel" not in str(detail)
    assert sources(reader) == {"open.txt"}
    assert "secret.txt" in sources(pipelines.get_or_create(OWNER, kid))
    assert reader.get_source_chunks("secret.txt") == []
    assert {x["name"] for x in reader.list_sources()} == {"open.txt"}
    with pytest.raises(HTTPException) as exc:
        kb_api._library_state(other, kid)
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException):
        kb_api._official_file_record(OWNER, kid, "secret.txt")
    pipelines.set_public(OWNER, kid, False)
    assert not sources(reader)
    pipelines.delete_kb(OWNER, kid)


def test_ai_plan_only_suggests(monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    import core.llm
    _no_quota(monkeypatch)
    kid, _ = pipelines.create_kb(OWNER, "智能整理")
    _upload(kid, [_uf("a.txt", "课程资料" * 20)])
    req = kb_api.OrganizeSuggestion(names=["a.txt"])
    reply = SimpleNamespace(content='[[0,"课件","",""]]')
    monkeypatch.setattr(core.llm, "get_llm", lambda **kw: SimpleNamespace(invoke=lambda m: reply))
    assert kb_api.suggest_organization(kid, req, OWNER)["rows"][0][1] == "课件"
    assert kb_api._library_state(OWNER, kid)["folders"] == {}
    with pytest.raises(HTTPException):
        kb_api.suggest_organization(kid, req, "other")
    reply.content = '[[2,"错误","",""]]'
    with pytest.raises(HTTPException):
        kb_api.suggest_organization(kid, req, OWNER)
    pipelines.delete_kb(OWNER, kid)


def test_organize_retry_boundary(monkeypatch, caplog):
    from types import SimpleNamespace

    import core.llm
    _no_quota(monkeypatch)
    kid, _ = pipelines.create_kb(OWNER, "重试边界")
    _upload(kid, [_uf("private.txt", "课程资料" * 20)])
    req = kb_api.OrganizeSuggestion(names=["private.txt"])
    calls = []
    replies = iter(["bad", '[[0,"课件","",""]]'])

    def invoke(messages):
        calls.append(1)
        if len(calls) > 2:
            raise ValueError("private.txt")
        return SimpleNamespace(content=next(replies))

    monkeypatch.setattr(core.llm, "get_llm", lambda **kw: SimpleNamespace(invoke=invoke))
    assert kb_api.suggest_organization(kid, req, OWNER)["rows"][0][1] == "课件"
    assert len(calls) == 2
    with pytest.raises(HTTPException) as err:
        kb_api.suggest_organization(kid, req, OWNER)
    assert err.value.status_code == 502 and len(calls) == 3
    assert "invalid response" in caplog.text and "provider failure" in caplog.text
    assert "private.txt" not in caplog.text
    pipelines.delete_kb(OWNER, kid)


def test_ai_plan_quota_and_single_row_compat(monkeypatch):
    """AI 整理扣 1 次问答额度、本地整理不扣；模型对单文件返回扁平单条时可兼容。"""
    from types import SimpleNamespace

    from fastapi import HTTPException

    import core.llm

    calls = []
    monkeypatch.setattr(kb_api.quota, "guard", lambda *a, **k: None)
    monkeypatch.setattr(kb_api.quota, "bump_usage", lambda *a, **k: None)
    monkeypatch.setattr(
        kb_api.quota, "consume", lambda uid, kind, n=1: calls.append((uid, kind, n))
    )
    kid, _ = pipelines.create_kb(OWNER, "智能整理额度")
    _upload(kid, [_uf("a.txt", "课程资料" * 20)])
    def asks():
        return [c for c in calls if c[1] == "ask"]
    assert asks() == []  # 上传入库只记 upload，不消耗问答额度
    # 本地整理（目录/分组/标签落盘）不消耗额度
    out = kb_api._library_state(
        OWNER,
        kid,
        kb_api.LibraryLayout(
            folders={"f1": ["课件", "", "folder"]},
            paths={"a.txt": "f1"},
            labels={"a.txt": "v1"},
            revision=0,
        ),
    )
    assert out["revision"] == 1
    assert asks() == []
    # AI 整理：只返回建议不改目录，且恰好扣一次 ask 额度
    req = kb_api.OrganizeSuggestion(names=["a.txt"])
    reply = SimpleNamespace(content='[0,"课件","",""]')
    monkeypatch.setattr(core.llm, "get_llm", lambda **kw: SimpleNamespace(invoke=lambda m: reply))
    assert kb_api.suggest_organization(kid, req, OWNER)["rows"] == [[0, "课件", "", ""]]
    assert asks() == [(OWNER, "ask", 1)]
    assert kb_api._library_state(OWNER, kid)["folders"] == {"f1": ["课件", "", "folder"]}
    # 非库主在额度校验之前就被拒绝
    with pytest.raises(HTTPException):
        kb_api.suggest_organization(kid, req, "other")
    assert asks() == [(OWNER, "ask", 1)]
    reply.content = '[[0,"课件",1,""]]'  # 字段类型错误仍拒绝
    with pytest.raises(HTTPException):
        kb_api.suggest_organization(kid, req, OWNER)
    pipelines.delete_kb(OWNER, kid)


def test_library_layout_roundtrip_validation_and_no_side_effects(monkeypatch):
    """目录/分组/标签持久化、乐观锁冲突、非法结构 400，且不影响文件与公开状态。"""
    _no_quota(monkeypatch)
    kid, _ = pipelines.create_kb(OWNER, "目录测试")
    _upload(kid, [_uf("a.txt", "甲" * 30), _uf("b.txt", "乙" * 30)])
    before_files = pipelines.get_files(OWNER, kid)
    before_public = pipelines.public_meta(kid)
    before_chunks = pipelines.get_or_create(OWNER, kid).count()

    first = kb_api.LibraryLayout(
        folders={"f1": ["课件", "", "folder"], "g1": ["第一讲", "f1", "group"]},
        paths={"a.txt": "g1"},
        labels={"a.txt": "v1"},
        revision=0,
    )
    out = kb_api._library_state(OWNER, kid, first)
    assert out["revision"] == 1
    assert out["folders"] == first.folders and out["paths"] == {"a.txt": "g1"}
    assert out["labels"] == {"a.txt": "v1"}
    assert out["visible"] == []  # 未公开时目录操作不会顺带公开文件
    assert kb_api._library_state(OWNER, kid)["folders"] == first.folders  # 落盘可重读

    with pytest.raises(HTTPException) as exc:
        kb_api._library_state(OWNER, kid, first)  # revision 0 已过期
    assert exc.value.status_code == 409

    cyclic = first.model_copy(
        update={"revision": 1, "folders": {"x": ["X", "y", "folder"], "y": ["Y", "x", "folder"]}}
    )
    with pytest.raises(HTTPException) as exc:
        kb_api._library_state(OWNER, kid, cyclic)
    assert exc.value.status_code == 400

    ghost = first.model_copy(update={"revision": 1, "folders": {}, "paths": {"a.txt": "nope"}})
    with pytest.raises(HTTPException) as exc:
        kb_api._library_state(OWNER, kid, ghost)
    assert exc.value.status_code == 400

    # 再应用一次布局（移动文件）→ 撤销 = 用当前 revision 重新提交上一版布局
    second = first.model_copy(update={"revision": 1, "paths": {"a.txt": "f1"}})
    out2 = kb_api._library_state(OWNER, kid, second)
    assert out2["revision"] == 2 and out2["paths"] == {"a.txt": "f1"}
    undo = kb_api.LibraryLayout(
        folders=out["folders"], paths=out["paths"], labels=out["labels"], revision=out2["revision"]
    )
    out3 = kb_api._library_state(OWNER, kid, undo)
    assert out3["revision"] == 3 and out3["paths"] == {"a.txt": "g1"}

    assert pipelines.get_files(OWNER, kid) == before_files
    assert pipelines.public_meta(kid) == before_public
    assert pipelines.get_or_create(OWNER, kid).count() == before_chunks
    pipelines.delete_kb(OWNER, kid)
