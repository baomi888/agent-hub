"""Split existing offline fonts by Unicode coverage without changing their glyphs.

Run with fontTools and Brotli available. Poster exports retain the original files.
"""

import hashlib
import json
import re
from collections import Counter
from copy import deepcopy
from io import BytesIO
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "frontend/public/fonts"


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


def main():
    text = "".join(p.read_text(encoding="utf8") for p in (ROOT / "frontend/src").rglob("*.tsx"))
    counts = Counter(c for c in text if "\u4e00" <= c <= "\u9fff")
    common = {ord(c) for c, _ in counts.most_common(768)}
    for rel in [
        "app/(console)/dashboard/page.tsx", "app/login/page.tsx",
        "components/chat/StudyHome.tsx", "components/chat/ShareHome.tsx",
        "components/Sidebar.tsx", "components/knowledge/KbCover.tsx",
        "components/library/PracticumPane.tsx", "components/guide/GuideModal.tsx",
    ]:
        common.update(ord(c) for c in (ROOT / "frontend/src" / rel).read_text(encoding="utf8"))
    common.update(map(ord, "知穗苞米呀"))
    original_css = (FONTS / "fonts.css").read_text(encoding="utf8")
    css = ["/* Original brand fonts. Unicode ranges load only the glyph subsets needed by the page. */"]
    manifest = {}
    dest = FONTS / "ui"
    dest.mkdir(exist_ok=True)
    for block in re.findall(r"@font-face\s*\{([^}]+)\}", original_css):
        family = re.search(r"font-family:\s*'([^']+)'", block)[1]
        weight = re.search(r"font-weight:\s*(\d+)", block)[1]
        filename = re.search(r"/fonts/([^']+\.woff2)", block)[1]
        original = TTFont(FONTS / filename)
        original.ensureDecompiled()
        codes = set(original.getBestCmap())
        common_codes = {c for c in codes if c < 0x3400 or c in common}
        remaining = sorted(codes - common_codes)
        groups = [common_codes] + [set(remaining[i:i + 768]) for i in range(0, len(remaining), 768)]
        covered = set()
        files = []
        for i, chars in enumerate(groups):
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
            name = f"{Path(filename).stem}-{i}.{digest}.woff2"
            (dest / name).write_bytes(content)
            # Full coverage, no overlap and identical advances preserve the original appearance.
            saved = TTFont(dest / name)
            cmap = saved.getBestCmap()
            assert set(cmap) == chars and not covered.intersection(chars)
            for code in chars:
                assert saved["hmtx"][cmap[code]] == original["hmtx"][original.getBestCmap()[code]]
            covered.update(chars)
            files.append({"file": name, "glyphs": len(chars), "bytes": (dest / name).stat().st_size})
            css.append(f'''@font-face {{
  font-family: "{family}";
  font-style: normal;
  font-weight: {weight};
  font-display: swap;
  src: url("/fonts/ui/{name}") format("woff2");
  unicode-range: {ranges(chars)};
}}''')
        assert covered == codes
        manifest[filename] = files
        print(filename, "core bytes", files[0]["bytes"], "subsets", len(files), flush=True)
    content = "\n".join(css) + "\n"
    (FONTS / "ui.css").write_text(content, encoding="utf8")
    version = hashlib.sha256(content.encode()).hexdigest()[:12]
    layout = ROOT / "frontend/src/app/layout.tsx"
    text = re.sub(
        r'href="/fonts/ui\.css(?:\?v=[^\"]*)?"',
        f'href="/fonts/ui.css?v={version}"',
        layout.read_text(encoding="utf8"),
    )
    layout.write_text(text, encoding="utf8")
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
