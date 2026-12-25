# -*- coding: utf-8 -*-
"""真实产品页实测（v5 无白边素材）：把对话页伙伴换成「五百万」方案，截三态 ×（桌面 1920×1080@1x / 手机 390×844@3x）
并读取真实 DOM 几何；另外在深色模式下截：现役小玉米 / 五百万未适配 / 五百万深色适配。

真实页面：本地 127.0.0.1:3000 真实构建（wubaiwan 主题 / dark 主题），API 用 route 演示数据（不改库）。
伙伴：产品尚未接入五百万，这里把 .zs-buddy 换成设计方案的 DOM + CSS（注入，不改源码）。
输出：out/real/*.png 与 out/real/measure.json
"""
import sys, io, json, re
from pathlib import Path
from urllib.parse import urlparse
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, r"E:/项目资料/苞米agent/.oil-ui/theme-wubaiwan-1224")
import shoot as S  # noqa: E402

BASE = "http://127.0.0.1:3000"
OUT = HERE / "out" / "real"
OUT.mkdir(parents=True, exist_ok=True)
ASSETS = HERE / "out" / "assets"
TOK = (HERE / ".tok_local").read_text().strip()
UID = S.UID

FILES = {
    "greet": ASSETS / "wubaiwan-greet-520.webp",
    "read": ASSETS / "wubaiwan-read-520.webp",
    "peek": ASSETS / "wubaiwan-peek-520.webp",
    "peek-blink": ASSETS / "wubaiwan-peek-blink-520.webp",
}

CLEAN_JS = """
() => {
  document.querySelectorAll('.ann-inline,.ann-tip,.guide-float,.install-banner,.feedback-notice,.push-nudge,.ann-modal,.guide-overlay').forEach(e => e.remove());
}
"""

INJECT_CSS = """
#wbSlot{position:absolute;right:44px;bottom:calc(100% - 5px);width:78px;height:78px;z-index:3;pointer-events:none;font-family:inherit}
#wbSlot img{position:absolute;left:50%;bottom:0;height:calc(100% - 2px);width:auto;transform:translateX(-50%);transform-origin:50% 100%;pointer-events:none;user-select:none;display:block;filter:drop-shadow(0 3px 3px rgba(92,60,24,.10))}
#wbSlot .blink{opacity:0;display:none}
#wbSlot.greet .main{animation:wbGreet 1.8s cubic-bezier(.34,1.3,.5,1) both}
#wbSlot.read .main{animation:wbRead 2.8s ease-in-out infinite}
#wbSlot.peek .main{animation:wbBreath 4.2s ease-in-out infinite,wbTilt 7.6s ease-in-out infinite}
#wbSlot.peek .blink{display:block;animation:wbBlink 5.6s step-end infinite}
#wbSlot .hit{position:absolute;inset:-6px;border:0;background:none;pointer-events:auto;cursor:pointer;padding:0}
#wbSlot .tools{position:absolute;right:0;bottom:calc(100% + 2px);display:flex;gap:2px;pointer-events:auto}
#wbSlot .tools button{width:24px;height:24px;border-radius:50%;border:0;background:transparent;color:var(--text-2);font-size:15px;line-height:1;padding:0;cursor:pointer;display:grid;place-items:center}
@keyframes wbGreet{0%{opacity:0;transform:translateX(-50%) translateY(14px) scale(.82) rotate(-4deg)}30%{opacity:1;transform:translateX(-50%) translateY(-4px) scale(1.04) rotate(3deg)}48%{transform:translateX(-50%) translateY(0) scale(.99) rotate(-2.5deg)}66%{transform:translateX(-50%) translateY(0) scale(1) rotate(2.5deg)}82%{transform:translateX(-50%) translateY(0) scale(1) rotate(-1.2deg)}100%{transform:translateX(-50%) translateY(0) scale(1) rotate(0)}}
@keyframes wbBreath{0%,100%{transform:translateX(-50%) scale(1,1)}50%{transform:translateX(-50%) scale(1.012,.982)}}
@keyframes wbTilt{0%,62%,100%{rotate:0deg}72%{rotate:-1.6deg}86%{rotate:1.2deg}}
@keyframes wbRead{0%,100%{transform:translateX(-50%) translateY(0) rotate(-1.5deg)}50%{transform:translateX(-50%) translateY(1.6px) rotate(1.5deg)}}
@keyframes wbBlink{0%,91%,97%,100%{opacity:0}92%,96%{opacity:1}}
@media(max-width:740px){#wbSlot{right:12px;bottom:calc(100% - 3px);width:58px;height:56px}}
/* 测量/静态截图：停掉动效，取基础帧 */
#wbSlot.static *{animation:none!important}
#wbSlot.static .blink{opacity:0!important}
/* 深色适配（方案）：用独立类模拟 .dark 作用域，raw 帧不挂此类 */
#wbSlot.darkfit img{filter:brightness(1.04) saturate(1.03) drop-shadow(0 2px 4px rgba(0,0,0,.5))}
"""

INJECT_JS = """
(opts) => {
  document.querySelectorAll('.zs-conversation .input-row .zs-buddy').forEach(e => { e.dataset.hiddenByInject = '1'; e.style.display = 'none'; });
  let old = document.getElementById('wbSlot'); if (old) old.remove();
  const row = document.querySelector('.zs-conversation .input-row');
  if (!row) return 'no-row';
  const el = document.createElement('div');
  el.id = 'wbSlot';
  el.className = opts.pose + (opts.still ? ' static' : '');
  el.innerHTML =
    '<img class="main" src="' + opts.assets[opts.pose] + '" alt="五百万 · ' + opts.alt + '">' +
    (opts.pose === 'peek' ? '<img class="blink" src="' + opts.assets['peek-blink'] + '" alt="" aria-hidden="true">' : '') +
    '<button type="button" class="hit" aria-label="' + opts.hit + '"></button>' +
    '<div class="tools"><button type="button" title="更换伙伴" aria-label="更换伙伴">⋯</button><button type="button" title="先隐藏伙伴" aria-label="先隐藏伙伴">×</button></div>';
  row.appendChild(el);
  return 'ok';
}
"""

MEASURE_JS = """
() => {
  const r = e => { if(!e) return null; const b = e.getBoundingClientRect(); return {x:+b.x.toFixed(2), y:+b.y.toFixed(2), w:+b.width.toFixed(2), h:+b.height.toFixed(2), right:+b.right.toFixed(2), bottom:+b.bottom.toFixed(2)}; };
  const row = document.querySelector('.zs-conversation .input-row');
  const slot = document.getElementById('wbSlot');
  const img = slot ? slot.querySelector('img.main') : null;
  const rr = r(row), sr = r(slot), ir = r(img), hr = r(slot && slot.querySelector('.hit'));
  const tools = slot ? Array.from(slot.querySelectorAll('.tools button')).map(r) : [];
  return {
    vw: innerWidth, vh: innerHeight, dpr: devicePixelRatio,
    dark: document.documentElement.classList.contains('dark'),
    special: document.documentElement.dataset.special,
    imgSrc: img ? img.getAttribute('src') : null,
    imgNat: img ? [img.naturalWidth, img.naturalHeight] : null,
    row: rr, slot: sr, img: ir, hit: hr, tools: tools,
    // 贴纸相对输入框的几何
    stickerH: ir ? +(ir.h / (window.devicePixelRatio || 1)).toFixed(2) : null,
    overlap: (ir && rr) ? +(ir.bottom - rr.y).toFixed(2) : null,
    rightOffset: (ir && rr) ? +(rr.right - ir.right).toFixed(2) : null,
    filter: img ? getComputedStyle(img).filter : null,
    rowBg: row ? getComputedStyle(row).backgroundColor : null,
    rowBorderTop: row ? getComputedStyle(row).borderTopWidth : null,
    rowRadius: row ? getComputedStyle(row).borderTopLeftRadius : null,
    convBg: (() => { const c = document.querySelector('.zs-conversation'); return c ? getComputedStyle(c).backgroundColor : null; })(),
    bodyBg: getComputedStyle(document.documentElement).backgroundColor,
  };
}
"""

# 三态文案（与设计稿一致）
POSES = {
    "greet": {"alt": "打招呼", "hit": "五百万在打招呼"},
    "read": {"alt": "读课件", "hit": "五百万正在查阅资料库"},
    "peek": {"alt": "探个头", "hit": "和五百万打个招呼"},
}


def handle(route, req):
    path = urlparse(req.url).path
    if path.startswith("/__wbw_assets/"):
        key = path.rsplit("/", 1)[-1].replace(".webp", "")
        f = FILES.get(key)
        if f and f.exists():
            return route.fulfill(status=200, content_type="image/webp", body=f.read_bytes())
        return route.fulfill(status=404, body="no")
    return S.handle_route(route, req)


def make_ctx(b, mobile=False, dark=False):
    ls = [
        {"name": "baomi.guide.v1." + UID, "value": "1"},
        {"name": "theme", "value": "dark" if dark else "light"},
        {"name": "zs.series", "value": "layer"},
    ]
    if not dark:
        ls.append({"name": "zs.special", "value": "wubaiwan"})
    kw = dict(
        viewport={"width": 390, "height": 844} if mobile else {"width": 1920, "height": 1080},
        device_scale_factor=3 if mobile else 1,
        storage_state={
            "cookies": [{"name": "baomi_session", "value": TOK, "domain": "127.0.0.1", "path": "/", "httpOnly": True, "sameSite": "Lax"}],
            "origins": [{"origin": BASE, "localStorage": ls}],
        },
    )
    if mobile:
        kw.update(is_mobile=True, has_touch=True)
    c = b.new_context(**kw)
    c.route("**/*", handle)
    return c


def open_chat(pg):
    pg.goto(BASE + "/", wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_selector(".session", timeout=25000)
    pg.wait_for_timeout(600)
    pg.evaluate(CLEAN_JS)
    pg.locator(".session", has_text="六级阅读").first.evaluate("e => e.click()")
    pg.wait_for_selector(".zs-conversation .input-row .zs-buddy", timeout=30000)
    pg.wait_for_timeout(1300)
    pg.evaluate(CLEAN_JS)
    # 等字体与伙伴素材
    pg.evaluate("() => document.fonts && document.fonts.ready")
    pg.wait_for_timeout(300)


def inject(pg, pose, still=True):
    assets = {k: "/__wbw_assets/%s.webp" % k for k in FILES}
    opts = dict(pose=pose, still=still, assets=assets, alt=POSES[pose]["alt"], hit=POSES[pose]["hit"])
    r = pg.evaluate(INJECT_JS, opts)
    pg.wait_for_timeout(450)
    # 确认背景图已加载
    pg.wait_for_function("() => { const i = document.querySelector('#wbSlot img.main'); return i && i.complete && i.naturalWidth > 0; }", timeout=8000)


def run():
    res = {"shots": {}, "measure": {}, "dark": {}}
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True)

        # ---------- 浅色（wubaiwan 主题）三态 × 双端 ----------
        for dev, mobile in (("d", False), ("m", True)):
            c = make_ctx(b, mobile, dark=False)
            pg = c.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)[:160]))
            open_chat(pg)
            pg.add_style_tag(content=INJECT_CSS)
            for pose in ("peek", "read", "greet"):
                inject(pg, pose, still=True)
                m = pg.evaluate(MEASURE_JS)
                name = "light_%s_%s" % (dev, pose)
                pg.screenshot(path=str(OUT / (name + ".png")))
                res["measure"][name] = m
                res["shots"][name] = str(OUT / (name + ".png"))
                print(name, "H=%.1f W=%.1f overlap=%.1f right=%.1f slot=%.0fx%.0f hit=%.0fx%.0f" % (
                    m["img"]["h"], m["img"]["w"], m["overlap"], m["rightOffset"], m["slot"]["w"], m["slot"]["h"], m["hit"]["w"], m["hit"]["h"]))
            res["errors_light_" + dev] = errs
            c.close()

        # ---------- 深色（theme=dark，无 special）----------
        for dev, mobile in (("d", False), ("m", True)):
            c = make_ctx(b, mobile, dark=True)
            pg = c.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)[:160]))
            open_chat(pg)
            # 1) 现役小玉米（不注入）
            pg.screenshot(path=str(OUT / ("dark_%s_corn.png" % dev)))
            res["dark"]["dark_%s_corn" % dev] = pg.evaluate(MEASURE_JS)
            # 2) 五百万 · 未适配（注入但不带 .dark 适配 —— 用静态 HTML 截同一帧，适配规则用类开关）
            pg.add_style_tag(content=INJECT_CSS)
            inject(pg, "peek", still=True)
            res["dark"]["dark_%s_raw" % dev] = pg.evaluate(MEASURE_JS)
            pg.screenshot(path=str(OUT / ("dark_%s_raw.png" % dev)))
            # 3) 五百万 · 深色适配（挂 darkfit）
            for pose in ("greet", "read"):
                inject(pg, pose, still=True)
                pg.evaluate("() => document.getElementById('wbSlot').classList.add('darkfit')")
                pg.wait_for_timeout(300)
                res["dark"]["dark_%s_%s_adapt" % (dev, pose)] = pg.evaluate(MEASURE_JS)
                pg.screenshot(path=str(OUT / ("dark_%s_%s_adapt.png" % (dev, pose))))
            inject(pg, "peek", still=True)
            pg.evaluate("() => document.getElementById('wbSlot').classList.add('darkfit')")
            pg.wait_for_timeout(250)
            res["dark"]["dark_%s_adapt" % dev] = pg.evaluate(MEASURE_JS)
            pg.screenshot(path=str(OUT / ("dark_%s_adapt.png" % dev)))
            res["errors_dark_" + dev] = errs
            c.close()
        b.close()

    (OUT / "measure.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", OUT / "measure.json")


if __name__ == "__main__":
    run()
