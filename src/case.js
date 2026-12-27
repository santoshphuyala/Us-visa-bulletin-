/* Case-status analysis for the USCIS tracker.
 *
 * Pure functions only (no DOM, no storage) so the stage machine, deadline
 * heuristics and snapshot diffing can be unit-tested under node
 * (tests/test_case_js.py) and reused unchanged by the page.
 *
 * `dict` is the NIEM event-code dictionary (window.EVENT_CODES): each entry is
 * {name, desc, cat} where cat is one of
 *   receipt | checks | biometrics | interview | approved | denied | card |
 *   hold | transfer | rfe | default
 * Passing it in keeps this module independent of globals.
 */
var CaseKit = (function () {
  'use strict';

  var DAY = 86400000;

  var STAGES = [
    { key: 'filed', label: 'Filed', short: 'Filed' },
    { key: 'receipt', label: 'Receipt issued', short: 'Receipt' },
    { key: 'biometrics', label: 'Biometrics', short: 'Biometrics' },
    { key: 'checks', label: 'Background checks', short: 'Checks' },
    { key: 'interview', label: 'Interview', short: 'Interview' },
    { key: 'decision', label: 'Decision', short: 'Decision' },
    { key: 'card', label: 'Card / final notice', short: 'Card' }
  ];

  /* Which rail step each event category belongs to. */
  var CAT_STAGE = {
    filed: 0, receipt: 1, biometrics: 2,
    checks: 3, rfe: 3, hold: 3, transfer: 3,
    interview: 4,
    approved: 5, denied: 5,
    card: 6,
    default: -1
  };

  var APPROVED_CODES = ['DA', 'DH', 'IEA', 'IEE', 'IEC', 'H008', 'SA'];
  var DENIED_CODES = ['EA', 'IFA'];

  /* USCIS receipt-number prefixes (first 3 letters) in current use. */
  var RECEIPT_PREFIXES = ['IOE', 'MSC', 'NBC', 'SRC', 'LIN', 'EAC', 'WAC', 'YSC',
    'ESC', 'VSC', 'CSC', 'TSC', 'NSC', 'PSC'];

  function upper(s) { return String(s == null ? '' : s).toUpperCase(); }

  function epoch(s) {
    if (!s) return NaN;
    if (typeof s === 'number') return s;
    var str = String(s);
    var d = new Date(str.length <= 10 ? str + 'T12:00:00Z' : str);
    return isNaN(d.getTime()) ? NaN : d.getTime();
  }

  function eventTime(ev) {
    return epoch(ev && (ev.createdAtTimestamp || ev.eventTimestamp || ev.eventDateTime));
  }

  function catOf(code, dict) {
    code = upper(code);
    if (APPROVED_CODES.indexOf(code) >= 0) return 'approved';
    if (DENIED_CODES.indexOf(code) >= 0) return 'denied';
    var entry = dict && dict[code];
    if (entry && entry.cat) return entry.cat;
    return 'default';
  }

  /* Dated events, newest first. */
  function timeline(d) {
    var out = [];
    ((d && d.events) || []).forEach(function (ev) {
      var t = eventTime(ev);
      if (!isFinite(t)) return;
      out.push({ code: upper(ev.eventCode), epoch: t, cat: null });
    });
    out.sort(function (a, b) { return b.epoch - a.epoch; });
    return out;
  }

  function submissionEpoch(d) {
    if (!d) return NaN;
    var direct = epoch(d.submissionTimestamp || d.submissionDate);
    if (isFinite(direct)) return direct;
    var evs = (d.events || []).map(eventTime).filter(isFinite);
    return evs.length ? Math.min.apply(null, evs) : NaN;
  }

  /* Current stage = rail step of the most recent dated event that maps to one,
     with an approved/denied/card event always winning (a case that was approved
     is decided even if a stale "checks" event is timestamped later). */
  function detectStage(d, dict, nowEpoch) {
    var now = isFinite(nowEpoch) ? nowEpoch : Date.now();
    var evs = timeline(d);
    var codes = ((d && d.events) || []).map(function (e) { return upper(e.eventCode); });
    var hasApproved = codes.some(function (c) { return APPROVED_CODES.indexOf(c) >= 0 || catOf(c, dict) === 'approved'; });
    var hasDenied = codes.some(function (c) { return DENIED_CODES.indexOf(c) >= 0; });
    var hasCard = codes.some(function (c) { return catOf(c, dict) === 'card'; });

    var idx = -1, since = NaN, code = null, cat = null;
    if (hasCard) {
      idx = 6;
    } else if (hasApproved || hasDenied || (d && d.closed === true)) {
      idx = 5;
    }
    for (var i = 0; i < evs.length; i++) {
      var c = catOf(evs[i].code, dict);
      var mapped = CAT_STAGE[c];
      if (mapped === undefined || mapped < 0) continue;
      if (idx >= 0 && mapped < idx) continue;   // don't regress past a decision/card
      if (idx < 0) idx = mapped;
      since = evs[i].epoch; code = evs[i].code; cat = c;
      break;
    }
    if (idx < 0) {
      // No recognised events: fall back to the filed date, if any.
      var sub = submissionEpoch(d);
      if (isFinite(sub)) { idx = 0; since = sub; code = 'SUBMIT'; cat = 'filed'; }
    }
    if (!isFinite(since)) since = NaN;
    var stage = idx >= 0 ? STAGES[idx] : null;
    return {
      key: stage ? stage.key : null,
      label: stage ? stage.label : 'Unknown',
      index: idx,
      sinceEpoch: since,
      daysInStage: isFinite(since) ? Math.max(0, Math.round((now - since) / DAY)) : null,
      evidenceCode: code,
      cat: cat,
      approved: hasApproved,
      denied: hasDenied
    };
  }

  /* Rail for the progress bar: every step up to `index` is done. */
  function stageRail(d, dict, nowEpoch) {
    var st = detectStage(d, dict, nowEpoch);
    return STAGES.map(function (s, i) {
      return {
        key: s.key,
        label: s.label,
        short: s.short,
        done: st.index >= 0 && i < st.index,
        current: i === st.index
      };
    });
  }

  /* Deadlines derived from notices and evidence requests.
     Heuristics (documented in the UI): an RFE notice gives 87 days to respond,
     a Notice of Intent to Deny/Revoke gives 30. Explicit due dates in the JSON
     always win. */
  function deadlines(d, nowEpoch) {
    var now = isFinite(nowEpoch) ? nowEpoch : Date.now();
    var out = [];

    function push(item) {
      item.daysLeft = Math.ceil((item.dueEpoch - now) / DAY);
      item.overdue = item.daysLeft < 0;
      item.urgent = item.daysLeft >= 0 && item.daysLeft <= 30;
      out.push(item);
    }

    ((d && d.notices) || []).forEach(function (n) {
      var type = upper(n && n.actionType);
      var gen = epoch(n && n.generationDate);
      if (n && n.appointmentDateTime) {
        var appt = epoch(n.appointmentDateTime);
        if (isFinite(appt)) {
          push({
            kind: 'appointment',
            label: 'Appointment / interview',
            dueEpoch: appt,
            source: type || 'Notice',
            heuristic: false
          });
        }
      }
      if (isFinite(gen) && /EVIDENCE|RFE/.test(type)) {
        push({
          kind: 'rfe',
          label: 'RFE response due (87 days)',
          dueEpoch: gen + 87 * DAY,
          source: type,
          heuristic: true
        });
      }
      if (isFinite(gen) && /INTENT TO DENY|INTENT TO REVOKE|NOID/.test(type)) {
        push({
          kind: 'noi',
          label: 'Response to intent notice due (30 days)',
          dueEpoch: gen + 30 * DAY,
          source: type,
          heuristic: true
        });
      }
    });

    ((d && d.evidenceRequests) || []).forEach(function (r) {
      var raw = r && (r.dueDate || r.responseDeadline || r.deadline || r.dueTimestamp);
      var due = epoch(raw);
      if (!isFinite(due)) return;
      push({
        kind: 'rfe',
        label: 'Evidence response due',
        dueEpoch: due,
        source: upper(r.requestType || r.type) || 'Evidence request',
        heuristic: false
      });
    });

    /* The same deadline can arrive twice — once as a standard-window heuristic
       from a notice and once as an explicit due date. Keep the explicit one. */
    var buckets = {}, deduped = [];
    out.forEach(function (x) {
      var key = x.kind + '|' + Math.round(x.dueEpoch / (7 * DAY));
      var existing = buckets[key];
      if (!existing) { buckets[key] = x; deduped.push(x); return; }
      if (existing.heuristic && !x.heuristic) {
        deduped[deduped.indexOf(existing)] = x;
        buckets[key] = x;
      }
    });

    deduped.sort(function (a, b) { return a.dueEpoch - b.dueEpoch; });
    return deduped;
  }

  function eventKey(ev) {
    return upper(ev && ev.eventCode) + '@' + (eventTime(ev) || 0);
  }

  function noticeKey(n) {
    return upper(n && n.actionType) + '@' + (epoch(n && n.generationDate) || 0) +
      '#' + upper(n && n.letterId);
  }

  /* Compare a stored snapshot with a freshly pasted case. */
  function diffSnapshots(prev, next, dict) {
    prev = prev || {};
    next = next || {};
    var prevKeys = {}, nextKeys = {};
    ((prev.events) || []).forEach(function (e) { prevKeys[eventKey(e)] = e; });
    ((next.events) || []).forEach(function (e) { nextKeys[eventKey(e)] = e; });

    var newEvents = [], removedEvents = [];
    Object.keys(nextKeys).forEach(function (k) { if (!prevKeys[k]) newEvents.push(nextKeys[k]); });
    Object.keys(prevKeys).forEach(function (k) { if (!nextKeys[k]) removedEvents.push(prevKeys[k]); });

    var pn = {}, nn = {};
    ((prev.notices) || []).forEach(function (n) { pn[noticeKey(n)] = n; });
    ((next.notices) || []).forEach(function (n) { nn[noticeKey(n)] = n; });
    var newNotices = [];
    Object.keys(nn).forEach(function (k) { if (!pn[k]) newNotices.push(nn[k]); });

    var prevStage = detectStage(prev, dict);
    var nextStage = detectStage(next, dict);
    var closedChanged = (prev.closed === true) !== (next.closed === true);
    var actionChanged = (prev.actionRequired === true) !== (next.actionRequired === true);

    return {
      newEvents: newEvents.sort(function (a, b) { return eventTime(a) - eventTime(b); }),
      removedEvents: removedEvents,
      newNotices: newNotices,
      confidenceChanged: (!!prev.ackedByAdjudicatorAndCms) !== (!!next.ackedByAdjudicatorAndCms),
      closedChanged: closedChanged,
      actionRequiredChanged: actionChanged,
      stageFrom: prevStage,
      stageTo: nextStage,
      stageChanged: prevStage.key !== nextStage.key,
      hasChanges: newEvents.length > 0 || removedEvents.length > 0 || newNotices.length > 0 ||
        closedChanged || actionChanged || prevStage.key !== nextStage.key
    };
  }

  /* One-line summary used by the saved-cases dashboard. */
  function summary(d, dict, nowEpoch) {
    var now = isFinite(nowEpoch) ? nowEpoch : Date.now();
    var st = detectStage(d, dict, now);
    var evs = timeline(d);
    var lastEventEpoch = evs.length ? evs[0].epoch : submissionEpoch(d);
    var sub = submissionEpoch(d);
    var dl = deadlines(d, now);
    var nextDeadline = null;
    for (var i = 0; i < dl.length; i++) {
      if (!dl[i].overdue) { nextDeadline = dl[i]; break; }
    }
    return {
      receipt: d && d.receiptNumber ? d.receiptNumber : '',
      form: d && d.formType ? d.formType : '',
      stageKey: st.key,
      stageLabel: st.label,
      daysInStage: st.daysInStage,
      daysIdle: isFinite(lastEventEpoch) ? Math.max(0, Math.round((now - lastEventEpoch) / DAY)) : null,
      daysSinceFiling: isFinite(sub) ? Math.max(0, Math.round((now - sub) / DAY)) : null,
      lastEventEpoch: isFinite(lastEventEpoch) ? lastEventEpoch : null,
      nextDeadline: nextDeadline,
      needsAttention: !!((d && d.actionRequired) || (nextDeadline && nextDeadline.urgent) ||
        (st.daysInStage !== null && st.daysInStage > 180 && !st.approved && !st.denied))
    };
  }

  function validateReceipt(raw) {
    var r = upper(raw).replace(/\s+/g, '');
    if (!r) return { valid: false, reason: 'empty', value: r };
    if (!/^[A-Z]{3}\d{10}$/.test(r)) {
      return { valid: false, reason: 'Expected 3 letters + 10 digits, e.g. IOE0912345678.', value: r };
    }
    if (RECEIPT_PREFIXES.indexOf(r.slice(0, 3)) < 0) {
      return { valid: false, reason: 'Unrecognised service-centre prefix “' + r.slice(0, 3) + '”.', value: r };
    }
    return { valid: true, reason: '', value: r };
  }

  /* Show enough of the receipt to recognise it, not enough to leak it. */
  function maskReceipt(raw) {
    var r = upper(raw);
    if (r.length < 8) return r ? '•••' : '';
    return r.slice(0, 5) + '•••••' + r.slice(-2);
  }

  return {
    STAGES: STAGES,
    APPROVED_CODES: APPROVED_CODES,
    DENIED_CODES: DENIED_CODES,
    RECEIPT_PREFIXES: RECEIPT_PREFIXES,
    eventTime: eventTime,
    submissionEpoch: submissionEpoch,
    catOf: catOf,
    timeline: timeline,
    detectStage: detectStage,
    stageRail: stageRail,
    deadlines: deadlines,
    diffSnapshots: diffSnapshots,
    summary: summary,
    validateReceipt: validateReceipt,
    maskReceipt: maskReceipt
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = CaseKit;
