# -*- coding: utf-8 -*-
"""把生图模型（v5：v3 原比例、仅去掉白色描边）输出的贴纸从纯平薄荷绿背景里抠成透明 PNG。
用法: venv/Scripts/python.exe keyout.py
"""
import os
import numpy as np
import cv2
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.join(HERE, "gen5")
OUT = os.path.join(HERE, "out", "assets")
os.makedirs(OUT, exist_ok=True)

SINGLE = {
    "greet": "五百万_打招呼_v5.png",
    "read": "五百万_读课件_v5.png",
}
PAIR = ("peek", "五百万_探个头_v5.png", "blink", "五百万_探个头_眨眼_v5.png")


def key(fname):
    img = np.array(Image.open(os.path.join(GEN, fname)).convert("RGB")).astype(np.float32)
    h, w, _ = img.shape
    border = np.concatenate([
        img[:12].reshape(-1, 3), img[-12:].reshape(-1, 3),
        img[:, :12].reshape(-1, 3), img[:, -12:].reshape(-1, 3),
    ])
    bg = np.median(border, axis=0)
    dist = np.sqrt(((img - bg) ** 2).sum(axis=2))
    cand = (dist < 52).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(cand, 4)
    bl = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
    bl.discard(0)
    fg = (1 - np.isin(labels, list(bl)).astype(np.uint8))
    n2, lab2, st2, _ = cv2.connectedComponentsWithStats(fg, 8)
    big = 1 + int(np.argmax(st2[1:, cv2.CC_STAT_AREA]))
    fg = (lab2 == big).astype(np.uint8)
    # v5 已无白边，腐蚀从 5x5 降到 3x3，避免把手绘勾线削细
    fg = cv2.erode(fg, np.ones((3, 3), np.uint8), iterations=1)
    alpha = cv2.GaussianBlur((fg * 255).astype(np.uint8), (0, 0), 1.8)
    a = alpha.astype(np.float32) / 255.0
    af = np.clip(a, 0.05, 1.0)[..., None]
    col = np.clip((img - (1 - a[..., None]) * bg) / af, 0, 255)
    col = np.where((a > 0.96)[..., None], img, col)
    rgba = np.dstack([col, a * 255]).astype(np.uint8)
    ys, xs = np.where(alpha > 12)
    return rgba, (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))


def save(name, rgba, box, pad=14):
    x0, y0, x1, y1 = box
    h, w = rgba.shape[:2]
    cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
    cx1, cy1 = min(w, x1 + pad), min(h, y1 + pad)
    crop = Image.fromarray(rgba[cy0:cy1, cx0:cx1], "RGBA")
    crop.save(os.path.join(OUT, "wubaiwan-%s.png" % name))
    ratio = 520.0 / crop.height
    small = crop.resize((int(round(crop.width * ratio)), 520), Image.LANCZOS)
    small.save(os.path.join(OUT, "wubaiwan-%s-520.webp" % name), quality=90, method=6, exact=True)
    bgim = Image.new("RGBA", crop.size, (251, 232, 206, 255))
    bgim.alpha_composite(crop)
    bgim.convert("RGB").resize((640, int(640 * crop.height / crop.width))).save(
        os.path.join(HERE, "out", "shots", "_key_%s.jpg" % name), quality=88)
    print(name, "crop", crop.size, "webp", os.path.getsize(os.path.join(OUT, "wubaiwan-%s-520.webp" % name)) // 1024, "KB")


if __name__ == "__main__":
    for k, f in SINGLE.items():
        rgba, box = key(f)
        save(k, rgba, box)
    pk, (x0, y0, x1, y1) = key(PAIR[1])
    bl, _ = key(PAIR[3])
    union = (min(x0, _[0]), min(y0, _[1]), max(x1, _[2]), max(y1, _[3]))
    save("peek", pk, union)
    save("peek-blink", bl, union)
