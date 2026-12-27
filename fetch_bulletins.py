"""Collect US Visa Bulletin tables since January 2015 into bulletins.json."""
import json, os, re, subprocess, sys, tempfile, time, datetime as dt
import requests
from bs4 import BeautifulSoup

BASE = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin"
INDEX_URL = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin.html"
OUT = "bulletins.json"
NEW_FILE = "new_bulletin.txt"
COOKIE_JAR = ".cookies.txt"
MONTHS = "january february march april may june july august september october november december".split()
MON = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()

# Realistic browser headers: travel.state.gov returns HTTP 403 for requests
# that don't look like a normal browser, so the User-Agent and Accept headers
# below mimic Chrome to avoid being blocked.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
              "image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

# Century pivot for two-digit years in bulletin dates. A 2-digit year greater
# than this is read as 19yy, otherwise 20yy. Bulletin dates are all 2000s+, so
# this is a guard against edge-case/legacy data rather than a live concern.
YEAR_PIVOT = 60

AREAS = {"ALL CHARGE": "All other (incl. Nepal)", "CHINA": "China", "INDIA": "India",
         "MEXICO": "Mexico", "PHILIP": "Philippines"}


def url(y, m):
    fy = y + 1 if m >= 10 else y  # US fiscal year starts in October
    return f"{BASE}/{fy}/visa-bulletin-for-{MONTHS[m-1]}-{y}.html"


def clean(cell):
    return " ".join(cell.get_text(" ").replace("\xa0", " ").split())


def category(label):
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


def date(text):
    t = text.replace(" ", "").upper().strip("*")
    if t in ("C", "U"): return t
    m = re.fullmatch(r"(\d{2})([A-Z]{3})(\d{2})", t)
    if not m or m[2] not in MON: return None
    y = int(m[3]); y += 1900 if y > YEAR_PIVOT else 2000
    return f"{y}-{MON.index(m[2])+1:02d}-{m[1]}"


def detect_chart(table):
    """Return 'FAD' (Final Action Dates) or 'DF' (Dates for Filing) for a table.

    The chart is identified from a nearby heading/caption rather than assumed
    from table order. Returns None when no label can be found, letting the
    caller fall back to order-based detection and log a warning.
    """
    texts = []
    prev = table.find_previous_sibling()
    while prev is not None and prev.name != "table":
        texts.append(prev.get_text(" ", strip=True))
        prev = prev.find_previous_sibling()
    combined = " ".join(texts).lower()
    own = table.get_text(" ", strip=True).lower()
    if "final action" in combined or "final action" in own:
        return "FAD"
    if "dates for filing" in combined or "dates for filing" in own:
        return "DF"
    return None


def build_columns(header, month, issues):
    """Map column index -> area name from the header row, flagging ambiguity."""
    cols = {}
    for i, h in enumerate(header):
        hu = h.upper()
        for k, a in AREAS.items():
            if k in hu:
                if a in cols.values():
                    issues.append(f"{month}: area '{a}' matched more than one column")
                if i in cols:
                    issues.append(f"{month}: column {i} matched more than one area")
                cols[i] = a
    return cols


def parse(html, month):
    """Parse all recognised tables into records. Returns (records, issues)."""
    records, issues = [], []
    dropped = set()
    seen = {}   # group -> set of chart types already parsed
    order = {}  # group -> count, used only when a chart label can't be found
    for table in BeautifulSoup(html, "html.parser").find_all("table"):
        rows = [[clean(c) for c in r.find_all(["td", "th"])] for r in table.find_all("tr")]
        if not rows or not rows[0]: continue
        first = rows[0][0].lower()
        group = "F" if "family" in first else "E" if "employment" in first else None
        if not group: continue
        chart = detect_chart(table)
        if chart is None:
            order[group] = order.get(group, 0) + 1
            if order[group] == 1:
                chart = "FAD"
            elif order[group] == 2:
                chart = "DF"
            else:
                issues.append(f"{month}: extra {group}-based table skipped (no chart label found)")
                continue
            issues.append(f"{month}: {group}-based table chart inferred from order")
        if chart in seen.get(group, set()):
            issues.append(f"{month}: duplicate {group}-based {chart} table skipped")
            continue
        seen.setdefault(group, set()).add(chart)
        cols = build_columns(rows[0], month, issues)
        for row in rows[1:]:
            if not row: continue
            cat = category(row[0])
            if not cat:
                dropped.add(row[0])
                continue
            for i, area in cols.items():
                d = date(row[i]) if i < len(row) else None
                if d:
                    records.append(dict(m=month, type=chart, cat=cat, area=area, date=d))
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
    """Fetch a URL with curl, returning (status_code, text) or raising.

    Uses the ``curl`` binary rather than ``requests`` because travel.state.gov
    runs an Akamai WAF that blocks Python's urllib3 TLS fingerprint with HTTP
    403 even when browser-like headers are sent. Curl's TLS fingerprint is
    not blocked, and curl is pre-installed on GitHub Actions runners. A cookie
    jar is used so the WAF session cookie set on the index page is replayed.
    """
    args = [
        "curl", "-s", "-L", "--compressed", "--max-time", "40",
        "-A", HEADERS["User-Agent"],
        "-H", f"Accept: {HEADERS['Accept']}",
        "-H", f"Accept-Language: {HEADERS['Accept-Language']}",
        "-b", cookie_jar, "-c", cookie_jar,
        "-w", "\\n__HTTP_STATUS__%{http_code}",
        url_,
    ]
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            proc = subprocess.run(args, capture_output=True, text=True, timeout=50)
            # Split the status marker off the end of the body.
            body, _, status_line = proc.stdout.rpartition("__HTTP_STATUS__")
            if status_line:
                status = int(status_line.strip())
            else:
                # No marker means curl failed to connect / timed out.
                raise requests.RequestException(
                    proc.stderr.strip() or "curl produced no status")
            # The -w format adds a leading newline before the marker; strip it.
            body = body.rstrip("\n")
            if proc.returncode != 0 and status == 0:
                raise requests.RequestException(
                    proc.stderr.strip() or f"curl exit {proc.returncode}")
            return status, body
        except (subprocess.TimeoutExpired, requests.RequestException) as exc:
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
    last = today.year * 12 + today.month  # zero-based index of next month

    # Visit the index page first to obtain the WAF session cookie, which the
    # monthly pages require. If this fails, the monthly fetches will likely
    # fail too, but we proceed and report per-month errors.
    try:
        _, _ = fetch_url(INDEX_URL, COOKIE_JAR)
    except requests.RequestException as e:
        warnings.append(f"index page: {e}")

    new, errors, warnings = [], [], []
    fetched = set()
    for n in range(2015 * 12, last + 1):
        y, m = divmod(n, 12); m += 1
        key = f"{y}-{m:02d}"
        if key in complete:
            continue
        fetched.add(key)
        try:
            status, body = fetch_url(url(y, m), COOKIE_JAR)
            if status == 404:
                if n < last - 1:
                    errors.append(f"{key}: page not found")
                continue
            if status >= 400:
                errors.append(f"{key}: HTTP {status}")
                continue
            rec, issues = parse(body, key)
            for issue in issues:
                warnings.append(f"{key}: {issue}")
            if rec:
                new += rec
                print(key, len(rec), "entries")
            else:
                errors.append(f"{key}: no tables recognised")
        except requests.RequestException as e:
            errors.append(f"{key}: {e}")
        time.sleep(2)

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

    # Fail (GitHub emails you) only if nothing at all could be collected,
    # or the current month failed to be fetched.
    if errors and not new and not old:
        sys.exit(1)
    if any(e.startswith(f"{today.year}-{today.month:02d}") for e in errors):
        sys.exit(1)


if __name__ == "__main__":
    main()
