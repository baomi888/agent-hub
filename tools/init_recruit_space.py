"""一次性初始化招新空间，使用已存在的账号 UID，拒绝覆盖已有空间。"""

import argparse

from core.recruit_schema import Code, Input, Label
from service.recruit_spaces import audit, transaction


class Setup(Input):
    space: Code
    name: Label
    admin: Label
    editor: Label
    reviewer: Label
    joinable: bool = False


def provision(setup: Setup):
    roles = {setup.admin: "admin", setup.editor: "editor", setup.reviewer: "reviewer"}
    if len(roles) != 3:
        raise ValueError("请使用三个不同的账号")
    with transaction(True) as db:
        if db.execute("SELECT 1 FROM recruit_spaces WHERE id=?", (setup.space,)).fetchone():
            raise ValueError("空间已存在")
        for uid in roles:
            if not db.execute("SELECT 1 FROM users WHERE id=? AND status=1", (uid,)).fetchone():
                raise ValueError("账号不存在或未启用")
        db.execute("INSERT INTO recruit_spaces VALUES(?,?,?)", (setup.space, setup.name, setup.joinable))
        for uid, role in roles.items():
            db.execute("INSERT INTO recruit_members VALUES(?,?,?,'active',NULL)", (setup.space, uid, role))
            audit(db, "system", setup.space, f"init:{role}:{uid}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("space", "name", "admin", "editor", "reviewer"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--joinable", action="store_true")
    args = Setup(**vars(parser.parse_args()))
    provision(args)
    print("已创建空间", args.space)
