#!/usr/bin/env python3
"""Build index.html from the sources in src/ and the dataset in data/.

Single-file site, no third-party packages: the NIEM event-code dictionary,
the Visa Bulletin dataset and the pure-logic modules (predict.js, case.js) are
inlined into src/app_template.html at their placeholder markers, so the page
stays self-contained (works offline and from file://) while the logic itself
stays modular and unit-testable under node.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "src" / "app_template.html"
OUTPUT = ROOT / "index.html"


def event_codes_js() -> str:
    source = (ROOT / "src" / "eventcodes.js").read_text(encoding="utf-8")
    match = re.search(r"window\.EVENT_CODES\s*=\s*(\{.*\})\s*;\s*$", source, re.S)
    if not match:
        raise SystemExit("build: EVENT_CODES not found in src/eventcodes.js")
    return match.group(1)


def vb_data_js() -> str:
    rows = json.loads((ROOT / "data" / "family.json").read_text(encoding="utf-8"))
    return json.dumps(rows, separators=(",", ":"))


def module_js(name: str) -> str:
    return (ROOT / "src" / name).read_text(encoding="utf-8").strip()


REPLACEMENTS = (
    ("/*__EVENT_CODES__*/{}", event_codes_js),
    ("/*__VB_DATA__*/[]", vb_data_js),
    ("/*__PREDICT_JS__*/", lambda: module_js("predict.js")),
    ("/*__CASE_JS__*/", lambda: module_js("case.js")),
)


def main() -> int:
    template = TEMPLATE.read_text(encoding="utf-8")
    out = template
    for marker, producer in REPLACEMENTS:
        if out.count(marker) != 1:
            raise SystemExit(f"build: expected exactly one {marker!r} in the template")
        out = out.replace(marker, producer())

    for _, producer in REPLACEMENTS:
        pass
    for marker, _ in REPLACEMENTS:
        name = marker.strip("/*{}[]")
        if name in out:
            raise SystemExit(f"build: placeholder {name} leaked into the output")

    OUTPUT.write_text(out, encoding="utf-8")
    print("built index.html:", len(out.encode()), "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
