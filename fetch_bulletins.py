"""Collect US Visa Bulletin tables since January 2015 into bulletins.json."""
import json, os, re, sys, time, datetime as dt
import requests
from bs4 import BeautifulSoup

BASE = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin"
OUT = "bulletins.json"
MONTHS = "january february march april may june july august september october november december".split()
MON = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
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
    y = int(m[3]); y += 1900 if y > 60 else 2000
    return f"{y}-{MON.index(m[2])+1:02d}-{m[1]}"

def parse(html, month):
    records, seen = [], {}
    for table in BeautifulSoup(html, "html.parser").find_all("table"):
        rows = [[clean(c) for c in r.find_all(["td", "th"])] for r in table.find_all("tr")]
        if not rows or not rows[0]: continue
        first = rows[0][0].lower()
        group = "F" if "family" in first else "E" if "employment" in first else None
        if not group: continue
        seen[group] = seen.get(group, 0) + 1
        if seen[group] > 2: continue
        chart = "FAD" if seen[group] == 1 else "DF"  # second table is Dates for Filing
        cols = {i: a for i, h in enumerate(rows[0]) for k, a in AREAS.items() if k in h.upper()}
        for row in rows[1:]:
            cat = category(row[0]) if row else None
            if not cat: continue
            for i, area in cols.items():
                d = date(row[i]) if i < len(row) else None
                if d: records.append(dict(m=month, type=chart, cat=cat, area=area, date=d))
    return records

def main():
    try: old = json.load(open(OUT))["records"]
    except FileNotFoundError: old = []
    have = {r["m"] for r in old}
    today = dt.date.today()
    last = today.year * 12 + today.month  # zero-based index of next month
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (personal visa bulletin checker)"
    new, errors = [], []
    for n in range(2015 * 12, last + 1):
        y, m = divmod(n, 12); m += 1
        key = f"{y}-{m:02d}"
        if key in have: continue
        try:
            r = s.get(url(y, m), timeout=40)
            if r.status_code == 404:
                if n < last - 1: errors.append(f"{key}: page not found")
                continue
            r.raise_for_status()
            rec = parse(r.text, key)
            if rec: new += rec; print(key, len(rec), "entries")
            else: errors.append(f"{key}: no tables recognised")
        except requests.RequestException as e:
            errors.append(f"{key}: {e}")
        time.sleep(2)
    if new:
        allr = sorted(old + new, key=lambda r: (r["m"], r["type"], r["cat"], r["area"]))
        json.dump({"records": allr, "cases": []}, open(OUT, "w"), indent=0)
        added = sorted({r["m"] for r in new})
        if have and added[-1] > max(have):
            open("new_bulletin.txt", "w").write(added[-1])
    print("\n".join(errors), file=sys.stderr)
    # Fail (GitHub emails you) only if nothing at all could be collected
    if errors and not new and not old: sys.exit(1)
    if any(e.startswith(f"{today.year}-{today.month:02d}") for e in errors): sys.exit(1)

if __name__ == "__main__":
    main()
