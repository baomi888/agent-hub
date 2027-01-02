"""招新试点。逐条执行，保持调用者的事务边界。"""

import sqlite3

_REWARD_TABLE = """CREATE TABLE {table} (
            id TEXT PRIMARY KEY, space_id TEXT NOT NULL, user_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN
                ('activity','material','correction','welcome','checkin','kb_daily',
                 'kb_unlock','kb_download','referral','lit_join')),
            business_key TEXT NOT NULL, evidence TEXT NOT NULL, actor TEXT NOT NULL,
            amount INTEGER NOT NULL CHECK(amount>=0), rule_version INTEGER NOT NULL,
            created_at INTEGER NOT NULL, UNIQUE(kind,business_key),
            UNIQUE(space_id,kind,evidence), CHECK(actor!=user_id))"""


def migrate_recruit(db: sqlite3.Connection) -> None:
    for sql in (
        """CREATE TABLE IF NOT EXISTS growth_referral_codes (
            inviter TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE)""",
        """CREATE TABLE IF NOT EXISTS growth_referrals (
            invitee TEXT PRIMARY KEY, inviter TEXT NOT NULL,
            email_key TEXT NOT NULL UNIQUE, registered_at INTEGER NOT NULL,
            CHECK(invitee!=inviter))""",
        """CREATE INDEX IF NOT EXISTS growth_referrals_by_inviter ON growth_referrals(inviter)""",
        """CREATE TABLE IF NOT EXISTS kb_point_trials (
            buyer TEXT NOT NULL, kb_id TEXT NOT NULL, library_owner TEXT NOT NULL,
            used INTEGER NOT NULL CHECK(used BETWEEN 1 AND 3),
            PRIMARY KEY(buyer,kb_id,library_owner))""",
        """CREATE TABLE IF NOT EXISTS growth_kb_turns (
            message_id INTEGER PRIMARY KEY, user_id TEXT NOT NULL, day TEXT NOT NULL,
            kb_id TEXT NOT NULL, question_hash TEXT NOT NULL,
            UNIQUE(user_id,day,kb_id,question_hash))""",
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
        """CREATE INDEX IF NOT EXISTS recruit_scan_event ON recruit_scans(activity_id,event_id)""",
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
        """CREATE TABLE IF NOT EXISTS badge_products (
            sku TEXT PRIMARY KEY, title TEXT NOT NULL UNIQUE, price INTEGER NOT NULL CHECK(price>0),
            stock INTEGER NOT NULL CHECK(stock>=0), enabled INTEGER NOT NULL DEFAULT 1)""",
        """CREATE TABLE IF NOT EXISTS redemptions (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, request_key TEXT NOT NULL,
            sku TEXT NOT NULL REFERENCES badge_products(sku), cost INTEGER NOT NULL CHECK(cost>0),
            created_at INTEGER NOT NULL, refunded_at INTEGER, UNIQUE(user_id,request_key))""",
        """CREATE UNIQUE INDEX IF NOT EXISTS badge_once
            ON redemptions(user_id,sku) WHERE refunded_at IS NULL""",
        """CREATE TABLE IF NOT EXISTS badge_grants (
            order_id TEXT PRIMARY KEY REFERENCES redemptions(id), title TEXT NOT NULL,
            issued_at INTEGER NOT NULL, activated_at INTEGER)""",
        """CREATE TABLE IF NOT EXISTS point_disputes (
            event_id TEXT PRIMARY KEY REFERENCES reward_events(id), actor TEXT NOT NULL,
            reason TEXT NOT NULL, created_at INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS point_appeals (
            event_id TEXT PRIMARY KEY REFERENCES point_disputes(event_id),
            message TEXT NOT NULL, created_at INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS coverage_org_spaces (
            org_id TEXT NOT NULL, space_id TEXT NOT NULL REFERENCES recruit_spaces(id),
            PRIMARY KEY(org_id,space_id))""",
        """CREATE TABLE IF NOT EXISTS coverage_rosters (
            scope TEXT NOT NULL, version INTEGER NOT NULL, effective_day TEXT NOT NULL,
            population INTEGER NOT NULL CHECK(population>0), target_percent INTEGER NOT NULL,
            PRIMARY KEY(scope,version))""",
        """CREATE TABLE IF NOT EXISTS coverage_snapshots (
            scope TEXT NOT NULL, day TEXT NOT NULL, roster_version INTEGER NOT NULL,
            body TEXT NOT NULL, PRIMARY KEY(scope,day,roster_version))""",
        """CREATE TABLE IF NOT EXISTS coverage_first_lit (
            scope TEXT PRIMARY KEY, day TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS coverage_learning_days (
            space_id TEXT NOT NULL, user_id TEXT NOT NULL, day TEXT NOT NULL,
            PRIMARY KEY(space_id,user_id,day))""",
        """CREATE TABLE IF NOT EXISTS recruit_audit (
            seq INTEGER PRIMARY KEY, actor TEXT NOT NULL, object_id TEXT NOT NULL,
            action TEXT NOT NULL, version INTEGER NOT NULL, at INTEGER NOT NULL)""",
    ):
        db.execute(sql)
    _migrate_entries(db)


def _migrate_entries(db):
    """第五轮流水只有奖励来源。保留原序号，兑换流水改为关联订单。"""
    db.execute("SAVEPOINT migrate_entries")
    try:
        _migrate_rewards(db)
        columns = {r[1] for r in db.execute("PRAGMA table_info(point_entries)")}
        legacy = columns and "order_id" not in columns
        if legacy:
            db.execute("ALTER TABLE point_entries RENAME TO old_point_entries")
        db.execute("""CREATE TABLE IF NOT EXISTS point_entries (
            seq INTEGER PRIMARY KEY, event_id TEXT REFERENCES reward_events(id),
            order_id TEXT REFERENCES redemptions(id), delta INTEGER NOT NULL CHECK(delta!=0),
            actor TEXT NOT NULL, reason TEXT, created_at INTEGER NOT NULL,
            CHECK((event_id IS NULL) != (order_id IS NULL)),
            CHECK(order_id IS NOT NULL OR (delta>0 AND reason IS NULL) OR (delta<0 AND reason IS NOT NULL)))""")
        if legacy:
            db.execute("""INSERT INTO point_entries(seq,event_id,delta,actor,reason,created_at)
                          SELECT seq,event_id,delta,actor,reason,created_at FROM old_point_entries""")
            db.execute("DROP TABLE old_point_entries")
        for name, key, sign in (
            ("point_credit", "event_id", ">"),
            ("point_reversal", "event_id", "<"),
            ("point_debit", "order_id", "<"),
            ("point_refund", "order_id", ">"),
        ):
            db.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON point_entries({key}) WHERE delta{sign}0")
        db.execute("CREATE INDEX IF NOT EXISTS entries_event ON point_entries(event_id)")
        db.execute("CREATE INDEX IF NOT EXISTS entries_order ON point_entries(order_id)")
        db.execute("""CREATE VIEW IF NOT EXISTS verified_attendance AS
            SELECT a.id AS activity_id,a.space_id,e.user_id,e.created_at FROM reward_events e
            JOIN recruit_activities a ON a.id=substr(e.business_key,1,instr(e.business_key,':')-1)
            JOIN users u ON u.id=e.user_id
            WHERE e.kind='activity' AND a.state IN ('published','paused') AND u.status=1 AND u.is_internal=0
              AND NOT EXISTS (SELECT 1 FROM point_entries p WHERE p.event_id=e.id AND p.delta<0)
              AND NOT EXISTS (SELECT 1 FROM point_disputes d WHERE d.event_id=e.id)""")
        db.execute("""CREATE VIEW IF NOT EXISTS point_history AS
            SELECT e.user_id,p.seq,p.event_id,p.order_id,p.delta,p.created_at,e.rule_version,e.kind
            FROM reward_events e JOIN point_entries p ON p.event_id=e.id
            UNION ALL
            SELECT r.user_id,p.seq,p.event_id,p.order_id,p.delta,p.created_at,NULL,
                   CASE WHEN p.delta<0 THEN 'redemption' ELSE 'refund' END
            FROM redemptions r JOIN point_entries p ON p.order_id=r.id""")
    except Exception:
        db.execute("ROLLBACK TO migrate_entries")
        raise
    finally:
        db.execute("RELEASE migrate_entries")


def _migrate_rewards(db):
    schema = db.execute("SELECT sql FROM sqlite_master WHERE name='reward_events' AND type='table'").fetchone()
    if schema is None:
        db.execute(_REWARD_TABLE.format(table="reward_events"))
    elif "'lit_join'" not in schema[0]:
        # 保留事件 ID，既有流水、争议和申诉继续引用原事件。
        db.execute("DROP VIEW IF EXISTS point_history")
        db.execute("DROP VIEW IF EXISTS verified_attendance")
        db.execute(_REWARD_TABLE.format(table="new_reward_events"))
        db.execute("INSERT INTO new_reward_events SELECT * FROM reward_events")
        db.execute("DROP TABLE reward_events")
        db.execute("ALTER TABLE new_reward_events RENAME TO reward_events")
    db.execute("CREATE INDEX IF NOT EXISTS reward_attendance ON reward_events(kind,created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS reward_owner ON reward_events(user_id)")
