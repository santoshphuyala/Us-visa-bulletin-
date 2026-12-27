"""Validate a bulletins.json dataset before the workflow commits it.

Checks record schema, calendar validity, duplicate keys, that the
dataset never shrinks relative to a baseline (the previously
committed file), and that months claimed complete in ``meta`` really
carry a plausible full set of records per chart.

Usage:
    python scripts/validate_bulletins.py [--baseline OLD.json] bulletins.json
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_bulletins as fb  # noqa: E402

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _valid_date(value):
    if value in ("C", "U"):
        return True
    try:
        return dt.date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def validate(data, baseline=None):
    """Return a list of validation error strings ([] means valid)."""
    errors = []
    records = data.get("records") if isinstance(data, dict) else None
    if not isinstance(records, list):
        return ["top level is not an object with a records list"]

    seen = set()
    for i, r in enumerate(records):
        if not isinstance(r, dict):
            errors.append(f"record {i}: not an object: {r!r}")
            continue
        if not all(isinstance(r.get(k), str)
                   for k in ("m", "type", "cat", "area", "date")):
            errors.append(f"record {i}: fields m/type/cat/area/date must be strings: {r!r}")
            continue
        if not MONTH_RE.match(r["m"]):
            errors.append(f"record {i}: bad month key {r['m']!r}")
        if r["type"] not in ("FAD", "DF"):
            errors.append(f"record {i}: bad chart type {r['type']!r}")
        if r["area"] not in fb.AREAS:
            errors.append(f"record {i}: unknown area {r['area']!r}")
        if not r["cat"]:
            errors.append(f"record {i}: empty category")
        if not _valid_date(r["date"]):
            errors.append(f"record {i}: invalid date {r['date']!r}")
        key = (r["m"], r["type"], r["cat"], r["area"])
        if key in seen:
            errors.append(f"record {i}: duplicate key {key}")
        seen.add(key)

    if baseline is not None:
        base_records = baseline.get("records", []) if isinstance(baseline, dict) else []
        if len(records) < len(base_records):
            errors.append(f"record count shrank: {len(base_records)} -> {len(records)}")
        base_counts = Counter(r["m"] for r in base_records if isinstance(r, dict) and "m" in r)
        new_counts = Counter(r["m"] for r in records if isinstance(r, dict) and "m" in r)
        for month, count in sorted(base_counts.items()):
            if new_counts.get(month, 0) < count:
                errors.append(f"month {month} shrank: {count} -> {new_counts.get(month, 0)} records")

    meta = data.get("meta", {}) if isinstance(data, dict) else {}
    by_month = {}
    for r in records:
        if isinstance(r, dict) and "m" in r:
            by_month.setdefault(r["m"], []).append(r)
    for month in meta.get("complete_months", []) if isinstance(meta, dict) else []:
        recs = by_month.get(month, [])
        if not fb.is_complete_records(recs):
            errors.append(f"meta.complete_months lists {month} but its records are "
                          f"incomplete ({len(recs)} records)")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", help="bulletins.json to validate")
    parser.add_argument("--baseline", help="previous bulletins.json to compare sizes against")
    args = parser.parse_args(argv)
    with open(args.dataset, encoding="utf-8") as f:
        data = json.load(f)
    baseline = None
    if args.baseline and os.path.exists(args.baseline):
        with open(args.baseline, encoding="utf-8") as f:
            baseline = json.load(f)
    errors = validate(data, baseline)
    if errors:
        for e in errors:
            print(f"INVALID: {e}", file=sys.stderr)
        return 1
    print(f"OK: {len(data['records'])} records validated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
