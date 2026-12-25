# -*- coding: utf-8 -*-
"""截图小工具：python render.py <html路径> <输出png> [宽] [高] [full=1]"""
import sys, os
from playwright.sync_api import sync_playwright

def shot(html, out, w=1440, h=900, full=False, selector=None):
    html = os.path.abspath(html)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
        pg.goto("file:///" + html.replace("\\", "/"))
        pg.wait_for_timeout(700)
        if selector:
            pg.locator(selector).screenshot(path=out)
        else:
            pg.screenshot(path=out, full_page=full)
        b.close()

if __name__ == "__main__":
    args = sys.argv[1:]
    html, out = args[0], args[1]
    w = int(args[2]) if len(args) > 2 else 1440
    h = int(args[3]) if len(args) > 3 else 900
    full = len(args) > 4 and args[4] == "full"
    sel = args[5] if len(args) > 5 else None
    shot(html, out, w, h, full, sel)
    print("saved", out)
