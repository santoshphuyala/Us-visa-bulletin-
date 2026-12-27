"""End-to-end smoke test of the built page in a headless DOM (jsdom).

The static tests prove the file is well formed and that every inline script
*parses*; this one proves the wiring actually runs: the predictor renders, a
priority date produces bands/progress/backtest output, the sample case is
analysed, saving populates the dashboard and a changed paste produces a diff.

jsdom is a dev-only dependency and is not installed by CI, so the test skips
unless `require('jsdom')` resolves (a local `npm i jsdom` is enough).
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"
NODE = shutil.which("node")


def _jsdom_available() -> bool:
    if not NODE:
        return False
    probe = "require.resolve('jsdom');"
    result = subprocess.run([NODE, "-e", probe], capture_output=True, text=True, cwd=ROOT)
    return result.returncode == 0


SMOKE = r"""
const { JSDOM, VirtualConsole } = require('jsdom');
const fs = require('fs');
const path = process.argv[2];
const problems = [];
const vc = new VirtualConsole();
/* jsdom does not implement window.scrollTo; ignore that, fail on anything else */
const record = (kind) => (...args) => {
  const msg = args.map(a => (a && a.message) || String(a)).join(' ');
  if (!/Not implemented/.test(msg)) problems.push(kind + ': ' + msg);
};
vc.on('jsdomError', record('jsdomError'));
vc.on('error', record('console.error'));

const dom = new JSDOM(fs.readFileSync(path, 'utf8'), {
  runScripts: 'dangerously', url: 'http://localhost/', virtualConsole: vc, pretendToBeVisual: true
});
const w = dom.window, d = w.document;
const $ = (id) => d.getElementById(id);
const checks = [];
function expect(name, cond) { checks.push([name, !!cond]); }

expect('no load errors', problems.length === 0);
expect('latest bulletin badge', /January 2027/.test($('badgeBulletin').textContent));
expect('F4 default', d.querySelector('[data-cat="F4"]').classList.contains('active'));
expect('ROW default', $('countrySel').value === 'ROW');
expect('stat cards', $('statCards').children.length === 4);
expect('backtest rendered', /Median error/.test($('backtestPanel').textContent));
expect('chart drawn', /<svg/.test($('chartBox').innerHTML));

const prio = $('prioDate');
prio.value = '2015-06-15';
prio.dispatchEvent(new w.Event('change'));
expect('progress ribbon', /Where you stand/.test($('progressRibbon').textContent));
expect('next bulletin window', /Next bulletin/.test($('progressRibbon').textContent));
expect('overall ETA', /One overall estimate/.test($('etaPanel').textContent));
expect('probability bands', /Median \(P50\)/.test($('bandPanel').textContent));
expect('band in chart', /rgba\(14,124,123,\.16\)/.test($('chartBox').innerHTML));
expect('scenarios', d.querySelectorAll('#predTableWrap tbody tr').length === 4);

$('targetDate').value = '2032-01-01';
$('targetDate').dispatchEvent(new w.Event('change'));
expect('reverse planner', /You would need/.test($('plannerResult').textContent));

$('sampleBtn').click();
expect('case visible', !$('caseResult').classList.contains('hidden'));
expect('stage rail', d.querySelectorAll('#caseStage .step').length === 7);
expect('interview stage', /Interview/.test($('caseStage').textContent));
expect('deadlines', /due in/.test($('caseDeadlines').textContent));

$('saveCaseBtn').click();
expect('dashboard row', d.querySelectorAll('#caseDashboard tbody tr').length === 1);
expect('receipt masked', /•••••/.test($('caseDashboard').textContent));

const changed = JSON.parse($('jsonInput').value);
changed.events.push({ eventCode: 'DA', eventTimestamp: '2026-12-24T00:00:00Z', createdAtTimestamp: '2026-12-24T00:00:00Z' });
$('jsonInput').value = JSON.stringify(changed);
$('parseBtn').click();
expect('diff callout', /change/.test($('caseDiff').textContent));
expect('stage advanced', /Decision/.test($('caseStage').textContent));
expect('no runtime errors', problems.length === 0);

const failed = checks.filter(([, ok]) => !ok).map(([n]) => n);
console.log('page smoke: ' + (checks.length - failed.length) + '/' + checks.length + ' checks passed');
if (failed.length) {
  console.log('failed: ' + failed.join(', '));
  console.log('errors: ' + problems.join(' | '));
  process.exit(1);
}
"""


@unittest.skipUnless(_jsdom_available(), "jsdom not installed (dev-only dependency)")
class TestPageSmoke(unittest.TestCase):
    def test_built_page_runs(self):
        with self.subTest("index.html"):
            import tempfile
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
                fh.write(SMOKE)
                path = fh.name
            result = subprocess.run([NODE, path, str(INDEX)], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
            self.assertIn("checks passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
