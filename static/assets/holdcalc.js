/* Hold-length calculator for Indiana emergency detention (IC 12-26-5-1(b)).
   Runs entirely in the browser; nothing is sent or stored.
   Counting rule used here: time on Saturdays, Sundays, and Indiana legal holidays
   (IC 1-1-9-1) does not count. If admission is after midnight and before 8:00 a.m.,
   the clock starts at 8:00 a.m. (IC 12-26-5-1(b)). */
(function () {
  const HOUR = 3600e3;

  // ---------- Indiana legal holidays ----------
  const pad = n => String(n).padStart(2, '0');
  const key = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  function nthWeekday(y, m, wd, n) { // n-th weekday (0=Sun) of month m (0-based)
    const d = new Date(y, m, 1); const off = (wd - d.getDay() + 7) % 7;
    return new Date(y, m, 1 + off + 7 * (n - 1));
  }
  function lastWeekday(y, m, wd) {
    const d = new Date(y, m + 1, 0); const off = (d.getDay() - wd + 7) % 7;
    return new Date(y, m, d.getDate() - off);
  }
  function easter(y) { // Anonymous Gregorian algorithm
    const a = y % 19, b = Math.floor(y / 100), c = y % 100, d = Math.floor(b / 4), e = b % 4,
      f = Math.floor((b + 8) / 25), g = Math.floor((b - f + 1) / 3), h = (19 * a + b - d - g + 15) % 30,
      i = Math.floor(c / 4), k = c % 4, l = (32 + 2 * e + 2 * i - h - k) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451),
      mo = Math.floor((h + l - 7 * m + 114) / 31), da = ((h + l - 7 * m + 114) % 31) + 1;
    return new Date(y, mo - 1, da);
  }
  function electionDay(y, m) { // first Tuesday after the first Monday
    const mon = nthWeekday(y, m, 1, 1); return new Date(y, m, mon.getDate() + 1);
  }
  function shiftWeekend(d) { // IC 1-1-9-1(b): Saturday -> Friday, Sunday -> Monday
    const wd = d.getDay();
    if (wd === 6) return new Date(d.getFullYear(), d.getMonth(), d.getDate() - 1);
    if (wd === 0) return new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);
    return d;
  }
  // Dates on which state offices observed shifted holidays (Indiana State Personnel Department).
  const OBSERVED = ['2026-07-03', '2026-11-27', '2026-12-24', '2027-07-05', '2027-11-26', '2027-12-23', '2027-12-24', '2027-12-31'];
  const holidayCache = {};
  function holidays(y) {
    if (holidayCache[y]) return holidayCache[y];
    const list = [
      new Date(y, 0, 1),                       // New Year's Day
      nthWeekday(y, 0, 1, 3),                   // Martin Luther King Jr.'s Birthday
      new Date(y, 1, 12),                       // Lincoln's Birthday
      nthWeekday(y, 1, 1, 3),                   // Washington's Birthday
      new Date(easter(y).getTime() - 2 * 864e5),// Good Friday
      electionDay(y, 4),                        // primary election
      lastWeekday(y, 4, 1),                     // Memorial Day
      new Date(y, 6, 4),                        // Independence Day
      nthWeekday(y, 8, 1, 1),                   // Labor Day
      nthWeekday(y, 9, 1, 2),                   // Columbus Day
      electionDay(y, 10),                       // general or municipal election
      new Date(y, 10, 11),                      // Veterans Day
      nthWeekday(y, 10, 4, 4),                  // Thanksgiving
      new Date(y, 11, 25),                      // Christmas
    ].map(shiftWeekend);
    const set = new Set(list.map(key));
    OBSERVED.filter(s => s.startsWith(String(y))).forEach(s => set.add(s));
    return (holidayCache[y] = set);
  }
  const counts = d => { const wd = d.getDay(); return wd !== 0 && wd !== 6 && !holidays(d.getFullYear()).has(key(d)); };
  const dayStart = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const nextDay = d => new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);

  // counted milliseconds between a and b (a <= b)
  function counted(a, b) {
    let t = 0, cur = a;
    while (cur < b) {
      const end = new Date(Math.min(nextDay(dayStart(cur)).getTime(), b.getTime()));
      if (counts(cur)) t += end - cur;
      cur = end;
    }
    return t;
  }
  // moment when counted time from a reaches ms
  function addCounted(a, ms) {
    let cur = a, left = ms;
    for (let i = 0; i < 2000; i++) {
      const end = nextDay(dayStart(cur));
      if (counts(cur)) {
        if (end - cur >= left) return new Date(cur.getTime() + left);
        left -= end - cur;
      }
      cur = end;
    }
    return null;
  }
  function clockStart(adm) {
    const h = adm.getHours();
    return h < 8 ? new Date(adm.getFullYear(), adm.getMonth(), adm.getDate(), 8, 0) : adm;
  }

  // ---------- UI ----------
  const $ = id => document.getElementById(id);
  const val = (d, t) => { const dv = $(d).value; if (!dv) return null; const tv = $(t).value || '12:00'; return new Date(`${dv}T${tv}`); };
  const fmt = d => d.toLocaleString('en-US', { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' });
  const dur = ms => { const h = ms / HOUR; return `${(h / 24).toFixed(1)} days (${Math.round(h)} hours)`; };

  function calc() {
    const out = $('hc-out');
    const adm = val('hc-adm-d', 'hc-adm-t');
    if (!adm) { out.innerHTML = '<p class="meta">Enter at least an admission date.</p>'; return; }
    const still = $('hc-still').checked;
    const dis = still ? new Date() : val('hc-dis-d', 'hc-dis-t');
    const filed = val('hc-fil-d', 'hc-fil-t'), appr = val('hc-app-d', 'hc-app-t'), hear = val('hc-hear-d', 'hc-hear-t');
    if (dis && dis < adm) { out.innerHTML = '<p class="hc-flag">The discharge date is before the admission date.</p>'; return; }
    const start = clockStart(adm);
    const d48 = addCounted(start, 48 * HOUR), d72 = addCounted(start, 72 * HOUR), d14 = addCounted(start, 14 * 24 * HOUR);
    const rows = [], flags = [];
    if (start.getTime() !== adm.getTime()) rows.push(['Clock starts', fmt(start) + ' (admitted between midnight and 8:00 a.m.)']);
    rows.push(['48-hour limit to file an application for detention', fmt(d48)]);
    rows.push(['72-hour limit unless a court approves the application', fmt(d72)]);
    rows.push(['14-day limit pending a final hearing', fmt(d14)]);
    if (dis) {
      rows.push([still ? 'Time held so far (calendar)' : 'Time held (calendar)', dur(dis - adm)]);
      rows.push([still ? 'Time held so far (counted under the statute)' : 'Time held (counted under the statute)', dur(dis > start ? counted(start, dis) : 0)]);
      if (filed ? filed > d48 : dis > d48) flags.push(filed ? 'The application for detention was filed after the 48-hour limit.' : 'The hold went past the 48-hour limit. That is only allowed if an application for detention was filed in time.');
      if (appr ? appr > d72 : dis > d72) flags.push(appr ? 'The court approved the application after the 72-hour limit.' : 'The hold went past the 72-hour limit. That is only allowed if a court approved the application in time.');
      if (hear ? hear > d14 : dis > d14) flags.push(hear ? 'The final hearing was held after the 14-day limit.' : 'The hold went past the 14-day limit. That is only allowed if a final hearing was held in time.');
    }
    out.innerHTML = `<table class="hc-table">${rows.map(r => `<tr><th>${r[0]}</th><td>${r[1]}</td></tr>`).join('')}</table>` +
      (flags.length ? `<div class="hc-flags"><h3>Possible issues:</h3><ul>${flags.map(f => `<li>${f}</li>`).join('')}</ul></div>`
        : (dis ? '<p class="meta">Based on the dates entered, the hold stayed within these limits.</p>' : ''));
  }
  document.addEventListener('input', e => { if (e.target.closest('#hc-form')) calc(); });
  document.addEventListener('change', e => {
    if (e.target.id === 'hc-still') { $('hc-dis').style.display = e.target.checked ? 'none' : ''; }
    if (e.target.closest('#hc-form')) calc();
  });
  window.holdCalc = { counted, addCounted, clockStart, holidays, key }; // for testing
})();
