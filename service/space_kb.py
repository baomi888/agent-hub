"""按空间、成员、文件版本授权。向量查询和模型调用期间不持有数据库事务。"""

import hashlib
import time
from uuid import uuid4

from fastapi import HTTPException

from core import account, quota
from kb import pipelines
from service import coverage, invite_points, points
from service.recruit_spaces import audit, member, require, transaction


def _contributor(db, uid, space):
    member(db, uid, space)
    require(db.execute("SELECT 1 FROM users WHERE id=? AND status=?", (uid, account.STATUS_ENABLE)).fetchone())


def _version(ids):
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def _source(grant):
    """只允许库主实际上传的单个来源。片段 ID 变化即视为另一个版本。"""
    uid, kid, name = grant["contributor"], grant["kb_id"], grant["source"]
    require(not pipelines.is_public(kid))
    require(any(f["name"] == name and f["origin"] == "upload" for f in pipelines.get_files(uid, kid)))
    try:
        pipe = pipelines.get_or_create(uid, kid)
    except pipelines.NotOwned:
        raise HTTPException(404, detail="unavailable") from None
    ids = pipe.source_ids(name)
    require(ids)
    version = _version(ids)
    require(grant.get("version", version) == version)
    return pipe, ids, version


def _summary(g):
    return {key: g[key] for key in ("id", "source", "version", "preview", "model", "expires_at", "status")}


def submit(owner, space, body):
    with transaction() as db:
        member(db, owner, space)
    grant = dict(body.model_dump(), id=uuid4().hex, space_id=space, contributor=owner, status="pending")
    _, _, grant["version"] = _source(grant)
    with transaction(True) as db:
        _contributor(db, owner, space)
        require(not pipelines.is_public(body.kb_id))
        now = int(time.time())
        require(body.expires_at > now, "expired", 422)
        duplicate = db.execute(
            """SELECT 1 FROM space_kb_grants WHERE space_id=? AND kb_id=? AND source=?
            AND version=? AND status!='revoked' AND expires_at>?""",
            (space, body.kb_id, body.source, grant["version"], now),
        ).fetchone()
        require(not duplicate, "already_submitted", 409)
        db.execute(
            """INSERT INTO space_kb_grants
            (id,space_id,contributor,kb_id,source,version,preview,model,expires_at,status,created_at)
            VALUES(:id,:space_id,:contributor,:kb_id,:source,:version,:preview,:model,:expires_at,:status,:created_at)""",
            grant | {"created_at": now},
        )
        audit(db, owner, grant["id"], "kb_submitted")
    return _summary(grant)


def _grant(db, space, gid):
    row = db.execute("SELECT * FROM space_kb_grants WHERE id=? AND space_id=?", (gid, space)).fetchone()
    require(row)
    return dict(row)


def _visible_rows(owner, space, pending):
    with transaction() as db:
        member(db, owner, space, {"admin"} if pending else None)
        now = time.time()
        return db.execute(
            """SELECT g.* FROM space_kb_grants g JOIN recruit_members m
            ON m.space_id=g.space_id AND m.user_id=g.contributor
            JOIN users u ON u.id=g.contributor AND u.status=1
            WHERE g.space_id=? AND g.status=? AND g.expires_at>? AND m.status='active'
            AND (m.expires_at IS NULL OR m.expires_at>?) ORDER BY g.created_at DESC""",
            (space, "pending" if pending else "active", now, now),
        ).fetchall()


def list_grants(owner, space, pending):
    valid = set()
    for row in _visible_rows(owner, space, pending):
        try:
            _source(dict(row))
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        else:
            valid.add(row["id"])
    # 索引读取期间可能发生退出或撤回。只取前后均可见的不可变授权。
    return [_summary(row) for row in _visible_rows(owner, space, pending) if row["id"] in valid]


def history(owner, space):
    """管理员可找回已过期、被替换或已撤回的授权编号，不返回正文。"""
    with transaction() as db:
        member(db, owner, space, {"admin"})
        rows = db.execute(
            "SELECT * FROM space_kb_grants WHERE space_id=? ORDER BY created_at DESC", (space,)
        ).fetchall()
    result = []
    for row in rows:
        item = _summary(row)
        if row["status"] != "revoked":
            if row["expires_at"] <= time.time():
                item["status"] = "expired"
            else:
                try:
                    _source(dict(row))
                except HTTPException as exc:
                    if exc.status_code != 404:
                        raise
                    item["status"] = "stale"
        result.append(item)
    with transaction() as db:
        member(db, owner, space, {"admin"})
    return result


def retire_deleted(owner, kid, source=None):
    with transaction(True) as db:
        rows = db.execute(
            """UPDATE space_kb_grants SET status='revoked' WHERE contributor=? AND kb_id=?
               AND status!='revoked' AND (? IS NULL OR source=?) RETURNING id""",
            (owner, kid, source, source),
        ).fetchall()
        for row in rows:
            audit(db, owner, row["id"], "kb_source_deleted")


def retire_replaced(owner, kid, *, include_missing=False):
    """读取索引后撤回旧授权。重建时还需撤回已从索引移除的来源。"""
    with transaction() as db:
        rows = db.execute(
            """SELECT id,source,version FROM space_kb_grants
            WHERE kb_id=? AND contributor=? AND status!='revoked' AND expires_at>?""",
            (kid, owner, time.time()),
        ).fetchall()
    if not rows:
        return
    pipe = pipelines.get_or_create(owner, kid)
    versions = {}
    for name in {row["source"] for row in rows}:
        ids = pipe.source_ids(name)
        if ids or include_missing:
            versions[name] = _version(ids)
    with transaction(True) as db:
        for row in rows:
            current = versions.get(row["source"])
            if not current or current == row["version"]:
                continue
            changed = db.execute(
                "UPDATE space_kb_grants SET status='revoked' WHERE id=? AND status!='revoked'", (row["id"],)
            )
            if changed.rowcount:
                audit(db, owner, row["id"], "kb_replaced")


def approve(owner, space, gid):
    g = _allowed(owner, space, gid, pending=True)
    require(owner != g["contributor"], "self_approval", 403)
    pipe, ids, _ = _source(g)
    digest = None
    if points.enabled(space):
        # 片段 ID、文件名随重传变化。仅用有序正文去重，不把资料写进积分库。
        chunks = pipe.get_source_chunks(g["source"])
        content = " ".join(" ".join(c["text"].split()) for c in chunks).strip()
        require(content and pipe.source_ids(g["source"]) == ids)
        digest = hashlib.sha256(content.encode()).hexdigest()
    with transaction(True) as db:
        member(db, owner, space, {"admin"})
        _contributor(db, g["contributor"], space)
        require(
            db.execute(
                """UPDATE space_kb_grants SET status='active',reviewer=?
            WHERE id=? AND status='pending' AND expires_at>?""",
                (owner, gid, time.time()),
            ).rowcount
        )
        if digest:
            points.record(db, owner, space, g["contributor"], "material", digest, gid)
        audit(db, owner, gid, "kb_approved")
    return {"id": gid, "status": "active"}


def revoke(owner, space, gid):
    with transaction(True) as db:
        g = _grant(db, space, gid)
        if g["contributor"] != owner:
            member(db, owner, space, {"admin"})
        if g["status"] != "revoked":
            db.execute("UPDATE space_kb_grants SET status='revoked' WHERE id=?", (gid,))
            audit(db, owner, gid, "kb_revoked")
    return {"id": gid, "status": "revoked"}


def _allowed(owner, space, gid, *, pending=False, purpose=None):
    with transaction() as db:
        return _check_allowed(db, owner, space, gid, pending=pending, purpose=purpose)


def _check_allowed(db, owner, space, gid, *, pending=False, purpose=None):
    member(db, owner, space, {"admin"} if pending else None)
    g = _grant(db, space, gid)
    require(g["status"] == ("pending" if pending else "active") and g["expires_at"] > time.time())
    _contributor(db, g["contributor"], space)
    if purpose:
        require(g[purpose])
    return g


def _recheck(owner, grant, purpose):
    # 先检查索引版本，最后读最新权限。撤权不必等待向量或模型调用完成。
    _source(grant)
    _allowed(owner, grant["space_id"], grant["id"], purpose=purpose)


def search(owner, space, gid, body):
    purpose = "model" if body.answer else "preview"
    g = _allowed(owner, space, gid, purpose=purpose)
    pipe, ids, _ = _source(g)
    quota.consume(owner, "ask")
    docs = pipe.retrieve_source(g["source"], ids, body.question, body.top_k)
    _recheck(owner, g, purpose)
    answer = None
    if body.answer:
        answer, _ = pipe.answer_from_docs(body.question, docs)
        _source(g)
        with transaction(True) as db:
            _check_allowed(db, owner, g["space_id"], g["id"], purpose=purpose)
            if answer and docs:
                coverage.learning(db, g["space_id"], owner)
                invite_points.learned(db, owner)
    citations = [
        {
            "chunk_id": doc.metadata["id"],
            "page": doc.metadata["page"],
            "text": doc.page_content if g["preview"] else None,
        }
        for doc, _ in docs
    ]
    return {"grant": _summary(g), "answer": answer, "citations": citations}


def citation(owner, space, gid, chunk_id):
    g = _allowed(owner, space, gid, purpose="preview")
    pipe, ids, _ = _source(g)
    require(chunk_id in ids)
    text = pipe.source_excerpt(g["source"], chunk_id)
    require(text)
    _recheck(owner, g, "preview")
    return {"grant": _summary(g), "chunk_id": chunk_id, "text": text}
