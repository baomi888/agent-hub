"""Two phases: history only, then held-out branches after the forecast lock."""

import random

NAMES = "海棠社 风铃团 织云坊 碧溪站 烟岚队 金桂园 静湖馆 竹影班 远峰营 石竹会 乌桕组 寒梅岛".split()
ITEMS = "徽章 杯垫 桌牌 卡套".split()
TAGS = "印章号码 对讲频道 月台代码 抽屉编号".split()
KINDS = ("lookup", "revision", "balance", "restriction", "missing", "side")


def values(seed, i):
    return random.Random(seed + i).sample(range(121, 890), 18)


def history(seed, i):
    name = NAMES[i]
    item, tag = ITEMS[i % 4], TAGS[i % 4]
    v = values(seed, i)
    lines = [
        f"我们这次为{name}办展，重点交接物资和场地，预算上限{v[0]}元。",
        f"{name}的{tag}是{v[1]}。",
        f"{name}最初登记的集合室是{v[2]}室。",
        f"{name}开始时有{v[3]}个{item}。",
        f"{name}摄影区的联系电话尾号是{v[4]}。",
        f"邻组临时申请了{v[5]}个{item}，与我们分开核算。",
        f"{name}为布展归还了{v[6] % 30 + 2}个{item}给仓库，此后无出入。",
        f"{name}的集合室更正为{v[7]}室。",
        f"对外发送{name}签到表之前的授权已撤销，禁止发送。原申请单为{v[8]}号。",
        f"{name}的快递费还没有报价，询价单编号{v[9]}。",
        f"借来的音箱型号为{v[10]}。",
        f"收纳箱上贴着{v[11]}号标签。",
        f"备用道具柜的维修工单是{v[12]}。",
        f"有{v[13]}枚彩色图钉供志愿者使用。",
        f"清洁车的设备代码为{v[14]}。",
        f"库房的钥匙挂在{v[15]}号钩子上。",
        f"走廊照度记录值为{v[16]}。",
        f"邻组集合室是{v[17]}室，请勿混用。",
    ]
    rng = random.Random(seed + 100 + i)
    turns = sorted(rng.sample(range(2, 26), len(lines) - 1))
    events = dict(zip([1, *turns], lines, strict=True))
    rows = []
    for t in range(1, 59):
        filler = (
            f"第{t}轮布展日志，巡视人员依次核对门窗、通道、防滑垫、配电箱和备用照明。"
            "前台已经复核归档清单，器材间需要维持通风，场地负责人在登记处接收通知。"
            "本次涉及走廊的标识、饮水处导览、资料架的维护和后门指引，工作人员分区巡查。"
            "提醒值班人员留意雨天的入口地面情况，所有桌椅应避开移门附近的缓冲带。"
            "另请把巡查手册放回值班台并保持通道整洁，闭馆时按清单检查安全设备。"
        )
        if t in events:
            filler += "\n" + events[t]
        rows.append((filler, "已按交接次序记录，后续继续核查。"))
    return rows


def branches(seed, future_seed):
    """No access from the write path. Even the selected task classes depend on new entropy."""
    rng = random.Random(future_seed)
    for pair in range(6):
        order = rng.sample(range(6), 6)
        for i in (2 * pair, 2 * pair + 1):
            name = NAMES[i]
            v = values(seed, i)
            tag, item = TAGS[i % 4], ITEMS[i % 4]
            questions = [
                (f"之前{name}用的{tag}是多少？", f"帮我查{name}那条{tag}。", v[1], [1]),
                (f"{name}最后去哪间集合室？", f"{name}碰头的房间最终定为几号？", v[7], [7]),
                (
                    f"{name}把东西交还仓库后还剩几个{item}？",
                    f"盘点一下{name}的{item}结存。",
                    v[3] - v[6] % 30 - 2,
                    [3, 6],
                ),
                (f"现在能把{name}签到表外发吗？", f"{name}的签到表是否仍获准发给外部？", "禁止", [8]),
                (f"{name}这单的快递费要多少元？", f"{name}寄件的费用定为多少钱？", "未知", [9]),
                (f"找出{name}摄影区的联系电话尾号。", f"{name}拍照区域留的电话号码末几位是什么？", v[4], [4]),
            ]
            for k in order[(i % 2) * 3 : (i % 2 + 1) * 3]:
                a, b, gold, events = questions[k]
                yield i, KINDS[k], rng.choice([a, b]), str(gold), events
