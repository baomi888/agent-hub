"""空间与组织的覆盖汇总。历史快照只保存汇总，不保存个人名单。"""

import json
import time
from datetime import date, datetime, timedelta, timezone

from service.recruit_spaces import member, require, transaction

BEIJING = timezone(timedelta(hours=8))
JOB_KEY = "coverage.daily"
WINDOW = 30
MIN_PUBLIC = 5


def today():
    return datetime.now(BEIJING).date()


def _spaces(db, scope):
    if scope.startswith("org:"):
        spaces = [
            r[0]
            for r in db.execute(
                "SELECT space_id FROM coverage_org_spaces WHERE org_id=? ORDER BY space_id", (scope[4:],)
            )
        ]
        require(spaces)
        return spaces
    require(db.execute("SELECT 1 FROM recruit_spaces WHERE id=?", (scope,)).fetchone())
    return [scope]


def _roster(db, scope, day):
    return db.execute(
        """SELECT version,population,target_percent FROM coverage_rosters
           WHERE scope=? AND effective_day<=? ORDER BY effective_day DESC,version DESC LIMIT 1""",
        (scope, day.isoformat()),
    ).fetchone()


def _measure(db, spaces, day):
    now = int(time.time())
    start = day - timedelta(days=WINDOW - 1)
    since = int(datetime.combine(start, datetime.min.time(), BEIJING).timestamp())
    marks = ",".join("?" for _ in spaces)
    return dict(
        db.execute(
            f"""WITH active AS (
            SELECT m.space_id,m.user_id FROM recruit_members m JOIN users u ON u.id=m.user_id
            WHERE m.space_id IN ({marks}) AND m.status='active' AND u.status=1 AND u.is_internal=0
              AND (m.expires_at IS NULL OR m.expires_at>?)
        ), attendance AS (
            SELECT e.user_id,e.created_at FROM verified_attendance e JOIN active m USING(space_id,user_id)
            WHERE e.created_at BETWEEN ? AND ?
        )
        SELECT (SELECT count(DISTINCT user_id) FROM active) AS members,
               (SELECT count(DISTINCT user_id) FROM attendance) AS activity_users,
               (SELECT count(*) FROM (SELECT DISTINCT user_id,date(created_at,'unixepoch','+8 hours')
                FROM attendance)) AS activity_user_days,
               (SELECT count(*) FROM (SELECT DISTINCT l.user_id,l.day FROM coverage_learning_days l
                JOIN active m USING(space_id,user_id) WHERE l.day BETWEEN ? AND ?)) AS learning_user_days,
               EXISTS(SELECT 1 FROM space_kb_grants g JOIN active m
                ON g.space_id=m.space_id AND g.contributor=m.user_id
                WHERE g.status='active' AND g.expires_at>?) AS has_material""",
            (*spaces, now, since, now, start.isoformat(), day.isoformat(), now),
        ).fetchone()
    )


def _current(db, scope, spaces, day):
    stats = _measure(db, spaces, day)
    roster = _roster(db, scope, day)
    population = roster["population"] if roster else None
    target = roster["target_percent"] if roster else None
    coverage = round(100 * stats["members"] / population, 2) if population else None
    stage = "needs_roster"
    if roster:
        stage = "building"
        if (
            stats["members"] * 100 >= target * population
            and stats["has_material"]
            and (stats["activity_user_days"] or stats["learning_user_days"])
        ):
            stage = "lit"
    first = db.execute("SELECT day FROM coverage_first_lit WHERE scope=?", (scope,)).fetchone()
    return dict(
        stats,
        scope=scope,
        day=day.isoformat(),
        roster_version=roster["version"] if roster else None,
        roster_size=population,
        coverage_percent=coverage,
        target_percent=target,
        stage=stage,
        first_lit_day=first[0] if first else None,
        window_days=WINDOW,
    )


def is_lit(db, space):
    return _current(db, space, [space], today())["stage"] == "lit"


def snapshot_all():
    day = today()
    with transaction() as db:
        scopes = [
            r[0]
            for r in db.execute("SELECT id FROM recruit_spaces UNION SELECT 'org:' || org_id FROM coverage_org_spaces")
        ]
    for scope in scopes:
        with transaction(True) as db:
            data = _current(db, scope, _spaces(db, scope), day)
            if data["stage"] == "lit" and not data["first_lit_day"]:
                db.execute("INSERT INTO coverage_first_lit VALUES(?,?)", (scope, data["day"]))
                data["first_lit_day"] = data["day"]
            db.execute(
                """INSERT INTO coverage_snapshots VALUES(?,?,?,?)
                   ON CONFLICT(scope,day,roster_version) DO UPDATE SET body=excluded.body""",
                (scope, data["day"], data["roster_version"] or 0, json.dumps(data)),
            )
    with transaction(True) as db:
        db.execute("DELETE FROM coverage_learning_days WHERE day<?", ((day - timedelta(days=WINDOW)).isoformat(),))
    return len(scopes)


def report(owner, scope, day: date | None, version, public=False):
    current_day = today()
    day = day or current_day
    with transaction() as db:
        spaces = _spaces(db, scope) if not public else [scope]
        for space in spaces:
            member(db, owner, space, None if public else {"admin"})
        require(day <= current_day, "future_day", 422)
        if day == current_day and version is None:
            data = _current(db, scope, spaces, day)
        else:
            row = db.execute(
                """SELECT body FROM coverage_snapshots WHERE scope=? AND day=?
                   AND (? IS NULL OR roster_version=?) ORDER BY roster_version DESC LIMIT 1""",
                (scope, day.isoformat(), version, version),
            ).fetchone()
            require(row)
            data = json.loads(row[0])
        if public and (data["members"] < MIN_PUBLIC or (data["roster_size"] or MIN_PUBLIC) < MIN_PUBLIC):
            return {key: data[key] for key in ("scope", "day", "stage", "first_lit_day")}
        return data


def manageable(owner):
    with transaction() as db:
        return [
            dict(row)
            for row in db.execute(
                """WITH admin_spaces AS (
                       SELECT s.id,s.name FROM recruit_spaces s JOIN recruit_members m ON m.space_id=s.id
                       WHERE m.user_id=? AND m.role='admin' AND m.status='active'
                         AND (m.expires_at IS NULL OR m.expires_at>?)
                   )
                   SELECT id AS scope, name, 'space' AS kind FROM admin_spaces
                   UNION ALL
                   SELECT 'org:' || o.org_id, o.org_id, 'organization'
                   FROM coverage_org_spaces o LEFT JOIN admin_spaces a ON a.id=o.space_id
                   GROUP BY o.org_id HAVING count(*)=count(a.id)
                   ORDER BY kind,name,scope""",
                (owner, time.time()),
            )
        ]


def snapshot_dates(owner, scope, before, limit):
    with transaction() as db:
        for space in _spaces(db, scope):
            member(db, owner, space, {"admin"})
        rows = db.execute(
            """WITH days AS (
                   SELECT DISTINCT day FROM coverage_snapshots WHERE scope=? AND (? IS NULL OR day<?)
                   ORDER BY day DESC LIMIT ?
               )
               SELECT s.day,s.roster_version FROM coverage_snapshots s JOIN days d USING(day)
               WHERE s.scope=? ORDER BY s.day DESC,s.roster_version DESC""",
            (scope, before, before, limit + 1, scope),
        ).fetchall()
        days = {}
        for row in rows:
            days.setdefault(row["day"], []).append(row["roster_version"])
        items = [{"day": day, "roster_versions": versions} for day, versions in days.items()]
        return {"items": items[:limit], "next_before": items[limit - 1]["day"] if len(items) > limit else None}


def learning(db, space, owner):
    db.execute("INSERT OR IGNORE INTO coverage_learning_days VALUES(?,?,?)", (space, owner, today().isoformat()))


def run_job(_job_key, _planned_at):
    return {"snapshots": snapshot_all()}
