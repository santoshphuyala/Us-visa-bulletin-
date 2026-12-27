"""Unit tests for src/case.js — stage detection, deadlines, diffing, receipts.

Run under node against the real module; skipped when node is unavailable.
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "src" / "case.js"
NODE = shutil.which("node")

HARNESS = r"""
const assert = require('assert');
const K = require(__MODULE__);
let checks = 0;
function eq(a, b, msg) { assert.strictEqual(a, b, msg); checks++; }
function ok(c, msg) { assert.ok(c, msg); checks++; }
function deep(a, b, msg) { assert.deepStrictEqual(a, b, msg); checks++; }

const DAY = 86400000;
const NOW = Date.UTC(2026, 11, 27);
const DICT = {
  IAF: { cat: 'receipt' }, IAA: { cat: 'receipt' },
  FN: { cat: 'checks' }, FNB: { cat: 'biometrics' }, FJ: { cat: 'interview' },
  DA: { cat: 'approved' }, EA: { cat: 'denied' }, CA: { cat: 'card' }
};

/* ---- stage machine ---------------------------------------------------- */
eq(K.STAGES.length, 7, "seven rail stages");
const caseA = {
  receiptNumber: 'IOE0912345678', formType: 'I-130',
  submissionTimestamp: '2024-03-15T14:20:00Z',
  events: [
    { eventCode: 'IAF', eventTimestamp: '2024-03-15T14:20:00Z' },
    { eventCode: 'FNB', eventTimestamp: '2024-06-10T00:00:00Z' }
  ]
};
const st = K.detectStage(caseA, DICT, NOW);
eq(st.key, 'biometrics', "latest mapped event wins");
eq(st.index, 2, "biometrics is rail index 2");
eq(st.daysInStage, Math.round((NOW - Date.UTC(2024, 5, 10)) / DAY), "days in stage");
eq(st.evidenceCode, 'FNB', "triggering event is reported");

ok(K.detectStage({ events: [{ eventCode: 'IAF', eventTimestamp: '2024-01-01T00:00:00Z' }] }, DICT, NOW).key === 'receipt',
   "receipt event maps to the receipt stage");
eq(K.detectStage({ submissionTimestamp: '2025-05-05T00:00:00Z' }, DICT, NOW).key, 'filed',
   "no events falls back to the filed date");
eq(K.detectStage({}, DICT, NOW).key, null, "nothing to infer from");
eq(K.detectStage({ events: [{ eventCode: 'ZZZ', eventTimestamp: '2025-01-01T00:00:00Z' }] }, DICT, NOW).key, 'filed',
   "unmapped codes still fall back to the filed date");

const approved = { events: [
  { eventCode: 'DA', eventTimestamp: '2025-01-01T00:00:00Z' },
  { eventCode: 'FN', eventTimestamp: '2026-01-01T00:00:00Z' }   // newer, but a decision wins
] };
const stA = K.detectStage(approved, DICT, NOW);
eq(stA.key, 'decision', "a decision is not overwritten by a newer check event");
ok(stA.approved, "approved flag");
const carded = { events: [
  { eventCode: 'DA', eventTimestamp: '2025-01-01T00:00:00Z' },
  { eventCode: 'CA', eventTimestamp: '2025-03-01T00:00:00Z' }
] };
eq(K.detectStage(carded, DICT, NOW).key, 'card', "card production is the furthest stage");
eq(K.detectStage({ events: [{ eventCode: 'EA', eventTimestamp: '2025-01-01T00:00:00Z' }] }, DICT, NOW).key, 'decision',
   "denial lands on the decision stage");

const rail = K.stageRail(caseA, DICT, NOW);
eq(rail.length, 7, "rail has one step per stage");
eq(rail.filter(r => r.done).length, 2, "earlier steps are done");
eq(rail.filter(r => r.current).length, 1, "exactly one current step");
eq(rail[2].current, true, "current step is the detected stage");

/* ---- deadlines -------------------------------------------------------- */
const withNotices = {
  notices: [
    { actionType: 'Request for Evidence', generationDate: '2026-11-20T00:00:00Z' },
    { actionType: 'Interview Notice', generationDate: '2026-12-01T00:00:00Z',
      appointmentDateTime: '2027-01-14T15:00:00Z' }
  ]
};
const dl = K.deadlines(withNotices, NOW);
eq(dl.length, 2, "one deadline per notice kind");
eq(dl[0].kind, 'appointment', "soonest deadline first");
eq(dl[0].daysLeft, 19, "appointment countdown");
ok(dl[0].urgent, "an appointment within 30 days is urgent");
const rfe = dl.filter(d => d.kind === 'rfe')[0];
eq(rfe.heuristic, true, "RFE deadline is marked as a heuristic");
eq(rfe.daysLeft, 50, "RFE window is 87 days from the notice");

/* an explicit due date beats the 87-day rule, and duplicates collapse */
const explicit = {
  notices: [{ actionType: 'Request for Evidence', generationDate: '2026-11-20T00:00:00Z' }],
  evidenceRequests: [{ requestType: 'Initial Evidence', dueDate: '2027-02-15T00:00:00Z' }]
};
const dl2 = K.deadlines(explicit, NOW);
eq(dl2.length, 1, "the same deadline is not listed twice");
eq(dl2[0].heuristic, false, "the explicit date wins");
eq(K.deadlines({}, NOW).length, 0, "no notices means no deadlines");
const overdue = K.deadlines({ notices: [{ actionType: 'Request for Evidence', generationDate: '2026-01-01T00:00:00Z' }] }, NOW)[0];
ok(overdue.overdue, "past deadlines are flagged overdue");
ok(!overdue.urgent, "overdue deadlines are not also urgent");

/* ---- snapshot diff ---------------------------------------------------- */
const before = {
  receiptNumber: 'IOE0912345678', actionRequired: false,
  events: [{ eventCode: 'IAF', eventTimestamp: '2024-03-15T14:20:00Z' }]
};
const after = JSON.parse(JSON.stringify(before));
after.events.push({ eventCode: 'FJ', eventTimestamp: '2026-12-20T00:00:00Z' });
const diff = K.diffSnapshots(before, after, DICT);
eq(diff.newEvents.length, 1, "new event detected");
ok(diff.stageChanged, "stage change detected");
eq(diff.stageFrom.key, 'receipt', "previous stage");
eq(diff.stageTo.key, 'interview', "new stage");
ok(diff.hasChanges, "changes are reported");
ok(!K.diffSnapshots(before, before, DICT).hasChanges, "an identical paste is not a change");
const removed = K.diffSnapshots(after, before, DICT);
eq(removed.removedEvents.length, 1, "disappearing events are reported");
eq(K.diffSnapshots({}, after, DICT).newEvents.length, 2, "first save diffs every event from empty");

/* ---- summaries / dashboard ------------------------------------------- */
const sum = K.summary({ receiptNumber: 'IOE0912345678', formType: 'I-130',
  submissionTimestamp: '2024-03-15T14:20:00Z', actionRequired: true,
  events: [{ eventCode: 'FNB', eventTimestamp: '2024-06-10T00:00:00Z' }] }, DICT, NOW);
eq(sum.receipt, 'IOE0912345678', "summary carries the receipt");
eq(sum.stageKey, 'biometrics', "summary carries the stage");
eq(sum.daysIdle, Math.round((NOW - Date.UTC(2024, 5, 10)) / DAY), "idle days since newest event");
ok(sum.needsAttention, "action-required cases need attention");
ok(!K.summary({ events: [{ eventCode: 'IAF', eventTimestamp: '2026-12-20T00:00:00Z' }] }, DICT, NOW).needsAttention,
   "a fresh quiet case is not flagged");
const stale = K.summary({ events: [{ eventCode: 'FNB', eventTimestamp: '2025-01-01T00:00:00Z' }] }, DICT, NOW);
ok(stale.needsAttention, "180+ days in a stage is worth flagging");

/* ---- receipts --------------------------------------------------------- */
eq(K.maskReceipt('IOE0912345678'), 'IOE09•••••78', "masking keeps a recognisable prefix/suffix");
eq(K.maskReceipt(''), '', "empty receipt masks to nothing");
ok(K.validateReceipt('IOE0912345678').valid, "valid receipt passes");
ok(K.validateReceipt('ioe 0912345678').valid, "case and spaces are normalised");
eq(K.validateReceipt('').reason, 'empty', "empty is reported as empty");
ok(!K.validateReceipt('IOE123').valid, "too-short receipt fails");
ok(!K.validateReceipt('XYZ1234567890').valid, "unknown prefix fails");

/* ---- the sample case in the page stays analysable --------------------- */
const tpl = require('fs').readFileSync(__TEMPLATE__, 'utf8');
ok(tpl.indexOf("receiptNumber:'IOE0912345678'") >= 0, "sample case is still present");

console.log('case.js: ' + checks + ' assertions passed');
"""


@unittest.skipUnless(NODE, "node not available")
class TestCaseJS(unittest.TestCase):
    def test_case_logic(self):
        script = (
            HARNESS
            .replace("__MODULE__", json.dumps(str(MODULE)))
            .replace("__TEMPLATE__", json.dumps(str(ROOT / "src" / "app_template.html")))
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
            fh.write(script)
            path = fh.name
        result = subprocess.run([NODE, path], capture_output=True, text=True)
        self.assertEqual(
            result.returncode, 0,
            f"case.js assertions failed:\n{result.stdout}\n{result.stderr}",
        )
        self.assertIn("assertions passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
