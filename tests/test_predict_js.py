"""Unit tests for src/predict.js — the prediction math behind the page.

The module is pure JavaScript, so it is exercised under node: a generated test
script requires the real file and asserts against both synthetic series (known
answers) and the committed dataset (sanity). Skipped when node is unavailable,
matching the static check in test_tracker_static.py.
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "src" / "predict.js"
DATA = ROOT / "data" / "family.json"
NODE = shutil.which("node")

HARNESS = r"""
const assert = require('assert');
const M = require(__MODULE__);
const rows = JSON.parse(require('fs').readFileSync(__DATA__, 'utf8'));
let checks = 0;
function ok(cond, msg) { assert.ok(cond, msg); checks++; }
function eq(a, b, msg) { assert.strictEqual(a, b, msg); checks++; }
function near(a, b, tol, msg) { assert.ok(Math.abs(a - b) <= tol, msg + ' (' + a + ' vs ' + b + ')'); checks++; }

/* ---- building blocks -------------------------------------------------- */
const syn = [
  { bulletin: '2024-01', status: 'date', date: '2020-01-01' },
  { bulletin: '2024-02', status: 'date', date: '2020-02-01' },   // +31 days
  { bulletin: '2024-03', status: 'current' },                    // no date: skipped
  { bulletin: '2024-04', status: 'date', date: '2020-04-01' }    // +60 days
];
eq(M.points(syn).length, 3, "current rows are skipped");
eq(M.points(syn)[2].bulletin, '2024-04', "points are sorted by bulletin");
assert.deepStrictEqual(M.moves(syn).map(m => m.days), [31, 60], "month-over-month moves");
checks++;
eq(M.mean([1, 2, 3]), 2, "mean");
eq(M.median([1, 2, 3, 4]), 2.5, "median (even length)");
eq(M.quantile([1, 2, 3, 4], 0.5), 2.5, "quantile interpolation");
eq(M.quantile([], 0.5), Infinity, "empty quantile is Infinity");
eq(M.monthsFor(100, 50), 2, "monthsFor rounds up");
eq(M.monthsFor(100, 0), Infinity, "monthsFor with zero pace");
eq(M.monthsFor(0, 50), 0, "monthsFor with no gap");

/* windowMean must average day counts (a regression: it once averaged objects) */
eq(M.windowMean([10, 30, 50], 2), 40, "windowMean takes the last n");

/* ---- paces ------------------------------------------------------------ */
const p = M.paces(syn);
eq(p.fast, 45.5, "fast pace = mean of recent moves");
eq(p.movesAll.length, 2, "paces exposes every move");
const f4 = rows.filter(r => r.category === 'F4' && r.country === 'ROW' && r.chart === 'final_action');
ok(p_n(f4) > 100, "F4 ROW series has real history");
function p_n(s) { return M.points(s).length; }
const pr = M.paces(f4);
ok(pr.fast > 0 && pr.base > 0 && pr.slow > 0, "real paces are positive numbers");
ok(pr.fast >= pr.slow, "fast pace is at least the slow pace");
eq(pr.movesAll.length, M.points(f4).length - 1, "one move per pair of bulletins");

/* linear series: +30 days of cutoff every bulletin */
function lbl(i) { const y = 2015 + Math.floor(i / 12), m = (i % 12) + 1; return y + '-' + (m < 10 ? '0' : '') + m; }
function iso(days) { return new Date(Date.UTC(2015, 0, 1) + days * 86400000).toISOString().slice(0, 10); }
const lin = [];
for (let i = 0; i < 80; i++) lin.push({ bulletin: lbl(i), status: 'date', date: iso(i * 30) });
near(M.regressionRate(lin, 24), 30, 1.5, "regression recovers a linear pace");
near(M.paces(lin).base, 30, 0.01, "base pace on a linear series");

/* ---- bootstrap -------------------------------------------------------- */
const mv = pr.movesAll.map(a => a.days);
const b1 = M.bootstrap(5000, mv, { iterations: 1000, seed: 7 });
const b2 = M.bootstrap(5000, mv, { iterations: 1000, seed: 7 });
eq(b1.p50, b2.p50, "bootstrap is deterministic for a given seed");
ok(b1.p10 <= b1.p50 && b1.p50 <= b1.p90, "percentiles are ordered");
ok(b1.within12 >= 0 && b1.within12 <= 1, "probabilities are in [0,1]");
eq(b1.poolSize, 24, "bootstrap defaults to the 24-move window");
eq(M.bootstrap(5000, mv, { iterations: 200, window: 0 }).poolSize, mv.length, "window:0 uses all moves");
eq(M.bootstrap(0, mv), null, "no gap means no distribution");
const flat = M.bootstrap(1000, Array(24).fill(0), { iterations: 100 });
eq(flat.neverProbability, 1, "a permanently flat cutoff never reaches the date");
ok(flat.p50 === Infinity, "flat history has no finite median");

/* ---- backtests -------------------------------------------------------- */
const hz = M.backtestHorizon(lin, { horizon: 12, window: 24 });
ok(hz.n > 0, "horizon backtest scores anchors");
near(hz.medianAbsErrorDays, 0, 0.5, "a perfectly linear series is predicted exactly");
eq(hz.within6Months, 1, "linear series is always within six months");
const bt = M.backtest(lin, { leadDays: 365, window: 24 });
ok(bt.n > 0, "reach-date backtest scores anchors");
eq(bt.medianAbsError, 0, "reach-date prediction on a linear series is exact");
const realHz = M.backtestHorizon(f4, { horizon: 12, window: 24, maxAnchors: 24 });
ok(realHz.n > 0, "real data produces scored anchors");
ok(realHz.medianAbsErrorDays > 0, "real data has non-zero error");
ok(realHz.rows.every(r => typeof r.errorDays === 'number' && Math.abs(r.errorDays) < 20000),
   "errors are reported in days, not milliseconds");

/* ---- fiscal year ------------------------------------------------------ */
const jan = M.fiscalInfo('2027-01');
eq(jan.fiscalYear, 2027, "January 2027 is FY2027");
eq(jan.monthInFy, 4, "January is the 4th month of the fiscal year");
ok(M.fiscalInfo('2026-10').isYearStart, "October starts a fiscal year");
ok(M.fiscalInfo('2027-09').isYearEnd, "September ends a fiscal year");
eq(M.nextBulletin('2026-12').bulletin, '2027-01', "December rolls into January");
eq(M.nextBulletin('2027-12').bulletin, '2028-01', "year rollover");
eq(M.nextBulletin('2026-12').bulletin, '2027-01', "next bulletin after 2026-12");
eq(M.nextBulletin('2026-12').publishedIn, '2026-12', "a bulletin is published in the preceding month");
eq(M.nextBulletin('2026-12').expectedFrom, '2026-12-08', "publication window start");
eq(M.nextBulletin('2026-12').expectedTo, '2026-12-15', "publication window end");
eq(M.nextBulletin('2027-01').publishedIn, '2027-01', "the February bulletin publishes in January");
const outl = M.fiscalOutlook(f4, '2026-12');
eq(outl.next.bulletin, '2027-01', "outlook follows the latest bulletin");
eq(outl.resetBulletin, '2027-10', "next reset is the October bulletin");
eq(outl.resetFy, 2028, "next reset opens FY2028");
ok(/fiscal year 2028/.test(outl.note), "note names the next reset");
ok(M.fiscalOutlook(f4, '2027-09').message !== null, "September gets an end-of-year warning");
ok(/reset/.test(M.fiscalOutlook(f4, '2027-09').message), "October gets a reset message");
const retro = M.retrogressionByMonth(f4);
eq(retro.total, M.moves(f4).length, "retrogression scan covers every move");

/* ---- reverse planner -------------------------------------------------- */
const day = M.DAY;
const target24 = 24 * 30.44 * day;
const easy = M.requiredPace(1000, 0, target24, mv);
eq(easy.months, 24, "planner measures the window in months");
near(easy.neededPerMonth, 1000 / 24, 0.01, "planner pace = gap / months");
eq(easy.verdict, 'plausible', "a pace inside the best 12 months is plausible");
const hard = M.requiredPace(100000, 0, target24, mv);
ok(hard.verdict === 'unlikely' || hard.verdict === 'stretch', "an extreme deadline is not plausible");
eq(M.requiredPace(0, 0, target24, mv).verdict, 'already-current', "current dates need no pace");

console.log('predict.js: ' + checks + ' assertions passed');
"""


@unittest.skipUnless(NODE, "node not available")
class TestPredictJS(unittest.TestCase):
    def test_predict_math(self):
        script = (
            HARNESS
            .replace("__MODULE__", json.dumps(str(MODULE)))
            .replace("__DATA__", json.dumps(str(DATA)))
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
            fh.write(script)
            path = fh.name
        result = subprocess.run([NODE, path], capture_output=True, text=True)
        self.assertEqual(
            result.returncode, 0,
            f"predict.js assertions failed:\n{result.stdout}\n{result.stderr}",
        )
        self.assertIn("assertions passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
