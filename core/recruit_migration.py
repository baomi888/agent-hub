"""招新试点。逐条执行，保持调用者的事务边界。"""

import sqlite3


def migrate_recruit(db: sqlite3.Connection) -> None:
    for sql in (
        """CREATE TABLE IF NOT EXISTS recruit_spaces (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, joinable INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS recruit_members (
            space_id TEXT NOT NULL, user_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('member','editor','admin','reviewer')),
            status TEXT NOT NULL CHECK(status IN ('pending','active','revoked')),
            expires_at INTEGER, PRIMARY KEY(space_id,user_id))""",
        """CREATE TABLE IF NOT EXISTS space_kb_grants (
            id TEXT PRIMARY KEY, space_id TEXT NOT NULL, contributor TEXT NOT NULL,
            kb_id TEXT NOT NULL, source TEXT NOT NULL, version TEXT NOT NULL,
            preview INTEGER NOT NULL, model INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending','active','revoked')),
            reviewer TEXT, created_at INTEGER NOT NULL)""",
        """CREATE INDEX IF NOT EXISTS space_kb_scope ON space_kb_grants(space_id,status,expires_at)""",
        """CREATE INDEX IF NOT EXISTS space_kb_source ON space_kb_grants(kb_id,source,status)""",
        """CREATE TABLE IF NOT EXISTS recruit_invites (
            id TEXT PRIMARY KEY, space_id TEXT NOT NULL, issuer TEXT NOT NULL,
            digest TEXT NOT NULL UNIQUE, expires_at INTEGER NOT NULL)""",
        """CREATE INDEX IF NOT EXISTS recruit_invite_space ON recruit_invites(space_id,issuer)""",
        """CREATE TABLE IF NOT EXISTS recruit_activities (
            id TEXT PRIMARY KEY, space_id TEXT NOT NULL, author TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('draft','published','paused','cancelled')),
            version INTEGER NOT NULL, body TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS recruit_visits (
            activity_id TEXT NOT NULL, user_id TEXT NOT NULL, channel TEXT,
            PRIMARY KEY(activity_id,user_id))""",
        """CREATE TABLE IF NOT EXISTS recruit_scans (
            activity_id TEXT NOT NULL, channel TEXT NOT NULL, event_id TEXT NOT NULL,
            PRIMARY KEY(activity_id,channel,event_id))""",
        """CREATE TABLE IF NOT EXISTS recruit_applications (
            id TEXT PRIMARY KEY, activity_id TEXT NOT NULL, user_id TEXT NOT NULL,
            job TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN
            ('submitted','interview','accepted','waitlisted','rejected','withdrawn')),
            version INTEGER NOT NULL, reviewer TEXT, created_at INTEGER NOT NULL,
            channel TEXT, purge_at INTEGER NOT NULL)""",
        """CREATE UNIQUE INDEX IF NOT EXISTS recruit_active
            ON recruit_applications(activity_id,user_id) WHERE status!='withdrawn'""",
        """CREATE INDEX IF NOT EXISTS recruit_capacity ON recruit_applications(activity_id,job,status)""",
        """CREATE INDEX IF NOT EXISTS recruit_mine ON recruit_applications(user_id,created_at)""",
        """CREATE TABLE IF NOT EXISTS recruit_forms (
            application_id TEXT NOT NULL, version INTEGER NOT NULL,
            body TEXT NOT NULL, PRIMARY KEY(application_id,version))""",
        """CREATE TABLE IF NOT EXISTS recruit_reviews (
            application_id TEXT NOT NULL, version INTEGER NOT NULL, reason TEXT NOT NULL,
            PRIMARY KEY(application_id,version))""",
        """CREATE TABLE IF NOT EXISTS recruit_requests (
            activity_id TEXT NOT NULL, user_id TEXT NOT NULL, request_key TEXT NOT NULL,
            application_id TEXT NOT NULL, PRIMARY KEY(activity_id,user_id,request_key))""",
        """CREATE TABLE IF NOT EXISTS reward_events (
            id TEXT PRIMARY KEY, space_id TEXT NOT NULL, user_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('activity','material','correction')),
            business_key TEXT NOT NULL, evidence TEXT NOT NULL, actor TEXT NOT NULL,
            amount INTEGER NOT NULL CHECK(amount>=0), rule_version INTEGER NOT NULL,
            created_at INTEGER NOT NULL, UNIQUE(kind,business_key),
            UNIQUE(space_id,kind,evidence), CHECK(actor!=user_id))""",
        """CREATE INDEX IF NOT EXISTS reward_owner ON reward_events(user_id)""",
        """CREATE TABLE IF NOT EXISTS point_entries (
            seq INTEGER PRIMARY KEY, event_id TEXT NOT NULL REFERENCES reward_events(id),
            delta INTEGER NOT NULL CHECK(delta!=0), actor TEXT NOT NULL,
            reason TEXT, created_at INTEGER NOT NULL,
            CHECK((delta>0 AND reason IS NULL) OR (delta<0 AND reason IS NOT NULL)))""",
        """CREATE UNIQUE INDEX IF NOT EXISTS point_credit ON point_entries(event_id) WHERE delta>0""",
        """CREATE UNIQUE INDEX IF NOT EXISTS point_reversal ON point_entries(event_id) WHERE delta<0""",
        """CREATE TABLE IF NOT EXISTS recruit_audit (
            seq INTEGER PRIMARY KEY, actor TEXT NOT NULL, object_id TEXT NOT NULL,
            action TEXT NOT NULL, version INTEGER NOT NULL, at INTEGER NOT NULL)""",
    ):
        db.execute(sql)
