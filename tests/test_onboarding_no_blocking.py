"""首屏 onboarding 不拦路：三层弹层降级后的守卫（2026-12-16）。

真实账号走查发现新用户首屏要连撞三层才能提问：上手说明（全屏模态）→
更新说明（全屏强制滑到底）→ 绑邮箱（右下角提示）。按 oil-ux 的最小决定
原则改成：首屏直通输入框，三层各自降级/挪走，且互不叠加。

这里钉住的是**结构**，不是某次截图：
  ① ConsoleLayout 不再挂 BindEmailHint（它挪到了设置页账号区）；
  ② GuideModal 是悬浮卡：无遮罩、无 aria-modal、无焦点守卫、无 Tab 锁；
  ③ AnnounceModal 是小提示：无全屏、无触底解锁（详见 test_announcements）；
  ④ 三层各自的"找回入口"都还在（设置页绑定区 / 上手说明再看一次 / ?ann= 预览）。

★ 假绿防护：断言源码前 `_code()` 剥注释 —— 三个组件顶部注释都写了旧机制
  （"全屏""遮罩""aria-modal"），不剥的话"不许出现"类断言会被注释骗红。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

LAYOUT = SRC / "components" / "console" / "ConsoleLayout.tsx"
GUIDE = SRC / "components" / "guide" / "GuideModal.tsx"
GUIDE_CSS = SRC / "app" / "styles" / "guide.css"
ANN_CSS = SRC / "app" / "styles" / "announce.css"
SETTINGS = SRC / "app" / "(console)" / "settings" / "page.tsx"
BINDHINT = SRC / "components" / "BindEmailHint.tsx"


def _read(p: Path) -> str:
    assert p.is_file(), f"文件不在了：{p}"
    return p.read_text(encoding="utf-8")


def _code(src: str) -> str:
    """剥块注释与整行 // 注释；注释里描述旧机制的话不算数。"""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"^\s*//.*$", "", src, flags=re.M)
    return src


# ---------------------------------------------------------------- ① 绑邮箱挪走


def test_bind_email_hint_is_not_mounted_globally():
    code = _code(_read(LAYOUT))
    assert "BindEmailHint" not in code, "ConsoleLayout 又挂了全局绑邮箱提示：首屏会多一层"
    # 反证：另外两层仍挂在外壳上（别把三层一起删了）
    assert "<GuideModal" in code and "<AnnounceModal" in code, "引导或公告从外壳丢了"


def test_settings_still_has_the_bind_entry():
    """挪走不等于删掉：设置页账号区仍要有绑定入口。"""
    code = _code(_read(SETTINGS))
    i = code.find("SecurityEmailSettings")
    assert i >= 0, "设置页没有安全邮箱设置入口，绑邮箱的路断了"
    # 组件本身仍在（也许别处还会用），只是不再全局挂载
    assert "window.localStorage" in _code(_read(BINDHINT)), "绑邮箱提示组件被删了"


# ---------------------------------------------------------------- ② 引导不拦路


def test_guide_is_a_float_card_not_a_modal():
    code = _code(_read(GUIDE))
    assert 'className="guide-float"' in code, "引导又变回全屏容器了"
    # 模态语义（aria-modal）与焦点陷阱都必须消失，否则背景输入框被锁
    assert 'aria-modal="true"' not in code, "引导又声明了模态"
    assert "onFocusIn" not in code, "焦点守卫回来了，会把焦点从输入框抢走"
    assert "guide-mask" not in code, "遮罩层又回来了"


def test_guide_css_does_not_cover_the_viewport():
    css = _code(_read(GUIDE_CSS))
    block = re.search(r"\.guide-float\s*\{([^}]*)\}", css)
    assert block, "找不到 .guide-float 的定义"
    body = block.group(1)
    assert "position: fixed" in body, "悬浮卡没有固定定位"
    # 外壳自己不铺满：靠 pointer-events:none 让背景（含输入框）可点
    assert "pointer-events: none" in body, "外壳拦截点击，背景输入框点不到"
    # 旧遮罩的半透明背景不能回来
    assert not re.search(r"\.guide-mask\s*\{", css), "旧的全屏遮罩样式还在"


# ---------------------------------------------------------------- ③ 互不叠加


def test_announce_defers_until_guide_is_done():
    """公告在引导没读完时顺延 —— 同一时刻只弹一层。"""
    code = _code(_read(SRC / "components" / "announce" / "AnnounceModal.tsx"))
    assert "guideDone" in code, "公告不再读引导状态"
    assert re.search(r"!dismissed\s*&&\s*guideDone", code), "公告没有给引导让路"
    # 引导的 key 与写入值必须和公告读的一致，否则顺延永远失效
    guide = _code(_read(GUIDE))
    assert re.search(r'const KEY = "baomi\.guide\.v1"', guide), "引导 key 改了"
    assert "localStorage.setItem(key, \"1\")" in _code(_read(SRC / "lib" / "hooks" / "useDismissed.ts")), (
        "已读写入值改了，公告的 guideDone 快照会永远读到 false"
    )


def test_neither_overlay_paints_a_full_screen_curtain():
    """两层都不能再铺满视口 —— 这是"首屏拦路"的物理定义。"""
    ann = _code(_read(ANN_CSS))
    guide = _code(_read(GUIDE_CSS))
    ann_page = re.search(r"\.ann-page\s*\{([^}]*)\}", ann)
    assert ann_page, "找不到 .ann-page"
    assert "inset: 0" not in ann_page.group(1), "公告外壳又铺满了视口"
    guide_float = re.search(r"\.guide-float\s*\{([^}]*)\}", guide)
    assert guide_float, "找不到 .guide-float"
    assert "inset: 0" not in guide_float.group(1), "引导外壳又铺满了视口"


# ---------------------------------------------------------------- ④ 找回入口


def test_announce_imports_every_hook_it_uses():
    """组件用了 useCallback 就必须 import，否则运行时 ReferenceError 整页白屏。

    2026-12-16 加 close() 时漏 import useCallback，真机走查才发现 —— 源码
    静态断言（检查 onClick={close}）全绿，但组件根本渲染不出来。这里补上。
    """
    code = _read(SRC / "components" / "announce" / "AnnounceModal.tsx")
    react_line = next((ln for ln in code.splitlines() if ln.startswith("import {") and 'from "react"' in ln), "")
    assert react_line, "找不到 react 的 import 行"
    # 用 \bhook\b（而非 hook(）：useRef<HTMLDivElement>(null) 是泛型调用，
    # 括号前有泛型参数，hook\( 会漏判。
    for hook in ("useCallback", "useEffect", "useRef", "useState", "useSyncExternalStore"):
        assert re.search(rf"\b{hook}\b", code), f"{hook} 没被用到，这条断言该删了"
        assert re.search(rf"\b{hook}\b", react_line), f"{hook} 用了却没 import：{react_line}"


def test_all_three_recovery_entrances_survive():
    """降级不等于删功能：三条找回入口都还在。"""
    # ① 设置页「上手说明 · 再看一次」——事件名不能改
    assert "GUIDE_OPEN_EVENT" in _code(_read(GUIDE)), "引导不监听再看一次事件了"
    settings = _code(_read(SETTINGS))
    assert 'label="上手说明"' in settings and "openGuide" in settings, (
        "设置页的上手说明再看一次入口丢了"
    )
    # ② ?ann= 全文预览
    ann = _code(_read(SRC / "components" / "announce" / "AnnounceModal.tsx"))
    assert 'get("ann")' in ann, "公告预览入口丢了"
    # ③ 设置页安全邮箱（上面已断言入口存在）
    assert "SecurityEmailSettings" in settings
