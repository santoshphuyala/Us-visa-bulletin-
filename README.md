# US Visa Bulletin Tracker — F4 focus (Nepal / ROW)

A single-file, browser-only web app (`index.html`, deployed to GitHub Pages)
that tracks USCIS case status and estimates approval timelines from Visa
Bulletin movement.

**Defaults:** category **F4** (brothers & sisters of U.S. citizens) ·
chargeability **ROW** — Nepal is covered by "All Chargeability Areas Except
Those Listed" in the Visa Bulletin · **Final Action** dates.
**F1, F2A, F2B and F3 remain fully searchable**, as do the IN / CN / MX / PH
columns.

## Features

1. **Approval timeline predictor** — enter your priority date (usually the
   date on your I-130 notice) to see your gap to the latest cutoff and a
   Fast / Base / Slow / Trend range of bulletin months in which the cutoff
   could reach your date. Rates are windowed average advances (12/24/36
   months) plus a regression cross-check — cutoffs sit flat most months,
   then jump, so a range is more honest than a single date. Includes a
   movement chart (last 2y / 5y / all history), recent-movement table,
   movement statistics, and a configurable post-current processing buffer
   (consular vs. adjustment of status).
2. **My USCIS case status** — paste the JSON your logged-in my.uscis.gov
   account returns (`/account/case-service/api/cases/<receipt>`) to get a
   decoded timeline (NIEM v5.0 event codes), notices, flags and
   days-since-filing. Step-by-step instructions and a copyable bookmarklet
   are built into the page, plus a one-click hand-off to the official
   egov.uscis.gov status page and a labelled sample case. Cases saved in the
   page stay in your browser's `localStorage`.
3. **All family categories** — latest cutoffs for F1/F2A/F2B/F3/F4 at a
   glance; click a row to load it into the predictor.

Everything runs locally in the browser: **no data leaves your device** and
the page has zero external asset requests (works offline / from `file://`).

## Layout

- `index.html` — the built site (self-contained: app + embedded data).
  **Do not hand-edit** — rebuild it (below).
- `src/app_template.html` — app source with two placeholders:
  `/*__EVENT_CODES__*/` and `/*__VB_DATA__*/`.
- `src/eventcodes.js` — NIEM v5.0 event-code dictionary, reused from
  [gsoosk/uscis-tracker](https://github.com/gsoosk/uscis-tracker) (MIT).
- `data/family.json` — family-category Visa Bulletin history
  (one record per line), from the CC0 dataset below.
- `build.py` — embeds `src/eventcodes.js` + `data/family.json` into
  `src/app_template.html` and writes `index.html`. Standard library only.
- `update_data.py` — downloads the latest upstream dataset, refreshes
  `data/family.json` (family categories only), and rebuilds `index.html`.
- `tests/test_tracker_static.py` — CI gate: placeholders replaced,
  committed build is current, embedded data matches `data/family.json`,
  F4/ROW defaults, family-only schema, no external assets, and a
  `node --check` syntax pass over the inline scripts when node is available.
- `.github/workflows/check-visa.yml` — daily (08:00 Nepal time): run tests,
  refresh data via `update_data.py`, validate, commit `data/family.json` +
  `index.html` if changed, and open an issue when a new bulletin month appears.
- `.github/workflows/deploy-pages.yml` — on push to `main`: run tests, then
  publish only `index.html` to GitHub Pages.

## Data source

[armanckeser/visa-bulletin-data](https://github.com/armanckeser/visa-bulletin-data)
(CC0) — machine-readable Visa Bulletin history refreshed daily by a GitHub
Action upstream. The tracker embeds the family subset
(bulletins from 2015-10 onward, all five chargeability areas).

Snapshot in this build: latest bulletin **2027-01** — F4 ROW Final Action
cutoff **2012-10-22**, Dates for Filing **2012-11-01**. Recent F4 ROW pace:
~146 days/month (12-mo avg), ~80 (24-mo), ~55 (36-mo); flat in 5 of the last
12 bulletins — hence the scenario range.

## Run locally

Open `index.html` in a browser, or serve the folder:

```sh
python3 -m http.server 8000   # then visit http://localhost:8000
```

## Rebuild / refresh data

```sh
python3 build.py        # rebuild index.html from src/ + data/family.json
python3 update_data.py  # download newest bulletin data, then rebuild
python -m unittest discover -s tests
```

Python ≥ 3.9, standard library only (plus `node` for the optional JS
syntax test). No `pip install` needed.

## Notes & disclaimer

- Nepal has no separate Visa Bulletin column — it is ROW. If the beneficiary
  is chargeable to another country, that column applies; confirm details
  with your attorney/NVC.
- USCIS offers no public API for personal cases (the Case Status API needs
  federal approval), so case tracking parses your own account JSON locally —
  the same approach as the open-source trackers credited below.
- Estimates only — not legal advice, not affiliated with USCIS or the U.S.
  Department of State. Always confirm with the
  [official Visa Bulletin](https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin.html)
  and the [official USCIS Case Status page](https://egov.uscis.gov/casestatus/landing.do).

## Credits

- Visa Bulletin data: [armanckeser/visa-bulletin-data](https://github.com/armanckeser/visa-bulletin-data) (CC0)
- Case-JSON approach & NIEM event-code dictionary: [gsoosk/uscis-tracker](https://github.com/gsoosk/uscis-tracker) (MIT)
- Independent inspiration: [humanstack/uscis-case-tracker](https://github.com/humanstack/uscis-case-tracker) (MIT)
