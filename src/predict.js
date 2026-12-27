/* Prediction math for the Visa Bulletin tracker.
 *
 * Pure functions only — no DOM, no globals other than this module object — so
 * the same code runs in the browser (embedded by build.py) and under node for
 * unit tests (tests/test_predict_js.py).
 *
 * A "series" is the list of rows for one category/country/chart, each like
 *   {bulletin:"2026-12", chart:"final_action", status:"date", date:"2012-10-22"}
 * where bulletin is "YYYY-MM" and status is "date" or "current".
 *
 * A "move" is the change in the published cutoff from one bulletin to the next,
 * in days (negative = retrogression, 0 = flat).
 */
var VBMath = (function () {
  'use strict';

  var DAY = 86400000;

  function isoToEpoch(s) {
    if (!s) return NaN;
    var d = new Date(String(s).length <= 10 ? String(s) + 'T12:00:00Z' : String(s));
    return isNaN(d.getTime()) ? NaN : d.getTime();
  }

  function bulletinToEpoch(b) {
    if (!b) return NaN;
    return Date.UTC(+String(b).slice(0, 4), +String(b).slice(5, 7) - 1, 1);
  }

  function mean(a) {
    if (!a || !a.length) return 0;
    var s = 0;
    for (var i = 0; i < a.length; i++) s += a[i];
    return s / a.length;
  }

  function median(a) {
    if (!a || !a.length) return 0;
    var s = a.slice().sort(function (x, y) { return x - y; });
    var m = Math.floor(s.length / 2);
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  }

  /* Linear-interpolated quantile over a *sorted* ascending array.
     Returns Infinity for an empty array (used for "never reached"). */
  function quantile(sorted, p) {
    if (!sorted || !sorted.length) return Infinity;
    if (sorted.length === 1) return sorted[0];
    if (p <= 0) return sorted[0];
    if (p >= 1) return sorted[sorted.length - 1];
    var idx = (sorted.length - 1) * p;
    var lo = Math.floor(idx), hi = Math.ceil(idx);
    if (lo === hi) return sorted[lo];
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (idx - lo);
  }

  /* Deterministic PRNG so bootstrap output is reproducible (and testable). */
  function mulberry32(seed) {
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* Dated points of a series, sorted by bulletin. */
  function points(series) {
    var out = [];
    (series || []).forEach(function (r) {
      if (!r || r.status !== 'date' || !r.date) return;
      var e = isoToEpoch(r.date);
      if (!isFinite(e)) return;
      out.push({ bulletin: r.bulletin, epoch: e });
    });
    out.sort(function (a, b) { return a.bulletin < b.bulletin ? -1 : 1; });
    return out;
  }

  /* Month-over-month moves of the cutoff, oldest first. */
  function moves(series) {
    var pts = points(series), out = [];
    for (var i = 1; i < pts.length; i++) {
      out.push({
        bulletin: pts[i].bulletin,
        days: Math.round((pts[i].epoch - pts[i - 1].epoch) / DAY)
      });
    }
    return out;
  }

  function lastN(a, n) { return n ? a.slice(Math.max(0, a.length - n)) : a.slice(); }

  function windowMean(mv, n) { return mean(lastN(mv, n)); }

  /* Average advance per bulletin month from a linear regression of cutoff vs
     bulletin date over the last n moves (cross-check on the window means). */
  function regressionRate(series, n) {
    var pts = lastN(points(series), n || 24);
    if (pts.length < 4) return 0;
    var xs = pts.map(function (p) { return bulletinToEpoch(p.bulletin) / DAY; });
    var ys = pts.map(function (p) { return p.epoch / DAY; });
    var mx = mean(xs), my = mean(ys), num = 0, den = 0;
    for (var i = 0; i < xs.length; i++) {
      num += (xs[i] - mx) * (ys[i] - my);
      den += (xs[i] - mx) * (xs[i] - mx);
    }
    if (!den) return 0;
    return (num / den) * 30.44;
  }

  /* The four paces shown in the UI. Moved here from the page so they can be
     unit-tested; the page only renders the result. */
  function paces(series) {
    var mv = moves(series);
    var days = mv.map(function (a) { return a.days; });
    var out = {
      fast: windowMean(days, 12),
      base: windowMean(days, 24),
      slow: windowMean(days, 36),
      trend: regressionRate(series, 24),
      moves12: lastN(mv, 12),
      moves24: lastN(mv, 24),
      movesAll: mv
    };
    if (!(out.fast > 0)) out.fast = out.base;
    if (!(out.base > 0)) out.base = out.fast;
    if (!(out.slow > 0)) out.slow = out.base > 0 ? out.base * 0.6 : 0;
    return out;
  }

  function monthsFor(gapDays, ratePerMonth) {
    if (!(gapDays > 0)) return 0;
    if (!(ratePerMonth > 0)) return Infinity;
    return Math.ceil(gapDays / ratePerMonth);
  }

  /* Bootstrap the "how many bulletins until the cutoff reaches my date?"
     distribution by resampling the *observed* month-over-month moves.
     Deliberately keeps flat and negative months in the pool — that is what
     makes the upper band honest. */
  function bootstrap(gapDays, moveList, opts) {
    opts = opts || {};
    var iterations = opts.iterations || 2000;
    var cap = opts.cap || 600;               // 50 years of bulletins
    var rnd = mulberry32(opts.seed === undefined ? 20261227 : opts.seed);
    var all = (moveList || []).filter(function (x) { return isFinite(x); });
    /* Resample the same window the "Base case" pace uses, so the distribution
       and the point estimate describe the same recent behaviour. Pass
       window:0 to resample the full history instead. */
    var window = opts.window === undefined ? 24 : opts.window;
    var pool = window ? lastN(all, window) : all;
    if (!(gapDays > 0) || !pool.length) return null;

    var samples = [], reached12 = 0, reached24 = 0, reached36 = 0, never = 0;
    for (var i = 0; i < iterations; i++) {
      var cum = 0, m = 0;
      while (cum < gapDays && m < cap) {
        cum += pool[Math.floor(rnd() * pool.length)];
        m++;
      }
      if (cum < gapDays) { m = Infinity; never++; }
      samples.push(m);
      if (m <= 12) reached12++;
      if (m <= 24) reached24++;
      if (m <= 36) reached36++;
    }
    var finite = samples.filter(function (x) { return isFinite(x); })
                        .sort(function (a, b) { return a - b; });
    return {
      iterations: iterations,
      poolSize: pool.length,
      window: window,
      p10: quantile(finite, 0.10),
      p25: quantile(finite, 0.25),
      p50: quantile(finite, 0.50),
      p75: quantile(finite, 0.75),
      p90: quantile(finite, 0.90),
      mean: finite.length ? mean(finite) : Infinity,
      within12: reached12 / iterations,
      within24: reached24 / iterations,
      within36: reached36 / iterations,
      neverProbability: never / iterations
    };
  }

  /* Replay the model on history: for each past bulletin, assume a priority
     date `leadDays` beyond that month's cutoff, predict how many bulletins the
     base pace needs, and compare with what actually happened.
     Anchors whose target was never reached yet are reported as `censored`
     rather than silently dropped (dropping them biases the result too rosy). */
  function backtest(series, opts) {
    opts = opts || {};
    var lead = opts.leadDays || 365;
    var maxAnchors = opts.maxAnchors || 24;
    var window = opts.window || 24;          // pace window, matches "Base case"
    var pts = points(series);
    var mv = moves(series).map(function (a) { return a.days; });
    var rows = [], censored = 0;

    for (var i = window; i < pts.length; i++) {
      var recent = mv.slice(Math.max(0, i - window), i);
      var rate = mean(recent);
      if (!(rate > 0)) continue;             // stalled: no prediction to score
      var target = pts[i].epoch + lead * DAY;
      var predicted = Math.ceil(lead / rate);
      var actual = null;
      for (var j = i + 1; j < pts.length; j++) {
        if (pts[j].epoch >= target) { actual = j - i; break; }
      }
      if (actual === null) { censored++; continue; }
      rows.push({
        bulletin: pts[i].bulletin,
        predicted: predicted,
        actual: actual,
        error: predicted - actual,           // >0 = model was too slow
        absError: Math.abs(predicted - actual)
      });
    }
    var scored = rows.slice(Math.max(0, rows.length - maxAnchors));
    var abs = scored.map(function (r) { return r.absError; });
    var errs = scored.map(function (r) { return r.error; });
    return {
      leadDays: lead,
      window: window,
      n: scored.length,
      censored: censored,
      medianAbsError: abs.length ? median(abs) : null,
      within6: scored.length ? scored.filter(function (r) { return r.absError <= 6; }).length / scored.length : null,
      within12: scored.length ? scored.filter(function (r) { return r.absError <= 12; }).length / scored.length : null,
      bias: errs.length ? mean(errs) : null,
      rows: scored
    };
  }

  /* Backtest version 2: predict the cutoff `horizon` bulletins ahead from the
     base pace and compare it with the cutoff that was actually published.
     Errors are in days, which is stable (unlike "months until my date", which
     explodes when the answer turns out to be 1–2 bulletins). */
  function backtestHorizon(series, opts) {
    opts = opts || {};
    var horizon = opts.horizon || 12;
    var window = opts.window || 24;
    var maxAnchors = opts.maxAnchors || 24;
    var pts = points(series);
    var mv = moves(series).map(function (a) { return a.days; });
    var rows = [];
    for (var i = window; i + horizon < pts.length; i++) {
      var rate = mean(mv.slice(Math.max(0, i - window), i));
      if (!(rate > 0)) continue;
      var predictedDays = rate * horizon;                       // days of advance
      var actualDays = (pts[i + horizon].epoch - pts[i].epoch) / DAY;
      rows.push({
        bulletin: pts[i].bulletin,
        target: pts[i + horizon].bulletin,
        predictedDays: Math.round(predictedDays),
        actualDays: Math.round(actualDays),
        errorDays: Math.round(predictedDays - actualDays)
      });
    }
    var scored = rows.slice(Math.max(0, rows.length - maxAnchors));
    var abs = scored.map(function (r) { return Math.abs(r.errorDays); });
    var errs = scored.map(function (r) { return r.errorDays; });
    return {
      horizon: horizon,
      window: window,
      n: scored.length,
      medianAbsErrorDays: abs.length ? median(abs) : null,
      medianAbsErrorMonths: abs.length ? median(abs) / 30.44 : null,
      within6Months: scored.length ? scored.filter(function (r) { return Math.abs(r.errorDays) <= 183; }).length / scored.length : null,
      within12Months: scored.length ? scored.filter(function (r) { return Math.abs(r.errorDays) <= 365; }).length / scored.length : null,
      biasDays: errs.length ? mean(errs) : null,
      rows: scored
    };
  }

  /* ---- fiscal year (Visa Bulletin numbers reset each 1 October) ---- */
  function fiscalInfo(bulletin) {
    if (!bulletin) return null;
    var y = +String(bulletin).slice(0, 4), m = +String(bulletin).slice(5, 7);
    var fy = m >= 10 ? y + 1 : y;
    var monthInFy = ((m - 10 + 12) % 12) + 1;
    return {
      fiscalYear: fy,
      monthInFy: monthInFy,
      isYearStart: monthInFy === 1,          // October
      isYearEnd: monthInFy >= 11              // August / September
    };
  }

  function nextBulletin(bulletin) {
    if (!bulletin) return null;
    var y = +String(bulletin).slice(0, 4), m = +String(bulletin).slice(5, 7);
    m += 1;
    if (m > 12) { m = 1; y += 1; }
    var pad = (m < 10 ? '0' : '') + m;
    /* A bulletin is named for the month it *covers* but is published in the
       preceding month — around the 8th–15th. */
    var py = y, pm = m - 1;
    if (pm < 1) { pm = 12; py -= 1; }
    var ppad = (pm < 10 ? '0' : '') + pm;
    return {
      bulletin: y + '-' + pad,
      publishedIn: py + '-' + ppad,
      expectedFrom: py + '-' + ppad + '-08',
      expectedTo: py + '-' + ppad + '-15',
      fiscal: fiscalInfo(y + '-' + pad)
    };
  }

  /* How often has the cutoff retrogressed, by calendar month? Grounds the
     fiscal-year warnings in this dataset instead of folklore. */
  function retrogressionByMonth(series) {
    var mv = moves(series), byMonth = {}, retro = [];
    for (var i = 0; i < mv.length; i++) {
      var m = +String(mv[i].bulletin).slice(5, 7);
      byMonth[m] = byMonth[m] || { months: 0, retro: 0 };
      byMonth[m].months++;
      if (mv[i].days < 0) { byMonth[m].retro++; retro.push(mv[i]); }
    }
    return { byMonth: byMonth, retrogressions: retro, total: mv.length };
  }

  /* End-of-year (Aug/Sep) and reset (Oct) outlook for the *next* bulletin. */
  function fiscalOutlook(series, latestBulletin) {
    var next = nextBulletin(latestBulletin);
    if (!next) return null;
    var stats = retrogressionByMonth(series);
    var f = next.fiscal;
    var resetBulletin = f.isYearStart ? next.bulletin : (f.fiscalYear + '-10');
    var resetFy = f.isYearStart ? f.fiscalYear : f.fiscalYear + 1;
    var note = 'Annual visa numbers reset every 1 October — fiscal year ' + resetFy +
      ' starts with the ' + resetBulletin + ' bulletin; August–September are when a ' +
      'category that has used its numbers can stall.';
    var message = null, level = 'info';
    if (f.isYearStart) {
      message = 'The ' + next.bulletin + ' bulletin opens fiscal year ' + f.fiscalYear +
        ' — annual visa numbers reset on 1 October, which is historically when the ' +
        'largest advances appear.';
      level = 'green';
    } else if (f.isYearEnd) {
      var retro = (stats.byMonth[8] ? stats.byMonth[8].retro : 0) + (stats.byMonth[9] ? stats.byMonth[9].retro : 0);
      message = 'The ' + next.bulletin + ' bulletin closes fiscal year ' + (f.fiscalYear) +
        '. Categories that have used their annual numbers can stall or retrogress in August–September' +
        (stats.retrogressions.length ? ' (' + retro + ' of ' + stats.retrogressions.length +
         ' retrogression months in this dataset fell in Aug/Sep)' : '') + '.';
      level = 'amber';
    }
    return {
      next: next,
      stats: stats,
      message: message,
      level: level,
      note: note,
      resetBulletin: resetBulletin,
      resetFy: resetFy
    };
  }

  /* Reverse planner: "I need this current by <date>". Compares the pace needed
     with the best pace this category has actually sustained. */
  function requiredPace(gapDays, fromEpoch, targetEpoch, moveList) {
    var months = Math.max(1, Math.round((targetEpoch - fromEpoch) / (30.44 * DAY)));
    var needed = gapDays > 0 ? gapDays / months : 0;
    var mv = (moveList || []).filter(function (x) { return isFinite(x); });
    var best12 = 0, best24 = 0, i, w;
    for (i = 0; i + 12 <= mv.length; i++) {
      w = mean(mv.slice(i, i + 12));
      if (w > best12) best12 = w;
    }
    for (i = 0; i + 24 <= mv.length; i++) {
      w = mean(mv.slice(i, i + 24));
      if (w > best24) best24 = w;
    }
    var verdict;
    if (gapDays <= 0) verdict = 'already-current';
    else if (needed <= best12) verdict = 'plausible';
    else if (needed <= Math.max(best24, best12)) verdict = 'stretch';
    else verdict = 'unlikely';
    return {
      months: months,
      neededPerMonth: needed,
      best12: best12,
      best24: best24,
      verdict: verdict
    };
  }

  return {
    DAY: DAY,
    isoToEpoch: isoToEpoch,
    bulletinToEpoch: bulletinToEpoch,
    mean: mean,
    median: median,
    quantile: quantile,
    mulberry32: mulberry32,
    points: points,
    moves: moves,
    windowMean: windowMean,
    regressionRate: regressionRate,
    paces: paces,
    monthsFor: monthsFor,
    bootstrap: bootstrap,
    backtest: backtest,
    backtestHorizon: backtestHorizon,
    fiscalInfo: fiscalInfo,
    nextBulletin: nextBulletin,
    retrogressionByMonth: retrogressionByMonth,
    fiscalOutlook: fiscalOutlook,
    requiredPace: requiredPace
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = VBMath;
