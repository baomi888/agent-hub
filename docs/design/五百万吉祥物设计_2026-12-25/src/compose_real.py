# -*- coding: utf-8 -*-
"""把两张真实截图里原来的小玉米抹掉（inpaint），再把「五百万」贴纸按设计位置贴上去。
输出: out/assets/real-desktop-chat-cat.png / real-mobile-chat-cat.png
"""
import os
import numpy as np
import cv2
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
A = os.path.join(HERE, "out", "assets")


def inpaint_corn(img, region, extra_dark=False):
    """img: BGR uint8; region: (x0,y0,x1,y1)"""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    s, v = hsv[..., 1], hsv[..., 2]
    m = np.zeros((h, w), np.uint8)
    x0, y0, x1, y1 = region
    sub_s = s[y0:y1, x0:x1]
    sub_v = v[y0:y1, x0:x1]
    hit = (sub_s > 105) & (sub_v > 70)
    if extra_dark:
        hit |= (sub_s > 70) & (sub_v < 140)
    m[y0:y1, x0:x1] = hit.astype(np.uint8) * 255
    m = cv2.dilate(m, np.ones((11, 11), np.uint8), iterations=1)
    # 只保留与命中块相连的区域，避免误伤
    return cv2.inpaint(img, m, 9, cv2.INPAINT_TELEA)


def paste_cat(bg_bgr, cat_rgba_path, anchor_right, anchor_bottom, target_h):
    cat = cv2.imdecode(np.array(bytearray(open(cat_rgba_path, "rb").read()), np.uint8), cv2.IMREAD_UNCHANGED)
    ch, cw = cat.shape[:2]
    new_w = int(round(target_h * cw / ch))
    cat_s = cv2.resize(cat, (new_w, target_h), interpolation=cv2.INTER_AREA)
    x0 = anchor_right - new_w
    y0 = anchor_bottom - target_h
    roi = bg_bgr[y0:y0 + target_h, x0:x0 + new_w].astype(np.float32)
    a = cat_s[..., 3:4].astype(np.float32) / 255.0
    comp = cat_s[..., :3].astype(np.float32) * a + roi * (1 - a)
    bg_bgr[y0:y0 + target_h, x0:x0 + new_w] = np.clip(comp, 0, 255).astype(np.uint8)
    return bg_bgr, (x0, y0, x0 + new_w, y0 + target_h)


def run(name, region, anchor_right, anchor_bottom, target_h, extra_dark=False):
    src = cv2.imdecode(np.fromfile(os.path.join(A, name), dtype=np.uint8), cv2.IMREAD_COLOR)
    clean = inpaint_corn(src.copy(), region, extra_dark)
    out, box = paste_cat(clean, os.path.join(A, "wubaiwan-peek.png"), anchor_right, anchor_bottom, target_h)
    outp = os.path.join(A, name.replace(".png", "-cat.png"))
    ok, buf = cv2.imencode(".png", out)
    buf.tofile(outp)
    print(name, "->", os.path.basename(outp), "cat box", box)
    # 局部对照图
    h, w = out.shape[:2]
    bx0, by0, bx1, by1 = box
    pad = 110
    x0, y0 = max(0, bx0 - pad), max(0, by0 - pad)
    x1, y1 = min(w, bx1 + pad), min(h, by1 + min(pad, 60))
    a = src[y0:y1, x0:x1]
    b = out[y0:y1, x0:x1]
    pair = np.hstack([a, np.full((a.shape[0], 6, 3), 255, np.uint8), b])
    scale = min(1.0, 900 / pair.shape[1])
    if scale < 1:
        pair = cv2.resize(pair, (int(pair.shape[1] * scale), int(pair.shape[0] * scale)), interpolation=cv2.INTER_AREA)
    cv2.imencode(".jpg", pair)[1].tofile(os.path.join(HERE, "out", "shots", "_pair_" + name.replace(".png", ".jpg")))


if __name__ == "__main__":
    # 桌面 1920×1080：贴纸高 76、底边 y=923、右边 x=1507
    run("real-desktop-chat.png", (1390, 820, 1560, 950), 1507, 923, 76, extra_dark=True)
    # 手机 1170×2532（3x）：贴纸高 162（= 54 CSS px），底边 y=2261、右边 x=926
    run("real-mobile-chat.png", (740, 2030, 990, 2280), 926, 2261, 162, extra_dark=True)
