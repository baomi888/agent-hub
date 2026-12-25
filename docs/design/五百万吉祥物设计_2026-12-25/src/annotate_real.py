# -*- coding: utf-8 -*-
"""把真实页面实测截图做成「三态 × 尺寸」标注板 + 深色适配对照板，并计算深色对比度。
输出：out/real/board_light_desktop.png / board_light_mobile.png / board_dark_compare.png / board_dark_states.png
     out/real/dark_contrast.json
"""
import sys, io, json
from pathlib import Path
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from PIL import Image, ImageDraw, ImageFont
import numpy as np

HERE = Path(__file__).resolve().parent
R = HERE / "out" / "real"
M = json.loads((R / "measure.json").read_text(encoding="utf-8"))

PAPER = (247, 239, 226)
CARD = (255, 252, 246)
INK = (64, 51, 41)
TEXT2 = (120, 102, 83)
LINE = (231, 217, 198)
ACC = (135, 91, 16)
OK = (95, 122, 69)
WARN = (176, 86, 60)
SOFT = (251, 243, 230)

FREG = "C:/Windows/Fonts/msyh.ttc"
FBOLD = "C:/Windows/Fonts/msyhbd.ttc"


def F(size, bold=False):
    return ImageFont.truetype(FBOLD if bold else FREG, size)


def pill(d, x, y, text, font, fg=INK, bg=(255, 253, 248), border=LINE, pad=(10, 5)):
    w = d.textlength(text, font=font)
    asc, desc = font.getmetrics()
    h = asc + desc
    box = (x, y, x + w + pad[0] * 2, y + h + pad[1] * 2)
    d.rounded_rectangle(box, radius=8, fill=bg, outline=border, width=2)
    d.text((x + pad[0], y + pad[1]), text, font=font, fill=fg)
    return box


def arrow(d, p1, p2, color=ACC, w=3, head=9):
    d.line([p1, p2], fill=color, width=w)
    (x1, y1), (x2, y2) = p1, p2
    if abs(x2 - x1) >= abs(y2 - y1):  # 水平
        s = 1 if x2 > x1 else -1
        d.polygon([(x2, y2), (x2 - s * head, y2 - head * 0.55), (x2 - s * head, y2 + head * 0.55)], fill=color)
        d.polygon([(x1, y1), (x1 + s * head, y1 - head * 0.55), (x1 + s * head, y1 + head * 0.55)], fill=color)
    else:
        s = 1 if y2 > y1 else -1
        d.polygon([(x2, y2), (x2 - head * 0.6, y2 - s * head), (x2 + head * 0.6, y2 - s * head)], fill=color)
        d.polygon([(x1, y1), (x1 - head * 0.6, y1 + s * head), (x1 + head * 0.6, y1 + s * head)], fill=color)


def dashed(d, p1, p2, color=ACC, w=2, dash=8, gap=6):
    (x1, y1), (x2, y2) = p1, p2
    L = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    if L == 0:
        return
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    t = 0.0
    while t < L:
        e = min(t + dash, L)
        d.line([(x1 + ux * t, y1 + uy * t), (x1 + ux * e, y1 + uy * e)], fill=color, width=w)
        t += dash + gap


def dashed_rect(d, box, color=ACC, w=2):
    x0, y0, x1, y1 = box
    dashed(d, (x0, y0), (x1, y0), color, w)
    dashed(d, (x1, y0), (x1, y1), color, w)
    dashed(d, (x1, y1), (x0, y1), color, w)
    dashed(d, (x0, y1), (x0, y0), color, w)


# --------- 颜色/对比度 ---------
def lum(rgb):
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]


def ratio(a, b):
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return float((hi + 0.05) / (lo + 0.05))


def analyze(path, m):
    im = Image.open(path).convert("RGB")
    a = np.array(im)
    dpr = int(m["dpr"])
    x0, y0 = int(m["img"]["x"] * dpr), int(m["img"]["y"] * dpr)
    x1, y1 = int(m["img"]["right"] * dpr), int(m["img"]["bottom"] * dpr)
    reg = a[y0:y1, x0:x1]
    g = reg.mean(2)
    hi = reg[g >= np.percentile(g, 99.0)].mean(0)
    mid = reg[(g < np.percentile(g, 90)) & (g > np.percentile(g, 30))].mean(0)
    bgp = a[int((y0 + y1) / 2), max(0, x0 - int(14 * dpr))]
    return dict(edge=[int(round(v)) for v in hi], mid=[int(round(v)) for v in mid], bg=[int(v) for v in bgp],
                edge_ratio=round(ratio(hi, bgp), 2), mid_ratio=round(ratio(mid, bgp), 2))


def hexs(c):
    return "#%02X%02X%02X" % tuple(int(v) for v in c)


STATE_META = {
    "greet": ("打招呼", "GREET", "抬爪歪头 1.8s 自动回落", "wubaiwan-greet-520.webp", "41 KB"),
    "read": ("读课件", "READ", "发送中且流式尚无正文 · 2.8s 循环", "wubaiwan-read-520.webp", "51 KB"),
    "peek": ("探个头", "PEEK · 默认", "呼吸 4.2s · 眨眼 5.6s · 歪头 7.6s", "wubaiwan-peek-520.webp + blink", "45 + 45 KB"),
}
ORDER = ["greet", "read", "peek"]
CV = {"greet": (1088, 1675), "read": (1415, 1427), "peek": (1179, 1370)}


def crop_geo(dev, m):
    """返回 (crop css box, zoom)：围绕贴纸与输入框上沿。"""
    row, img = m["row"], m["img"]
    if dev == "d":
        L, T, Rr, B = img["x"] - 92, img["y"] - 86, row["right"] + 14, row["y"] + 66
        Z = 2.15
    else:
        L, T, Rr, B = img["x"] - 62, img["y"] - 74, row["right"] + 6, row["y"] + 46
        Z = 1.42
    return (L, T, Rr, B), Z


def crop_img(dev, shot, m, crop, Z):
    L, T, Rr, B = crop
    dpr = int(m["dpr"])
    im = Image.open(R / shot).convert("RGB")
    box = (int(round(L * dpr)), int(round(T * dpr)), int(round(Rr * dpr)), int(round(B * dpr)))
    c = im.crop(box)
    return c.resize((int(round(c.width * Z)), int(round(c.height * Z))), Image.LANCZOS)


def draw_marks(img, dev, m, crop, Z, show_w=True, show_h=True, show_slot=True, show_anchor=True):
    """在放大图上画尺寸标注。坐标换算：CSS px → 输出 px = (v - crop0) * dpr * Z。"""
    L, T = crop[0], crop[1]
    dpr = int(m["dpr"])
    K = dpr * Z
    row, img_r, slot = m["row"], m["img"], m["slot"]
    d = ImageDraw.Draw(img, "RGBA")

    def X(v):
        return (v - L) * K

    def Y(v):
        return (v - T) * K

    f = F(22, True)
    fs = F(18)

    # 槽位虚线（78×78 / 58×56）
    if show_slot:
        dashed_rect(d, (X(slot["x"]), Y(slot["y"]), X(slot["right"]), Y(slot["bottom"])), color=(135, 91, 16, 170), w=2)
        pill(d, X(slot["x"]) + 4, Y(slot["y"]) - 34, "槽位 %d×%d" % (round(slot["w"]), round(slot["h"])), fs, fg=ACC, bg=(255, 253, 248), border=(214, 190, 150), pad=(6, 3))

    # 高度箭头（贴纸左侧）
    if show_h:
        xh = X(img_r["x"]) - 14
        y1, y2 = Y(img_r["y"]), Y(img_r["bottom"])
        arrow(d, (xh, y1), (xh, y2))
        dashed(d, (xh, y1), (X(img_r["x"]), y1), color=(135, 91, 16, 140), w=1)
        dashed(d, (xh, y2), (X(img_r["x"]), y2), color=(135, 91, 16, 140), w=1)
        t = "高 %d" % round(img_r["h"])
        tw = d.textlength(t, font=f)
        pill(d, xh - tw - 26, (y1 + y2) / 2 - 19, t, f, fg=(255, 249, 236), bg=INK, border=INK, pad=(8, 4))

    # 宽度箭头（贴纸下方，输入框里）
    if show_w:
        yw = Y(img_r["bottom"]) + 15
        x1, x2 = X(img_r["x"]), X(img_r["right"])
        arrow(d, (x1, yw), (x2, yw))
        dashed(d, (x1, yw - 8), (x1, Y(img_r["bottom"])), color=(135, 91, 16, 140), w=1)
        dashed(d, (x2, yw - 8), (x2, Y(img_r["bottom"])), color=(135, 91, 16, 140), w=1)
        t = ("宽 %.1f" % img_r["w"])
        tw = d.textlength(t, font=f)
        pill(d, (x1 + x2) / 2 - tw / 2 - 10, yw + 12, t, f, fg=ACC, bg=(255, 253, 248), border=(214, 190, 150), pad=(8, 4))

    # 压上沿：贴纸底部与输入框上沿重合的小括号 + 标签
    if show_anchor:
        cx = X((img_r["x"] + img_r["right"]) / 2)
        yr = Y(row["y"])
        d.ellipse([cx - 5, yr - 5, cx + 5, yr + 5], fill=(176, 86, 60))
        t = "压上沿 %.0f" % m["overlap"]
        tw = d.textlength(t, font=fs)
        px, py = cx + 14, yr + 14
        if px + tw + 26 > img.width:
            px = cx - tw - 30
        d.line([(cx, yr + 5), (px + 4, py + 16)], fill=(176, 86, 60), width=2)
        pill(d, px, py, t, fs, fg=(255, 249, 236), bg=(150, 70, 46), border=(150, 70, 46), pad=(7, 3))
    return img


def board_light(dev):
    mobile = dev == "m"
    W = 1500
    rows = []
    for pose in ORDER:
        m = M["measure"]["light_%s_%s" % (dev, pose)]
        crop, Z = crop_geo(dev, m)
        im = crop_img(dev, "light_%s_%s.png" % (dev, pose), m, crop, Z)
        draw_marks(im, dev, m, crop, Z, show_w=True, show_h=True, show_slot=True, show_anchor=True)
        rows.append((pose, m, im))

    HEAD = 112
    RH = rows[0][2].height + 26
    H = HEAD + RH * 3 + 78
    b = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(b)
    d.text((34, 26), "五百万 · 真机尺寸实测｜%s" % ("手机 390×844 @3x（1170×2532）" if mobile else "桌面 1920×1080 @1x"), font=F(34, True), fill=INK)
    sub = "真实产品页（本地 127.0.0.1:3000 构建 · 五百万主题）注入五百万伙伴方案后，用 DOM getBoundingClientRect() 实测；尺寸单位 CSS px%s" % ("，设备像素 = CSS × 3" if mobile else "")
    d.text((34, 74), sub, font=F(17), fill=TEXT2)

    y = HEAD
    for pose, m, im in rows:
        name, en, trig, fname, fsz = STATE_META[pose]
        d.rounded_rectangle((28, y, W - 28, y + RH - 12), radius=18, fill=CARD, outline=LINE, width=2)
        x = 46
        b.paste(im, (x, y + 18))
        d.rectangle((x - 1, y + 17, x + im.width, y + 18 + im.height), outline=LINE, width=1)
        tx = x + im.width + 32
        d.text((tx, y + 20), "%s" % name, font=F(30, True), fill=INK)
        d.text((tx + d.textlength(name, font=F(30, True)) + 12, y + 33), en, font=F(17), fill=TEXT2)
        d.text((tx, y + 68), trig, font=F(17), fill=ACC)

        img_r, slot, hit, row = m["img"], m["slot"], m["hit"], m["row"]
        lines = [
            ("贴纸", "%d × %.1f  (高 × 宽)" % (round(img_r["h"]), img_r["w"]) + ("   = %d × %d 设备像素" % (round(img_r["h"] * m["dpr"]), round(img_r["w"] * m["dpr"])) if mobile else ""), True),
            ("槽位", "%d × %d，图片 height = 槽位 − 2px，底边对齐" % (round(slot["w"]), round(slot["h"])), False),
            ("压上沿", "%.1f px（贴纸底边 − 输入框上沿；已含输入框 1px 边框）" % m["overlap"], True),
            ("距右边", "%.1f px（贴纸右缘 → 输入框右缘；CSS right:%s，居中于槽位）" % (m["rightOffset"], "44px" if not mobile else "12px"), False),
            ("点击热区", "%d × %d（槽位外扩 6px；≥44 触控线）" % (round(hit["w"]), round(hit["h"])), False),
            ("素材", "%d×%d PNG → %s WebP（%s）" % (CV[pose][0], CV[pose][1], fsz, fname), False),
        ]
        yy = y + 100
        for k, v, strong in lines:
            d.text((tx, yy), k, font=F(16, True), fill=TEXT2)
            # 长句自动换行
            words = v
            maxw = W - 28 - 24 - (tx + 88)
            cur, buf = "", ""
            out = []
            for ch in words:
                if d.textlength(cur + ch, font=F(17 if not strong else 18, strong)) > maxw:
                    out.append(cur); cur = ch
                else:
                    cur += ch
            out.append(cur)
            for i, ln in enumerate(out):
                d.text((tx + 88, yy + i * 26), ln, font=F(18 if strong else 17, strong), fill=INK if strong else TEXT2)
            yy += 26 * len(out) + 6
        y += RH

    foot = "量法：显示坐标由真实 DOM 读出（未用公式倒推）；截图与 measure.json 同源。页面：真实五百万主题对话页；伙伴：设计方案注入（产品尚未接入五百万）。"
    d.line((28, H - 62, W - 28, H - 62), fill=LINE, width=2)
    d.text((34, H - 50), foot, font=F(16), fill=TEXT2)
    out = R / ("board_light_%s.png" % ("mobile" if mobile else "desktop"))
    b.save(out)
    print("saved", out, b.size)


def ring_white_ratio(path):
    """轮廓外 9px 环带里「近白且低饱和」像素占比：衡量白边是否还在。"""
    from PIL import ImageFilter
    im = Image.open(path).convert("RGBA")
    a = np.array(im).astype(np.float32)
    mask = ((a[..., 3] / 255.0) > 0.5)
    mi = Image.fromarray((mask * 255).astype(np.uint8))
    dil = np.array(mi.filter(ImageFilter.MaxFilter(9))) > 128
    ero = np.array(mi.filter(ImageFilter.MinFilter(9))) > 128
    ring = dil & ~ero
    rgb = a[..., :3]
    near_white = (rgb.min(2) > 225) & ((rgb.max(2) - rgb.min(2)) < 22)
    return float((near_white & ring).sum()) / max(1, int(ring.sum()))


def dark_stats(path, m):
    im = Image.open(path).convert("RGB")
    a = np.array(im).astype(np.float32)
    dpr = int(m["dpr"])
    x0, y0 = int(m["img"]["x"] * dpr), int(m["img"]["y"] * dpr)
    x1, y1 = int(m["img"]["right"] * dpr), int(m["img"]["bottom"] * dpr)
    reg = a[y0:y1, x0:x1]
    g = reg.mean(2)
    bg = a[int((y0 + y1) / 2), max(0, x0 - int(14 * dpr))]
    hi = reg[g >= np.percentile(g, 99.5)].mean(0)
    sel = reg[(g > np.percentile(g, 35)) & (g < np.percentile(g, 90))]
    mid = sel.mean(0)
    return dict(hi=[int(round(v)) for v in hi], mid=[int(round(v)) for v in mid], bg=[int(v) for v in bg],
                hi_ratio=round(ratio(hi, bg), 2), mid_ratio=round(ratio(mid, bg), 2), mean_g=float(g.mean()),
                hi_ratio_bg=round(ratio(mid, np.array([54, 46, 29])), 2))


def board_dark():
    stats = {}
    for dev in ("d", "m"):
        for kind in ("raw", "adapt"):
            stats[dev + "_" + kind] = dark_stats(R / ("dark_%s_%s.png" % (dev, kind)), M["dark"]["dark_%s_%s" % (dev, kind)])
    # 现役小玉米（深色）最亮处
    im = np.array(Image.open(R / "dark_d_corn.png").convert("RGB"))
    crop = im[858:920, 1454:1522]
    g = crop.mean(2)
    hi = crop[g >= np.percentile(g, 97)].mean(0)
    bg = im[890, 1420]
    stats["corn_d"] = dict(hi=[int(round(v)) for v in hi], bg=[int(v) for v in bg], hi_ratio=round(ratio(hi, bg), 2))
    # 白边去除量（素材层，v3 vs v5）
    rings = {}
    for n in ("greet", "read", "peek"):
        rings[n] = (round(ring_white_ratio(HERE / "out" / "assets_v3" / ("wubaiwan-%s.png" % n)) * 100, 1),
                    round(ring_white_ratio(HERE / "out" / "assets" / ("wubaiwan-%s.png" % n)) * 100, 1))
    stats["ring"] = rings
    (R / "dark_contrast.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")

    CW = 500
    cards = []
    for dev in ("d", "m"):
        m = M["dark"]["dark_%s_corn" % dev]
        row = m["row"]
        if dev == "d":
            L, T, Rr, B = row["right"] - 150, row["y"] - 92, row["right"] + 14, row["y"] + 66
        else:
            L, T, Rr, B = row["right"] - 160, row["y"] - 82, row["right"] + 6, row["y"] + 46
        for kind in ("corn", "raw", "adapt"):
            src = "dark_%s_%s.png" % (dev, kind)
            mm = M["dark"].get("dark_%s_%s" % (dev, kind)) or M["dark"]["dark_%s_corn" % dev]
            dpr = int(mm["dpr"])
            imm = Image.open(R / src).convert("RGB")
            box = (int(round(L * dpr)), int(round(T * dpr)), int(round(Rr * dpr)), int(round(B * dpr)))
            c = imm.crop(box)
            nw = CW
            nh = int(round(c.height * nw / c.width))
            cards.append((dev, kind, c.resize((nw, nh), Image.LANCZOS)))

    hcard = {dev: max(c.height for d0, _, c in cards if d0 == dev) for dev in ("d", "m")}
    W = 3 * CW + 2 * 18 + 2 * 30
    rowH = {dev: hcard[dev] + 100 for dev in ("d", "m")}
    HEAD = 132
    H = HEAD + rowH["d"] + rowH["m"] + 170
    b = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(b)
    d.text((30, 22), "五百万 v5 · 深色模式适配实测（真实页面 theme=dark）", font=F(32, True), fill=INK)
    d.text((30, 70), "左：现役小玉米（对照）｜中：五百万 v5（已去白边）直接用 ｜ 右：五百万 v5 + 深色滤镜（提亮 1.04 + 投影，不加描边/光晕）", font=F(17), fill=TEXT2)

    labels = {"corn": "现役小玉米 · 对照", "raw": "五百万 v5 · 未处理", "adapt": "五百万 v5 · 深色适配"}
    y = HEAD
    for dev in ("d", "m"):
        for i, kind in enumerate(("corn", "raw", "adapt")):
            _, _, c = next(x for x in cards if x[0] == dev and x[1] == kind)
            x = 30 + i * (CW + 18)
            d.rounded_rectangle((x - 8, y - 8, x + CW + 8, y + hcard[dev] + 92), radius=16, fill=CARD, outline=LINE, width=2)
            b.paste(c, (x, y))
            col = OK if kind == "adapt" else (WARN if kind == "raw" else TEXT2)
            tag = labels[kind]
            d.rounded_rectangle((x + 6, y + 6, x + 6 + d.textlength(tag, font=F(17, True)) + 20, y + 38), radius=8, fill=(255, 253, 248), outline=LINE, width=1)
            d.text((x + 16, y + 10), tag, font=F(17, True), fill=INK if kind != "raw" else WARN)
            if kind == "corn":
                st = stats["corn_d"]
                t1 = "最亮处 %s · 对暗底 %.1f : 1" % (hexs(st["hi"]), st["hi_ratio"])
                t2 = "彩色本体原样用在深色（现役做法）"
            else:
                st = stats[dev + "_" + kind]
                if kind == "raw":
                    t1 = "毛色中间调 %s · 对暗底 %.2f : 1" % (hexs(st["mid"]), st["mid_ratio"])
                    t2 = "无白边可发光，但在深底上略沉（亮度均值 %.1f）" % st["mean_g"]
                else:
                    rw = stats[dev + "_raw"]
                    t1 = "毛色中间调 %s · 对暗底 %.2f : 1（+%.0f%%）" % (hexs(st["mid"]), st["mid_ratio"], (st["mean_g"] / rw["mean_g"] - 1) * 100)
                    t2 = "只做整体提亮 4%% + 2px 投影；不加描边、不加光晕（最亮处 %.1f:1）" % st["hi_ratio"]
            d.text((x + 4, y + c.height + 16), t1, font=F(19, True), fill=col)
            d.text((x + 4, y + c.height + 46), t2, font=F(15), fill=TEXT2)
        y += rowH[dev]

    fy = H - 156
    d.line((30, fy - 10, W - 30, fy - 10), fill=LINE, width=2)
    r = stats["ring"]
    d.text((30, fy), "① 白边去除核对（素材层，轮廓外 9px 环带里近白像素占比）：", font=F(17, True), fill=INK)
    d.text((30, fy + 30),
           "打招呼 %.1f%% → %.1f%%　读课件 %.1f%% → %.1f%%　探个头 %.1f%% → %.1f%%　（v5 环带只剩深棕勾线；残留的近白来自外伸的细白胡须与眼高光）" % (
               r["greet"][0], r["greet"][1], r["read"][0], r["read"][1], r["peek"][0], r["peek"][1]),
           font=F(16), fill=TEXT2)
    d.text((30, fy + 66), "② 深色适配规则（一条 CSS，不改素材、不加字节；无描边、无光晕）：", font=F(17, True), fill=INK)
    d.text((30, fy + 96),
           '.dark .zs-buddy[data-pet="cat"] img { filter: brightness(1.04) saturate(1.03) drop-shadow(0 2px 4px rgba(0,0,0,.5)); }',
           font=F(16), fill=ACC)
    d.text((30, fy + 126), "浅色保持 drop-shadow(0 3px 3px rgba(92,60,24,.10))；「⋯ / ×」与「显示伙伴」胶囊走 --text-2 等令牌，深色自动跟随。", font=F(15), fill=TEXT2)
    out = R / "board_dark_compare.png"
    b.save(out)
    print("saved", out, b.size)


def board_dark_states():
    # 深色适配后 三态：桌面 3 张 + 手机 3 张
    CW = 500
    items = []
    for dev in ("d", "m"):
        for pose in ORDER:
            shot = "dark_%s_adapt.png" % dev if pose == "peek" else "dark_%s_%s_adapt.png" % (dev, pose)
            if not (R / shot).exists():
                continue
            m = M["dark"].get("dark_%s_%s_adapt" % (dev, pose)) or M["dark"]["dark_%s_adapt" % dev]
            base = M["dark"]["dark_%s_adapt" % dev]
            crop, _ = crop_geo(dev, base)   # 同设备三态用同一裁切框，便于对比
            dpr = int(m["dpr"])
            L, T, Rr, B = crop
            imm = Image.open(R / shot).convert("RGB")
            box = (int(round(L * dpr)), int(round(T * dpr)), int(round(Rr * dpr)), int(round(B * dpr)))
            c = imm.crop(box)
            nw = CW
            nh = int(round(c.height * nw / c.width))
            items.append((dev, pose, c.resize((nw, nh), Image.LANCZOS)))
    rows = [("d", "桌面 1920×1080 @1x · 贴纸高 76px"), ("m", "手机 390×844 @3x · 贴纸高 54px")]
    card_h = max(c.height for _, _, c in items)
    W = 3 * CW + 2 * 18 + 2 * 30
    HEAD = 106
    rowH = card_h + 70
    H = HEAD + rowH * 2 + 40
    b = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(b)
    d.text((30, 22), "五百万 · 深色适配后的三态（真实页面注入 · theme=dark）", font=F(30, True), fill=INK)
    d.text((30, 68), "同一枚深色滤镜（提亮 1.04 + 投影）作用于三态；v5 无白边、无光晕，轮廓由深棕勾线直接收边", font=F(17), fill=TEXT2)
    y = HEAD
    for dev, cap in rows:
        d.text((30, y), cap, font=F(18, True), fill=ACC)
        y += 30
        for i, pose in enumerate(ORDER):
            it = next((x for x in items if x[0] == dev and x[1] == pose), None)
            if not it:
                continue
            _, _, c = it
            x = 30 + i * (CW + 18)
            d.rounded_rectangle((x - 8, y - 6, x + CW + 8, y + c.height + 46), radius=16, fill=CARD, outline=LINE, width=2)
            b.paste(c, (x, y))
            nm, en, _, _, _ = STATE_META[pose]
            d.text((x + 4, y + c.height + 8), "%s  %s" % (nm, en), font=F(18, True), fill=INK)
        y += rowH
    out = R / "board_dark_states.png"
    b.save(out)
    print("saved", out, b.size)


if __name__ == "__main__":
    board_light("d")
    board_light("m")
    board_dark()
    board_dark_states()
