"""Static + data checks for the rewritten tracker (index.html).

The app is a single self-contained HTML file: the Visa Bulletin family
dataset (data/family.json) and the NIEM event-code dictionary
(src/eventcodes.js) are embedded by build.py. These tests pin the
invariants CI depends on:
  * build placeholders are replaced, and the committed build is current
  * defaults are F4 + ROW (Nepal) + Final Action
  * embedded data == data/family.json, family categories/countries only
  * no external assets (the page must work offline / from file://)
  * every inline <script> parses under node when available
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"
TEMPLATE = ROOT / "src" / "app_template.html"
FAMILY_JSON = ROOT / "data" / "family.json"

FAMILY_CATS = {"F1", "F2A", "F2B", "F3", "F4"}
COUNTRIES = {"ROW", "IN", "CN", "MX", "PH"}
CHARTS = {"final_action", "dates_for_filing"}
ROW_FIELDS = {"bulletin", "chart", "category", "country", "status", "date"}


def _embedded(html, marker):
    """Decode the JS value assigned after `marker` (e.g. 'window.VB_DATA = ')."""
    start = html.index(marker) + len(marker)
    while html[start] in " \t\r\n":
        start += 1
    value, _end = json.JSONDecoder().raw_decode(html, start)
    return value


class TestTrackerStatic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX.read_text(encoding="utf-8")
        cls.template = TEMPLATE.read_text(encoding="utf-8")
        cls.family_file = json.loads(FAMILY_JSON.read_text(encoding="utf-8"))
        cls.vb_data = _embedded(cls.html, "window.VB_DATA = ")

    # -- build integrity -------------------------------------------------
    def test_template_has_each_placeholder_once(self):
        for marker in ("__VB_DATA__", "__EVENT_CODES__", "__PREDICT_JS__", "__CASE_JS__"):
            self.assertEqual(self.template.count(marker), 1, f"{marker} must appear once")

    def test_logic_modules_are_embedded(self):
        self.assertIn("var VBMath = (function", self.html)
        self.assertIn("var CaseKit = (function", self.html)
        self.assertIn("PR.bootstrap(", self.html)
        self.assertIn("CK.diffSnapshots(", self.html)

    # -- document structure (regression: a duplicated tail shipped once) ---
    def test_document_closes_exactly_once(self):
        for name, text in (("index.html", self.html), ("template", self.template)):
            self.assertEqual(text.count("</html>"), 1, f"{name} closes </html> more than once")
            self.assertEqual(text.count("<html"), 1, f"{name} opens <html> more than once")
            self.assertEqual(text.count("</body>"), 1, f"{name} closes </body> more than once")

    def test_nothing_after_the_document(self):
        for name, text in (("index.html", self.html), ("template", self.template)):
            tail = text[text.rindex("</html>") + len("</html>"):]
            self.assertEqual(tail.strip(), "", f"{name} has content after </html>: {tail[:80]!r}")
        # every </script> must belong to an opened <script> (no stray closers)
        self.assertEqual(self.html.count("<script"), self.html.count("</script>"),
                         "unbalanced <script> tags in index.html")

    def test_new_feature_hooks_present(self):
        for element_id in (
            "progressRibbon", "etaPanel", "bandPanel", "plannerResult",
            "backtestPanel", "targetDate", "caseStage", "caseDiff",
            "caseDeadlines", "caseDashboard", "exportCasesBtn", "maskToggle",
        ):
            self.assertIn(f'id="{element_id}"', self.template, f"missing #{element_id}")

    def test_placeholders_replaced_in_build(self):
        self.assertNotIn("__VB_DATA__", self.html)
        self.assertNotIn("__EVENT_CODES__", self.html)

    def test_committed_build_is_current(self):
        before = INDEX.read_bytes()
        subprocess.run(
            [sys.executable, str(ROOT / "build.py")],
            check=True, capture_output=True, text=True, cwd=ROOT,
        )
        after = INDEX.read_bytes()
        self.assertEqual(
            before, after,
            "index.html is stale — run `python3 build.py` (or update_data.py) "
            "and commit the rebuilt index.html",
        )

    def test_event_code_dictionary_embedded(self):
        # JS object literal (unquoted keys), so regex-check key definitions.
        self.assertRegex(self.html, r"\bIAF\s*:")  # receipt
        self.assertRegex(self.html, r"\bDA\s*:")   # approved

    # -- requirements: F4 default, Nepal = ROW, all cats searchable -----
    def test_defaults_are_f4_row_final_action(self):
        tpl = self.template
        self.assertIn('data-cat="F4"', tpl)
        self.assertIn("||'F4'", tpl)  # state.cat fallback
        self.assertIn('<option value="ROW" selected>', tpl)
        self.assertIn('<option value="final_action" selected>', tpl)

    def test_all_family_categories_present_in_ui(self):
        for cat in sorted(FAMILY_CATS):
            self.assertIn(f'data-cat="{cat}"', self.template)

    # -- embedded data ----------------------------------------------------
    def test_embedded_data_matches_family_json(self):
        self.assertEqual(self.vb_data, self.family_file)

    def test_data_is_family_only_and_well_formed(self):
        self.assertGreaterEqual(len(self.vb_data), 6000)
        for row in self.vb_data:
            self.assertEqual(set(row), ROW_FIELDS)
            self.assertIn(row["category"], FAMILY_CATS)
            self.assertIn(row["country"], COUNTRIES)
            self.assertIn(row["chart"], CHARTS)
            self.assertIn(row["status"], {"date", "current"})

    def test_history_covers_latest_bulletin(self):
        latest = max(row["bulletin"] for row in self.vb_data)
        self.assertGreaterEqual(latest, "2027-01")
        f4_row_fa = [
            r for r in self.vb_data
            if r["category"] == "F4" and r["country"] == "ROW"
            and r["chart"] == "final_action"
        ]
        self.assertTrue(f4_row_fa)
        self.assertEqual(f4_row_fa[-1]["bulletin"], latest)

    # -- self-containment ---------------------------------------------------
    def test_no_external_assets(self):
        external = re.findall(
            r'<(?:script|link|img)[^>]+(?:src|href)\s*=\s*"https?://', self.html
        )
        self.assertEqual(external, [])

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_inline_scripts_parse_under_node(self):
        blocks = re.findall(r"<script>(.*?)</script>", self.html, re.S)
        self.assertTrue(blocks)
        for i, block in enumerate(blocks):
            with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False, encoding="utf-8"
            ) as fh:
                fh.write(block)
                path = fh.name
            result = subprocess.run(
                ["node", "--check", path], capture_output=True, text=True
            )
            self.assertEqual(
                result.returncode, 0,
                f"script block {i} failed node --check:\n{result.stderr}",
            )


if __name__ == "__main__":
    unittest.main()
