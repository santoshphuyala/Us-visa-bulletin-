# US Visa Bulletin Tracker

Collects US Visa Bulletin tables (Final Action Dates and Dates for Filing)
for the current month and the upcoming months into `bulletins.json`, and runs
daily on GitHub Actions to keep the data current and alert when a new bulletin
month appears. A static tracker page (`index.html`, deployed to GitHub Pages)
visualises the synced data in the browser, and `server.py` provides a local
viewer with periodic syncing.

## Layout

- `fetch_bulletins.py` — the scraper. Fetches the bulletin PDF from
  `travel.state.gov` via the `cors.tools` proxy (which bypasses the
  Cloudflare WAF that blocks direct access from CI runners), parses the
  Markdown table output, and merges the results into `bulletins.json`.
- `index.html` — the tracker UI (single-file page: priority-date status,
  predictor, forecasts, case tracking, notes). `visa_bulletin_tracker.html`
  is a byte-identical copy kept for the local server's historical route;
  the test suite asserts the two never drift apart. Edit both or
  re-copy one over the other after editing.
- `server.py` — local development/preview server. Serves `index.html`
  at `/`, the latest data at `/bulletins.json`, and accepts `POST /sync`
  to force a refresh from GitHub. Only the tracker HTML files and
  `bulletins.json` are served — never repository source, tests, logs,
  or `.git`. See "Running the local server" below.
- `scripts/validate_bulletins.py` — schema/shrink/completeness validator
  the workflow runs on freshly fetched data before committing it.
- `requirements.txt` — no third-party Python packages are required; the
  script uses only the standard library. Python 3.12 is used in CI
  (any Python ≥ 3.9 works locally).
- `tests/` — unit tests for the parsing, date/category/chart logic, the
  file-writing helpers, `main()` failure paths (404s, partial parses,
  corrupt data files), the server's sync/allowlist logic, dataset
  validation, and static checks of the tracker page (including a
  `node --check` syntax pass over its inline script when Node is
  available).
- `.github/workflows/check-visa.yml` — daily schedule that runs the tests,
  fetches/validates bulletins, commits any updated `bulletins.json`
  (validated never to shrink), uploads `fetch_errors.log` as a workflow
  artifact, and opens a GitHub issue when a new bulletin month is published.
- `.github/workflows/deploy-pages.yml` — tests, then publishes a minimal
  site directory (`index.html`, its copy, and `bulletins.json`) to
  GitHub Pages on pushes to `main`.

## Output format

`bulletins.json` (one record per line, so bot commits stay reviewable):

```json
{
  "records": [
    {"m":"2024-01","type":"FAD","cat":"F1","area":"All other (incl. Nepal)","date":"2024-01-01"}
  ],
  "meta": {"complete_months": ["2024-01"], "attempts": {}}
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
  `China`, `India`, `Mexico`, `Philippines`). The mapping comes from the
  table header row itself, never from assumed column positions.
- `date` — `YYYY-MM-DD`, or the literal `C` (current) / `U` (unavailable).

The `meta` block tracks which months have been fully collected and how many
attempts incomplete months have had. A month counts as complete only when
**both** charts parsed with a plausible minimum number of records/categories
per chart — a truncated proxy response never marks a month complete, and
reaching any attempt count never marks a month complete either (incomplete
months keep being retried on each run). A `404` for a future month simply
means "not posted yet": it is not counted as an attempt and never marks the
month complete.

Data-safety guarantees:

- A failed, blocked, or partial fetch never deletes previously collected
  records. Partial parses merge per record; a month's old records are only
  replaced wholesale after a complete parse of that month.
- A corrupt `bulletins.json` is backed up to `bulletins.json.corrupt.bak`
  and left untouched (the run fails) instead of being reset to empty.
- The scraper refuses to write a dataset smaller than the existing one.

## Running locally

```bash
python fetch_bulletins.py                 # current month + next two
python fetch_bulletins.py --backfill-from 2024-01 --backfill-to 2024-06
python fetch_bulletins.py --out path/to/bulletins.json
```

Running the script updates `bulletins.json` in place. A `new_bulletin.txt`
file is written when a month newer than the existing data is found (a stale
one from a previous run is removed at startup). Diagnostics go to
`fetch_errors.log` next to the output file; that log is intentionally not
committed to git.

## Running the local server

```bash
python server.py            # http://127.0.0.1:8000
HOST=0.0.0.0 PORT=8000 python server.py   # deliberate LAN/preview exposure
```

Configuration via environment: `HOST` (default `127.0.0.1`), `PORT`
(default `8000`), `BULLETINS_REMOTE_URL` (default: this repo's
`bulletins.json` on `main` via the raw URL), `SYNC_INTERVAL` (seconds,
default `3600`). Endpoints: `GET /` and `GET /index.html` (tracker),
`GET /bulletins.json` (latest synced data), `POST /sync` (force refresh;
`GET /sync` returns 405 so a bare link cannot trigger a write). Synced
payloads are validated before they replace the local file, which is
written atomically.

## Tests

```bash
python -m unittest discover -s tests
```

## Notes

- By default the script targets the current month plus the next two months
  to check for upcoming bulletins. Use `--backfill-from/--backfill-to`
  (above) to fill a historical range explicitly. Note the tracker mainly
  analyses family-based categories (F1–F4) and its forecasts need at least
  a few months of history, so a freshly seeded dataset shows limited
  trend/predictor output until enough months accumulate.
- The bulletin PDF is fetched through `cors.tools` because `travel.state.gov`
  serves its HTML pages behind a Cloudflare WAF that blocks all direct
  requests from CI runners. The PDF files are not WAF-protected, and the
  proxy retrieves them successfully, returning clean Markdown tables.
  Treat proxy output as untrusted: HTTP 429/5xx responses are retried with
  backoff, oversized responses are rejected, and every parsed row is
  validated (header-derived areas, real calendar dates, dropped rows are
  reported in `fetch_errors.log`).
- Requests are throttled (a short sleep between fetches) to be polite to the
  reader proxy, and transient network errors are retried with backoff.
- The tracker page stores your cases/notes only in your browser's
  `localStorage`. The optional AI Analysis button sends bulletin facts
  (never your API key anywhere except Anthropic, and the key itself is
  not saved) using a key you paste in for that session.
