/* The wall: the page the bedroom projector shows. Reads /wall-data (wall_dash.py); it shows, it never controls.

   One 16:9 stage scaled to whatever screen it is on, so the same page fills a monitor today and the projector
   later. A screen is a small object that other files add (wall-market.js, wall-jarvis.js, wall-sky.js):
     title, sub     the words in the top band (text, or a function of the data)
     ready(d)       has it got what it needs to be worth showing
     mount(root)    build its elements once, when it takes the wall
     update(d)      new data arrived (every few seconds)
     frame(c, t, dt)  for a painted screen: draw one frame on the shared canvas (paint: true)
     leave()        it is giving the wall up
   Which screen has the wall: a black page when Jarvis switched it off; the wake-up light before the alarm; the
   screen Jarvis is holding it on; otherwise the page takes turns through whatever is worth seeing now (turns()).
   Address-bar switches for trying it: ?screen=market (hold one), &symbol=NVDA, ?at=2026-12-04T05:50 (pretend
   it is that time), ?stay (don't go dark when the room is empty). */
'use strict';
const Wall = (() => {
  const params = new URLSearchParams(location.search);
  const $ = id => document.getElementById(id);
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const smooth = t => { t = clamp(t); return t * t * (3 - 2 * t); };
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const screens = {};
  let data = null, heardAt = 0, version = null, stale = false;

  /* ---------- Time: the PC's clock, or a pretended one ---------- */
  const pretend = params.get('at') ? Date.parse(params.get('at')) : NaN, began = performance.now();
  let skew = 0;
  const nowMs = () => Number.isNaN(pretend) ? Date.now() + skew : pretend + (performance.now() - began);
  const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const two = n => String(n).padStart(2, '0');

  /* ---------- Words and numbers ---------- */
  const MINUS = '−';
  const fmt = {
    // 51620.39 -> 51,620   346.85 -> 346.85   0.05615 -> 0.0562   0.00000326 -> 0.00000326
    price(v) {
      if (v == null || Number.isNaN(v)) return '';
      const a = Math.abs(v);
      if (a >= 10000) return Math.round(v).toLocaleString('en-US');
      if (a >= 1) return v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      if (a >= .01) return v.toFixed(4);
      return a === 0 ? '0' : v.toFixed(Math.min(10, 2 - Math.floor(Math.log10(a))));
    },
    pct(v, digits) {
      if (v == null || Number.isNaN(v)) return '';
      const a = Math.abs(v), d = digits ?? (a >= 10 ? 1 : 2);
      return (v > 0 ? '+' : v < 0 ? MINUS : '') + a.toFixed(d) + '%';
    },
    money(v) { return v == null ? '' : '$' + Math.round(v).toLocaleString('en-US'); },
    big(v) {   // 262985282 -> 263M
      if (v == null) return '';
      for (const [limit, unit] of [[1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'K']]) if (v >= limit) return (v / limit).toFixed(v / limit >= 100 ? 0 : 1) + unit;
      return String(Math.round(v));
    },
    clock(ms, seconds = false) {
      const d = new Date(ms);
      return `${(d.getHours() + 11) % 12 + 1}:${two(d.getMinutes())}${seconds ? ':' + two(d.getSeconds()) : ''}`;
    },
    ampm: ms => new Date(ms).getHours() < 12 ? 'AM' : 'PM',
    day(ms) { const d = new Date(ms); return `${DAYS[d.getDay()].slice(0, 3)} ${MONTHS[d.getMonth()]} ${d.getDate()}`; },
    weekday: ms => DAYS[new Date(ms).getDay()],
    // 8040 seconds -> "2 h 14 min"; under an hour "14 min"; under a minute "under a minute"
    span(seconds) {
      seconds = Math.max(0, seconds);
      const h = Math.floor(seconds / 3600), m = Math.floor(seconds % 3600 / 60);
      if (h >= 48) return `${Math.round(seconds / 86400)} days`;
      return h ? `${h} h ${two(m)} min` : m ? `${m} min` : 'under a minute';
    },
    ago(seconds) {
      if (seconds < 90) return 'just now';
      if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
      if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
      return `${Math.round(seconds / 86400)} d ago`;
    },
  };
  const dir = v => v > .004 ? 'up' : v < -.004 ? 'down' : 'flat';
  const arrow = v => v > .004 ? '▲' : v < -.004 ? '▼' : '–';

  /* ---------- Building elements ---------- */
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  const NS = 'http://www.w3.org/2000/svg';
  function svg(tag, attrs = {}) {
    const node = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    return node;
  }
  // A small line for a run of numbers, stretched to its box. base: a level to rule a faint line at.
  function spark(values, cls = '', base = null) {
    const box = svg('svg', { viewBox: '0 0 100 30', preserveAspectRatio: 'none', class: 'spark ' + cls, 'aria-hidden': 'true' });
    if (!values || values.length < 2) return box;
    const all = base == null ? values : [...values, base], lo = Math.min(...all), hi = Math.max(...all), span = hi - lo || 1;
    const y = v => 28 - (v - lo) / span * 26;
    if (base != null) box.append(svg('line', { x1: 0, x2: 100, y1: y(base), y2: y(base), class: 'spark-base' }));
    box.append(svg('polyline', { points: values.map((v, i) => `${(i / (values.length - 1) * 100).toFixed(1)},${y(v).toFixed(1)}`).join(' ') }));
    return box;
  }
  // Keeps one child per key in `parent`, in the order given, making new ones with make(item) and filling every
  // one with fill(node, item). Children whose key has gone are removed. Returns the nodes in order.
  function keyed(parent, items, key, make, fill) {
    const have = new Map([...parent.children].map(node => [node.dataset.key, node]));
    const nodes = items.map(item => {
      const k = String(key(item));
      let node = have.get(k);
      if (node) have.delete(k); else { node = make(item); node.dataset.key = k; }
      fill(node, item);
      return node;
    });
    for (const gone of have.values()) gone.remove();
    nodes.forEach((node, i) => { if (parent.children[i] !== node) parent.insertBefore(node, parent.children[i] || null); });
    return nodes;
  }
  // Where things were before a change, then glide each from there to where it is now.
  function glide(nodes, change) {
    const before = new Map(nodes().map(node => [node, node.getBoundingClientRect()]));
    change();
    if (calm) return;
    for (const node of nodes()) {
      const was = before.get(node), is = node.getBoundingClientRect();
      if (!was || (Math.abs(was.top - is.top) < 1 && Math.abs(was.left - is.left) < 1)) continue;
      node.animate([{ transform: `translate(${was.left - is.left}px, ${was.top - is.top}px)` }, { transform: 'none' }],
        { duration: 700, easing: 'cubic-bezier(.16,1,.3,1)' });
    }
  }

  /* ---------- What Jarvis knows ---------- */
  const held = { id: null, since: 0, dur: 0, at: 0 };          // the screen that has the wall
  const NEEDS = { ticker: 'ticker', room: 'home', sky: 'planes', earth: 'earth' };   // what a screen shows that is only fetched while it is up
  let polling = false, pollAgain = false, pollTimer = 0;
  function refreshSoon() {      // a new screen has the wall: ask now for what it shows, not at the next five-second turn
    if (polling) { pollAgain = true; return; }
    clearTimeout(pollTimer); refresh();
  }
  async function refresh() {
    let wait = 5000;
    polling = true;
    const asked = locks;
    try {
      const one = params.get('symbol') ? `&symbol=${encodeURIComponent(params.get('symbol'))}` : '';
      const response = await fetch(`/wall-data?screen=${encodeURIComponent(held.id || '')}${one}`, { cache: 'no-store' });
      if (!response.ok) throw new Error(response.status);
      const fresh = await response.json(); heardAt = performance.now();
      if (asked !== locks && data) Object.assign(fresh.want, kept(data.want));   // asked before the lock changed: keep the lock's word
      data = fresh;
      if (Number.isNaN(pretend)) skew = data.now * 1000 - Date.now();
      if (params.get('symbol')) data.want.symbol = params.get('symbol').toUpperCase();
      if (!data.market || (NEEDS[held.id] && !data[NEEDS[held.id]])) wait = 1200;   // still being fetched for the first time
      const screen = screens[held.id];
      if (screen && screen.update && held.root) screen.update(data, held.root);
      direct();
    } catch (error) { wait = 8000; }
    polling = false;
    pollTimer = setTimeout(refresh, pollAgain ? 0 : wait); pollAgain = false;
  }
  // The money screens' prices, every second while one is up (/wall-live: each trade laid over the minute's
  // quotes, live_prices.py). The five-second poll above still brings everything else.
  const LIVE = new Set(['market', 'ticker', 'brief']);
  async function liveRefresh() {
    let wait = 1000;
    const id = held.id, screen = screens[id];
    if (data && LIVE.has(id) && held.root && !document.hidden && !document.body.classList.contains('away')) {
      try {
        const symbol = params.get('symbol') || data.want.symbol || '';
        const got = await (await fetch(`/wall-live?screen=${id}&symbol=${encodeURIComponent(symbol)}`, { cache: 'no-store' })).json();
        if (held.id === id && got.market) {
          data.market = got.market; data.live = got.live;
          if (id === 'ticker' && got.ticker) data.ticker = got.ticker;
          if (screen.update) screen.update(data, held.root);
        }
      } catch (error) { wait = 5000; }
    }
    setTimeout(liveRefresh, wait);
  }
  // A price that changed glows for a moment in the colour of its move, the way a trading app's does.
  function flash(node, value, ring = false) {
    const was = parseFloat(node.dataset.was);
    node.dataset.was = value;
    if (calm || value == null || Number.isNaN(was) || value === was) return;
    const colour = getComputedStyle(document.documentElement).getPropertyValue(value > was ? '--up-ink' : '--down-ink').trim();
    node.animate(ring ? [{ boxShadow: `inset 0 0 0 .2rem ${colour}` }, { boxShadow: 'inset 0 0 0 .2rem transparent' }]
      : [{ color: colour, textShadow: `0 0 .5em ${colour}` }, {}], { duration: 900, easing: 'ease-out' });
  }
  async function checkVersion() {   // the page's own files changed on the PC: reload at the next change of screen
    try {
      const found = (await (await fetch('/ui-version', { cache: 'no-store' })).json()).version;
      if (version && found && found !== version) stale = true;
      version = version || found;
    } catch (error) { /* next time */ }
  }

  /* ---------- Which screen has the wall ---------- */
  const SUNRISE_BEFORE = 20 * 60, SUNRISE_AFTER = 25 * 60;   // seconds either side of the alarm
  function sunriseDue(ms) {
    const wake = data && data.wake; if (!wake) return false;
    const s = ms / 1000;
    return (wake.next && wake.next - s <= SUNRISE_BEFORE) || (wake.prev && s - wake.prev < SUNRISE_AFTER);
  }
  // The screens worth a turn right now, each with how long it stays (seconds).
  function turns() {
    const phase = data.market && data.market.session ? data.market.session.phase : 'closed';
    const working = data.agents && data.agents.counts && data.agents.counts.working > 0;
    const launchSoon = data.launch && data.launch.net - nowMs() / 1000 < 86400;
    const hour = new Date(nowMs()).getHours(), evening = hour >= 18 || hour < 6;
    let list;
    if (phase === 'pre') list = [['brief', 80], ['market', 80]];
    else if (phase === 'open') list = [['market', 170], ['brief', 40]];
    else if (phase === 'post') list = [['market', 90], ['brief', 40], ['sky', 60]];
    else list = evening ? [['sky', 150], ['art', 120], ['market', 45], ['lab', 35]] : [['market', 60], ['sky', 90], ['lab', 40], ['art', 90]];
    if (working) list.splice(1, 0, ['jarvis', 40]);
    if (data.music && data.music.playing) list.splice(1, 0, ['music', 60]);
    if (launchSoon) list.push(['launch', 30]);
    return list.filter(([id]) => screens[id] && screens[id].ready(data));
  }
  // An agent that has just finished gets the wall for a while, so its report is seen as it lands.
  let finished = null, landed = false;
  function reports() {
    const all = data.agents && data.agents.agents; if (!all) return;
    const done = new Set(all.filter(a => !a.live && (a.status === 'completed' || a.status === 'failed')).map(a => `${a.name}:${a.updated_at}`));
    if (finished) for (const key of done) if (!finished.has(key)) landed = true;
    finished = done;
  }
  let turnAt = 0;
  function wanted(ms) {
    const asked = params.get('screen');
    if (asked && screens[asked]) return { id: asked, dur: Infinity };
    if (data.want.dark) return { id: 'dark', dur: Infinity };
    if (!data.want.hold && sunriseDue(ms) && screens.sunrise) return { id: 'sunrise', dur: Infinity };
    if (data.want.hold && screens[data.want.screen]) return { id: data.want.screen, dur: Infinity };
    return null;
  }
  function direct() {
    if (!data) return;
    const ms = nowMs(), t = performance.now() / 1000, fixed = wanted(ms);
    reports();
    if (landed && fixed) landed = false;      // the wall is held on something: the report waits on the Jarvis screen
    if (fixed) {
      const again = fixed.id === held.id && (fixed.id !== 'answer' || (data.want.answer || {}).at === held.at);
      if (!again) take(fixed.id, fixed.dur, t);
      return;
    }
    if (landed) { landed = false; if (screens.jarvis && screens.jarvis.ready(data)) return take('jarvis', 50, t); }
    if (held.id && screens[held.id] && t - held.since < held.dur && held.dur !== Infinity) return;
    if (stale) return location.reload();
    const list = turns(); if (!list.length) return take('wait', 5, t);
    const [id, dur] = list[turnAt++ % list.length];
    if (id === held.id && list.length === 1) { held.since = t; held.dur = dur; return; }
    take(id, dur, t);
  }
  function countdown(dur) {     // the thin bar along the bottom: how long this screen has left; none while it is held
    const bar = $('turn').firstElementChild;
    bar.getAnimations().forEach(a => a.cancel());
    if (Number.isFinite(dur) && !calm) bar.animate([{ transform: 'scaleX(0)' }, { transform: 'scaleX(1)' }], { duration: dur * 1000, easing: 'linear', fill: 'forwards' });
    $('turn').hidden = !Number.isFinite(dur);
  }
  const text = (value, d) => typeof value === 'function' ? value(d) : value || '';
  function take(id, dur, t) {
    const stage = $('screens'), old = held.root, was = screens[held.id];
    if (was && was.leave) was.leave();
    if (old) { old.classList.remove('on'); setTimeout(() => old.remove(), 650); }
    const screen = screens[id];
    Object.assign(held, { id, since: t, dur, root: null, at: data && data.want.answer ? data.want.answer.at : 0 });
    document.body.dataset.screen = id;
    document.body.classList.toggle('bare', !!(screen && screen.bare));
    document.body.classList.toggle('painted', !!(screen && screen.paint));
    countdown(dur);
    if (!screen) return;
    const root = el('section', `screen s-${id}`);
    held.root = root;
    stage.append(root);
    if (screen.mount) screen.mount(root, data);
    if (screen.update) screen.update(data, root);
    requestAnimationFrame(() => requestAnimationFrame(() => root.classList.add('on')));
    head();
    if (NEEDS[id]) refreshSoon();
  }

  /* ---------- A click moves the wall on; the lock keeps it where it is ---------- */
  // Asked for 2026-12-08: "when i click on the different slides they go to the next one and also add a way for me to
  // lock it on there". The lock is Jarvis's own hold (POST /wall-hold, wall.lock), so it outlasts a reload and he
  // knows the wall is held. A click on a locked wall only nudges the padlock; a hold Jarvis put up for a while
  // (a stock, an answer) is let go by a click. The wake-up light, a dark wall and ?screen= are never clicked away.
  const NO_LOCK = new Set(['dark', 'wait', 'sunrise', 'film']);   // a film ends by being stopped, not unlocked
  const kept = want => ({ hold: want.hold, until: want.until, screen: want.screen });
  const lockedHere = () => !!(data && data.want.hold && !data.want.until);
  let asking = false, locks = 0;
  function lockView() {
    const button = $('lock'), on = lockedHere();
    button.hidden = !data || !held.id || NO_LOCK.has(held.id) || !!params.get('screen');
    button.classList.toggle('on', on);
    button.setAttribute('aria-pressed', String(on));
    $('lock-words').textContent = on ? 'Locked · click to unlock' : 'Lock here';
  }
  function nudge() { const button = $('lock'); button.classList.remove('nudge'); void button.offsetWidth; button.classList.add('nudge'); }
  async function hold(screen) {     // lock the wall on `screen`, or let it go with '': true once Jarvis has it
    asking = true;
    try {
      const response = await fetch('/wall-hold', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(screen ? { screen } : {}) });
      if (!response.ok) return false;
      Object.assign(data.want, kept(await response.json())); locks++;
      return true;
    } catch (error) { return false; } finally { asking = false; }
  }
  async function next() {
    if (!data || asking || params.get('screen') || data.want.dark) return;
    if (lockedHere()) return nudge();
    if (!data.want.hold && sunriseDue(nowMs())) return;
    if (data.want.hold && !(await hold(''))) return;
    held.dur = 0; direct();
  }
  async function toggleLock(event) {
    event.stopPropagation();
    if (!data || asking) return;
    if (lockedHere()) {
      if (!(await hold(''))) return nudge();
      held.since = performance.now() / 1000; held.dur = 60; countdown(60);   // unlocked: one more minute here, then on
    } else {
      if (!(await hold(held.id))) return nudge();
      held.dur = Infinity; countdown(Infinity);
    }
    lockView();
  }

  /* ---------- The top band ---------- */
  function sessionWords(session, ms) {
    if (!session) return '';
    const s = ms / 1000, left = session.change ? session.change - s : null;
    if (session.phase === 'pre') return left > 0 ? `Pre-market · opens in ${fmt.span(left)}` : 'Pre-market';
    if (session.phase === 'open') return left > 0 ? `Market open · closes in ${fmt.span(left)}` : 'Market open';
    if (session.phase === 'post') return 'After hours';
    if (session.phase === 'night') return left > 0 ? `Overnight session · pre-market in ${fmt.span(left)}` : 'Overnight session';
    if (session.opens && session.opens > s) {
      const day = session.opens - s < 86400 && new Date(session.opens * 1000).getDate() === new Date(ms).getDate() ? '' : fmt.weekday(session.opens * 1000).slice(0, 3) + ' ';
      return `Market closed · opens ${day}${fmt.clock(session.opens * 1000)} ${fmt.ampm(session.opens * 1000)}`;
    }
    return 'Market closed';
  }
  function head() {
    const ms = nowMs(), screen = screens[held.id];
    $('clock').textContent = fmt.clock(ms);
    $('date').textContent = fmt.day(ms);
    if (!data) return;
    lockView();
    const w = data.weather;
    $('weather').textContent = w ? `${w.temp}° ${w.words}` : '';
    $('title').textContent = screen ? text(screen.title, data) : '';
    $('sub').textContent = screen ? text(screen.sub, data) : '';
    let chip = screen && screen.chip ? text(screen.chip, data) : '';
    if (chip && LIVE.has(held.id) && data.live && data.live.on) chip += ' · Live';     // trades are coming in
    $('chip').hidden = !chip; $('chip').textContent = chip;
    if (screen && screen.chip) $('chip').dataset.phase = data.market && data.market.session ? data.market.session.phase : '';
  }

  /* ---------- Painted screens share one canvas ---------- */
  const cv = $('paint'), ctx = cv.getContext('2d');
  const view = { w: 1920, h: 1080, k: 1 };
  function resize() {
    const stage = $('stage'), fit = Math.min(innerWidth / 16, innerHeight / 9);
    stage.style.width = fit * 16 + 'px'; stage.style.height = fit * 9 + 'px';
    document.documentElement.style.fontSize = fit * 16 / 120 + 'px';        // 1rem = 16px on a 1920-wide stage
    const ratio = Math.min(window.devicePixelRatio || 1, 2560 / Math.max(1, fit * 16));
    cv.width = Math.round(fit * 16 * ratio); cv.height = Math.round(fit * 9 * ratio);
    view.k = cv.width / 1920;
  }
  let last = performance.now(), frames = 0, tick = 0;
  function frame(stamp) {
    requestAnimationFrame(frame);
    const dt = Math.min(.1, (stamp - last) / 1000); last = stamp;
    if (stamp - tick > 1000) { tick = stamp; head(); direct(); away(); }
    const screen = screens[held.id];
    if (!screen || !screen.frame || document.hidden) return;
    ctx.setTransform(view.k, 0, 0, view.k, 0, 0);            // painted screens draw in 1920 x 1080
    screen.frame(ctx, stamp / 1000, dt, data);
    frames++;
  }

  /* ---------- An empty room: nothing to light it for ---------- */
  function away() {
    const reachable = heardAt && performance.now() - heardAt < 120000;
    // Nobody in the room, or whoever is in it is asleep (wall.looks_asleep: never while a film or a held screen is up).
    // A film plays on to an empty room too, and the morning is for waking.
    const nobody = data && data.room && (data.room.occupied === false || data.room.asleep === true);
    const empty = reachable && nobody && !params.has('stay') && !params.get('screen') && !['sunrise', 'morning', 'film'].includes(held.id);
    document.body.classList.toggle('away', !!empty);
  }

  async function stayAwake() {
    try { const lock = await navigator.wakeLock.request('screen'); lock.addEventListener('release', () => { if (!document.hidden) stayAwake(); }); } catch (error) { /* Windows decides */ }
  }
  let pointing = 0;
  function start() {
    screens.dark = { bare: true, ready: () => true };
    screens.wait = { bare: true, ready: () => true, mount(root) { root.append(el('p', 'waiting', 'Getting the wall ready…')); } };
    addEventListener('resize', resize); resize();
    addEventListener('pointermove', () => { document.body.classList.add('pointing'); clearTimeout(pointing); pointing = setTimeout(() => document.body.classList.remove('pointing'), 3000); });
    $('stage').addEventListener('click', next);
    $('lock').addEventListener('click', toggleLock);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) { last = performance.now(); stayAwake(); } });
    refresh(); liveRefresh(); stayAwake(); checkVersion(); setInterval(checkVersion, 120000);
    requestAnimationFrame(frame);
  }
  return { screens, add: (id, screen) => { screens[id] = screen; }, start, el, svg, spark, keyed, glide, flash, fmt, dir, arrow, clamp, lerp, smooth, calm,
    now: nowMs, view, params, sessionWords, MINUS,
    get data() { return data; }, get held() { return held; }, get frames() { return frames; } };
})();
window.Wall = Wall;
