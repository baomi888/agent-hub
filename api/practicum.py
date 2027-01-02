import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core import account, session
from core.auth import get_current_user

router = APIRouter(dependencies=[Depends(get_current_user)])


def folder():
    return Path(__file__).resolve().parents[1] / "data" / "practice"


def catalog():
    return json.loads((folder() / "catalog.json").read_text(encoding="utf8"))


@router.get("")
def listing(owner: str = Depends(get_current_user)):
    data = catalog()
    with db() as conn:
        for course in data["courses"]:
            cid = course["id"]
            course["uploaded_at"] = (
                course.get("uploaded_at")
                or datetime.fromtimestamp((folder() / "catalog.json").stat().st_mtime, timezone.utc).isoformat()
            )
            course["favorited"] = bool(
                conn.execute("SELECT 1 FROM practicum_favorites WHERE owner=? AND course=?", (owner, cid)).fetchone()
            )
            course["favorites"] = conn.execute(
                "SELECT COUNT(*) FROM practicum_favorites WHERE course=?", (cid,)
            ).fetchone()[0]
            course["posts"] = conn.execute("SELECT COUNT(*) FROM practicum_posts WHERE course=?", (cid,)).fetchone()[0]
    return data


@router.get("/{case_id}/resource/{resource_id}")
def resource(case_id: str, resource_id: str):
    case = next((c for c in catalog()["cases"] if c["id"] == case_id), None)
    if not case:
        raise HTTPException(404)
    if resource_id == "video" and case.get("video"):
        return FileResponse(
            folder() / case_id / "teaching-video.mp4",
            media_type="video/mp4",
            headers={"Cache-Control": "private, no-store"},
        )
    if resource_id.startswith("page") and resource_id[4:].isdigit() and int(resource_id[4:]) < case["pages"]:
        return FileResponse(
            folder() / case_id / (resource_id + ".png"),
            media_type="image/png",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )
    if resource_id.startswith("code") and resource_id[4:] in [s["id"] for s in case["sources"]]:
        return {"text": (folder() / case_id / (resource_id + ".txt")).read_text(encoding="utf8")}
    raise HTTPException(404)


def db():
    conn = session._conn()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS practicum_favorites "
        "(owner TEXT NOT NULL, course TEXT NOT NULL, PRIMARY KEY(owner,course))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS practicum_posts "
        "(id TEXT PRIMARY KEY,owner TEXT NOT NULL,course TEXT NOT NULL,body TEXT NOT NULL,created TEXT NOT NULL)"
    )
    return conn


def check_course(course_id):
    if not any(c["id"] == course_id for c in catalog()["courses"]):
        raise HTTPException(404)


class FavoriteBody(BaseModel):
    favorited: bool


class CommentBody(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@router.put("/courses/{course_id}/favorite")
def favorite(owner: str = Depends(get_current_user), course_id: str = "", body: FavoriteBody = None):
    check_course(course_id)
    with db() as conn:
        if body.favorited:
            conn.execute("INSERT OR IGNORE INTO practicum_favorites(owner,course) VALUES (?,?)", (owner, course_id))
        else:
            conn.execute("DELETE FROM practicum_favorites WHERE owner=? AND course=?", (owner, course_id))
        n = conn.execute("SELECT COUNT(*) FROM practicum_favorites WHERE course=?", (course_id,)).fetchone()[0]
    return {"favorited": body.favorited, "favorites": n}


@router.get("/courses/{course_id}/comments")
def comments(owner: str = Depends(get_current_user), course_id: str = ""):
    check_course(course_id)
    with db() as conn:
        rows = conn.execute(
            "SELECT id,owner,body,created FROM practicum_posts WHERE course=? ORDER BY created DESC LIMIT 50",
            (course_id,),
        ).fetchall()
    results = []
    for r in rows:
        user = account.get_user(r[1]) or {}
        results.append(
            {
                "id": r[0],
                "text": r[2],
                "created": r[3],
                "mine": r[1] == owner,
                "author": user.get("nickname") or user.get("username") or "同学",
            }
        )
    return {"items": results}


@router.post("/courses/{course_id}/comments")
def comment(owner: str = Depends(get_current_user), course_id: str = "", body: CommentBody = None):
    check_course(course_id)
    text = body.text.strip()
    if not text:
        raise HTTPException(422, detail="请填写留言")
    with db() as conn:
        conn.execute(
            "INSERT INTO practicum_posts VALUES (?,?,?,?,?)",
            (uuid.uuid4().hex, owner, course_id, text, datetime.now(timezone.utc).isoformat()),
        )
    return {"ok": True}


@router.delete("/courses/{course_id}/comments/{post_id}")
def remove_comment(owner: str = Depends(get_current_user), course_id: str = "", post_id: str = ""):
    check_course(course_id)
    with db() as conn:
        cur = conn.execute(
            "DELETE FROM practicum_posts WHERE id=? AND course=? AND owner=?", (post_id, course_id, owner)
        )
        if not cur.rowcount:
            raise HTTPException(404)
    return {"ok": True}
