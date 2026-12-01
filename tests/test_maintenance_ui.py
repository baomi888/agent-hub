"""系统维护中弹窗的结构性约束。

这组断言守的是"改坏了不报错、只在真机上难看/出事"的事：
  · 挂根布局而不是 ConsoleLayout —— 论坛/资料库/登录页不在 (console) 组；
  · 层级高于公告 —— 否则被没关掉的公告压住，用户根本看不到维护提示；
  · 无任何关闭途径 —— 部署窗口里点提交会写半截数据；
  · 请求失败保留上次状态 —— 后端重启那一两秒不能把弹窗关掉；
  · 部署脚本 build 前开、异常也关 —— 否则站点会永久停在维护页。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
COMP = FE / "src/components/maintenance/MaintenanceModal.tsx"
LAYOUT = FE / "src/app/layout.tsx"
CSS = FE / "src/app/styles/maintenance.css"
GLOBALS = FE / "src/app/globals.css"
DEPLOY = ROOT / "deploy.sh"


def _read(p: Path) -> str:
    assert p.exists(), f"文件不存在: {p}"
    return p.read_text(encoding="utf-8")


def _block(css: str, selector: str) -> str:
    hits = re.findall(re.escape(selector) + r"\s*\{([^{}]*)\}", css, re.S)
    assert hits, f"{selector} 在 CSS 里找不到"
    return "\n".join(hits)


def test_mounted_in_root_layout():
    src = _read(LAYOUT)
    assert "MaintenanceModal" in src, "维护窗没挂根布局"
    body = src.split("<body", 1)[1]
    assert "<MaintenanceModal />" in body, "维护窗没渲染在 body 里"


def test_z_index_above_announcement():
    """公告 110、toast 100、账号 97。维护窗必须比它们都高。"""
    own = _block(_read(CSS), ".maint-page")
    z = re.search(r"z-index:\s*(\d+)", own)
    assert z, "维护窗没写 z-index"
    ann = _block(_read(FE / "src/app/styles/announce.css"), ".ann-page")
    ann_z = re.search(r"z-index:\s*(\d+)", ann)
    assert ann_z, "公告层没有 z-index"
    assert int(z.group(1)) > int(ann_z.group(1)), (
        f"维护窗 z-index {z.group(1)} 不高于公告 {ann_z.group(1)}，会被公告压住"
    )


def test_css_imported_after_announce():
    css = _read(GLOBALS)
    imports = [ln for ln in css.splitlines() if "@import" in ln]
    idx_maint = next((i for i, ln in enumerate(imports) if "maintenance.css" in ln), -1)
    idx_ann = next((i for i, ln in enumerate(imports) if "announce.css" in ln), -1)
    assert idx_maint >= 0, "globals.css 没引入 maintenance.css"
    assert idx_ann >= 0, "globals.css 里找不到 announce.css"
    assert idx_maint > idx_ann, "maintenance.css 必须排在 announce.css 之后"


def test_no_dismiss_path():
    """维护期间不许有任何关掉的路：按钮、Esc、点遮罩都不行。"""
    src = _read(COMP)
    # 剥注释再扫：头部注释里就写着"没有关闭按钮"，直接 in 会误红（坑 53）
    code = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    code = re.sub(r"(?m)^\s*//.*$", "", code)
    assert "onKeyDown" not in code, "维护窗不该监听键盘（Esc 不能关）"
    assert "onClick" not in code, "维护窗不该有点击关闭"
    assert not re.search(r"关闭|稍后再说|skip|dismiss", code, re.I), (
        "维护窗里出现了关闭入口或文案"
    )
    assert "aria-modal=\"true\"" in code, "缺 aria-modal，读屏软件不会当作模态窗"


def test_poll_is_no_store_and_keeps_last_state():
    src = _read(COMP)
    assert 'fetch("/api/maintenance"' in src, "没请求维护端点"
    assert 'cache: "no-store"' in src, "会被 Service Worker 缓存，部署完还弹着"
    assert 'credentials: "include"' in src, "项目约定：所有 fetch 带登录态"
    assert "setInterval" in src, "没有轮询：部署比一次页面停留长时不会自动恢复"
    # 失败分支必须直接 return，不能 setState(false)
    m = re.search(r"if \(!res\.ok\) return;([^\n]*)", src)
    assert m, "HTTP 失败时没有明确跳过"
    assert "setState" not in m.group(1), "失败时改了状态 —— 后端重启那一秒会把窗关掉"


def test_top_safe_area_respected():
    """iPad 主屏玻璃条刚修过，新组件不能贴顶。"""
    own = _block(_read(CSS), ".maint-page")
    assert "var(--app-safe-top)" in own, "维护窗顶部没走安全区变量，iPad 上会被玻璃糊住"


def test_deploy_script_wires_maintenance():
    src = _read(DEPLOY)
    assert "maintenance) do_maintenance" in src, "deploy.sh 没有维护子命令"
    assert "trap cleanup_maintenance EXIT" in src, "异常退出没 trap，会永久停在维护页"
    assert "MAINTENANCE_SET_BY_DEPLOY=1" in src, "没记录是谁开的，可能误关管理员手动开的维护"
    build = src.index("6. 前端依赖与构建")
    assert src.index("do_maintenance on") < build, "维护必须在 build 之前开启"


def test_manual_maintenance_does_not_auto_clear():
    """手动开的维护，跑一次部署后不能被自动关掉。"""
    src = _read(DEPLOY)
    fn = _block(src, "cleanup_maintenance()")
    assert "MAINTENANCE_SET_BY_DEPLOY" in fn, (
        "清理逻辑没判归属 —— 管理员手动开的维护会被部署误关"
    )
