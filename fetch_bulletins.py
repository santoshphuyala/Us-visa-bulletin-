"""Collect US Visa Bulletin tables (current + future months) into bulletins.json.

Fetches the PDF version of each bulletin through the cors.tools proxy,
which bypasses the Cloudflare WAF that blocks direct access to
travel.state.gov from CI runners.  The proxy returns the PDF content
as clean Markdown with pipe-delimited tables.

Safety properties (see README):
- A failed/partial fetch never deletes previously collected records.
- A month is only replaced wholesale once a complete parse of both
  charts was obtained; partial parses are merged per-record.
- Months are never marked complete merely because a retry cap was
  hit, and a 404 for a not-yet-posted future month is not an attempt.
- A corrupt bulletins.json is backed up and left untouched instead of
  being silently reset to an empty dataset.
"""
import argparse
import calendar
import json
import os
import re
import shutil
import sys
import time
import datetime as dt
import urllib.request
import urllib.error
import urllib.parse

PDF_BASE = "https://travel.state.gov/content/dam/visas/Bulletins"
PROXY_BASE = "https://cors.tools/proxy?url="
OUT = "bulletins.json"
NEW_FILE = "new_bulletin.txt"
MONTHS = "january february march april may june july august september october november december".split()
MON = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
AREAS = ["All other (incl. Nepal)", "China", "India", "Mexico", "Philippines"]
MONTH_KEY_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

# A complete bulletin chart currently carries 70 records (14 categories
# x 5 areas).  Require a conservative floor so a truncated proxy
# response can never be mistaken for a complete month, while still
# tolerating future category additions/removals.
MIN_RECORDS_PER_CHART = 25
MIN_CATS_PER_CHART = 5
MAX_BODY_BYTES = 10 * 1024 * 1024

# Century pivot for two-digit years in bulletin dates.
YEAR_PIVOT = 60

# Matches date values (DDMMMYY with optional spaces, or standalone C/U,
# optionally wrapped in footnote asterisks) in table cells.
# Case-insensitive.  Word boundaries prevent matching C in C5, U in NU, etc.
DATE_RE = re.compile(r'\*?(?:\d{1,2}\s*[A-Z]{3}\s*\d{2}|[CU])\*?', re.IGNORECASE)

# Realistic browser headers sent to the cors.tools proxy.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


def pdf_url(y, m):
    """Return the PDF URL for a given year and month."""
    return f"{PDF_BASE}/visabulletin_{MONTHS[m-1].capitalize()}{y}_vF.pdf"


def proxy_url(u):
    """Build a cors.tools proxy URL for the given target URL."""
    return f"{PROXY_BASE}{urllib.parse.quote(u, safe='')}"


def date(text):
    """Parse a bulletin date string into ISO format (YYYY-MM-DD).

    Accepts C (current), U (unavailable), or DDMMMYY (e.g. 22JAN21).
    Returns None for unrecognised or calendrically impossible values
    (e.g. 29FEB23, 32JAN21).
    """
    t = text.replace(" ", "").replace("\xa0", "").upper().strip("*")
    if t in ("C", "U"):
        return t
    m = re.fullmatch(r"(\d{1,2})([A-Z]{3})(\d{2})", t)
    if not m or m[2] not in MON:
        return None
    y = int(m[3]); y += 1900 if y > YEAR_PIVOT else 2000
    month = MON.index(m[2]) + 1
    day = int(m[1])
    if day < 1 or day > calendar.monthrange(y, month)[1]:
        return None
    return f"{y}-{month:02d}-{day:02d}"


def category(label):
    """Map a category label to the standard category name."""
    s = label.lower()
    # Require a boundary after the code so "F1XYZ" is not silently F1.
    m = re.match(r"f([1-4][ab]?)(?![a-z0-9])", s)
    if m: return "F" + m[1].upper()
    if "other workers" in s: return "EB3 Other Workers"
    if "religious" in s: return "Religious Workers"
    if "rural" in s: return "EB5 Rural"
    if "unemployment" in s: return "EB5 High Unemployment"
    if "infrastructure" in s: return "EB5 Infrastructure"
    if s.startswith("5th"):
        if "non-regional" in s or "unreserved" in s: return "EB5 Unreserved"
        return None if ("regional" in s or "target" in s) else "EB5 Unreserved"
    m = re.match(r"([1-4])(st|nd|rd|th)(?![a-z])", s)
    return "EB" + m[1] if m else None


def area_for_cell(cell):
    """Map a table header cell to a chargeability area, or None."""
    s = cell.lower()
    if "all chargeability" in s or "all other" in s:
        return AREAS[0]
    if "china" in s:
        return "China"
    if "india" in s:
        return "India"
    if "mexico" in s:
        return "Mexico"
    if "philippines" in s:
        return "Philippines"
    return None


def _chart_for_line(stripped, low):
    """Return FAD/DF if a line is a chart section heading, else None.

    Only markdown headings or "A. ..." / "B. ..." section lines count,
    so body text or footnotes merely mentioning a chart cannot flip
    the chart type mid-table.
    """
    if stripped.startswith("#"):
        m = re.search(r"\b(final action dates|dates for filing)\b", low)
    else:
        m = re.match(r"^[a-d]\.\s+.*\b(final action dates|dates for filing)\b", low)
    if not m:
        return None
    return "FAD" if m[1].startswith("final") else "DF"


def parse(text, month):
    """Parse markdown bulletin text into records. Returns (records, issues).

    The cors.tools proxy returns the PDF as clean Markdown with pipe-
    delimited tables.  Each chart table has a header row like:

      | Family-Sponsored | All Chargeability Areas Except Those Listed |
        CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |

    followed by a separator row, then data rows:

      | F1 | 22JAN21 | 22JAN21 | 22JAN21 | 22SEP08 | 01NOV13 |

    Column-to-area mapping is taken from the header row itself, never
    assumed by position.  Chart type is determined from the nearest
    preceding section heading: "Final Action Dates" -> FAD,
    "Dates for Filing" -> DF.  Every dropped data row is reported in
    issues rather than silently skipped.
    """
    records, issues = [], []
    dropped = set()
    chart = None
    current_areas = list(AREAS)
    collecting_areas = []

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()

        # Section headers set the chart type (markdown headings or
        # lettered section lines only).
        new_chart = _chart_for_line(stripped, low)
        if new_chart:
            chart = new_chart
            current_areas = list(AREAS)
            collecting_areas = []
            continue

        # Skip page headers and other non-data lines.
        if "department" in low and not stripped.startswith("|"):
            continue

        # Parse markdown table rows (must start and end with |).
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.split("|")[1:-1]]
            if not cells:
                continue
            # Skip separator rows (--- cells).
            if all(re.match(r'^[-:]+$', c) for c in cells if c):
                continue
            # Header rows: collect area columns across possibly
            # multi-line headers until all five areas are known.
            is_header = any(
                "chargeability" in c.lower()
                or "family-sponsored" in c.lower()
                or "employment-based" in c.lower()
                or area_for_cell(c) is not None
                for c in cells
            )
            if is_header:
                for c in cells:
                    a = area_for_cell(c)
                    if a and a not in collecting_areas:
                        collecting_areas.append(a)
                if len(collecting_areas) == 5:
                    current_areas = list(collecting_areas)
                    collecting_areas = []
                continue
            if not cells[0]:
                continue
            if not chart:
                continue
            cat = category(cells[0])
            date_cells = cells[1:]
            if len(date_cells) != 5:
                if cat:
                    dropped.add(f"malformed row skipped (expected 5 date cells): {cells[0]!r} {date_cells!r}")
                continue
            if not all(DATE_RE.fullmatch(c) for c in date_cells):
                if cat:
                    dropped.add(f"row with unrecognised date values skipped: {cells[0]!r} {date_cells!r}")
                continue
            parsed_dates = [date(c) for c in date_cells]
            if any(d is None for d in parsed_dates):
                if cat:
                    dropped.add(f"row with invalid calendar dates skipped: {cells[0]!r} {date_cells!r}")
                continue
            if cat:
                for i, d in enumerate(parsed_dates):
                    records.append(dict(m=month, type=chart, cat=cat,
                                        area=current_areas[i], date=d))
            else:
                dropped.add(f"unrecognised category label skipped: {cells[0]!r}")

    for label in sorted(dropped):
        issues.append(label)
    return records, issues


def has_both_charts(records):
    charts = {r["type"] for r in records}
    return "FAD" in charts and "DF" in charts


def is_complete_records(records):
    """True only if both charts are present with a plausible minimum
    number of records/categories per chart, so a truncated proxy
    response cannot be mistaken for a complete bulletin month."""
    if not records or not has_both_charts(records):
        return False
    for chart in ("FAD", "DF"):
        recs = [r for r in records if r["type"] == chart]
        if len(recs) < MIN_RECORDS_PER_CHART:
            return False
        if len({r["cat"] for r in recs}) < MIN_CATS_PER_CHART:
            return False
    return True


def write_json(path, obj):
    """Write JSON atomically so a crash can't leave a truncated file.

    Bulletin datasets are written with one record per line so the
    daily bot commits stay reviewable (a new month is a new block of
    lines instead of a whole-file reformat).
    """
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if (isinstance(obj, dict)
                and isinstance(obj.get("records"), list)
                and set(obj) <= {"records", "meta"}):
            f.write('{\n"records": [\n')
            lines = [json.dumps(r, ensure_ascii=False, separators=(",", ":"))
                     for r in obj["records"]]
            if lines:
                f.write(",\n".join(lines) + "\n")
            f.write('],\n"meta": '
                    + json.dumps(obj.get("meta", {}), ensure_ascii=False, indent=1)
                    + "\n}\n")
        else:
            json.dump(obj, f, indent=1, ensure_ascii=False)
            f.write("\n")
    os.replace(tmp, path)


def fetch_url(url_, cookie_jar=None, attempts=3, base=2.0):
    """Fetch a URL with urllib, returning (status_code, text) or raising.

    Uses urllib from the standard library — no third-party packages
    needed.  Transient failures (network errors and HTTP 429/5xx from
    the proxy) are retried with backoff; other HTTP statuses are
    returned to the caller immediately.  ``cookie_jar`` is accepted
    for backwards compatibility and ignored.
    """
    last_exc = None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url_, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = resp.read(MAX_BODY_BYTES + 1)
                if len(body) > MAX_BODY_BYTES:
                    raise RuntimeError(f"response from {url_!r} exceeds {MAX_BODY_BYTES} bytes")
                return resp.status, body.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(MAX_BODY_BYTES + 1).decode("utf-8", errors="replace")
            except Exception:
                body = ""
            if (exc.code == 429 or exc.code >= 500) and attempt < attempts:
                last_exc = exc
                time.sleep(base * attempt)
                continue
            return exc.code, body
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt < attempts:
                time.sleep(base * attempt)
    raise last_exc


def month_range(first, last):
    """Yield (year, month, key) for each month from first to last inclusive."""
    y, m = int(first[:4]), int(first[5:7])
    end_y, end_m = int(last[:4]), int(last[5:7])
    while (y, m) <= (end_y, end_m):
        yield y, m, f"{y}-{m:02d}"
        m += 1
        if m > 12:
            m = 1
            y += 1


def parse_cli(argv):
    parser = argparse.ArgumentParser(
        description="Collect US Visa Bulletin tables into bulletins.json.")
    parser.add_argument("--out", default=OUT,
                        help="output JSON path (default: %(default)s)")
    parser.add_argument("--backfill-from", dest="backfill_from",
                        help="first month to backfill, YYYY-MM (requires --backfill-to)")
    parser.add_argument("--backfill-to", dest="backfill_to",
                        help="last month to backfill, YYYY-MM (requires --backfill-from)")
    args = parser.parse_args(argv)
    if bool(args.backfill_from) != bool(args.backfill_to):
        parser.error("--backfill-from and --backfill-to must be given together")
    if args.backfill_from:
        for value in (args.backfill_from, args.backfill_to):
            if not MONTH_KEY_RE.match(value):
                parser.error(f"month must be YYYY-MM, got {value!r}")
        if args.backfill_from > args.backfill_to:
            parser.error("--backfill-from must not be after --backfill-to")
    return args


def _validate_loaded(data, path):
    """Validate the loaded bulletins.json shape; raise ValueError if bad."""
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise ValueError("top level is not an object with a records list")
    meta = data.get("meta", {})
    if not isinstance(meta, dict):
        raise ValueError("meta is not an object")
    for r in data["records"]:
        if not isinstance(r, dict) or not all(
                isinstance(r.get(k), str) for k in ("m", "type", "cat", "area", "date")):
            raise ValueError(f"malformed record: {r!r}")
    return data["records"], meta


def main(argv=None):
    # argv=None keeps programmatic callers (tests, embeddings) working;
    # the CLI entry point below passes sys.argv explicitly.
    args = parse_cli([] if argv is None else argv)
    out_path = args.out
    base_dir = os.path.dirname(os.path.abspath(out_path))
    new_path = os.path.join(base_dir, NEW_FILE)
    log_path = os.path.join(base_dir, "fetch_errors.log")

    try:
        with open(out_path, encoding="utf-8") as f:
            loaded = json.load(f)
        old, meta_in = _validate_loaded(loaded, out_path)
        complete = set(meta_in.get("complete_months", []))
        attempts = dict(meta_in.get("attempts", {}))
    except FileNotFoundError:
        old, complete, attempts = [], set(), {}
    except (json.JSONDecodeError, ValueError) as e:
        backup = out_path + ".corrupt.bak"
        try:
            shutil.copyfile(out_path, backup)
            hint = f" A backup was copied to {backup}."
        except OSError:
            hint = ""
        print(f"error: {out_path} is corrupt ({e}); refusing to overwrite it.{hint}",
              file=sys.stderr)
        raise SystemExit(2)

    # Derive completeness for legacy files that predate the meta block,
    # using the same strict completeness bar as live fetches.
    if not complete:
        by_month = {}
        for r in old:
            by_month.setdefault(r["m"], []).append(r)
        complete = {m for m, recs in by_month.items() if is_complete_records(recs)}

    # A stale alert file from an earlier local run must not trigger a
    # false "new bulletin" alert: remove it now, rewrite only if earned.
    try:
        os.remove(new_path)
    except FileNotFoundError:
        pass

    today = dt.date.today()
    current_key = f"{today.year}-{today.month:02d}"
    backfill = bool(args.backfill_from)

    targets = []
    if backfill:
        for y, m, key in month_range(args.backfill_from, args.backfill_to):
            targets.append((y, m, key, key == current_key))
    else:
        # Target months: current month + next 2 months (check for future data).
        for offset in range(3):
            y, m = today.year, today.month + offset
            while m > 12:
                m -= 12; y += 1
            key = f"{y}-{m:02d}"
            if key not in complete:
                targets.append((y, m, key, offset == 0))

    new, errors, warnings = [], [], []
    fetched = set()
    skipped_not_posted = set()  # future-month 404s: not attempts, never complete
    parsed = {}
    for y, m, key, is_current in targets:
        fetched.add(key)
        try:
            status, body = fetch_url(proxy_url(pdf_url(y, m)), None)
            if status == 404:
                if is_current or backfill:
                    msg = f"{key}: HTTP 404 (bulletin not found)"
                    (errors if is_current else warnings).append(msg)
                else:
                    # Future month simply not posted yet: no attempt
                    # counted, month stays incomplete and is retried
                    # on the next run until it actually appears.
                    skipped_not_posted.add(key)
                continue
            if status >= 400:
                msg = f"{key}: HTTP {status}: {body[:200]!r}"
                (errors if is_current else warnings).append(msg)
                continue
            # Check for Cloudflare block page in the response body.
            if "cloudflare" in body.lower() or "just a moment" in body.lower():
                msg = f"{key}: Cloudflare WAF block: {body[:200]!r}"
                (errors if is_current else warnings).append(msg)
                continue
            rec, issues = parse(body, key)
            for issue in issues:
                warnings.append(f"{key}: {issue}")
            parsed[key] = rec
            if rec:
                new += rec
                print(key, len(rec), "entries")
                if not is_complete_records(rec):
                    warnings.append(f"{key}: incomplete bulletin parsed ({len(rec)} records); "
                                    "previous records kept for missing entries, will retry")
            elif is_current:
                errors.append(f"{key}: no tables recognised (body: {body[:300]!r})")
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as e:
            msg = f"{key}: {e}"
            (errors if is_current else warnings).append(msg)
        time.sleep(1)

    # Merge per record: never delete old keys except for months whose
    # fresh parse is complete (only those may be replaced wholesale).
    replaced_months = {k for k, recs in parsed.items() if is_complete_records(recs)}
    merged_by_key = {}
    for r in old:
        if r["m"] not in replaced_months:
            merged_by_key[(r["m"], r["type"], r["cat"], r["area"])] = r
    for r in new:
        merged_by_key[(r["m"], r["type"], r["cat"], r["area"])] = r
    deduped = sorted(merged_by_key.values(),
                     key=lambda r: (r["m"], r["type"], r["cat"], r["area"]))

    # Update completeness/attempts.  Reaching the attempt threshold is
    # reported but NEVER marks a month complete: incomplete months are
    # retried on the next run instead of being silently abandoned.
    complete_before, attempts_before = set(complete), dict(attempts)
    for key in fetched:
        if key in skipped_not_posted:
            continue
        if is_complete_records(parsed.get(key, [])):
            complete.add(key)
            attempts.pop(key, None)
        else:
            attempts[key] = attempts.get(key, 0) + 1
            if attempts[key] >= 3:
                warnings.append(f"{key}: still incomplete after {attempts[key]} attempts; "
                                "will keep retrying on each run")
    new_meta = {"complete_months": sorted(complete), "attempts": attempts}
    meta_changed = (new_meta["complete_months"] != sorted(complete_before)
                    or new_meta["attempts"] != attempts_before)

    fatal = False
    if old and len(deduped) < len(old):
        # Safety net: the merge above should make this impossible, but
        # never write a smaller dataset over a larger one.
        errors.append(f"internal error: merged dataset shrank from {len(old)} "
                      f"to {len(deduped)} records; writing nothing")
        fatal = True

    if deduped and not fatal and (deduped != old or meta_changed):
        write_json(out_path, {"records": deduped, "meta": new_meta})
        added = sorted({r["m"] for r in new})
        if deduped != old and added and added[-1] > max({r["m"] for r in old}, default=""):
            with open(new_path, "w", encoding="utf-8") as f:
                f.write(added[-1])

    print("\n".join(warnings), file=sys.stderr)
    print("\n".join(errors), file=sys.stderr)

    # Persist diagnostics so failures are visible even when the job fails.
    with open(log_path, "w", encoding="utf-8") as f:
        for w in warnings:
            f.write(w + "\n")
        for e in errors:
            f.write(e + "\n")
        f.write(f"\nSummary: {len(new)} new records, {len(old)} old records, "
                f"{len(errors)} errors, {len(warnings)} warnings\n")

    if fatal:
        sys.exit(1)
    # Fail only if the current month failed while in normal (non-backfill) mode.
    if not backfill:
        if errors and not new and not old:
            sys.exit(1)
        if any(e.startswith(current_key) for e in errors):
            sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
