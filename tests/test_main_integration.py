"""Integration test for main() using a fake session and temp working directory.

Uses early-2015 dates so main() only iterates over a couple of months instead
of the full 2015->present history. Note: the loop runs up to `last = year*12+
month`, so a mid-February date fetches January, February, AND March.
"""
import datetime as dt
import json
import os
import tempfile
import unittest
from unittest import mock

import fetch_bulletins as fb


PAGE_BOTH = """<html><body>
<div><h3>FAMILY-BASED VISAS - Final Action Dates</h3>
<table><tr><th>Family-Based Visas</th><th>All Charge</th></tr>
<tr><td>F1</td><td>01Jan24</td></tr></table></div>
<div><h3>FAMILY-BASED VISAS - Dates for Filing</h3>
<table><tr><th>Family-Based Visas</th><th>All Charge</th></tr>
<tr><td>F1</td><td>01Mar24</td></tr></table></div>
</body></html>"""


class _Resp:
    def __init__(self, status, text):
        self.status_code = status
        self.text = text

    def raise_for_status(self):
        pass


class _FakeSession:
    def __init__(self):
        self.headers = {}

    def get(self, url, timeout=40):
        return _Resp(200, PAGE_BOTH)


class MainIntegrationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        self._sess = _FakeSession()

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def _write_initial(self, records, meta=None):
        with open(fb.OUT, "w") as f:
            json.dump({"records": records, "meta": meta or {}}, f)

    def _run(self, today):
        with mock.patch.object(fb.requests, "Session", return_value=self._sess), \
                mock.patch.object(fb.dt, "date") as d, \
                mock.patch.object(fb.time, "sleep"):
            d.today.return_value = today
            fb.main()

    def test_first_run_creates_file_with_meta(self):
        self._write_initial([])
        # today = mid-Feb 2015 -> fetches 2015-01, 02, 03.
        self._run(dt.date(2015, 2, 15))

        with open(fb.OUT) as f:
            data = json.load(f)
        self.assertEqual(data["meta"]["complete_months"],
                         ["2015-01", "2015-02", "2015-03"])
        types = {r["type"] for r in data["records"]}
        self.assertEqual(types, {"FAD", "DF"})

    def test_complete_months_skipped(self):
        # Pre-mark 2015-01 complete; only 2015-02 and 2015-03 should be fetched.
        self._write_initial(
            [{"m": "2015-01", "type": "FAD", "cat": "F1",
              "area": "All other (incl. Nepal)", "date": "2024-01-01"}],
            {"complete_months": ["2015-01"], "attempts": {}},
        )
        self._run(dt.date(2015, 2, 15))

        with open(fb.OUT) as f:
            data = json.load(f)
        months = {r["m"] for r in data["records"]}
        self.assertEqual(months, {"2015-01", "2015-02", "2015-03"})
        # 2015-01's original record preserved.
        fad_jan = [r for r in data["records"]
                   if r["m"] == "2015-01" and r["type"] == "FAD"]
        self.assertEqual(len(fad_jan), 1)

    def test_new_bulletin_file_written(self):
        self._write_initial(
            [{"m": "2015-01", "type": "FAD", "cat": "F1",
              "area": "All other (incl. Nepal)", "date": "2024-01-01"}],
            {"complete_months": ["2015-01"], "attempts": {}},
        )
        self._run(dt.date(2015, 2, 15))
        self.assertTrue(os.path.exists(fb.NEW_FILE))
        with open(fb.NEW_FILE) as f:
            self.assertEqual(f.read(), "2015-03")

    def test_partial_month_not_marked_complete(self):
        partial_page = """<html><body>
        <div><h3>FAMILY-BASED VISAS - Final Action Dates</h3>
        <table><tr><th>Family-Based Visas</th><th>All Charge</th></tr>
        <tr><td>F1</td><td>01Jan24</td></tr></table></div>
        </body></html>"""

        class PartialSession(_FakeSession):
            def get(self, url, timeout=40):
                return _Resp(200, partial_page)

        self._write_initial([])
        sess = PartialSession()
        # today = mid-Jan 2015 -> fetches 2015-01 and 2015-02.
        # Create the date BEFORE patching: fb.dt is the datetime module, so
        # patching fb.dt.date replaces datetime.date globally.
        today = dt.date(2015, 1, 15)
        with mock.patch.object(fb.requests, "Session", return_value=sess), \
                mock.patch.object(fb.dt, "date") as d, \
                mock.patch.object(fb.time, "sleep"):
            d.today.return_value = today
            fb.main()

        with open(fb.OUT) as f:
            data = json.load(f)
        # Records written (partial data is still saved), but months NOT complete.
        self.assertTrue(len(data["records"]) > 0)
        self.assertEqual(data["meta"]["complete_months"], [])
        # Each partial month recorded one attempt.
        self.assertEqual(data["meta"]["attempts"]["2015-01"], 1)
        self.assertEqual(data["meta"]["attempts"]["2015-02"], 1)


if __name__ == "__main__":
    unittest.main()
