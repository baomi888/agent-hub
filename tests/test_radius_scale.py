"""圆角只有三档：卡片 12 / 控件 10 / 胶囊 999（2026-11-16 P1 收敛）。

背景：评审实测量到首页同屏并存 8px×100、4px×68、999px×13、12px×11、16px×4、50%×4，
相邻的卡片与卡内小按钮只差 4px —— 既不像"两档"，也不像"随手写的"，
而是两者之间没有任何可读的语义差。收敛后只剩三种语义：

  · 装内容的（卡片 / 面板 / 弹层 / 输入区）= 12
  · 手能点的（按钮 / 输入 / 标签 / 图标底座）= 10
  · 成条的（胶囊 / 进度 / 开关轨道 / 微标）= 999
  · 例外只有 0（贴边）与 50%（正圆，它不是圆角档位）

为什么要有守卫：这类"值散开"的坏**不会报错**、也不影响任何接口，
上线后只是"看着有点不对"，评审下轮又会当新问题提一遍。
所以这里钉三件事：
  1. 任何 CSS 里的 border-radius 字面量只能落在三档 + 0/50%；
  2. 三档本身由 --r-card / --r-ctl / --r-pill 定义，别名 --radius-* 不许另开尺寸；
  3. 扫描量有下限（文件数与声明数），防止 glob 写错时"零命中即通过"。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
TOKENS = SRC / "app" / "styles" / "tokens.css"

# 三档的定义值。改档位只改这里和 tokens.css，两处必须同时改。
TIERS = {
    "--r-card": "12px",
    "--r-ctl": "10px",
    "--r-pill": "999px",
}

# 三档的引用写法 + 两个例外
ALLOWED_ATOMS = {
    "var(--r-card)",
    "var(--r-ctl)",
    "var(--r-pill)",
    "var(--radius-xs)",
    "var(--radius-sm)",
    "var(--radius-md)",
    "var(--radius-lg)",
    "var(--radius-xl)",
    "var(--radius-2xl)",
    "var(--radius-3xl)",
    "var(--radius-4xl)",
    # 校园模块的二级别名，定义在 campus.css 里（:root 的 --campus-radius:
    # var(--radius-lg)），最终仍落到卡片档。test_alias_points_to_tier 会钉它。
    "var(--campus-radius)",
    # 开机页 logo 贴纸底座：96→270px 之间要同一个比例，固定 px 必有一头不对。
    # 它不是"第四档"，是唯一一处随尺寸缩放的圆角；test_icon_radius_is_local
    # 钉住"只有 boot.css 能用"，不许扩散成通用档位。
    "var(--r-icon)",
    "0",
    "50%",
    "inherit",
    "unset",
}

# 扫描量下限：现在约 30 个样式表 / 300+ 条声明。低于这个数说明 glob 没扫到东西。
MIN_FILES = 25
MIN_DECLS = 250


def _css_files() -> list[Path]:
    out = []
    for p in SRC.rglob("*.css"):
        parts = p.parts
        if "node_modules" in parts or "_backup" in parts:
            continue
        out.append(p)
    return sorted(out)


def _strip_comments(src: str) -> str:
    return re.sub(r"/\*.*?\*/", "", src, flags=re.S)


def _decls() -> list[tuple[str, str]]:
    """返回 [(相对路径, border-radius 的值)]，注释已剥掉。"""
    found = []
    for path in _css_files():
        src = _strip_comments(path.read_text(encoding="utf-8"))
        for m in re.finditer(r"border-radius\s*:\s*([^;{}]+)", src):
            found.append((str(path.relative_to(SRC)), m.group(1).strip()))
    return found


def test_scan_is_not_empty():
    """先钉扫描量：扫不到文件时下面所有断言都会空过。"""
    files = _css_files()
    assert len(files) >= MIN_FILES, f"只扫到 {len(files)} 个样式表，glob 可能坏了"
    decls = _decls()
    assert len(decls) >= MIN_DECLS, f"只扫到 {len(decls)} 条 border-radius，解析可能坏了"


def test_only_three_tiers():
    """任何圆角字面量只能落在三档（或 0 / 50%）。"""
    bad = []
    for rel, value in _decls():
        for atom in value.split():
            if atom not in ALLOWED_ATOMS:
                bad.append(f"{rel} -> border-radius: {value}")
                break
    assert not bad, "圆角散值回流了：\n" + "\n".join(sorted(set(bad))[:20])


def test_tiers_are_defined_once():
    """三档只在 tokens.css 定义，且别名必须指回来。"""
    src = _strip_comments(TOKENS.read_text(encoding="utf-8"))
    for name, value in TIERS.items():
        pat = re.compile(rf"{re.escape(name)}\s*:\s*([^;]+);")
        m = pat.search(src)
        assert m, f"tokens.css 里找不到 {name}"
        assert m.group(1).strip() == value, (
            f"{name} 应该等于 {value}，实际是 {m.group(1).strip()}"
        )

    # 别名一律指向三档，不许自己写新尺寸
    aliases = dict(re.findall(r"(--radius-[a-z0-9-]+)\s*:\s*([^;]+);", src))
    assert aliases, "tokens.css 里没有 --radius-* 别名"
    for name, value in aliases.items():
        assert value.strip() in {f"var({k})" for k in TIERS}, (
            f"{name} 自己定义了尺寸 {value.strip()}，应该指向三档之一"
        )


def test_campus_alias_points_to_tier():
    """校园模块的 --campus-radius 必须仍然指回三档，不能自己长出一个尺寸。"""
    campus = _strip_comments(
        (SRC / "campus" / "styles" / "campus.css").read_text(encoding="utf-8")
    )
    m = re.search(r"--campus-radius\s*:\s*([^;]+);", campus)
    assert m, "campus.css 里找不到 --campus-radius"
    assert m.group(1).strip() in {f"var({k})" for k in TIERS} | {
        "var(--radius-lg)"
    }, f"--campus-radius 变成了 {m.group(1).strip()}"


def test_px_literals_do_not_come_back():
    """反证用：三档定义之外，全站不该再出现 4px / 8px / 16px 这类圆角字面量。"""
    src_all = ""
    for path in _css_files():
        src_all += _strip_comments(path.read_text(encoding="utf-8"))
    for legacy in ("4px", "8px", "16px", "14px", "6px", "22px"):
        pat = re.compile(rf"border-radius\s*:\s*[^;{{}}]*\b{re.escape(legacy)}\b")
        assert not pat.search(src_all), f"又出现了 border-radius: {legacy}"


def test_icon_radius_is_local():
    """--r-icon 是"唯一一处跟着尺寸走"的圆角，必须钉死它不扩散。

    它存在的理由只有一个：开机页那块 logo 底座在 96→270px 之间要同一个比例。
    一旦它变成通用档位（别的组件也开始引），这个例外就等于取消了圆角三档，
    所以这里同时钉三件事：定义唯一、值仍是 24%、使用者只有 boot.css。
    """
    tokens = _strip_comments(TOKENS.read_text(encoding="utf-8"))
    m = re.search(r"--r-icon\s*:\s*([^;]+);", tokens)
    assert m, "tokens.css 里找不到 --r-icon"
    assert m.group(1).strip() == "24%", f"--r-icon 变成了 {m.group(1).strip()}"
    assert len(re.findall(r"--r-icon\s*:", tokens)) == 1, "--r-icon 被重复定义"

    users = []
    for path in _css_files():
        body = _strip_comments(path.read_text(encoding="utf-8"))
        if "var(--r-icon)" in body:
            users.append(path.name)
    assert users == ["boot.css"], (
        f"--r-icon 只该给开机页用，现在也被这些引用了：{', '.join(users)}"
    )

def _css_block(rel: str, selector: str, nth: int = 1) -> str:
    """取某个选择器第 nth 次出现的块（已剥注释）。

    nth 是必须的：s1-cards.css 里 `.s1card` 先用于变量定义块、再用于样式块，
    写死取第一个会拿到没有 border-radius 的那个，断言就成了守空气。
    """
    src = _strip_comments((SRC / rel).read_text(encoding="utf-8"))
    pat = re.compile(
        r"(?m)^\s*" + re.escape(selector) + r"\s*\{([^}]*)\}"
    )
    matches = list(pat.finditer(src))
    assert len(matches) >= nth, f"{rel} 里 {selector} 只出现 {len(matches)} 次，取不到第 {nth} 个"
    return matches[nth - 1].group(1)


def _pinned_radius(rel: str, selector: str, nth: int = 1) -> str:
    m = re.search(r"border-radius\s*:\s*([^;{}]+)", _css_block(rel, selector, nth))
    assert m, f"{rel} {selector} 第 {nth} 块里没有 border-radius"
    return m.group(1).strip()


def test_semantic_tiers_are_pinned():
    """77 处收敛不只是「换个合法值」，每处还得归对语义档。

    闸门 test_only_three_tiers 只挡散值回流，挡不住「把进度条从胶囊改成 10px」
    这种合法但错档的改动。这里挑 12 处有争议的钉住归档依据：
      进度/胶囊 → --r-pill，卡片/弹层 → --r-card，
      按钮/输入 → --r-ctl，微标/小标签 → --radius-xs，装饰直角 → 0。
    """
    pins = {
        # 进度轨道/填充：成条的 → 胶囊档
        ("app/styles/console.css", ".fsx-track"): "var(--r-pill)",
        ("app/styles/console.css", ".fsx-fill"): "var(--r-pill)",
        ("app/styles/console.css", ".kb-build-track"): "var(--r-pill)",
        ("app/styles/console.css", ".kb-build-fill"): "var(--r-pill)",
        # 弹层外壳：装内容的 → 卡片档
        ("app/styles/components.css", ".mm-wrap.mm-full"): "var(--r-card)",
        ("app/styles/maintenance.css", ".maint-mark"): "var(--r-card)",
        ("app/styles/s1-cards.css", ".s1card"): "var(--r-card)",
        # 控件：手能点的 → 控件档
        ("app/styles/navtile.css", ".navtile"): "var(--r-ctl)",
        ("campus/styles/campus.css", ".campus-draw-chip-input"): "var(--r-ctl)",
        # 微标/小标签：沿用 campus 同模块 28 处的既有惯例
        ("campus/styles/campus.css", ".campus-draw-chip-count"): "var(--r-pill)",
        ("app/styles/practice.css", ".pqs-code"): "var(--radius-xs)",
        # 试管只圆上沿、菱形刻度直角：注释明确要贴边/直角
        ("campus/styles/campus.css", ".campus-draw-tube-stick"): "var(--r-ctl) var(--r-ctl) 0 0",
        ("app/styles/s1-cards.css", ".pips i"): "0",
    }
    for (rel, selector), expected in pins.items():
        # .s1card 同名块有两处：第一个只定义变量，样式在第二个
        nth = 2 if (rel, selector) == ("app/styles/s1-cards.css", ".s1card") else 1
        got = _pinned_radius(rel, selector, nth)
        assert got == expected, f"{rel} {selector}#{nth}: 期望 {expected}，实际 {got}"
