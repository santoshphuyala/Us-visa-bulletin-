#!/usr/bin/env python3
"""Refresh the Visa Bulletin data embedded in index.html.

Downloads the full machine-readable Visa Bulletin history from the
open-source CC0 dataset (armanckeser/visa-bulletin-data, refreshed daily
by a GitHub Action upstream), keeps only the family-based categories
(F1/F2A/F2B/F3/F4), writes them one-record-per-line to data/family.json
(so bot commits stay reviewable), then rebuilds index.html via build.py.

Standard library only — no third-party packages required.
"""
import json
import pathlib
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
URL = (
    "https://raw.githubusercontent.com/armanckeser/"
    "visa-bulletin-data/main/data/visa_bulletin.json"
)
FIELDS = ("bulletin", "chart", "category", "country", "status", "date")


def main() -> int:
    print(f"Downloading {URL}")
    with urllib.request.urlopen(URL, timeout=120) as response:
        data = json.loads(response.read())
    rows = data["rows"] if isinstance(data, dict) else data

    family = [
        {field: row[field] for field in FIELDS if field in row}
        for row in rows
        if row.get("kind") == "family"
    ]
    family.sort(
        key=lambda r: (r["bulletin"], r["category"], r["country"], r["chart"])
    )
    if not family:
        print("ERROR: upstream dataset returned no family rows", file=sys.stderr)
        return 1

    out_path = ROOT / "data" / "family.json"
    out_path.parent.mkdir(exist_ok=True)
    lines = [json.dumps(row, separators=(",", ":")) for row in family]
    out_path.write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8")

    latest = max(row["bulletin"] for row in family)
    print(f"Saved {len(family)} family rows to data/family.json")
    print(f"LATEST_BULLETIN={latest}")
    print("Rebuilding index.html ...")
    subprocess.run([sys.executable, str(ROOT / "build.py")], check=True)
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
