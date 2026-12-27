# US Visa Bulletin Tracker

Collects US Visa Bulletin tables (Final Action Dates and Dates for Filing)
back to January 2015 into `bulletins.json`, and runs daily on GitHub Actions to
keep the data current and alert when a new bulletin month appears.

## Layout

- `fetch_bulletins.py` — the scraper. Fetches one page per month from
  `travel.state.gov`, parses the Family- and Employment-based tables, and
  merges the results into `bulletins.json`.
- `requirements.txt` — pinned Python dependencies (`requests`,
  `beautifulsoup4`).
- `tests/` — unit tests for the parsing, date/category/chart logic, and the
  network/file helpers.
- `.github/workflows/check-visa.yml` — daily schedule that runs the scraper,
  commits any updated `bulletins.json`, and opens a GitHub issue when a new
  bulletin month is published.

## Output format

`bulletins.json`:

```json
{
  "records": [
    {"m": "2024-01", "type": "FAD", "cat": "F1", "area": "All other (incl. Nepal)", "date": "2024-01-01"}
  ],
  "meta": {
    "complete_months": ["2024-01"],
    "attempts": {}
  }
}
```

Record fields:

- `m` — bulletin month, `YYYY-MM`.
- `type` — `FAD` (Final Action Dates) or `DF` (Dates for Filing). The chart
  type is detected from a nearby heading rather than assumed from table order.
- `cat` — the visa category (e.g. `F1`, `EB1`, `EB3 Other Workers`,
  `EB5 Rural`).
- `area` — the chargeable area / country column (`All other (incl. Nepal)`,
  `China`, `India`, `Mexico`, `Philippines`).
- `date` — `YYYY-MM-DD`, or the literal `C` (current) / `U` (unavailable).

The `meta` block tracks which months have been fully collected (both charts)
and how many attempts partial months have had, so incomplete months are
re-fetched rather than silently treated as done.

## Running locally

```bash
pip install -r requirements.txt
python fetch_bulletins.py
```

Running the script updates `bulletins.json` in place. A `new_bulletin.txt`
file is written when a month newer than the existing data is found.

## Tests

```bash
pip install -r requirements.txt
python -m unittest discover -s tests
```

## Notes

- The US fiscal year starts in October, so a bulletin URL for a month in
  October–December uses the next calendar year in the path.
- Requests are throttled (a short sleep between fetches) to be polite to the
  source site, and transient network errors are retried with backoff.
