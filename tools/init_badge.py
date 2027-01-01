"""按已批准的库存创建新身份牌，重复执行不能重置库存。"""

import argparse

from core.recruit_schema import Code, Input, Label, Positive
from service.recruit_spaces import transaction


class Badge(Input):
    sku: Code
    title: Label
    price: Positive
    stock: Positive


def provision(badge: Badge):
    with transaction(True) as db:
        created = db.execute(
            """INSERT INTO badge_products(sku,title,price,stock)
               VALUES(:sku,:title,:price,:stock) ON CONFLICT DO NOTHING""",
            badge.model_dump(),
        )
        if not created.rowcount:
            raise ValueError("商品编号或名称已存在，未修改库存")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sku", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--price", required=True, type=int)
    parser.add_argument("--stock", required=True, type=int)
    provision(Badge(**vars(parser.parse_args())))
