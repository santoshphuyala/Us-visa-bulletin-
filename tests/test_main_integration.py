"""Integration test for main() using a fake fetch_url and temp working dir.

Uses early dates so the target months are manageable.  main() targets the
current month + next 2 months, so a mid-January date fetches Jan, Feb, Mar.
"""
import datetime as dt
import json
import os
import tempfile
import unittest
from unittest import mock

import fetch_bulletins as fb


PAGE_BOTH = """## A. Final Action Dates for Family-Sponsored Preference Class

| Family-Sponsored | All Chargeability Areas Except Those Listed | CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |
| --- | --- | --- | --- | --- | --- |
| F1 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 |
| F2A | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 |
| F2B | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 |
| F3 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 |
| F4 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 |

## B. Dates for Filing Family-Sponsored Visa Applications

| Family-Sponsored | All Chargeability Areas Except Those Listed | CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |
| --- | --- | --- | --- | --- | --- |
| F1 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 |
| F2A | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 |
| F2B | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 |
| F3 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 |
| F4 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 |
"""

PARTIAL_PAGE = """## A. Final Action Dates for Family-Sponsored Preference Class

| Family-Sponsored | All Chargeability Areas Except Those Listed | CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |
| --- | --- | --- | --- | --- | --- |
| F1 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 |
| F2A | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 | 01Jan24 |
"""


class MainIntegrationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        self._page = PAGE_BOTH

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def _write_initial(self, records, meta=None):
        with open(fb.OUT, "w") as f:
            json.dump({"records": records, "meta": meta or {}}, f)

    def _fake_fetch(self, page=None):
        """Return a fetch_url replacement that always serves *page*."""
        page = page or self._page

        def _fetch(url_, cookie_jar, **kw):
            return 200, page

        return _fetch

    def _run(self, today, fetch_fn=None, argv=None):
        fetch_fn = fetch_fn or self._fake_fetch()
        with mock.patch.object(fb, "fetch_url", side_effect=fetch_fn), \
                mock.patch.object(fb.dt, "date") as d, \
                mock.patch.object(fb.time, "sleep"):
            d.today.return_value = today
            fb.main([] if argv is None else argv)

    def test_first_run_creates_file_with_meta(self):
        self._write_initial([])
        # today = mid-Jan 2025 -> fetches 2025-01, 02, 03.
        self._run(dt.date(2025, 1, 15))

        with open(fb.OUT) as f:
            data = json.load(f)
        self.assertEqual(data["meta"]["complete_months"],
                         ["2025-01", "2025-02", "2025-03"])
        types = {r["type"] for r in data["records"]}
        self.assertEqual(types, {"FAD", "DF"})

    def test_complete_months_skipped(self):
        # Pre-mark 2025-01 complete; only 2025-02 and 2025-03 should be fetched.
        self._write_initial(
            [{"m": "2025-01", "type": "FAD", "cat": "F1",
              "area": "All other (incl. Nepal)", "date": "2024-01-01"}],
            {"complete_months": ["2025-01"], "attempts": {}},
        )
        self._run(dt.date(2025, 1, 15))

        with open(fb.OUT) as f:
            data = json.load(f)
        months = {r["m"] for r in data["records"]}
        self.assertEqual(months, {"2025-01", "2025-02", "2025-03"})
        # 2025-01's original record preserved.
        fad_jan = [r for r in data["records"]
                   if r["m"] == "2025-01" and r["type"] == "FAD"]
        self.assertEqual(len(fad_jan), 1)

    def test_new_bulletin_file_written(self):
        self._write_initial(
            [{"m": "2025-01", "type": "FAD", "cat": "F1",
              "area": "All other (incl. Nepal)", "date": "2024-01-01"}],
            {"complete_months": ["2025-01"], "attempts": {}},
        )
        self._run(dt.date(2025, 1, 15))
        self.assertTrue(os.path.exists(fb.NEW_FILE))
        with open(fb.NEW_FILE) as f:
            self.assertEqual(f.read(), "2025-03")

    def test_partial_month_not_marked_complete(self):
        self._write_initial([])
        # today = mid-Jan 2025 -> fetches 2025-01 and 2025-02.
        # Create the date BEFORE patching: fb.dt is the datetime module, so
        # patching fb.dt.date replaces datetime.date globally.
        today = dt.date(2025, 1, 15)
        self._run(today, fetch_fn=self._fake_fetch(PARTIAL_PAGE))

        with open(fb.OUT) as f:
            data = json.load(f)
        # Records written (partial data is still saved), but months NOT complete.
        self.assertTrue(len(data["records"]) > 0)
        self.assertEqual(data["meta"]["complete_months"], [])
        # Each partial month recorded one attempt.
        self.assertEqual(data["meta"]["attempts"]["2025-01"], 1)
        self.assertEqual(data["meta"]["attempts"]["2025-02"], 1)


    def test_404_current_month_keeps_records_and_counts_one_attempt(self):
        # Regression: an all-404 run used to delete the current month's
        # records and persist the deletion.
        old = [{"m": "2025-01", "type": t, "cat": "F1",
                "area": "All other (incl. Nepal)", "date": "2024-01-01"}
               for t in ("FAD", "DF")]
        self._write_initial(old)
        today = dt.date(2025, 1, 15)

        def _404(url_, cookie_jar=None, **kw):
            return 404, "not found"

        with self.assertRaises(SystemExit) as cm:
            self._run(today, fetch_fn=_404)
        self.assertEqual(cm.exception.code, 1)

        with open(fb.OUT) as f:
            data = json.load(f)
        # Existing records survive; future-month 404s (Feb/Mar) are not
        # attempts and nothing is marked complete.
        expected = sorted(old, key=lambda r: (r["m"], r["type"], r["cat"], r["area"]))
        self.assertEqual(data["records"], expected)
        self.assertEqual(data["meta"]["attempts"].get("2025-01"), 1)
        self.assertNotIn("2025-02", data["meta"]["attempts"])
        self.assertNotIn("2025-03", data["meta"]["attempts"])
        self.assertEqual(data["meta"]["complete_months"], [])

    def test_partial_refetch_keeps_previous_chart_records(self):
        # Old month has FAD+DF; a refetch returning only FAD must update
        # FAD values without deleting the DF records.
        old = []
        for t in ("FAD", "DF"):
            for area in fb.AREAS:
                old.append({"m": "2025-01", "type": t, "cat": "F1",
                            "area": area, "date": "2020-01-01"})
        self._write_initial(old)
        today = dt.date(2025, 1, 15)
        self._run(today, fetch_fn=self._fake_fetch(PARTIAL_PAGE))

        with open(fb.OUT) as f:
            data = json.load(f)
        jan = [r for r in data["records"] if r["m"] == "2025-01"]
        fad = [r for r in jan if r["type"] == "FAD"]
        df = [r for r in jan if r["type"] == "DF"]
        self.assertTrue(all(r["date"] == "2024-01-01" for r in fad))
        self.assertTrue(df and all(r["date"] == "2020-01-01" for r in df))
        # Still incomplete: FAD-only parse must not mark the month complete.
        self.assertNotIn("2025-01", data["meta"]["complete_months"])

    def test_corrupt_data_file_is_backed_up_not_overwritten(self):
        with open(fb.OUT, "w") as f:
            f.write("{not json")
        today = dt.date(2025, 1, 15)
        with self.assertRaises(SystemExit) as cm:
            self._run(today)
        self.assertEqual(cm.exception.code, 2)
        with open(fb.OUT) as f:
            self.assertEqual(f.read(), "{not json")
        self.assertTrue(os.path.exists(fb.OUT + ".corrupt.bak"))

    def test_backfill_range_targets_only_that_range(self):
        self._write_initial([])
        today = dt.date(2025, 1, 15)
        self._run(today, argv=["--backfill-from", "2024-01",
                                "--backfill-to", "2024-02"])
        with open(fb.OUT) as f:
            data = json.load(f)
        self.assertEqual(data["meta"]["complete_months"], ["2024-01", "2024-02"])
        self.assertEqual({r["m"] for r in data["records"]}, {"2024-01", "2024-02"})


if __name__ == "__main__":
    unittest.main()
