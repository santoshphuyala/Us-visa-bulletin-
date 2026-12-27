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
2. **Probability bands (P10 / P50 / P90)** — instead of four point paces
   only, the page resamples the month-over-month moves the category has
   actually published (flat and negative months included) to estimate how
   many bulletins the cutoff could need, with the chance of landing within
   12 / 24 / 36 bulletins. The movement chart draws the same percentiles as
   a shaded 10–90% fan around the median projection.
3. **Backtest** — replay of the model on its own history: at each of the
   last bulletins, predict the cutoff 12 bulletins ahead from the base pace
   and compare with what was published (median error, hit rates within ±6 /
   ±12 months, direction of bias), plus a second "when does a date one year
   ahead become current?" view. Anchors that are still unresolved are
   reported as censored rather than dropped.
4. **Fiscal-year awareness** — annual visa numbers reset each 1 October;
   the page flags the next reset / year-end boundary and reports how often
   this category has retrogressed in August–September.
5. **Reverse planner** — pick a target date and see the pace it would
   require versus the best pace the category has actually sustained.
6. **One overall ETA** — bulletin gate (base pace) + your processing buffer,
   with a note that adapts to the stage of the case you have loaded.
7. **Progress ribbon** — how far the cutoff has moved toward your date, the
   recent 3-bulletin movement, and when the next bulletin is expected.
8. **My USCIS case status** — paste the JSON your logged-in my.uscis.gov
   account returns (`/account/case-service/api/cases/<receipt>`) to get a
   decoded timeline (NIEM v5.0 event codes), notices, flags and
   days-since-filing. Step-by-step instructions and a copyable bookmarklet
   are built into the page, plus a one-click hand-off to the official
   egov.uscis.gov status page and a labelled sample case. Cases saved in the
   page stay in your browser's `localStorage`.
9. **Stage machine** — the case is mapped onto a seven-step rail
   (filed → receipt → biometrics → background checks → interview → decision
   → card) with days in the current stage and the triggering event code.
10. **Deadlines & action items** — appointment dates from notices, RFE /
    intent-to-deny due dates (explicit when the JSON has them, otherwise the
    standard 87 / 30-day window, marked as a heuristic), with countdowns.
11. **Change tracking** — saving a case keeps up to five snapshots, so a
    later paste reports exactly what changed (new events, new notices, stage
    moves, flag changes).
12. **Saved-cases dashboard** — every saved receipt with stage, time idle and
    next deadline, sorted by who needs attention, plus JSON export/import
    backup (receipt numbers masked by default).
13. **All family categories** — latest cutoffs for F1/F2A/F2B/F3/F4 at a
    glance; click a row to load it into the predictor.

Everything runs locally in the browser: **no data leaves your device** and
the page has zero external asset requests (works offline / from `file://`).

## Layout

- `index.html` — the built site (self-contained: app + embedded data).
  **Do not hand-edit** — rebuild it (below).
- `src/app_template.html` — app source with four placeholders:
  `/*__EVENT_CODES__*/`, `/*__VB_DATA__*/`, `/*__PREDICT_JS__*/` and
  `/*__CASE_JS__*/`.
- `src/predict.js` — pure prediction math (moves, windowed paces,
  regression, bootstrap percentiles, backtests, fiscal-year calendar,
  reverse planner). No DOM access.
- `src/case.js` — pure case logic (stage machine, deadline heuristics,
  snapshot diffing, dashboard summaries, receipt masking/validation).
  No DOM access.
- `src/eventcodes.js` — NIEM v5.0 event-code dictionary, reused from
  [gsoosk/uscis-tracker](https://github.com/gsoosk/uscis-tracker) (MIT).
- `data/family.json` — family-category Visa Bulletin history
  (one record per line), from the CC0 dataset below.
- `build.py` — embeds `src/eventcodes.js`, `data/family.json`,
  `src/predict.js` and `src/case.js` into `src/app_template.html` and writes
  `index.html`. Standard library only.
- `update_data.py` — downloads the latest upstream dataset, refreshes
  `data/family.json` (family categories only), and rebuilds `index.html`.
- `tests/test_tracker_static.py` — CI gate: placeholders replaced,
  committed build is current, embedded data matches `data/family.json`,
  F4/ROW defaults, family-only schema, no external assets, the document
  closes exactly once with nothing after `</html>`, and a `node --check`
  syntax pass over the inline scripts when node is available.
- `tests/test_predict_js.py` — 60+ assertions over `src/predict.js` under
  node: known-answer checks on synthetic series, determinism of the
  bootstrap, backtest correctness on a linear series, fiscal-year calendar.
- `tests/test_case_js.py` — assertions over `src/case.js`: stage machine
  edge cases (decisions never regress, unknown codes fall back to filed),
  deadline heuristics and de-duplication, snapshot diffing, summaries,
  masking and receipt validation.
- `tests/test_page_smoke.py` — loads the built page in jsdom and drives it
  (priority date → bands/progress/backtest, sample case → stage/deadlines,
  save → dashboard, changed paste → diff). Skips unless `jsdom` is
  installed; it is a dev-only dependency, not used by CI.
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
