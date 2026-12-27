"""Static checks for the tracker page (index.html).

These exist because the inline <script> previously shipped with
syntax errors that killed the whole page and no test caught it.
"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"
MIRROR = ROOT / "visa_bulletin_tracker.html"


def _script(html):
    blocks = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert blocks, "no inline script block found"
    return blocks[-1]


def _function_segment(html, name):
    start = html.index(f"function {name}")
    nxt = html.find("\nfunction ", start + 1)
    return html[start:nxt if nxt != -1 else len(html)]


class TestTrackerStatic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX.read_text(encoding="utf-8")

    def test_duplicate_pages_are_identical(self):
        self.assertEqual(INDEX.read_bytes(), MIRROR.read_bytes(),
                         "index.html and visa_bulletin_tracker.html must not drift apart")

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_inline_script_parses_under_node(self):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as f:
            f.write(_script(self.html))
            path = f.name
        try:
            result = subprocess.run(["node", "--check", path],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0,
                             f"tracker script failed node --check:\n{result.stderr}")
        finally:
            Path(path).unlink(missing_ok=True)

    def test_no_undefined_catch_handler_call(self):
        self.assertNotIn("catch(e){t(", self.html)

    def test_forecast_filters_by_area(self):
        segment = _function_segment(self.html, "renderForecast")
        self.assertIn("r.area===S.set.area", segment)

    def test_category_table_filters_by_selected_category(self):
        segment = _function_segment(self.html, "renderCatTable")
        self.assertIn("r.cat===S.set.cat", segment)


if __name__ == "__main__":
    unittest.main()
