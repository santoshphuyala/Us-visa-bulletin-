"""Collect US Visa Bulletin tables (current + future months) into bulletins.json.

Fetches the PDF version of each bulletin through the cors.tools proxy,
which bypasses the Cloudflare WAF that blocks direct access to
travel.state.gov from CI runners.  The proxy returns the PDF content
as clean Markdown with pipe-delimited tables.
"""
import json, os, re, sys, time, datetime as dt
import urllib.request, urllib.error, urllib.parse

PDF_BASE = "https://travel.state.gov/content/dam/visas/Bulletins"
PROXY_BASE = "https://cors.tools/proxy?url="
OUT = "bulletins.json"
NEW_FILE = "new_bulletin.txt"
MONTHS = "january february march april may june july august september october november december".split()
MON = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
AREAS = ["All other (incl. Nepal)", "China", "India", "Mexico", "Philippines"]

# Century pivot for two-digit years in bulletin dates.
YEAR_PIVOT = 60

# Matches date values (DDMMMYY with optional spaces, or standalone C/U)
# in table cells.  Case-insensitive.  Word boundaries prevent matching
# C in C5, U in NU, etc.
DATE_RE = re.compile(r'\d{1,2}\s*[A-Z]{3}\s*\d{2}|\b[CU]\b', re.IGNORECASE)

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
    Returns None for unrecognised values.
    """
    t = text.replace(" ", "").replace("\xa0", "").upper().strip("*")
    if t in ("C", "U"):
        return t
    m = re.fullmatch(r"(\d{1,2})([A-Z]{3})(\d{2})", t)
    if not m or m[2] not in MON:
        return None
    y = int(m[3]); y += 1900 if y > YEAR_PIVOT else 2000
    return f"{y}-{MON.index(m[2])+1:02d}-{int(m[1]):02d}"


def category(label):
    """Map a category label to the standard category name."""
    s = label.lower()
    m = re.match(r"f([1-4][ab]?)", s)
    if m: return "F" + m[1].upper()
    if "other workers" in s: return "EB3 Other Workers"
    if "religious" in s: return "Religious Workers"
    if "rural" in s: return "EB5 Rural"
    if "unemployment" in s: return "EB5 High Unemployment"
    if "infrastructure" in s: return "EB5 Infrastructure"
    if s.startswith("5th"):
        if "non-regional" in s or "unreserved" in s: return "EB5 Unreserved"
        return None if ("regional" in s or "target" in s) else "EB5 Unreserved"
    m = re.match(r"([1-4])(st|nd|rd|th)", s)
    return "EB" + m[1] if m else None


def parse(text, month):
    """Parse markdown bulletin text into records. Returns (records, issues).

    The cors.tools proxy returns the PDF as clean Markdown with pipe-
    delimited tables.  Each chart table has a header row like:

      | Family-Sponsored | All Chargeability Areas Except Those Listed |
        CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |

    followed by a separator row, then data rows:

      | F1 | 22JAN21 | 22JAN21 | 22JAN21 | 22SEP08 | 01NOV13 |

    Chart type is determined from the nearest preceding heading:
    "Final Action Dates" → FAD, "Dates for Filing" → DF.
    """
    records, issues = [], []
    dropped = set()
    chart = None
    lines = text.split("\n")

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()

        # Section headers set the chart type.
        if "final action dates" in low:
            chart = "FAD"
            continue
        if "dates for filing" in low:
            chart = "DF"
            continue

        # Skip page headers and other non-data lines.
        if "department" in low:
            continue

        # Parse markdown table rows (must start and end with |).
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.split("|")[1:-1]]
            # Skip separator rows (--- cells).
            if all(re.match(r'^[-:]+$', c) for c in cells if c):
                continue
            # Skip header rows (contain "chargeability" or "family-sponsored"
            # or "employment-based" in the category column).
            if cells and ("chargeability" in cells[0].lower() or
                          "family-sponsored" in cells[0].lower() or
                          "employment-based" in cells[0].lower()):
                continue
            if cells and not cells[0]:
                continue
            if not chart:
                continue
            # A data row should have a category in the first cell and
            # exactly 5 date values in the remaining cells.
            cat = category(cells[0]) if cells[0] else None
            date_cells = cells[1:] if cells[0] else cells
            if len(date_cells) == 5 and all(DATE_RE.fullmatch(c) for c in date_cells):
                if cat:
                    for i, c in enumerate(date_cells):
                        d = date(c)
                        if d:
                            records.append(dict(m=month, type=chart, cat=cat,
                                                area=AREAS[i], date=d))
                else:
                    if cells[0]:
                        dropped.add(cells[0])

    for label in sorted(dropped):
        issues.append(f"{month}: unrecognised category label skipped: {label!r}")
    return records, issues


def has_both_charts(records):
    charts = {r["type"] for r in records}
    return "FAD" in charts and "DF" in charts


def write_json(path, obj):
    """Write JSON atomically so a crash can't leave a truncated file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=0)
    os.replace(tmp, path)


def fetch_url(url_, cookie_jar, attempts=3, base=2.0):
    """Fetch a URL with urllib, returning (status_code, text) or raising.

    Uses urllib from the standard library — no third-party packages
    needed.  The URL is typically a cors.tools proxy URL, which fetches
    the target page from its own servers (bypassing Cloudflare WAFs).
    """
    req = urllib.request.Request(url_, headers=HEADERS)
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                status = resp.status
                body = resp.read().decode("utf-8", errors="replace")
                return status, body
        except urllib.error.HTTPError as exc:
            # Non-2xx: return the status and body so callers can inspect.
            body = exc.read().decode("utf-8", errors="replace")
            return exc.code, body
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt < attempts:
                time.sleep(base * attempt)
    raise last_exc


def main():
    try:
        with open(OUT) as f:
            data = json.load(f)
        old = data.get("records", [])
        complete = set(data.get("meta", {}).get("complete_months", []))
        attempts = dict(data.get("meta", {}).get("attempts", {}))
    except (FileNotFoundError, json.JSONDecodeError):
        old, complete, attempts = [], set(), {}

    # Derive completeness for legacy files that predate the meta block.
    if not complete:
        by_month = {}
        for r in old:
            by_month.setdefault(r["m"], []).append(r)
        complete = {m for m, recs in by_month.items() if has_both_charts(recs)}

    today = dt.date.today()

    # Target months: current month + next 2 months (check for future data).
    targets = []
    for offset in range(3):
        y, m = today.year, today.month + offset
        while m > 12:
            m -= 12; y += 1
        key = f"{y}-{m:02d}"
        if key not in complete:
            targets.append((y, m, key, offset == 0))

    new, errors, warnings = [], [], []
    fetched = set()
    for y, m, key, is_current in targets:
        fetched.add(key)
        try:
            status, body = fetch_url(proxy_url(pdf_url(y, m)), None)
            if status == 404:
                continue  # Future month not yet posted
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
            if rec:
                new += rec
                print(key, len(rec), "entries")
            elif is_current:
                errors.append(f"{key}: no tables recognised (body: {body[:300]!r})")
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as e:
            msg = f"{key}: {e}"
            (errors if is_current else warnings).append(msg)
        time.sleep(1)

    # Merge: replace old records for months we re-fetched, keep the rest.
    kept = [r for r in old if r["m"] not in fetched]
    merged = sorted(kept + new, key=lambda r: (r["m"], r["type"], r["cat"], r["area"]))
    deduped, seen_keys = [], set()
    for r in merged:
        k = (r["m"], r["type"], r["cat"], r["area"])
        if k not in seen_keys:
            seen_keys.add(k)
            deduped.append(r)

    # Update completeness: a fetched month is complete only when both charts
    # were collected. Re-try partial months a few times, then stop and warn.
    for key in fetched:
        month_recs = [x for x in new if x["m"] == key]
        if has_both_charts(month_recs):
            complete.add(key)
            attempts.pop(key, None)
        else:
            attempts[key] = attempts.get(key, 0) + 1
            if attempts[key] >= 3:
                complete.add(key)
                warnings.append(f"{key}: partial data after {attempts[key]} attempts; "
                                "marked complete to stop retrying")

    if deduped and deduped != old:
        write_json(OUT, {"records": deduped,
                         "meta": {"complete_months": sorted(complete),
                                  "attempts": attempts}})
        added = sorted({r["m"] for r in new})
        if added and added[-1] > max({r["m"] for r in old}, default=""):
            with open(NEW_FILE, "w") as f:
                f.write(added[-1])

    print("\n".join(warnings), file=sys.stderr)
    print("\n".join(errors), file=sys.stderr)

    # Persist diagnostics so failures are visible even when the job fails.
    with open("fetch_errors.log", "w") as f:
        for w in warnings:
            f.write(w + "\n")
        for e in errors:
            f.write(e + "\n")
        f.write(f"\nSummary: {len(new)} new records, {len(old)} old records, "
                f"{len(errors)} errors, {len(warnings)} warnings\n")

    # Fail only if the current month failed and nothing was collected.
    if errors and not new and not old:
        sys.exit(1)
    current_key = f"{today.year}-{today.month:02d}"
    if any(e.startswith(current_key) for e in errors):
        sys.exit(1)


if __name__ == "__main__":
    main()
