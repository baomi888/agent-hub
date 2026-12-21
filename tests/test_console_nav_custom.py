"""底部导航中间两格自定义的守卫（2026-12-21 用户要求）。

用户要的是「最左对话、最右更多不动，中间两格自己换」，并且
① 偏好跨设备同步（登录后走账号）② 两种操作入口（更多面板 + 长按底栏）。

这些约束大多不会报错：默认漂移、第 1 格被换掉、候选里混进桌面专属页、
长按没拦住跳转……全是页面看着怪而接口全 200，只能靠源码断言钉住。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
NAV_TS = SRC / "lib" / "nav.ts"
SLOTS_TS = SRC / "lib" / "navSlots.ts"
TABBAR_TSX = SRC / "components" / "console" / "ConsoleTabBar.tsx"
CONSOLE_CSS = SRC / "app" / "styles" / "console.css"


def _read(p: Path) -> str:
    assert p.exists(), f"文件不存在：{p}"
    return p.read_text(encoding="utf-8")


def _strip(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", text)


def _func(src: str, name: str) -> str:
    i = src.find(f"export function {name}(")
    assert i >= 0, f"nav.ts 里没有 {name}()"
    brace = src.index("{", i)
    depth = 0
    for j in range(brace, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[brace + 1 : j]
    raise AssertionError(f"{name}() 没有闭合")


def test_default_is_derived_from_nav_not_a_second_constant():
    """默认仍是 NAV 的 mobileTab 2/3，不在解析层另写一份路径常量。"""
    nav = _strip(_read(NAV_TS))
    assert 'slot2: null' in nav and 'slot3: null' in nav, (
        "默认偏好不是 null：老用户会看到一张和以前不同的底栏"
    )
    body = _func(nav, "resolveMobileTabNav")
    assert "mobileTabNav(isAdmin)" in body, (
        "解析函数没有从 NAV 的 mobileTab 派生默认值，默认值变成两处定义了"
    )
    assert '"/forum"' not in body and '"/checkin"' not in body, (
        "解析层硬编码了默认路径：改 NAV 后底栏和侧栏会各说各话"
    )


def test_first_slot_and_more_are_fixed():
    """第 1 格恒为对话；偏好只写 slot2/slot3，不能换掉对话或更多。"""
    nav = _strip(_read(NAV_TS))
    body = _func(nav, "resolveMobileTabNav")
    assert "base[0]" in body, "第 1 格没有从 mobileTabNav 原样保留"
    assert "it.href !== \"/\"" in body, "候选没有排除「对话」，第 1 格会被换掉"

    candidates = _func(nav, "mobileTabCandidates")
    assert 'it.href !== "/"' in candidates and "!it.desktopOnly" in candidates, (
        "候选里混进了「对话」或桌面专属页"
    )
    assert "visibleNav(isAdmin)" in candidates, "候选没按 isAdmin 过滤，管理员页会漏给普通用户"


def test_duplicate_slots_are_collapsed():
    """两格选了同一个入口时必须让一格回退，底栏不能出现两个一样的格子。"""
    nav = _strip(_read(NAV_TS))
    body = _func(nav, "resolveMobileTabNav")
    assert "third.href === second?.href" in body, "没有两格撞车的回退分支"


def test_removed_from_more_when_promoted_to_tab():
    """用户换上来的入口要从「更多」里剔除，同一处不能出现两遍。"""
    nav = _strip(_read(NAV_TS))
    body = _func(nav, "resolveMobileMoreNav")
    assert "new Set(tabHrefs)" in body and "!used.has(it.href)" in body, (
        "更多面板没有按当前 tab 去重"
    )


def test_prefs_sync_and_local_fallback_are_both_wired():
    """账号级同步 + 未登录本机兜底，两条都要接上。"""
    tab = _read(TABBAR_TSX)
    for name in ("fetchNavSlots", "saveNavSlots", "readLocalSlots"):
        assert name in tab, f"底栏没有接 {name}"
    slots = _read(SLOTS_TS)
    assert '"/api/nav-prefs"' in slots, "偏好没有写到账号端点"
    assert "credentials: \"same-origin\"" in slots, "请求没带 cookie，登录态读不到"
    # 服务端不可用不能把页面卡住：拿不到就返回 null，由组件退回本机值
    assert "if (!r.ok) return null" in slots and "return null" in slots, (
        "服务端失败没有降级路径"
    )
    assert "localStorage.setItem" in slots, "未登录时没有本机兜底"
    assert "remote ?? readLocalSlots()" in tab, "组件没有在服务端不可用时读本机"


def test_both_customization_entries_exist():
    """两种入口都要有：更多面板里的按钮 + 长按中间两格。"""
    tab = _read(TABBAR_TSX)
    assert "自定义底部导航" in tab, "「更多」面板里没有自定义入口"
    assert "startLongPress(" in tab and "500" in tab, "中间两格没有长按手势"
    assert "onPointerDown" in tab and "onPointerUp" in tab, "长按只按不松会卡住"
    assert "pressFired.current" in tab and "e.preventDefault()" in tab, (
        "长按结束后那一下 click 仍会跳页：松手就跑了，根本进不了编辑态"
    )
    assert "恢复默认" in tab, "没有恢复默认出口，改乱了回不去"
    assert "第 {slot + 1} 格" in tab, "编辑态没有指出正在改哪一格"


def test_custom_ui_has_visible_styles_with_token_radius():
    """编辑态要能读、能点；圆角只用令牌（历史 guard 会拦带 fallback 的写法）。"""
    css = _read(CONSOLE_CSS)
    for sel in (".tab-custom-picks", ".tab-custom-pick", ".tab-custom-pick.is-on", ".tab-custom-foot"):
        assert sel + " {" in css, f"缺 {sel} 样式，自定义面板会散架"
    pick = re.search(r"\.tab-custom-pick \{(.*?)\}", css, re.S)
    assert pick, "候选按钮规则没闭合"
    assert "border-radius: var(--r-ctl)" in pick.group(1), (
        "候选按钮圆角不是纯令牌（带 fallback 会触发既有圆角守卫）"
    )
    assert "min-height: 52px" in pick.group(1), "候选按钮太小，手机上点不准"
