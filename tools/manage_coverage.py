"""配置审核通过的组织范围与名册，或重算当日快照。"""

import argparse
from datetime import date

from service import coverage
from service.recruit_spaces import transaction


def create_org(org, spaces):
    unique_spaces = sorted(set(spaces))
    if not unique_spaces:
        raise ValueError("至少指定一个空间")
    with transaction(True) as db:
        if db.execute("SELECT 1 FROM coverage_org_spaces WHERE org_id=?", (org,)).fetchone():
            raise ValueError("组织范围已存在。范围变更请新建组织，历史汇总保留原权限范围")
        for space in unique_spaces:
            if not db.execute("SELECT 1 FROM recruit_spaces WHERE id=?", (space,)).fetchone():
                raise ValueError(f"空间不存在 {space}")
            db.execute("INSERT INTO coverage_org_spaces VALUES(?,?)", (org, space))


def set_roster(scope, version, effective_day, population, target):
    if not (0 < version <= 2147483647 and 0 < population <= 2147483647 and 1 <= target <= 100):
        raise ValueError("请输入正整数版本、正整数人数和 1 至 100 的点亮目标")
    with transaction(True) as db:
        coverage._spaces(db, scope)
        previous = db.execute(
            "SELECT version,effective_day FROM coverage_rosters WHERE scope=? ORDER BY version DESC LIMIT 1",
            (scope,),
        ).fetchone()
        if previous and (previous["version"] >= version or previous["effective_day"] > effective_day.isoformat()):
            raise ValueError("新版本须递增，生效日期不能早于上一版本")
        db.execute(
            "INSERT INTO coverage_rosters VALUES(?,?,?,?,?)",
            (scope, version, effective_day.isoformat(), population, target),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    org = commands.add_parser("org")
    org.add_argument("id")
    org.add_argument("spaces", nargs="+")
    roster = commands.add_parser("roster")
    roster.add_argument("scope")
    roster.add_argument("version", type=int)
    roster.add_argument("effective_day", type=date.fromisoformat)
    roster.add_argument("population", type=int)
    roster.add_argument("target", type=int)
    commands.add_parser("snapshot")
    args = parser.parse_args()
    if args.command == "org":
        create_org(args.id, args.spaces)
    elif args.command == "roster":
        set_roster(args.scope, args.version, args.effective_day, args.population, args.target)
    else:
        print(coverage.snapshot_all())


if __name__ == "__main__":
    main()
