# US Visa Bulletin Tracker

Collects US Visa Bulletin tables (Final Action Dates and Dates for Filing)
for the current month and the upcoming months into `bulletins.json`, and runs
daily on GitHub Actions to keep the data current and alert when a new bulletin
month appears.

## Layout

- `fetch_bulletins.py` — the scraper. Fetches the bulletin PDF from
  `travel.state.gov` via the `cors.tools` proxy (which bypasses the
  Cloudflare WAF that blocks direct access from CI runners), parses the
  Markdown table output, and merges the results into `bulletins.json`.
- `requirements.txt` — no third-party Python packages are required; the script
  uses only the standard library and the pre-installed `curl` binary.
- `tests/` — unit tests for the parsing, date/category/chart logic, and the
  file-writing helpers.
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
  type is detected from the PDF section heading rather than assumed from row
  order.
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
python fetch_bulletins.py
```

Running the script updates `bulletins.json` in place. A `new_bulletin.txt`
file is written when a month newer than the existing data is found.

## Tests

```bash
python -m unittest discover -s tests
```

## Notes

- The script targets the current month plus the next two months to check for
  upcoming bulletins. Historical months are not backfilled.
- The bulletin PDF is fetched through `cors.tools` because `travel.state.gov`
  serves its HTML pages behind a Cloudflare WAF that blocks all direct
  requests from CI runners. The PDF files are not WAF-protected, and the
  proxy retrieves them successfully, returning clean Markdown tables.
- Requests are throttled (a short sleep between fetches) to be polite to the
  reader proxy, and transient network errors are retried with backoff.
