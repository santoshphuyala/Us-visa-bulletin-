"""Collect US Visa Bulletin tables (current + future months) into bulletins.json.

Fetches the PDF version of each bulletin via the r.jina.ai reader proxy,
which bypasses the Cloudflare WAF that blocks direct access to
travel.state.gov from CI runners.
"""
import json, os, re, subprocess, sys, time, datetime as dt

PDF_BASE = "https://travel.state.gov/content/dam/visas/Bulletins"
READER = "https://r.jina.ai/"
OUT = "bulletins.json"
NEW_FILE = "new_bulletin.txt"
COOKIE_JAR = ".cookies.txt"
MONTHS = "january february march april may june july august september october november december".split()
MON = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
AREAS = ["All other (incl. Nepal)", "China", "India", "Mexico", "Philippines"]

# Century pivot for two-digit years in bulletin dates.
YEAR_PIVOT = 60

# Matches date values (DDMMMYY with optional spaces, or standalone C/U)
# in PDF text lines.  Case-insensitive because r.jina.ai may return mixed
# case.  Word boundaries prevent matching C in C5, U in NU, etc.
DATE_RE = re.compile(r'\d{1,2}\s*[A-Z]{3}\s*\d{2}|\b[CU]\b', re.IGNORECASE)

# Realistic browser headers sent to the r.jina.ai reader.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


def pdf_url(y, m):
    """Return the PDF URL for a given year and month."""
    return f"{PDF_BASE}/visabulletin_{MONTHS[m-1].capitalize()}{y}_vF.pdf"


def reader_url(u):
    """Prefix a URL with the r.jina.ai reader proxy."""
    return f"{READER}{u}"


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
    """Parse PDF text into records. Returns (records, issues).

    The PDF text from r.jina.ai has a simple line-based structure:

      A. Final Action Dates for Family-Sponsored ...
      Family-Sponsored
      All Chargeability Areas Except Those Listed
      CHINA-mainland born
      INDIA  MEXICO  PHILIPPINES
      F1  22JAN21  22JAN21  22JAN21  22SEP08  01NOV13
      F2A  22NOV26  22NOV26  22NOV26  22MAY26  22NOV26

    Some rows have the category on one line and the dates on the next
    (e.g. "Certain Religious Workers" followed by "15DEC22 ..."), and
    some have a continuation line starting with ">" (e.g. "5th Unreserved").
    """
    records, issues = [], []
    dropped = set()
    lines = text.split("\n")
    chart = None       # 'FAD' or 'DF'
    pending_cat = None  # category label seen on a line without dates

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

        # A data row has exactly 5 date values.
        matches = list(DATE_RE.finditer(stripped))
        if len(matches) == 5 and chart:
            cat_text = stripped[:matches[0].start()].strip()
            cat = category(cat_text)
            if cat is None and pending_cat:
                cat = pending_cat
            if cat:
                pending_cat = None
                for i, m in enumerate(matches):
                    d = date(m.group(0))
                    if d:
                        records.append(dict(m=month, type=chart, cat=cat,
                                            area=AREAS[i], date=d))
            else:
                if cat_text:
                    dropped.add(cat_text)
        elif len(matches) == 0:
            # No dates on this line: might be a category label on its own
            # line, waiting for the data row to follow.
            cat = category(stripped)
            if cat:
                pending_cat = cat
        # Lines with 1-4 date matches are skipped (page headers, partial
        # rows, column headers with date-like text, etc.)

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

    Uses curl because it is pre-installed on GitHub Actions runners.
    The URL is typically a r.jina.ai reader URL, which fetches the
    target page from its own servers (bypassing Cloudflare WAFs).
    """
    args = [
        "curl", "-s", "-L", "--compressed", "--max-time", "40",
        "-A", HEADERS["User-Agent"],
        "-H", f"Accept: {HEADERS['Accept']}",
        "-H", f"Accept-Language: {HEADERS['Accept-Language']}",
        "-b", cookie_jar, "-c", cookie_jar,
        "-w", "\n__HTTP_STATUS__%{http_code}",
        url_,
    ]
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            proc = subprocess.run(args, capture_output=True, text=True, timeout=50)
            body, _, status_line = proc.stdout.rpartition("__HTTP_STATUS__")
            if status_line:
                status = int(status_line.strip())
            else:
                raise RuntimeError(proc.stderr.strip() or "curl produced no status")
            body = body.rstrip("\n")
            if proc.returncode != 0 and status == 0:
                raise RuntimeError(proc.stderr.strip() or f"curl exit {proc.returncode}")
            return status, body
        except (subprocess.TimeoutExpired, RuntimeError) as exc:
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
            status, body = fetch_url(reader_url(pdf_url(y, m)), COOKIE_JAR)
            if status == 404:
                continue  # Future month not yet posted
            if status >= 400:
                msg = f"{key}: HTTP {status}"
                (errors if is_current else warnings).append(msg)
                continue
            # Check for Cloudflare block page in the response body.
            if "cloudflare" in body.lower() or "just a moment" in body.lower():
                msg = f"{key}: Cloudflare WAF block"
                (errors if is_current else warnings).append(msg)
                continue
            rec, issues = parse(body, key)
            for issue in issues:
                warnings.append(f"{key}: {issue}")
            if rec:
                new += rec
                print(key, len(rec), "entries")
            elif is_current:
                errors.append(f"{key}: no tables recognised")
        except (RuntimeError, subprocess.TimeoutExpired) as e:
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
