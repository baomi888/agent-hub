"""Keep original glyphs in small UI cores and contiguous on-demand Unicode blocks.

First run node tools/collect_ui_font_text.mjs. Requires fontTools and Brotli.
Full font files remain available for canvas poster exports.
"""

import hashlib
import json
import re
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from io import BytesIO
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "frontend/public/fonts"
BLOCK_SIZE = 512


def ranges(codes):
    groups = []
    start = end = None
    for code in sorted(codes):
        if end is not None and code == end + 1:
            end = code
            continue
        if start is not None:
            groups.append(f"U+{start:X}" + (f"-{end:X}" if end != start else ""))
        start = end = code
    if start is not None:
        groups.append(f"U+{start:X}" + (f"-{end:X}" if end != start else ""))
    return ",".join(groups)


def build_face(spec):
    filename, family, weight, common = spec
    dest = FONTS / "ui"
    original = TTFont(FONTS / filename)
    original.ensureDecompiled()
    original_cmap = original.getBestCmap()
    codes = set(original_cmap)
    core = codes.intersection(common)
    blocks = {}
    for code in codes:
        if code not in core:
            start = code // BLOCK_SIZE * BLOCK_SIZE
            blocks[start] = {c for c in codes if start <= c < start + BLOCK_SIZE}
    groups = [("core", core, ranges(core))]
    groups.extend((f"u{start:X}", chars, f"U+{start:X}-{start + BLOCK_SIZE - 1:X}")
                  for start, chars in sorted(blocks.items()))
    covered = set()
    files = []
    rules = []
    for label, chars, unicode_range in groups:
        if not chars:
            continue
        font = deepcopy(original)
        options = subset.Options()
        options.layout_features = ["*"]
        options.recalc_timestamp = False
        tool = subset.Subsetter(options=options)
        tool.populate(unicodes=chars)
        tool.subset(font)
        font.flavor = "woff2"
        buffer = BytesIO()
        font.save(buffer)
        content = buffer.getvalue()
        digest = hashlib.sha256(content).hexdigest()[:12]
        name = f"{Path(filename).stem}-{label}.{digest}.woff2"
        (dest / name).write_bytes(content)
        saved = TTFont(BytesIO(content))
        cmap = saved.getBestCmap()
        assert set(cmap) == chars
        for code in chars:
            assert saved["hmtx"][cmap[code]] == original["hmtx"][original_cmap[code]]
        covered.update(chars)
        files.append({"file": name, "glyphs": len(chars), "bytes": len(content)})
        rules.append(f'''@font-face {{
  font-family: "{family}";
  font-style: normal;
  font-weight: {weight};
  font-display: swap;
  src: url("/fonts/ui/{name}") format("woff2");
  unicode-range: {unicode_range};
}}''')
    assert covered == codes
    # Last matching faces take priority. Common UI characters use the small core
    # even if a supplemental block also includes those characters.
    rules = rules[1:] + rules[:1]
    return filename, files, rules


def main():
    characters = json.loads((ROOT / "tools/ui_font_characters.json").read_text(encoding="utf8"))["characters"]
    common = {ord(c) for c in characters}
    (FONTS / "ui").mkdir(exist_ok=True)
    specs = []
    for block in re.findall(r"@font-face\s*\{([^}]+)\}", (FONTS / "fonts.css").read_text(encoding="utf8")):
        specs.append((
            re.search(r"/fonts/([^']+\.woff2)", block)[1],
            re.search(r"font-family:\s*'([^']+)'", block)[1],
            re.search(r"font-weight:\s*(\d+)", block)[1],
            common,
        ))
    manifest = {}
    css = ["/* Original brand glyphs. Small common UI faces take priority over on-demand Unicode blocks. */"]
    with ProcessPoolExecutor(max_workers=4) as pool:
        for filename, files, rules in pool.map(build_face, specs):
            manifest[filename] = files
            css.extend(rules)
            print(filename, "core", files[0]["bytes"], "bytes;", len(files), "subsets", flush=True)
    content = "\n".join(css) + "\n"
    (FONTS / "ui.css").write_text(content, encoding="utf8")
    version = hashlib.sha256(content.encode()).hexdigest()[:12]
    layout = ROOT / "frontend/src/app/layout.tsx"
    text = re.sub(
        r'href="/fonts/ui\.css(?:\?v=[^\"]*)?"',
        f'href="/fonts/ui.css?v={version}"',
        layout.read_text(encoding="utf8"),
    )
    if "uiFontPreloads" not in text:
        text = 'import { uiFontPreloads } from "@/lib/uiFontAssets";\n' + text
        text = text.replace(
            '        <link rel="stylesheet" href="/fonts/ui.css',
            '        {uiFontPreloads.map((href) => <link key={href} rel="preload" as="font" '
            'type="font/woff2" crossOrigin="anonymous" href={href} />)}\n'
            '        <link rel="stylesheet" href="/fonts/ui.css',
        )
    layout.write_text(text, encoding="utf8")
    preload = ["/fonts/ui/" + manifest[name][0]["file"]
               for name in ["NotoSansSC-400.woff2", "LXGWWenKaiScreen-400.woff2"]]
    assets = "// Generated by tools/split_ui_fonts.py. Only preload the two critical UI faces.\n"
    assets += "export const uiFontPreloads = " + json.dumps(preload, indent=2) + " as const;\n"
    (ROOT / "frontend/src/lib/uiFontAssets.ts").write_text(assets, encoding="utf8")
    (FONTS / "ui/manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
