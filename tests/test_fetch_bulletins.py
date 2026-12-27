"""Tests for fetch_bulletins.py.

Run with: python -m unittest discover -s tests
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import fetch_bulletins as fb


def make_table(group, chart_label, header, rows):
    """Build a snippet: a heading naming the chart, then a table."""
    head = f"<h3>{group} - {chart_label}</h3>"
    head_cells = "".join(f"<th>{h}</th>" for h in header)
    body = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>"
        for row in rows
    )
    return f"<div>{head}<table><tr>{head_cells}</tr>{body}</table></div>"


def make_page():
    """A page with Family and Employment groups, each with FAD + DF tables."""
    fam = make_table("FAMILY-BASED VISAS", "Final Action Dates",
                     ["Family-Based Visas", "All Charge", "China"],
                     [["F1", "01Jan24", "C"], ["F2A", "U", "01Feb24"]])
    fam_df = make_table("FAMILY-BASED VISAS", "Dates for Filing",
                        ["Family-Based Visas", "All Charge", "China"],
                        [["F1", "01Mar24", "01Mar24"]])
    emp = make_table("EMPLOYMENT-BASED VISAS", "Final Action Dates",
                     ["Employment-Based Visas", "All Charge", "India"],
                     [["1st", "01Apr24", "01Apr24"],
                      ["Other Workers", "C", "U"]])
    emp_df = make_table("EMPLOYMENT-BASED VISAS", "Dates for Filing",
                        ["Employment-Based Visas", "All Charge", "India"],
                        [["1st", "01May24", "01May24"]])
    return "<html><body>" + fam + fam_df + emp + emp_df + "</body></html>"


class TestUrl(unittest.TestCase):
    def test_january_uses_same_fiscal_year(self):
        self.assertIn("/2024/", fb.url(2024, 1))
        self.assertTrue(fb.url(2024, 1).endswith("visa-bulletin-for-january-2024.html"))

    def test_october_uses_next_fiscal_year(self):
        # US fiscal year starts in October, so Oct 2024 belongs to FY2025.
        self.assertIn("/2025/", fb.url(2024, 10))
        self.assertTrue(fb.url(2024, 10).endswith("visa-bulletin-for-october-2024.html"))

    def test_december_uses_next_fiscal_year(self):
        self.assertIn("/2025/", fb.url(2024, 12))


class TestClean(unittest.TestCase):
    def test_collapses_whitespace_and_nbsp(self):
        from bs4 import BeautifulSoup
        cell = BeautifulSoup("<td>a\xa0  b   c</td>", "html.parser").td
        self.assertEqual(fb.clean(cell), "a b c")


class TestCategory(unittest.TestCase):
    def test_family(self):
        self.assertEqual(fb.category("F1"), "F1")
        self.assertEqual(fb.category("f2a"), "F2A")
        self.assertEqual(fb.category("F4"), "F4")

    def test_eb_ordinal(self):
        self.assertEqual(fb.category("1st"), "EB1")
        self.assertEqual(fb.category("2nd"), "EB2")
        self.assertEqual(fb.category("3rd"), "EB3")
        self.assertEqual(fb.category("4th"), "EB4")

    def test_eb_special(self):
        self.assertEqual(fb.category("Other Workers"), "EB3 Other Workers")
        self.assertEqual(fb.category("Religious Workers"), "Religious Workers")
        self.assertEqual(fb.category("Rural"), "EB5 Rural")
        self.assertEqual(fb.category("High Unemployment"), "EB5 High Unemployment")
        self.assertEqual(fb.category("Infrastructure"), "EB5 Infrastructure")

    def test_eb5_reserved(self):
        self.assertIsNone(fb.category("5th Reserved for Regional"))
        self.assertIsNone(fb.category("5th Targeted Employment Area"))

    def test_eb5_unreserved(self):
        self.assertEqual(fb.category("5th Unreserved"), "EB5 Unreserved")
        self.assertEqual(fb.category("5th Non-Regional"), "EB5 Unreserved")

    def test_unknown(self):
        self.assertIsNone(fb.category("something entirely different"))


class TestDate(unittest.TestCase):
    def test_standard(self):
        self.assertEqual(fb.date("01Jan24"), "2024-01-01")
        self.assertEqual(fb.date("15Dec23"), "2023-12-15")

    def test_current_and_unavailable(self):
        self.assertEqual(fb.date("C"), "C")
        self.assertEqual(fb.date("U"), "U")

    def test_star_stripped(self):
        self.assertEqual(fb.date("*01Jan24*"), "2024-01-01")

    def test_two_digit_year_pivot(self):
        # 70 -> 1970, 59 -> 2059 (guards the YEAR_PIVOT boundary).
        self.assertEqual(fb.date("01Jan70"), "1970-01-01")
        self.assertEqual(fb.date("01Jan59"), "2059-01-01")

    def test_invalid(self):
        self.assertIsNone(fb.date("not-a-date"))
        self.assertIsNone(fb.date("01XYZ24"))  # bad month
        self.assertIsNone(fb.date(""))


class TestDetectChart(unittest.TestCase):
    def test_detects_from_heading(self):
        from bs4 import BeautifulSoup
        html = "<div><h3>Employment - Final Action Dates</h3>" \
               "<table><tr><th>Category</th></tr><tr><td>1st</td></tr></table></div>"
        t = BeautifulSoup(html, "html.parser").find("table")
        self.assertEqual(fb.detect_chart(t), "FAD")

    def test_detects_dates_for_filing(self):
        from bs4 import BeautifulSoup
        html = "<div><h3>Employment - Dates for Filing</h3>" \
               "<table><tr><th>Category</th></tr><tr><td>1st</td></tr></table></div>"
        t = BeautifulSoup(html, "html.parser").find("table")
        self.assertEqual(fb.detect_chart(t), "DF")

    def test_unknown_returns_none(self):
        from bs4 import BeautifulSoup
        html = "<div><p>no label here</p>" \
               "<table><tr><th>Category</th></tr><tr><td>1st</td></tr></table></div>"
        t = BeautifulSoup(html, "html.parser").find("table")
        self.assertIsNone(fb.detect_chart(t))


class TestBuildColumns(unittest.TestCase):
    def test_maps_areas(self):
        issues = []
        cols = fb.build_columns(["Category", "All Charge", "China"], "2024-01", issues)
        self.assertEqual(cols, {1: "All other (incl. Nepal)", 2: "China"})
        self.assertEqual(issues, [])

    def test_flags_duplicate_area(self):
        issues = []
        fb.build_columns(["Category", "All Charge", "ALL CHARGE"], "2024-01", issues)
        self.assertTrue(any("more than one column" in i for i in issues))


class TestParse(unittest.TestCase):
    def test_full_page(self):
        recs, issues = fb.parse(make_page(), "2024-01")
        by = {(r["type"], r["cat"], r["area"]): r["date"] for r in recs}

        # Family FAD
        self.assertEqual(by[("FAD", "F1", "All other (incl. Nepal)")], "2024-01-01")
        self.assertEqual(by[("FAD", "F1", "China")], "C")
        self.assertEqual(by[("FAD", "F2A", "All other (incl. Nepal)")], "U")
        # Family DF
        self.assertEqual(by[("DF", "F1", "All other (incl. Nepal)")], "2024-03-01")
        # Employment FAD
        self.assertEqual(by[("FAD", "EB1", "All other (incl. Nepal)")], "2024-04-01")
        self.assertEqual(by[("FAD", "EB3 Other Workers", "India")], "U")
        # Employment DF
        self.assertEqual(by[("DF", "EB1", "India")], "2024-05-01")
        self.assertEqual(issues, [])

    def test_chart_detection_prefers_label_not_order(self):
        # Reverse the table order: DF table first, then FAD. Labels still win.
        fam_df = make_table("FAMILY-BASED VISAS", "Dates for Filing",
                            ["Family-Based Visas", "All Charge"],
                            [["F1", "01Mar24"]])
        fam_fad = make_table("FAMILY-BASED VISAS", "Final Action Dates",
                             ["Family-Based Visas", "All Charge"],
                             [["F1", "01Jan24"]])
        recs, issues = fb.parse("<html><body>" + fam_df + fam_fad + "</body></html>", "2024-01")
        self.assertEqual({r["type"] for r in recs}, {"DF", "FAD"})
        self.assertEqual(issues, [])

    def test_order_fallback_warns(self):
        # No chart labels -> order-based detection, and a warning is emitted.
        t1 = "<div><table><tr><th>Family-Based Visas</th><th>All Charge</th></tr>" \
             "<tr><td>F1</td><td>01Jan24</td></tr></table></div>"
        t2 = "<div><table><tr><th>Family-Based Visas</th><th>All Charge</th></tr>" \
             "<tr><td>F1</td><td>01Mar24</td></tr></table></div>"
        recs, issues = fb.parse("<html><body>" + t1 + t2 + "</body></html>", "2024-01")
        self.assertEqual({r["type"] for r in recs}, {"FAD", "DF"})
        self.assertTrue(any("inferred from order" in i for i in issues))

    def test_duplicate_table_skipped(self):
        t = make_table("FAMILY-BASED VISAS", "Final Action Dates",
                       ["Family-Based Visas", "All Charge"], [["F1", "01Jan24"]])
        recs, issues = fb.parse("<html><body>" + t + t + "</body></html>", "2024-01")
        self.assertEqual(len(recs), 1)
        self.assertTrue(any("duplicate" in i for i in issues))

    def test_unknown_category_reported(self):
        t = make_table("FAMILY-BASED VISAS", "Final Action Dates",
                       ["Family-Based Visas", "All Charge"],
                       [["F1", "01Jan24"], ["Mystery Category", "02Jan24"]])
        recs, issues = fb.parse("<html><body>" + t + "</body></html>", "2024-01")
        self.assertEqual(len(recs), 1)
        self.assertTrue(any("Mystery Category" in i for i in issues))

    def test_non_family_employment_table_ignored(self):
        t = make_table("SOME OTHER TABLE", "Final Action Dates",
                       ["Category", "All Charge"], [["F1", "01Jan24"]])
        recs, issues = fb.parse("<html><body>" + t + "</body></html>", "2024-01")
        self.assertEqual(recs, [])


class TestHasBothCharts(unittest.TestCase):
    def test_true(self):
        recs = [{"type": "FAD"}, {"type": "DF"}]
        self.assertTrue(fb.has_both_charts(recs))

    def test_false(self):
        self.assertFalse(fb.has_both_charts([{"type": "FAD"}]))
        self.assertFalse(fb.has_both_charts([]))


class TestWriteJson(unittest.TestCase):
    def test_atomic_write(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.json")
            fb.write_json(path, {"records": [{"a": 1}]})
            with open(path) as f:
                self.assertEqual(json.load(f), {"records": [{"a": 1}]})
            # No leftover temp file.
            self.assertFalse(os.path.exists(path + ".tmp"))


class TestFetchUrl(unittest.TestCase):
    """Tests for fetch_url (curl-based), which mocks subprocess.run."""

    def _curl_output(self, body, status):
        """Build the stdout string curl would produce with our -w marker."""
        return f"{body}\n__HTTP_STATUS__{status}"

    def test_success(self):
        proc = mock.Mock(stdout=self._curl_output("<html>ok</html>", 200),
                         returncode=0, stderr="")
        with mock.patch.object(fb.subprocess, "run", return_value=proc):
            status, body = fb.fetch_url("http://x", "jar.txt")
        self.assertEqual(status, 200)
        self.assertEqual(body, "<html>ok</html>")

    def test_http_404_returned(self):
        proc = mock.Mock(stdout=self._curl_output("not found", 404),
                         returncode=0, stderr="")
        with mock.patch.object(fb.subprocess, "run", return_value=proc):
            status, body = fb.fetch_url("http://x", "jar.txt")
        self.assertEqual(status, 404)

    def test_retries_then_succeeds(self):
        exc = fb.requests.RequestException("timeout")
        proc_ok = mock.Mock(stdout=self._curl_output("ok", 200),
                            returncode=0, stderr="")
        with mock.patch.object(fb.subprocess, "run",
                               side_effect=[exc, proc_ok]) as run, \
                mock.patch("fetch_bulletins.time.sleep"):
            status, body = fb.fetch_url("http://x", "jar.txt")
        self.assertEqual(status, 200)
        self.assertEqual(run.call_count, 2)

    def test_raises_after_exhausting(self):
        exc = fb.requests.RequestException("timeout")
        with mock.patch.object(fb.subprocess, "run", side_effect=exc), \
                mock.patch("fetch_bulletins.time.sleep"):
            with self.assertRaises(fb.requests.RequestException):
                fb.fetch_url("http://x", "jar.txt")


if __name__ == "__main__":
    unittest.main()
