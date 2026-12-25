# -*- coding: utf-8 -*-
"""v5 设计稿：分段截图 + 交互巡检（Edge headless）。
用法：/d/App/Python313/python.exe shoot_v3.py
"""
import os, sys, json
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
HTML = os.path.join(HERE, "out", "五百万吉祥物设计稿.html")
SHOTS = os.path.join(HERE, "out", "shots")
URL = "file:///" + HTML.replace("\\", "/")
os.makedirs(SHOTS, exist_ok=True)

res = {}


def run():
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.goto(URL)
        pg.wait_for_timeout(600)

        # ---- 基础巡检 ----
        base = pg.evaluate("""() => {
          const imgs = Array.from(document.images);
          return {
            sparks: document.querySelectorAll('.spark').length,
            broken: imgs.filter(i => !i.complete || i.naturalWidth === 0).map(i => i.getAttribute('src')),
            imgs: imgs.length,
            overX: document.documentElement.scrollWidth - window.innerWidth,
            mainAnims: getComputedStyle(document.querySelector('#buddyMain')).animationName,
            blinkAnim: getComputedStyle(document.querySelector('#slot .blink')).animationName,
            slot: document.querySelector('#slot').className
          };
        }""")
        res["base"] = base

        # ---- 全页与分段截图 ----
        pg.screenshot(path=os.path.join(SHOTS, "v5_full.png"), full_page=True)
        pg.screenshot(path=os.path.join(SHOTS, "v5_hero.png"))
        for i in range(1, 9):
            el = pg.locator("#s%d" % i)
            el.scroll_into_view_if_needed()
            pg.wait_for_timeout(150)
            el.screenshot(path=os.path.join(SHOTS, "v5_s%d.png" % i))

        # ---- 三态切换 + 自动回落 ----
        pg.locator("#stage").scroll_into_view_if_needed()
        pg.click("#poseSeg button[data-pose='read']")
        pg.wait_for_timeout(300)
        r1 = pg.evaluate("() => ({cls: document.querySelector('#slot').className, src: document.querySelector('#buddyMain').getAttribute('src'), hint: document.querySelector('#poseHint').textContent})")
        pg.screenshot(path=os.path.join(SHOTS, "v5_pose_read.png"), clip={"x": 70, "y": 150, "width": 760, "height": 620})
        pg.click("#poseSeg button[data-pose='greet']")
        pg.wait_for_timeout(350)
        r2 = pg.evaluate("() => ({cls: document.querySelector('#slot').className, src: document.querySelector('#buddyMain').getAttribute('src'), anim: getComputedStyle(document.querySelector('#buddyMain')).animationName})")
        pg.screenshot(path=os.path.join(SHOTS, "v5_pose_greet.png"), clip={"x": 70, "y": 150, "width": 760, "height": 620})
        pg.wait_for_timeout(1800)
        r3 = pg.evaluate("() => ({cls: document.querySelector('#slot').className, src: document.querySelector('#buddyMain').getAttribute('src'), blink: getComputedStyle(document.querySelector('#slot .blink')).animationName})")
        res["poses"] = {"read": r1, "greet": r2, "after1800": r3}

        # ---- 点击伙伴 = 打招呼 ----
        pg.click("#buddyHit")
        pg.wait_for_timeout(200)
        res["hitGreet"] = pg.evaluate("() => document.querySelector('#slot').className")

        # ---- 尺寸切换（先回到 peek 静态，避免 greet 动画的 transform 污染尺寸读数） ----
        pg.click("#poseSeg button[data-pose='peek']")
        pg.evaluate("document.getElementById('motionSw').click()")
        pg.wait_for_timeout(300)
        pg.click("#sizeSeg button[data-size='m']")
        pg.wait_for_timeout(250)
        pg.screenshot(path=os.path.join(SHOTS, "v5_size_m.png"), clip={"x": 70, "y": 150, "width": 760, "height": 620})
        res["sizeM"] = pg.evaluate("() => { const r = document.querySelector('#buddyMain').getBoundingClientRect(); const c = document.querySelector('#rig .composer').getBoundingClientRect(); return {h: Math.round(r.height), w: Math.round(r.width), overlap: Math.round(r.bottom - c.top)}; }")
        pg.click("#sizeSeg button[data-size='d']")
        pg.wait_for_timeout(250)
        res["sizeD"] = pg.evaluate("() => { const r = document.querySelector('#buddyMain').getBoundingClientRect(); const c = document.querySelector('#rig .composer').getBoundingClientRect(); return {h: Math.round(r.height), w: Math.round(r.width), overlap: Math.round(r.bottom - c.top)}; }")

        # ---- 动效开关（上一步已关，这里先记录关态再重新打开） ----
        res["motionOff"] = pg.evaluate("() => ({rig: document.querySelector('#rig').className, anim: getComputedStyle(document.querySelector('#buddyMain')).animationName})")
        pg.evaluate("document.getElementById('motionSw').click()")
        pg.wait_for_timeout(150)

        # ---- 设置卡：换五百万 -> toast -> 撤回 ----
        pg.locator("#s5").scroll_into_view_if_needed()
        pg.wait_for_timeout(200)
        pg.click("#optCat")
        pg.wait_for_timeout(500)
        s1 = pg.evaluate("() => ({row: document.querySelector('#rowVal').textContent, toast: document.querySelector('#toast').className, tT: document.querySelector('#toastT').textContent, mini: document.querySelector('#miniSlot').className, miniSrc: document.querySelector('#miniMain').getAttribute('src'), stored: localStorage.getItem('zs.buddy'), catOn: document.querySelector('#optCat').classList.contains('on'), menuT: document.querySelector('#menuSwitchT').textContent})")
        pg.screenshot(path=os.path.join(SHOTS, "v5_switch_cat.png"), clip={"x": 70, "y": 0, "width": 1300, "height": 900})
        pg.click("#toastUndo")
        pg.wait_for_timeout(400)
        s2 = pg.evaluate("() => ({row: document.querySelector('#rowVal').textContent, stored: localStorage.getItem('zs.buddy'), cornOn: document.querySelector('#optCorn').classList.contains('on'), miniSrc: document.querySelector('#miniMain').getAttribute('src'), menuT: document.querySelector('#menuSwitchT').textContent, toastT: document.querySelector('#toastT').textContent})")
        res["picker"] = {"afterCat": s1, "afterUndo": s2}

        # ---- 对话菜单：换伙伴 / 打招呼 / 隐藏 ----
        pg.click("#btnMore")
        pg.wait_for_timeout(250)
        pg.locator("#miniDev").screenshot(path=os.path.join(SHOTS, "v5_menu_open.png"))
        popOpen = pg.evaluate("() => ({open: document.querySelector('#petPop').classList.contains('open'), expanded: document.querySelector('#btnMore').getAttribute('aria-expanded')})")
        pg.click("#menuSwitch")
        pg.wait_for_timeout(500)
        m1 = pg.evaluate("() => ({mini: document.querySelector('#miniSlot').className, miniSrc: document.querySelector('#miniMain').getAttribute('src'), row: document.querySelector('#rowVal').textContent, toast: document.querySelector('#toastT').textContent})")
        pg.wait_for_timeout(1700)
        m2 = pg.evaluate("() => ({mini: document.querySelector('#miniSlot').className, miniSrc: document.querySelector('#miniMain').getAttribute('src'), open: document.querySelector('#petPop').classList.contains('open')})")
        # 隐藏与恢复
        pg.click("#btnHide")
        pg.wait_for_timeout(300)
        h1 = pg.evaluate("() => ({chip: document.querySelector('#hiddenChip').className, vis: getComputedStyle(document.querySelector('#miniSlot')).visibility, tools: getComputedStyle(document.querySelector('#miniTools')).display, toast: document.querySelector('#toastT').textContent})")
        pg.locator("#miniDev").screenshot(path=os.path.join(SHOTS, "v5_hidden.png"))
        pg.click("#btnRestore")
        pg.wait_for_timeout(300)
        h2 = pg.evaluate("() => ({chip: document.querySelector('#hiddenChip').className, vis: getComputedStyle(document.querySelector('#miniSlot')).visibility, cls: document.querySelector('#miniSlot').className})")
        pg.wait_for_timeout(1800)
        h3 = pg.evaluate("() => ({cls: document.querySelector('#miniSlot').className})")
        res["mini"] = {"popOpen": popOpen, "afterSwitch": m1, "after1800": m2, "hidden": h1, "restored": h2, "restoredAfter": h3}
        pg.locator("#miniDev").screenshot(path=os.path.join(SHOTS, "v5_mini_peek.png"))

        # ---- 实拍对照 ----
        pg.locator("#s6").scroll_into_view_if_needed()
        pg.wait_for_timeout(200)
        pg.locator("#realD").screenshot(path=os.path.join(SHOTS, "v5_real_d.png"))
        pg.locator("#realM").screenshot(path=os.path.join(SHOTS, "v5_real_m.png"))
        pg.evaluate("document.getElementById('cornSw').click()")
        pg.wait_for_timeout(300)
        pg.locator("#realD").screenshot(path=os.path.join(SHOTS, "v5_real_d_corn.png"))
        pg.locator("#realM").screenshot(path=os.path.join(SHOTS, "v5_real_m_corn.png"))
        res["overlay"] = pg.evaluate("() => { const q = s => document.querySelector(s); return {dCat: q('#realD .shot').naturalWidth, dOv: q('#realD .ov.corn').getBoundingClientRect().height, dOvTop: q('#realD .ov.corn').getBoundingClientRect().top - q('#realD').getBoundingClientRect().top, showCorn: q('#realD').classList.contains('show-corn')}; }")
        pg.evaluate("document.getElementById('cornSw').click()")

        res["errors"] = errs
        ctx.close()

        # ---- reduced-motion ----
        ctx2 = b.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        pg2 = ctx2.new_page()
        pg2.goto(URL)
        pg2.wait_for_timeout(500)
        rm = pg2.evaluate("""() => {
          const main = document.querySelector('#buddyMain'), blink = document.querySelector('#slot .blink');
          const out = {peek: getComputedStyle(main).animationName, blink: getComputedStyle(blink).animationName, blinkOp: getComputedStyle(blink).opacity};
          document.querySelector('#poseSeg button[data-pose=read]').click();
          out.read = getComputedStyle(main).animationName;
          document.querySelector('#poseSeg button[data-pose=greet]').click();
          out.greet = getComputedStyle(main).animationName;
          out.swap = document.querySelector('#slot').classList.contains('swap');
          return out;
        }""")
        res["reducedMotion"] = rm
        ctx2.close()

        # ---- 窄视口（390，viewport meta=1200 缩放） ----
        ctx3 = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        pg3 = ctx3.new_page()
        pg3.goto(URL)
        pg3.wait_for_timeout(600)
        res["narrow"] = pg3.evaluate("() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, iw: window.innerWidth})")
        pg3.screenshot(path=os.path.join(SHOTS, "v5_narrow_390.png"), full_page=True)
        ctx3.close()
        b.close()


if __name__ == "__main__":
    run()
    print(json.dumps(res, ensure_ascii=False, indent=1))
