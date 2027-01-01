"""空间与招新。写操作先取得 SQLite 写锁，再查权限、时限、版本与名额。"""

import json
import time
from uuid import uuid4

from core.recruit_schema import Activity, Form
from service.recruit_spaces import audit, member, require, transaction, withdraw_ineligible


def create(owner, body):
    with transaction(True) as db:
        member(db, owner, body.space_id, {"admin", "editor"})
        aid = uuid4().hex
        db.execute(
            "INSERT INTO recruit_activities VALUES(?,?,?,'draft',1,?)",
            (aid, body.space_id, owner, body.model_dump_json()),
        )
        audit(db, owner, aid, "draft")
        return {"activity_id": aid, "state": "draft", "version": 1}


def activity(db, aid):
    row = db.execute("SELECT * FROM recruit_activities WHERE id=?", (aid,)).fetchone()
    require(row)
    return row, Activity.model_validate_json(row["body"])


def change_state(owner, aid, version, action):
    moves = {
        "publish": ({"draft"}, "published"),
        "pause": ({"published"}, "paused"),
        "resume": ({"paused"}, "published"),
        "cancel": ({"draft", "paused", "published"}, "cancelled"),
    }
    with transaction(True) as db:
        row, body = activity(db, aid)
        member(db, owner, row["space_id"], {"admin"})
        if action == "publish":
            require(row["author"] != owner, "self_approval", 403)
        sources, target = moves[action]
        require(row["version"] == version and row["state"] in sources, "version_or_state", 409)
        if target == "published":
            require(time.time() < body.closes_at, "closed", 409)
        db.execute("UPDATE recruit_activities SET state=?,version=version+1 WHERE id=?", (target, aid))
        audit(db, owner, aid, action, version + 1)
        return {"activity_id": aid, "version": version + 1, "state": target}


def visible(db, owner, aid):
    row, body = activity(db, aid)
    require(row["state"] in ("published", "paused"))
    if body.audience == "members":
        member(db, owner, row["space_id"])
    return row, body


def list_activities(owner, space, offset, limit, *, managing=False):
    """发现列表沿用详情权限，不写入访问或渠道统计。"""
    with transaction() as db:
        if managing:
            member(db, owner, space, {"admin"})
        now = time.time()
        rows = db.execute(
            """SELECT e.id AS activity_id,e.space_id,e.state,e.version,
                      json_extract(e.body,'$.title') AS title,
                      json_extract(e.body,'$.audience') AS audience,
                      json_extract(e.body,'$.opens_at') AS opens_at,
                      json_extract(e.body,'$.closes_at') AS closes_at
               FROM recruit_activities e LEFT JOIN recruit_members m
                 ON m.user_id=:owner AND m.space_id=e.space_id AND m.status='active'
                AND (m.expires_at IS NULL OR m.expires_at>:now)
               WHERE (:space IS NULL OR e.space_id=:space)
               AND (:managing OR (e.state IN ('published','paused')
                    AND (json_extract(e.body,'$.audience')='authenticated' OR m.user_id IS NOT NULL)))
               ORDER BY opens_at DESC,e.id LIMIT :take OFFSET :offset""",
            dict(owner=owner, space=space, managing=managing, now=now, take=limit + 1, offset=offset),
        ).fetchall()
        return {
            "items": [
                dict(row, can_submit=row["state"] == "published" and row["opens_at"] <= now < row["closes_at"])
                for row in rows[:limit]
            ],
            "next_offset": offset + limit if len(rows) > limit else None,
        }


def scan(aid, event):
    with transaction(True) as db:
        row = db.execute(
            "SELECT body FROM recruit_activities WHERE id=? AND state IN ('published','paused')", (aid,)
        ).fetchone()
        if row and event.channel in Activity.model_validate_json(row["body"]).channels:
            db.execute(
                """INSERT INTO recruit_scans SELECT ?,?,?
                   WHERE NOT EXISTS (SELECT 1 FROM recruit_scans WHERE activity_id=? AND event_id=?)""",
                (aid, event.channel, event.event_id, aid, event.event_id),
            )


def first_channel(db, aid, owner, channel):
    # 首次提交后固定来源，包括没有渠道的直接报名。
    prior = db.execute(
        """SELECT channel FROM recruit_applications WHERE activity_id=? AND user_id=?
        ORDER BY created_at,rowid LIMIT 1""",
        (aid, owner),
    ).fetchone()
    if prior:
        return prior[0]
    visit = db.execute("SELECT channel FROM recruit_visits WHERE activity_id=? AND user_id=?", (aid, owner)).fetchone()
    return (visit and visit[0]) or channel


def detail(owner, aid, channel):
    with transaction(True) as db:
        row, body = visible(db, owner, aid)
        source = first_channel(db, aid, owner, channel if channel in body.channels else None)
        db.execute(
            """INSERT INTO recruit_visits VALUES(?,?,?)
            ON CONFLICT(activity_id,user_id) DO UPDATE SET channel=excluded.channel
            WHERE recruit_visits.channel IS NOT excluded.channel""",
            (aid, owner, source),
        )
        receipt_row = db.execute(
            """SELECT * FROM recruit_applications WHERE activity_id=? AND user_id=?
            AND status!='withdrawn'""",
            (aid, owner),
        ).fetchone()
        now = time.time()
        return {
            **body.model_dump(exclude={"channels"}),
            "activity_id": aid,
            "state": row["state"],
            "version": row["version"],
            "form_version": 1,
            "can_submit": row["state"] == "published" and body.opens_at <= now < body.closes_at,
            "has_opened": now >= body.opens_at,
            "channel": source,
            "receipt": receipt(receipt_row) if receipt_row else None,
        }


def check_window(row, body):
    require(row["state"] == "published", "submissions_paused", 409)
    require(body.opens_at <= time.time() < body.closes_at, "closed", 409)


def check_job(db, aid, body, form, exclude=""):
    require(form.form_version == 1, "stale_form", 409)
    require(form.job in body.jobs, "unknown_job", 422)
    check_capacity(db, aid, body, form.job, exclude)


def check_capacity(db, aid, body, job, exclude):
    if body.audience == "members":
        withdraw_ineligible(db, activity=aid)
    used = db.execute(
        """SELECT COUNT(*) FROM recruit_applications WHERE activity_id=? AND job=?
        AND id!=? AND status NOT IN ('withdrawn','rejected','waitlisted')""",
        (aid, job, exclude),
    ).fetchone()[0]
    require(used < body.jobs[job], "full", 409)


def receipt(row):
    return {k: row[k] for k in ("id", "activity_id", "job", "status", "version", "created_at")} | {
        "query_path": "/api/me/applications/" + row["id"]
    }


def owned(db, owner, app_id):
    row = db.execute("SELECT * FROM recruit_applications WHERE id=? AND user_id=?", (app_id, owner)).fetchone()
    require(row)
    return row


def mine(owner, app_id=None):
    with transaction(True) as db:
        withdraw_ineligible(db, user=owner)
        if app_id is not None:
            return receipt(owned(db, owner, app_id))
        return [
            receipt(r)
            for r in db.execute(
                "SELECT * FROM recruit_applications WHERE user_id=? ORDER BY created_at DESC,id", (owner,)
            )
        ]


def save_form(db, app_id, version, form):
    data = form.model_dump(include=set(Form.model_fields))
    db.execute("INSERT INTO recruit_forms VALUES(?,?,?)", (app_id, version, json.dumps(data, ensure_ascii=False)))


def submit(owner, aid, form):
    with transaction(True) as db:
        key = (aid, owner, form.idempotency_key)
        prior = db.execute(
            """SELECT application_id FROM recruit_requests
            WHERE activity_id=? AND user_id=? AND request_key=?""",
            key,
        ).fetchone()
        if prior:
            return receipt(owned(db, owner, prior[0]))
        row, body = visible(db, owner, aid)
        active = db.execute(
            """SELECT * FROM recruit_applications WHERE activity_id=?
            AND user_id=? AND status!='withdrawn'""",
            (aid, owner),
        ).fetchone()
        if active:
            db.execute("INSERT INTO recruit_requests VALUES(?,?,?,?)", (*key, active["id"]))
            return receipt(active)
        check_window(row, body)
        check_job(db, aid, body, form)
        app_id = uuid4().hex
        channel = first_channel(db, aid, owner, form.channel if form.channel in body.channels else None)
        db.execute(
            """INSERT INTO recruit_applications
            (id,activity_id,user_id,job,status,version,created_at,channel,purge_at)
            VALUES(?,?,?,?,'submitted',1,?,?,?)""",
            (app_id, aid, owner, form.job, int(time.time()), channel, body.closes_at + 86400 * body.retention_days),
        )
        save_form(db, app_id, 1, form)
        db.execute("INSERT INTO recruit_requests VALUES(?,?,?,?)", (*key, app_id))
        audit(db, owner, app_id, "submitted")
        return receipt(owned(db, owner, app_id))


def revise(owner, app_id, version, form=None):
    with transaction(True) as db:
        app = owned(db, owner, app_id)
        aid = app["activity_id"]
        row, body = visible(db, owner, aid)
        require(app["version"] == version, "stale_application", 409)
        require(time.time() < body.closes_at, "closed", 409)
        if form is None:
            require(app["status"] in ("submitted", "interview", "waitlisted"), "invalid_state", 409)
            db.execute("UPDATE recruit_applications SET status='withdrawn',version=version+1 WHERE id=?", (app_id,))
            action = "withdrawn"
        else:
            check_window(row, body)
            require(app["status"] == "submitted", "invalid_state", 409)
            check_job(db, aid, body, form, app_id)
            save_form(db, app_id, version + 1, form)
            db.execute(
                "UPDATE recruit_applications SET job=?,reviewer=NULL,version=version+1 WHERE id=?", (form.job, app_id)
            )
            action = "edited"
        audit(db, owner, app_id, action, version + 1)
        return receipt(owned(db, owner, app_id))


def review_context(db, owner, app_id, assign=False):
    app = db.execute("SELECT * FROM recruit_applications WHERE id=? AND purge_at>?", (app_id, time.time())).fetchone()
    require(app and app["user_id"] != owner and app["status"] != "withdrawn")
    row, body = activity(db, app["activity_id"])
    require(row["state"] in ("published", "paused"))
    member(db, owner, row["space_id"], {"admin"} if assign else {"reviewer"})
    if body.audience == "members":
        member(db, app["user_id"], row["space_id"])
    require(assign or app["reviewer"] == owner)
    return app, body


def assigned_form(owner, app_id):
    with transaction() as db:
        app, _ = review_context(db, owner, app_id)
        form = db.execute(
            "SELECT body FROM recruit_forms WHERE application_id=? ORDER BY version DESC LIMIT 1", (app_id,)
        ).fetchone()
        require(form)
        return {"id": app_id, "status": app["status"], "version": app["version"], "form": json.loads(form[0])}


def assign(owner, app_id, request):
    with transaction(True) as db:
        app, body = review_context(db, owner, app_id, True)
        member(db, request.reviewer, body.space_id, {"reviewer"})
        require(request.reviewer != app["user_id"])
        require(
            app["version"] == request.version and app["status"] in ("submitted", "interview", "waitlisted"),
            "version_or_state",
            409,
        )
        db.execute(
            "UPDATE recruit_applications SET reviewer=?,version=version+1 WHERE id=?", (request.reviewer, app_id)
        )
        audit(db, owner, app_id, "assign:" + request.reviewer, request.version + 1)
        return {"id": app_id, "version": request.version + 1}


def review(owner, app_id, request):
    moves = {
        "submitted": {"interview", "rejected"},
        "interview": {"accepted", "waitlisted", "rejected"},
        "waitlisted": {"accepted", "rejected"},
    }
    with transaction(True) as db:
        app, body = review_context(db, owner, app_id)
        require(
            app["version"] == request.version and request.target in moves.get(app["status"], set()),
            "version_or_state",
            409,
        )
        if request.target == "accepted":
            check_capacity(db, app["activity_id"], body, app["job"], app_id)
        db.execute("UPDATE recruit_applications SET status=?,version=version+1 WHERE id=?", (request.target, app_id))
        db.execute("INSERT INTO recruit_reviews VALUES(?,?,?)", (app_id, request.version + 1, request.reason))
        audit(db, owner, app_id, request.target, request.version + 1)
        return {"id": app_id, "version": request.version + 1, "status": request.target}


def purge_expired():
    """供维护任务调用，删除过期表单和评语，保留最小回执。"""
    with transaction(True) as db:
        now = time.time()
        withdraw_ineligible(db)
        db.execute("DELETE FROM recruit_invites WHERE expires_at<=?", (now,))
        for table in ("recruit_forms", "recruit_reviews"):
            db.execute(
                f"DELETE FROM {table} WHERE application_id IN (SELECT id FROM recruit_applications WHERE purge_at<=?)",
                (now,),
            )


def inspect_activity(owner, aid):
    with transaction(True) as db:
        row, body = activity(db, aid)
        member(db, owner, row["space_id"], {"admin"})
        withdraw_ineligible(db, activity=aid)
        queue = db.execute(
            """SELECT id,job,status,version,reviewer FROM recruit_applications
            WHERE activity_id=? AND status NOT IN ('withdrawn','accepted','rejected') AND purge_at>?""",
            (aid, time.time()),
        )
        return {
            "activity_id": aid,
            "version": row["version"],
            "state": row["state"],
            "activity": body,
            "queue": [dict(r) for r in queue],
        }


def assignments(owner, space):
    with transaction(True) as db:
        member(db, owner, space, {"reviewer"})
        withdraw_ineligible(db, space=space)
        return [
            dict(row)
            for row in db.execute(
                """
            SELECT a.id,a.activity_id,a.job,a.status,a.version FROM recruit_applications a
            JOIN recruit_activities e ON e.id=a.activity_id
            WHERE e.space_id=? AND e.state IN ('published','paused') AND a.reviewer=?
            AND a.status IN ('submitted','interview','waitlisted') AND a.purge_at>? ORDER BY a.created_at""",
                (space, owner, time.time()),
            )
        ]


def channels(owner, aid):
    """每个渠道仅展示汇总，撤回重报仍按同一个申请人统计。"""
    with transaction() as db:
        row, body = activity(db, aid)
        member(db, owner, row["space_id"], {"admin"})
        scans = dict(
            db.execute(
                """SELECT channel,count(*) FROM recruit_scans WHERE rowid IN (
                   SELECT min(rowid) FROM recruit_scans WHERE activity_id=? GROUP BY event_id) GROUP BY channel""",
                (aid,),
            )
        )
        # 旧数据的访问渠道可能在报名后被改写。以首次申请为准，同时校正两项计数。
        visits = {}
        submissions = {}
        rows = db.execute(
            """
            WITH first AS (
                SELECT user_id,channel,row_number() OVER (PARTITION BY user_id ORDER BY created_at,rowid) AS n
                FROM recruit_applications WHERE activity_id=?
            ), views AS (SELECT user_id,channel FROM recruit_visits WHERE activity_id=?)
            SELECT f.channel,count(v.user_id),count(*) FROM first f LEFT JOIN views v USING(user_id)
            WHERE f.n=1 GROUP BY f.channel
            UNION ALL
            SELECT channel,count(*),0 FROM views WHERE user_id NOT IN (SELECT user_id FROM first) GROUP BY channel
        """,
            (aid, aid),
        )
        for code, seen, submitted in rows:
            visits[code] = visits.get(code, 0) + seen
            submissions[code] = submissions.get(code, 0) + submitted
        participants = db.execute(
            "SELECT count(*) FROM verified_attendance WHERE activity_id=?", (aid,)
        ).fetchone()[0]
        return {
            "title": body.title,
            "state": row["state"],
            "verified_participants": participants,
            "channels": [
                {
                    "channel": code,
                    "scans": scans.get(code, 0),
                    "visitors": visits.get(code, 0),
                    "applicants": submissions.get(code, 0),
                }
                for code in [*body.channels, None]
            ],
        }
