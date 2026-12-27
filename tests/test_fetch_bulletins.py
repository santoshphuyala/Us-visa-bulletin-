"""Unit tests for fetch_bulletins: proxy URL building and markdown parsing."""
import json, os, tempfile, unittest
from unittest import mock

import fetch_bulletins as fb


# --- Sample markdown text (as returned by cors.tools proxy) ---

FAD_FAMILY = """# Visa Bulletin

## A. Final Action Dates for Family-Sponsored Preference Class

| Family-Sponsored | All Chargeability Areas Except Those Listed | CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |
| --- | --- | --- | --- | --- | --- |
| F1 | 22JAN21 | 22JAN21 | 22JAN21 | 22SEP08 | 01NOV13 |
| F2A | 22NOV26 | 22NOV26 | 22NOV26 | 22MAY26 | 22NOV26 |
| F2B | 22AUG20 | 22AUG20 | 22AUG20 | 15MAY10 | 01OCT13 |
| F3 | 22OCT15 | 22OCT15 | 22OCT15 | 15JUL02 | 01AUG06 |
| F4 | 22OCT12 | 22OCT12 | 15FEB07 | 22APR01 | 15MAY09 |
"""

DF_FAMILY = """# Visa Bulletin

## B. Dates for Filing Family-Sponsored Visa Applications

| Family-Sponsored | All Chargeability Areas Except Those Listed | CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |
| --- | --- | --- | --- | --- | --- |
| F1 | 01FEB21 | 01FEB21 | 01FEB21 | 01DEC08 | 22APR15 |
| F2A | C | C | C | C | C |
| F2B | 01SEP20 | 01SEP20 | 01SEP20 | 22MAR11 | 01OCT14 |
| F3 | 01NOV15 | 01NOV15 | 01NOV15 | 01DEC02 | 22OCT06 |
| F4 | 01NOV12 | 01NOV12 | 15AUG07 | 30APR01 | 15NOV09 |
"""

FAD_EMPLOYMENT = """# Visa Bulletin

## A. Final Action Dates for Employment-Based Preference Cases

| Employment-Based | All Chargeability Areas Except Those Listed | CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |
| --- | --- | --- | --- | --- | --- |
| 1st | C | 01AUG23 | 01FEB23 | C | C |
| 2nd | 01APR25 | 01OCT21 | 01NOV13 | 01APR25 | 01APR25 |
| 3rd | 15JUN24 | 22JAN22 | 22JAN14 | 15JUN24 | 15AUG23 |
| Other Workers | 01JUN22 | 01OCT19 | 22JAN14 | 01JUN22 | 01JAN22 |
| 4th/Religious Workers | 15DEC22 | 15DEC22 | 15DEC22 | 15DEC22 | 15DEC22 |
| 5th Unreserved | C | 01JAN17 | 01DEC23 | C | C |
"""


class TestProxyUrl(unittest.TestCase):
    def test_pdf_url_format(self):
        u = fb.pdf_url(2026, 12)
        self.assertEqual(u, "https://travel.state.gov/content/dam/visas/Bulletins"
                           "/visabulletin_December2026_vF.pdf")

    def test_proxy_url_encodes_target(self):
        target = "https://travel.state.gov/content/dam/visas/Bulletins/visabulletin_December2026_vF.pdf"
        u = fb.proxy_url(target)
        self.assertTrue(u.startswith(fb.PROXY_BASE))
        # The target URL should be URL-encoded (slashes become %2F).
        self.assertNotIn("travel.state.gov" in u and "://" in u.split("url=")[1],
                         [True])  # encoded, no raw :// after url=


class TestDate(unittest.TestCase):
    def test_two_digit_year(self):
        self.assertEqual(fb.date("22JAN21"), "2021-01-22")

    def test_one_digit_day(self):
        self.assertEqual(fb.date("1JUN22"), "2022-06-01")

    def test_current(self):
        self.assertEqual(fb.date("C"), "C")

    def test_unavailable(self):
        self.assertEqual(fb.date("U"), "U")

    def test_with_spaces(self):
        self.assertEqual(fb.date("01 AUG 23"), "2023-08-01")

    def test_with_star(self):
        self.assertEqual(fb.date("*22JAN21*"), "2021-01-22")

    def test_invalid(self):
        self.assertIsNone(fb.date("not a date"))
        self.assertIsNone(fb.date(""))

    def test_century_pivot(self):
        self.assertEqual(fb.date("01JAN99"), "1999-01-01")
        self.assertEqual(fb.date("01JAN21"), "2021-01-01")


class TestCategory(unittest.TestCase):
    def test_family_categories(self):
        self.assertEqual(fb.category("F1"), "F1")
        self.assertEqual(fb.category("F2A"), "F2A")
        self.assertEqual(fb.category("F2B"), "F2B")
        self.assertEqual(fb.category("F3"), "F3")
        self.assertEqual(fb.category("F4"), "F4")

    def test_employment_categories(self):
        self.assertEqual(fb.category("1st"), "EB1")
        self.assertEqual(fb.category("2nd"), "EB2")
        self.assertEqual(fb.category("3rd"), "EB3")
        self.assertEqual(fb.category("4th"), "EB4")
        self.assertEqual(fb.category("Other Workers"), "EB3 Other Workers")
        self.assertEqual(fb.category("Religious Workers"), "Religious Workers")
        self.assertEqual(fb.category("5th Unreserved"), "EB5 Unreserved")

    def test_eb5_set_asides(self):
        self.assertEqual(fb.category("EB5 Rural"), "EB5 Rural")
        self.assertEqual(fb.category("EB5 High Unemployment"), "EB5 High Unemployment")
        self.assertEqual(fb.category("EB5 Infrastructure"), "EB5 Infrastructure")

    def test_unrecognised(self):
        self.assertIsNone(fb.category("CHINA-mainland born"))
        self.assertIsNone(fb.category(""))


class TestParse(unittest.TestCase):
    def test_family_fad(self):
        rec, issues = fb.parse(FAD_FAMILY, "2026-12")
        self.assertEqual(issues, [])
        self.assertEqual(len(rec), 25)  # 5 categories x 5 areas
        types = {r["type"] for r in rec}
        self.assertEqual(types, {"FAD"})
        cats = {r["cat"] for r in rec}
        self.assertEqual(cats, {"F1", "F2A", "F2B", "F3", "F4"})
        f1 = [r for r in rec if r["cat"] == "F1"]
        self.assertEqual(f1[0], {"m": "2026-12", "type": "FAD", "cat": "F1",
                                 "area": "All other (incl. Nepal)",
                                 "date": "2021-01-22"})
        self.assertEqual(f1[4], {"m": "2026-12", "type": "FAD", "cat": "F1",
                                 "area": "Philippines",
                                 "date": "2013-11-01"})

    def test_family_df(self):
        rec, issues = fb.parse(DF_FAMILY, "2026-12")
        self.assertEqual(issues, [])
        self.assertEqual(len(rec), 25)
        types = {r["type"] for r in rec}
        self.assertEqual(types, {"DF"})
        f2a = [r for r in rec if r["cat"] == "F2A"]
        self.assertTrue(all(r["date"] == "C" for r in f2a))

    def test_employment_fad(self):
        rec, issues = fb.parse(FAD_EMPLOYMENT, "2026-12")
        self.assertEqual(issues, [])
        cats = {r["cat"] for r in rec}
        self.assertIn("EB1", cats)
        self.assertIn("EB3 Other Workers", cats)
        self.assertIn("Religious Workers", cats)
        self.assertIn("EB5 Unreserved", cats)
        eb1 = [r for r in rec if r["cat"] == "EB1"]
        self.assertEqual(len(eb1), 5)
        self.assertEqual(eb1[0]["date"], "C")
        self.assertEqual(eb1[1]["date"], "2023-08-01")  # China
        self.assertEqual(eb1[2]["date"], "2023-02-01")  # India

    def test_employment_and_family_both_charts(self):
        text = FAD_FAMILY + "\n" + DF_FAMILY
        rec, issues = fb.parse(text, "2026-12")
        self.assertEqual(issues, [])
        self.assertEqual(len(rec), 50)
        self.assertTrue(fb.has_both_charts(rec))

    def test_unknown_category_reported(self):
        text = """## A. Final Action Dates for Family-Sponsored Preference Class

| Family-Sponsored | All Chargeability Areas Except Those Listed | CHINA-mainland born | INDIA | MEXICO | PHILIPPINES |
| --- | --- | --- | --- | --- | --- |
| F1 | 22JAN21 | 22JAN21 | 22JAN21 | 22SEP08 | 01NOV13 |
| WEIRD | 22JAN21 | 22JAN21 | 22JAN21 | 22SEP08 | 01NOV13 |
"""
        rec, issues = fb.parse(text, "2026-12")
        self.assertEqual(len(rec), 5)  # only F1
        self.assertEqual(len(issues), 1)
        self.assertIn("WEIRD", issues[0])

    def test_no_chart_no_records(self):
        rec, issues = fb.parse("just some random text\nnothing useful", "2026-12")
        self.assertEqual(rec, [])
        self.assertEqual(issues, [])


class TestWriteJson(unittest.TestCase):
    def test_atomic_write(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "bulletins.json")
            fb.write_json(p, {"records": [], "meta": {}})
            with open(p) as f:
                self.assertEqual(json.load(f), {"records": [], "meta": {}})
            self.assertFalse(os.path.exists(p + ".tmp"))


if __name__ == "__main__":
    unittest.main()
