"""Keep the English explainer figures in sync with the Vietnamese ones (ADR-0054).

The Vietnamese fragments (src/explainer/vi/*.html) and runtime (src/explainer/explainer.js) are the source.
English text lives in src/explainer/i18n/en.json, keyed by a hash of each Vietnamese text segment.

  python3 scripts/explainer_i18n.py dump src/explainer   # list segments into i18n/segments.vi.json
  python3 scripts/explainer_i18n.py apply src/explainer  # write en/*.html and explainer.en.js; exit 1 on missing keys
"""
import hashlib
import json
import re
import sys
from pathlib import Path

VN = re.compile(r"[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]", re.I)
SEG = re.compile(r'[^"`<>{}$\n\\]+')
mode, root = sys.argv[1], Path(sys.argv[2])
key = lambda text: hashlib.sha1(text.encode()).hexdigest()[:8]


def sources():
    """Yield (path, text, start offset) of every translatable source; the runtime skips its TEMPLATES table."""
    for f in sorted((root / "vi").glob("*.html")):
        yield f, f.read_text(), 0
    js = (root / "explainer.js").read_text()
    yield root / "explainer.js", js, js.index("const LANG")


def segments(text, start):
    """Yield regex matches of Vietnamese text segments after `start`."""
    for m in SEG.finditer(text, start):
        if VN.search(m.group(0)) and m.group(0).strip():
            yield m


if mode == "dump":
    out = {}
    for _, text, start in sources():
        for m in segments(text, start):
            out.setdefault(key(m.group(0).strip()), m.group(0).strip())
    (root / "i18n/segments.vi.json").write_text(json.dumps(out, ensure_ascii=False, indent=0))
    print(len(out), "segments")
else:
    en = json.loads((root / "i18n/en.json").read_text())
    missing = set()

    def translate(text, start):
        parts, last = [], 0
        for m in segments(text, start):
            raw = m.group(0)
            core = raw.strip()
            k = key(core)
            if k not in en:
                missing.add(k)
                continue
            lead = raw[: len(raw) - len(raw.lstrip())]
            trail = raw[len(raw.rstrip()):]
            parts.append(text[last:m.start()] + lead + en[k] + trail)
            last = m.end()
        return "".join(parts) + text[last:]

    (root / "en").mkdir(exist_ok=True)
    for path, text, start in sources():
        out = translate(text, start)
        if path.suffix == ".html":
            out = out.replace('href="/vi/', 'href="/en/')
            (root / "en" / path.name).write_text(out)
        else:
            out = out.replace('toLocaleString("vi")', 'toLocaleString("en")')
            (root / "explainer.en.js").write_text(out)
    print("missing", len(missing))
    if missing:
        print(sorted(missing)[:20])
        sys.exit(1)
