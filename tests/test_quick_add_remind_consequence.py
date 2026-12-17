"""快速添加设时间后的「后果前确认」（2026-12-17）。

用户在一行里写「明天 9 点交作业」→ 系统解析出截止时间 → 给一排 chip 问
要不要提醒。旧版只在这排 chip 出现后设提醒，**不告诉用户这台设备到点
会不会响**；而「还没开提醒权限」那句坏消息在页顶，离决定很远，用户设完
以为会响，实际收不到 —— 错过截止是真实后果。

这一批把后果放到决定的同一刻：chip 出现时探测本机能不能通知，不能就在
chip 上方就地说明 + 一键「打开提醒」（手势触发，开了才真正设）。

钉的是"编译/tsc 都看不出退化"的那几条：
  1. 后果提示与 chip 同处一个容器（rem-quickchip-wrap），而不是移到页顶；
  2. 本机判断用 findMyDevice，不许拿账号级 subscribed 冒充（手机开了电脑也响的坑）；
  3. 开权限在用户手势里调 enablePush（浏览器对非手势的 requestPermission 直接拒）；
  4. 反证：后果提示必须有两个不同出口（打开提醒 / 不提醒），否则用户被困。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
REM = SRC / "app" / "(console)" / "reminders" / "page.tsx"
PUSH = SRC / "lib" / "push.ts"
CSS = SRC / "app" / "styles" / "console.css"


def _code(p: Path) -> str:
    """剥注释再断言：注释里写着旧机制的词，留着会自证其有。"""
    src = p.read_text(encoding="utf-8")
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


def test_consequence_sits_with_the_decision():
    """后果提示与 chip 必须在同一个 wrap 容器里，且提示在 chip 之前。"""
    code = _code(REM)
    assert 'className="rem-quickchip-wrap"' in code, "缺把后果与决定收在一起的容器"
    warn = code.index('className="rem-quickchip-warn"')
    chip = code.index('className="rem-quickchip"', warn)
    assert warn < chip, "后果提示跑到了决定（chip）之后，等于没提前说"
    # 后果句要出现在提示块里（剥注释后的字面量）
    assert "这台设备到点不会通知你" in code[warn:chip], "后果提示没说清到点不通知"


def test_uses_this_device_not_account_level():
    """本机判断必须走 findMyDevice；不许拿账号级 subscribed 冒充。"""
    code = _code(REM)
    assert "findMyDevice" in code, "没用 findMyDevice 认本机"
    # 后果探测那段必须用 device_list 喂给 findMyDevice（不是 subscribed）
    probe = code[code.index("quickParse"):] if "quickParse" in code else code
    m = re.search(r"findMyDevice\([^)]*device_list[^)]*\)", probe)
    assert m, "findMyDevice 没喂 device_list，探测还是账号级的糊涂状态"


def test_open_push_is_gesture_and_rechecks():
    """开权限必须在按钮手势里调 enablePush，成功后 reload 刷新结论。"""
    code = _code(REM)
    fn = re.search(r"const enableQuickPush[\s\S]{0,600}", code)
    assert fn, "缺就地开权限的函数"
    body = fn.group(0)
    assert "enablePush()" in body, "没调 enablePush"
    assert "setQuickPushReady(true)" in body, "开成功后没更新本机结论"
    assert "reload()" in body, "开成功后没重新拉 push 状态"
    # 按钮的 onClick 必须连到这个函数（手势），不是自动跑
    assert re.search(r"onClick=\{\(\) => void enableQuickPush\(\)\}", code), "开权限按钮没连到手势函数"


def test_two_exits_so_user_is_not_trapped():
    """反证：给了后果提示就必须同时给「打开提醒」和三个 chip 选择。"""
    code = _code(REM)
    warn = code[code.index('className="rem-quickchip-warn"'):]
    warn = warn[: warn.index('className="rem-quickchip"')]
    assert "打开提醒" in warn, "后果提示没给开权限的出口"
    # chip 里的三个决定仍在（尤其「不提醒」——用户有权拒绝）
    chip = code[code.index('className="rem-quickchip"'):]
    chip = chip[: chip.index(");\n", chip.index("不提醒"))] if ");\n" in chip else chip
    assert "提前 1 小时" in chip and "到时间提醒" in chip and "不提醒" in chip, "chip 的三个出口被改丢了"


def test_warning_style_uses_existing_tokens():
    """新样式只许用项目已有令牌，不许引入没有的 --status-warning 系列。"""
    css = _code(CSS)
    m = re.search(r"\.rem-quickchip-warn\s*\{([^}]*)\}", css, flags=re.S)
    assert m, "缺后果提示的样式"
    body = m.group(1)
    assert "--warning-ink" in body, "后果提示没用项目现有的 warning 令牌"
    assert "--status-warning" not in body, "用了项目里不存在的 --status-warning 令牌"
    assert "min-height: 44px" in _code(CSS)[_code(CSS).index(".rem-quickchip-warn > button"):], \
        "打开提醒按钮没有 44px 触控热区"
