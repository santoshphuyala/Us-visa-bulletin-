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

## B. Dates for Filing Family-Sponsored Visa Applications

| Family-Sponsored | All Chargeability Areas Except Those Listed | CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |
| --- | --- | --- | --- | --- | --- |
| F1 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 |
| F2A | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 | 01Mar24 |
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

    def _run(self, today, fetch_fn=None):
        fetch_fn = fetch_fn or self._fake_fetch()
        with mock.patch.object(fb, "fetch_url", side_effect=fetch_fn), \
                mock.patch.object(fb.dt, "date") as d, \
                mock.patch.object(fb.time, "sleep"):
            d.today.return_value = today
            fb.main()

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


if __name__ == "__main__":
    unittest.main()
