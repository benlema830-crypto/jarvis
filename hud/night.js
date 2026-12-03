/* The night display: what the laptop on the shelf shows after dark. Reads /night-data (night_dash.py) and the live
   event stream; it shows, it never controls. Drawn on one canvas in a 1600 x 900 stage scaled to the screen.

   One slow sky of stars is always there. Every half minute or so the stars pull together into the time, hold, and
   let go; between those a plate takes the screen:
     horizon   the night as a valley under the horizon line, the sun rolling along it towards sunrise and the alarm
     weather   the wind as it really blows, what is really falling, the temperature
     orb       Jarvis, breathing slowly, and what finished overnight; he takes the screen whenever he is talking
     launch    the next rocket on its pad and the countdown to it
     station   the space station over the Earth right now, and how far it is from this room
   The ink is red at night and warms to amber towards sunrise and in the twenty minutes before the alarm. When the
   room is empty the screen goes black. A click goes back to the agent board.
   Address-bar switches for trying it: ?stay (don't return to the board in daytime), ?plate=weather (hold one plate),
   ?at=2026-12-03T06:25 (pretend it is that time). */
'use strict';
(() => {
const K = window.NightKit, { TAU, RAD, clamp, lerp, smooth, easeOut, easeInOut, ink } = K;
const params = new URLSearchParams(location.search);
const cv = document.getElementById('sky'), ctx = cv.getContext('2d', { alpha: false });
const glowA = document.createElement('canvas'), glowB = document.createElement('canvas');
const gA = glowA.getContext('2d'), gB = glowB.getContext('2d');
const SW = 1600, SH = 900, FPS = 40;
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const pinned = params.get('plate');
let W = 0, H = 0, scale = 1, view = { x0: 0, y0: 0, x1: SW, y1: SH };

/* ---------- Time: the PC's clock, carried forward (the laptop's own may be minutes off) ---------- */
const pretend = params.get('at') ? Date.parse(params.get('at')) : NaN, began = performance.now();
let skew = 0, utcOffset = -new Date().getTimezoneOffset() * 60;
const nowMs = () => Number.isNaN(pretend) ? Date.now() + skew : pretend + (performance.now() - began);
function wall(ms) {
  const d = new Date(ms + utcOffset * 1000);
  return { h: d.getUTCHours(), m: d.getUTCMinutes(), s: d.getUTCSeconds(), day: d.getUTCDay(), date: d.getUTCDate(), month: d.getUTCMonth() };
}
const DAYS = ['SUNDAY', 'MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY'];
const MONTHS = ['JANUARY', 'FEBRUARY', 'MARCH', 'APRIL', 'MAY', 'JUNE', 'JULY', 'AUGUST', 'SEPTEMBER', 'OCTOBER', 'NOVEMBER', 'DECEMBER'];
const two = n => String(n).padStart(2, '0');
const clockWords = ms => { const w = wall(ms); return `${(w.h + 11) % 12 + 1}:${two(w.m)}`; };

/* ---------- What Jarvis knows (night_dash.py) and what he is doing ---------- */
let data = { place: null, weather: null, launch: null, iss: null, room: {}, wake: {}, jobs: {}, night: true };
let heardAt = 0, dayPolls = 0, version = null, stale = false;
async function refresh() {
  let wait = 15000;
  try {
    const response = await fetch('/night-data', { cache: 'no-store' });
    if (response.status === 401) return location.replace('/login');
    if (!response.ok) throw new Error(response.status);
    data = await response.json(); heardAt = performance.now();
    if (Number.isNaN(pretend)) skew = data.now * 1000 - Date.now();
    utcOffset = data.utc_offset ?? utcOffset;
    if (!data.weather || !data.place) wait = 4000;                 // still being fetched for the first time
    dayPolls = data.night === false ? dayPolls + 1 : 0;
    if (dayPolls >= 2 && !params.has('stay') && !pinned) return location.replace('/board');   // morning: the board's turn
  } catch (error) { wait = 8000; }
  setTimeout(refresh, wait);
}
async function checkVersion() {   // the page's own files changed on the PC: reload at the next quiet moment
  try {
    const found = (await (await fetch('/ui-version', { cache: 'no-store' })).json()).version;
    if (version && found && found !== version) stale = true;
    version = version || found;
  } catch (error) { /* next time */ }
}
const jarvis = { state: 'standby', level: 0, levelAt: 0, changed: 0, online: false, greeted: false };
function listen() {
  const stream = new EventSource('/events');
  stream.onmessage = message => {
    let event; try { event = JSON.parse(message.data); } catch (error) { return; }
    if (event.type === 'hello' || event.type === 'state') {
      const state = event.state || 'standby';
      if (state !== jarvis.state && jarvis.greeted) jarvis.changed = performance.now();
      jarvis.state = state; jarvis.online = true; jarvis.greeted = true;
    } else if (event.type === 'level') { jarvis.level = clamp((event.v || 0) * 4); jarvis.levelAt = performance.now(); }
  };
  stream.onerror = () => { jarvis.online = false; jarvis.state = 'standby'; };   // EventSource reconnects by itself
}
// Thinking and speaking always count. "Listening" is also where he rests when set to listen all the time, so it only
// counts for a little while after he switched into it (the chime, a follow-up).
function busy() {
  if (jarvis.state === 'thinking' || jarvis.state === 'speaking') return jarvis.state;
  return jarvis.state === 'listening' && jarvis.changed && performance.now() - jarvis.changed < 20000 ? 'listening' : '';
}
const reachable = () => heardAt && performance.now() - heardAt < 120000;

/* ---------- The feel of the hour: how warm the ink is, how bright, and whether anyone is here to see it ---------- */
const mood = { warm: 0, gain: .7, dark: 0, alt: -40 };
function feel(ms, dt) {
  const hour = wall(ms).h;
  mood.alt = data.place ? K.sun(ms, data.place.lat, data.place.lon).alt : hour >= 8 && hour < 16 ? 20 : -40;
  const toWake = data.wake && data.wake.next ? data.wake.next - ms / 1000 : 1e9;
  const sinceWake = data.wake && data.wake.prev ? ms / 1000 - data.wake.prev : 1e9;
  const before = smooth(1 - toWake / 1200), after = 1 - smooth((sinceWake - 2700) / 900);   // 20 min up to it, 45 min on from it
  const warm = Math.max(smooth((mood.alt + 9) / 12), before, sinceWake < 3600 ? after : 0);
  const gain = lerp(1, .68, smooth((-mood.alt - 6) / 8) * (1 - warm));
  const ease = 1 - Math.exp(-dt / 3);
  mood.warm += (warm - mood.warm) * ease; mood.gain += (gain - mood.gain) * ease;
  const empty = reachable() && data.room && data.room.occupied === false && !busy() && !pinned;
  mood.dark = clamp(mood.dark + dt * (empty ? 1 / 5 : -1 / 1.4));
  ink.set(mood.warm, mood.gain);
}

/* ---------- The sky ---------- */
const POLE = { x: 800, y: -300 }, TURN = TAU / 2700;     // the stars wheel round a point above the screen, once in 45 minutes
const sky = { stars: [], held: [], rot: 0, gain: 1, wanted: 1, streak: null, nextStreak: 30 };
function seedSky() {
  const rand = K.rng(11), far = 60 + Math.max(...[[view.x0, view.y0], [view.x1, view.y0], [view.x0, view.y1], [view.x1, view.y1]].map(([x, y]) => Math.hypot(x - POLE.x, y - POLE.y)));
  const count = Math.round(640 * Math.PI * far * far / (SW * SH));
  const old = sky.held; sky.stars = []; sky.held = [];
  for (let i = 0; i < count; i++) {
    const mag = Math.pow(rand(), 3.2);
    sky.stars.push({ a: rand() * TAU, r: Math.sqrt(rand()) * far, mag, size: .8 + 2.1 * mag, glow: .4 + .6 * mag, ph: rand() * TAU, sp: .6 + rand() * 1.8, x: 0, y: 0, seen: false, pull: null });
  }
  if (old.length) clockPlate.shown = '';   // the screen changed size mid-clock: form it again
}
function placeStars(dt) {
  sky.rot += dt * TURN;
  for (const s of sky.stars) {
    s.x = POLE.x + Math.cos(s.a + sky.rot) * s.r; s.y = POLE.y + Math.sin(s.a + sky.rot) * s.r;
    s.seen = s.x > view.x0 - 4 && s.x < view.x1 + 4 && s.y > view.y0 - 4 && s.y < view.y1 + 4;
  }
}
const PULL = 2.7, LET_GO = 2.3, SPREAD = .3;   // seconds to gather, seconds to drift home, how staggered the starts are
// Where a gathered (or gathering) star is right now. p.fx/fy: where it set off from when that wasn't its place in the sky.
function heldAt(s, out) {
  const p = s.pull, e = easeInOut((p.k - p.wait * SPREAD) / (1 - SPREAD));
  const bx = p.fx ?? s.x, by = p.fy ?? s.y, dx = p.tx - bx, dy = p.ty - by, arc = Math.sin(Math.PI * e) * p.bend;
  out.x = bx + dx * e - dy * arc; out.y = by + dy * e + dx * arc; out.e = e;
  return out;
}
const spot = { x: 0, y: 0, e: 0 };
// Stars settle on `targets` ({x, y, end}). Stars already holding a place move to a new one, so 6:41 flows into 6:42.
function gather(targets) {
  const holding = sky.held.filter(s => s.pull.dir > 0), free = sky.stars.filter(s => s.seen && !s.pull && s.mag < .55);
  for (let i = free.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [free[i], free[j]] = [free[j], free[i]]; }
  targets.forEach((t, i) => {
    const s = holding[i] || free.pop(); if (!s) return;
    let fx = null, fy = null;
    if (s.pull) { heldAt(s, spot); fx = spot.x; fy = spot.y; } else sky.held.push(s);
    s.pull = { tx: t.x, ty: t.y, end: t.end, fx, fy, k: 0, dir: 1, wait: Math.random(), bend: (Math.random() - .5) * .5, speed: fx === null ? 1 : 2 };
  });
  for (const s of holding.slice(targets.length)) release(s);
}
function release(s) { const p = s.pull; if (!p) return; heldAt(s, spot); p.dir = -1; if (p.fx !== null) { p.fx = p.fy = null; p.k = spot.e >= 1 ? 1 : p.k; } p.speed = 1; }
const releaseAll = () => sky.held.forEach(release);
function drawSky(t, dt) {
  placeStars(dt);
  sky.gain += (sky.wanted - sky.gain) * (1 - Math.exp(-dt / 1.2));
  const light = smooth((mood.alt + 7) / 7);                  // the stars go out as the sky lightens
  const base = sky.gain * (1 - .92 * light);
  ctx.fillStyle = ink.line(1);
  for (const s of sky.stars) {
    if (!s.seen || s.pull) continue;
    const a = s.glow * base * (calm ? 1 : .78 + .22 * Math.sin(t * s.sp + s.ph));
    if (a < .02) continue;
    ctx.globalAlpha = a;
    if (s.size < 1.2) ctx.fillRect(s.x - s.size, s.y - s.size, s.size * 2, s.size * 2);
    else { ctx.beginPath(); ctx.arc(s.x, s.y, s.size, 0, TAU); ctx.fill(); }
  }
  // The gathered stars: brighter, and the ones at a stroke's ends and corners larger, like the named stars of a constellation.
  ctx.fillStyle = ink.hot(1);
  for (let i = sky.held.length - 1; i >= 0; i--) {
    const s = sky.held[i], p = s.pull;
    p.k = clamp(p.k + p.dir * p.speed * dt / (p.dir > 0 ? PULL : LET_GO));
    if (p.dir < 0 && p.k <= 0) { s.pull = null; sky.held.splice(i, 1); continue; }
    heldAt(s, spot);
    ctx.globalAlpha = lerp(s.glow * base, .95, spot.e);
    ctx.beginPath(); ctx.arc(spot.x, spot.y, lerp(s.size, p.end ? 5.6 : 3.1, spot.e), 0, TAU); ctx.fill();
  }
  ctx.globalAlpha = 1;
  if (calm) return;
  sky.nextStreak -= dt;                                      // now and then, a shooting star
  if (sky.nextStreak < 0 && base > .5) {
    sky.nextStreak = 40 + Math.random() * 70;
    const a = (.15 + Math.random() * .25) * Math.PI * (Math.random() < .5 ? 1 : -1) + Math.PI / 2;
    sky.streak = { x: lerp(view.x0, view.x1, .15 + Math.random() * .7), y: lerp(view.y0, view.y1, Math.random() * .35), dx: Math.cos(a), dy: Math.sin(a), age: 0 };
  }
  if (sky.streak) {
    const k = sky.streak; k.age += dt;
    const head = easeOut(k.age / .8) * 420, tail = Math.max(0, head - 150), a = smooth(1 - k.age / .9) * base;
    const g = ctx.createLinearGradient(k.x + k.dx * tail, k.y + k.dy * tail, k.x + k.dx * head, k.y + k.dy * head);
    g.addColorStop(0, ink.line(0)); g.addColorStop(1, ink.hot(a));
    ctx.strokeStyle = g; ctx.lineWidth = 2; ctx.lineCap = 'round';
    ctx.beginPath(); ctx.moveTo(k.x + k.dx * tail, k.y + k.dy * tail); ctx.lineTo(k.x + k.dx * head, k.y + k.dy * head); ctx.stroke();
    if (k.age > .9) sky.streak = null;
  }
}

/* ---------- Shared by the plates ---------- */
// life: seconds since the plate took the screen; left: seconds until it gives it up.
const WRITE = 2.6;
const inked = (life, delay = 0, over = WRITE) => clamp((life - delay) / over);
function words(runs, x, y, size, o = {}) {
  return K.write(ctx, runs, x, y, size, { ...o, color: o.hot ? ink.hot(o.a ?? 1) : ink.line(o.a ?? 1), head: ink.hot(1), progress: o.p ?? 1 });
}
const fit = (runs, most) => { const w = K.width(runs); return w <= most ? runs : runs.map(([text, size]) => [text, size * most / w]); };
function line(x0, y0, x1, y1, a, width = 2, p = 1) {
  if (p <= 0) return;
  ctx.strokeStyle = ink.line(a); ctx.lineWidth = width; ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(lerp(x0, x1, p), lerp(y0, y1, p)); ctx.stroke();
}
function halo(x, y, radius, a, hot = false) {
  if (a <= .003 || radius <= 0) return;
  const g = ctx.createRadialGradient(x, y, 0, x, y, radius), c = hot ? ink.hot.bind(ink) : ink.line.bind(ink);
  g.addColorStop(0, c(a)); g.addColorStop(.35, c(a * .42)); g.addColorStop(1, c(0));
  ctx.fillStyle = g; ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
}
function span(seconds, size, unit = .46) {   // 18720 -> 5H 12M, the units set smaller
  seconds = Math.max(0, seconds);
  const h = Math.floor(seconds / 3600), m = Math.floor(seconds % 3600 / 60), small = size * unit;
  return h ? [[String(h), size], ['H', small], [' ', small], [two(m), size], ['M', small]] : [[String(m), size], ['M', small]];
}
const hourWords = ms => { const w = wall(ms); return `${(w.h + 11) % 12 + 1}:${two(w.m)}`; };

/* ---------- The time, in stars ---------- */
const clockPlate = {
  id: 'clock', dur: 11, shown: '', formed: 0, gone: false, stars: .8,
  ready: () => true,
  enter() { this.shown = ''; this.gone = false; },
  draw(life, left, ms) {
    const text = clockWords(ms), leaving = left < LET_GO + .2, size = 380, base = 600;
    if (text !== this.shown && !leaving) {
      this.formed = this.shown ? life - 1.2 : life; this.shown = text;
      if (!calm) gather(K.along(text, 800, base, size, 21, { align: 'center' }));
    }
    if (leaving && !this.gone) { this.gone = true; releaseAll(); }
    const since = life - this.formed, out = smooth(left / 1.5);
    // Once the stars are in place the figure is drawn through them, the way a star chart joins a constellation.
    words(this.shown, 800, base, size, { align: 'center', weight: calm ? .05 : .03, a: (calm ? .9 : .66) * out, p: calm ? 1 : inked(since, 1.7, 1.9) });
    const w = wall(ms);
    words(`${DAYS[w.day]} · ${MONTHS[w.month]} ${w.date}`, 800, 776, 42, { align: 'center', weight: .095, a: .78 * out, p: inked(life, 2.2, 1.8) });
  },
};

/* ---------- The night as a valley: the sun below the horizon, on its way to sunrise ---------- */
const HY = 540, X0 = 300, X1 = 1300, DEEP = 270;
const horizonPlate = {
  id: 'horizon', dur: 30, stars: .62, kept: null,
  // The stretch the sun is in now: from the last sunset to the next sunrise (or, in daylight, sunrise to sunset).
  stretch(ms) {
    if (!data.place) return null;
    if (this.kept && Math.abs(ms - this.kept.at) < 240000) return this.kept.v;
    const { lat, lon } = data.place, times = K.sunTimes(ms, lat, lon), up = K.sun(ms, lat, lon).alt > K.RISE;
    const from = up ? times.lastRise : times.lastSet, to = up ? times.nextSet : times.nextRise;
    let v = null;
    if (from && to && to - from < 86400000) {
      const alts = []; let peak = 0;
      for (let i = 0; i <= 80; i++) { const a = K.sun(lerp(from, to, i / 80), lat, lon).alt - K.RISE; alts.push(a); if (Math.abs(a) > Math.abs(peak)) peak = a; }
      v = { up, from, to, alts, peak: peak || 1 };
    }
    this.kept = { at: ms, v };
    return v;
  },
  ready() { return !!data.place && !!this.stretch(nowMs()); },
  enter() {},
  draw(life, left, ms, t) {
    const v = this.stretch(ms); if (!v) return;
    const { up, from, to, alts, peak } = v, side = up ? -1 : 1;
    const xAt = when => lerp(X0, X1, (when - from) / (to - from));
    const curve = u => { const f = clamp(u) * 80, i = Math.min(79, Math.floor(f)); return HY + side * lerp(alts[i], alts[i + 1], f - i) / peak * DEEP; };
    const done = clamp((ms - from) / (to - from)), sx = lerp(X0, X1, done), sy = curve(done);
    const near = up ? 1 : smooth((mood.alt + 18) / 17);        // how close the sun is to showing
    // First light: a glow on the horizon where the sun will come up, wider and stronger as it gets close.
    ctx.save(); ctx.beginPath(); ctx.rect(view.x0 - 40, view.y0 - 40, view.x1 - view.x0 + 80, HY - view.y0 + 40); ctx.clip();   // 40: the picture wanders a few pixels
    const high = clamp(Math.abs(sy - HY) / DEEP);               // a low sun is small and soft; it grows as it climbs
    halo(up ? sx : X1, HY, 150 + 640 * near, (.05 + .2 * near) * inked(life, .6, 3));   // in the ink's own colour: warm, never grey
    ctx.restore();
    line(90, HY, 1510, HY, .85, 2.4, easeOut(inked(life, 0, 1.6)));
    // An hour mark for every hour of the night, with the clock hour over every third one.
    const p = inked(life, .8), wake = data.wake && data.wake.next * 1000, flag = !up && wake > ms && wake < to ? xAt(wake) : -999;
    const hour = 3600000, first = Math.ceil((from + utcOffset * 1000) / hour) * hour - utcOffset * 1000;
    for (let when = first; when < to; when += hour) {
      const x = xAt(when); if ((x - X0) / (X1 - X0) > p) break;
      const h = wall(when).h, major = h % 3 === 0;
      line(x, HY, x, HY - (major ? 13 : 7), major ? .7 : .4, 1.6);
      if (major && Math.abs(x - flag) > 46 && x - X0 > 30 && X1 - x > 30) words(String((h + 11) % 12 + 1), x, HY - 24, 17, { align: 'center', a: .55 });
    }
    // How deep the twilights go, for a close look.
    const level = -18 - K.RISE;
    if (!up && peak < level) {
      let a = 0, b = 80; while (alts[a] > level) a++; while (alts[b] > level) b--;
      const xl = lerp(X0, X1, (a - (level - alts[a]) / (alts[a - 1] - alts[a])) / 80), xr = lerp(X0, X1, (b + (level - alts[b]) / (alts[b + 1] - alts[b])) / 80), y = HY + level / peak * DEEP;
      const dusk = ctx.createLinearGradient(0, HY, 0, y); dusk.addColorStop(0, ink.line(.2 * inked(life, 1, 2))); dusk.addColorStop(1, ink.line(0));
      ctx.fillStyle = dusk; ctx.beginPath(); ctx.moveTo(X0, HY); ctx.lineTo(xl, y); ctx.lineTo(xr, y); ctx.lineTo(X1, HY); ctx.closePath(); ctx.fill();   // twilight: the sky still holds some light down to here
      ctx.setLineDash([3, 9]); line(xl, y, xr, y, .4, 1.4, inked(life, 1.6, 1.6)); ctx.setLineDash([]);
      words('TRUE NIGHT BELOW THIS LINE', (xl + xr) / 2, y + 30, 15, { align: 'center', a: .5, p: inked(life, 2.4, 1.4), track: 34 });
    }
    // The valley itself: faint where the sun has been, bright and moving where it has still to go.
    const drawn = easeInOut(inked(life, .5, 2.8));
    ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.lineWidth = 2.2;
    const path = (u0, u1) => { ctx.beginPath(); for (let i = 0; i <= 60; i++) { const u = lerp(u0, u1, i / 60); ctx[i ? 'lineTo' : 'moveTo'](lerp(X0, X1, u), curve(u)); } ctx.stroke(); };
    ctx.strokeStyle = ink.line(.4); path(0, Math.min(done, drawn));
    if (drawn > done) { ctx.strokeStyle = ink.line(.9); ctx.setLineDash([16, 13]); ctx.lineDashOffset = calm ? 0 : -t * 14; path(done, drawn); ctx.setLineDash([]); ctx.lineDashOffset = 0; }
    for (const [x, on] of [[X0, true], [X1, drawn >= 1]]) if (on) { ctx.fillStyle = ink.line(.9); ctx.beginPath(); ctx.arc(x, HY, 5, 0, TAU); ctx.fill(); }
    // The sun.
    const lit = easeOut(inked(life, 1.2, 1.4)), beat = calm ? 1 : 1 + .05 * Math.sin(t * 1.3);
    halo(sx, sy, (70 + 150 * near) * (.5 + .5 * high) * beat, (.34 + .3 * near) * (.62 + .38 * high) * lit, true);
    ctx.fillStyle = ink.hot(lit); ctx.beginPath(); ctx.arc(sx, sy, 13 * lit, 0, TAU); ctx.fill();
    // Each end of the night, named beside its end of the line.
    const names = up ? ['SUNRISE', 'SUNSET'] : ['SUNSET', 'SUNRISE'], ty = up ? -84 : 40, pn = inked(life, 1.4, 1.6);
    words(names[0], X0 - 26, HY + ty, 20, { align: 'right', a: .6, p: pn, track: 22 }); words(hourWords(from), X0 - 26, HY + ty + 48, 34, { align: 'right', a: .85, p: pn });
    words(names[1], X1 + 26, HY + ty, 20, { a: .6, p: pn, track: 22 }); words(hourWords(to), X1 + 26, HY + ty + 48, 34, { a: .95, p: pn, hot: near > .4 });
    // The alarm, flagged where it falls in the night.
    if (flag > 0) {
      const pf = easeOut(inked(life, 2, 1.2));
      line(flag, HY, flag, HY - 74, .9, 2, pf);
      if (pf >= 1) { ctx.fillStyle = ink.hot(.95); ctx.beginPath(); ctx.moveTo(flag, HY - 74); ctx.lineTo(flag - 24, HY - 64); ctx.lineTo(flag, HY - 54); ctx.closePath(); ctx.fill(); }
      words(`ALARM ${hourWords(wake)}`, flag, HY - 92, 22, { align: 'center', a: .9, p: inked(life, 2.6, 1.2), track: 20 });
    }
    // The one number to read from bed.
    // The alarm when one is coming tonight (in summer it falls after sunrise, off the end of the line); else the sun.
    const alarm = wake > ms && wake - ms < (up ? 3 : 16) * 3600000, big = (alarm ? wake - ms : to - ms) / 1000;
    const label = alarm ? 'UNTIL THE ALARM' : up ? 'OF DAYLIGHT LEFT' : 'UNTIL SUNRISE', by = up ? 760 : 290;
    words(span(big, 190), 800, by, 190, { align: 'center', weight: .07, a: 1, p: inked(life, .3, 2.2) });
    words(label, 800, by + 82, 44, { align: 'center', weight: .095, a: .85, p: inked(life, 1.8, 1.6), track: 24 });
  },
};

/* ---------- The weather outside, as it is ---------- */
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
const falling = code => [71, 73, 75, 77, 85, 86].includes(code) ? 'snow' : code >= 95 ? 'storm' : (code >= 51 && code <= 67) || (code >= 80 && code <= 82) ? 'rain' : code === 45 || code === 48 ? 'fog' : '';
const weatherPlate = {
  id: 'weather', dur: 32, stars: .9, wind: [], bits: [], kind: '', bolt: null, nextBolt: 5,
  ready: () => !!data.weather,
  enter() {
    const w = data.weather, rand = Math.random;
    this.kind = falling(w.code);
    this.stars = this.kind ? .12 : lerp(.95, .12, w.cloud / 100);             // an overcast sky shows no stars
    const spanX = view.x1 - view.x0, spanY = view.y1 - view.y0;
    this.wind = Array.from({ length: calm ? 50 : 120 }, () => ({ x: view.x0 + rand() * spanX, y: view.y0 + rand() * spanY, trail: [], age: rand() * 6, life: 4 + rand() * 5 }));
    const hard = this.kind === 'snow' ? w.snow / 1.2 : w.rain / 4;             // 0 a trace, 1 heavy
    const count = !this.kind || this.kind === 'fog' ? 0 : Math.round((this.kind === 'snow' ? lerp(130, 520, clamp(hard)) : lerp(90, 420, clamp(hard))) * (calm ? .4 : 1));
    this.bits = Array.from({ length: count }, () => ({ x: view.x0 + rand() * spanX, y: view.y0 + rand() * spanY, z: .25 + .75 * rand(), ph: rand() * TAU }));
  },
  draw(life, left, ms, t, dt) {
    const w = data.weather; if (!w) return;
    const from = w.wind_from * RAD, wx = -Math.sin(from), wy = Math.cos(from);   // the screen as a map, north at the top
    const speed = clamp(26 + w.wind * 9, 26, 330), spanX = view.x1 - view.x0, spanY = view.y1 - view.y0, show = smooth(life / 2.5);
    // The wind: threads of air moving the way and at the speed it is really blowing, wandering a little as air does.
    ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.lineWidth = 1.5;
    for (const s of this.wind) {
      const bend = (K.noise(s.x * .0016 + 9, s.y * .0016 + t * .03) - .5) * 2.1, c = Math.cos(bend), n = Math.sin(bend);
      s.x += (wx * c - wy * n) * speed * dt; s.y += (wx * n + wy * c) * speed * dt; s.age += dt;
      s.trail.push(s.x, s.y); if (s.trail.length > 44) s.trail.splice(0, 2);
      const out = s.x < view.x0 - 60 || s.x > view.x1 + 60 || s.y < view.y0 - 60 || s.y > view.y1 + 60;
      if (out || s.age > s.life) { if (out || s.age > s.life + 1) { s.x = view.x0 + Math.random() * spanX; s.y = view.y0 + Math.random() * spanY; s.trail = []; s.age = 0; } }
      if (s.trail.length < 6) continue;
      ctx.strokeStyle = ink.line((this.kind ? .2 : .36) * show * smooth(s.age / 1.2) * smooth(s.life + 1 - s.age));
      ctx.beginPath(); ctx.moveTo(s.trail[0], s.trail[1]); for (let i = 2; i < s.trail.length; i += 2) ctx.lineTo(s.trail[i], s.trail[i + 1]); ctx.stroke();
    }
    // What is falling.
    if (this.kind === 'snow') {
      ctx.fillStyle = ink.hot(1);
      for (const b of this.bits) {
        b.y += (38 + 95 * b.z) * dt; b.x += (wx * (14 + w.wind * 5) * b.z + Math.sin(t * (.6 + b.z) + b.ph) * 16 * b.z) * dt;
        if (b.y > view.y1 + 8) { b.y = view.y0 - 8; b.x = view.x0 + Math.random() * spanX; }
        if (b.x > view.x1 + 8) b.x -= spanX + 16; else if (b.x < view.x0 - 8) b.x += spanX + 16;
        ctx.globalAlpha = (.2 + .7 * b.z * b.z) * show;
        ctx.beginPath(); ctx.arc(b.x, b.y, .9 + 3.3 * b.z * b.z, 0, TAU); ctx.fill();
      }
      ctx.globalAlpha = 1;
    } else if (this.kind === 'rain' || this.kind === 'storm') {
      const lean = wx * clamp(w.wind / 30) * .55;
      ctx.lineWidth = 1.5; ctx.strokeStyle = ink.line(1);
      for (const b of this.bits) {
        const v = 760 + 520 * b.z, len = 22 + 34 * b.z;
        b.y += v * dt; b.x += v * lean * dt;
        if (b.y > view.y1 + 60) { b.y = view.y0 - 60 * Math.random() - 10; b.x = view.x0 - 200 + Math.random() * (spanX + 400); }
        ctx.globalAlpha = (.14 + .4 * b.z) * show;
        ctx.beginPath(); ctx.moveTo(b.x, b.y); ctx.lineTo(b.x - lean * len, b.y - len); ctx.stroke();
      }
      ctx.globalAlpha = 1;
    } else if (this.kind === 'fog') {
      for (let i = 0; i < 6; i++) {
        const y = lerp(view.y0, view.y1, (i + .5) / 6) + Math.sin(t * .11 + i * 2.1) * 26, h = 150 + 50 * Math.sin(i * 1.7);
        const g = ctx.createLinearGradient(0, y - h, 0, y + h); g.addColorStop(0, ink.line(0)); g.addColorStop(.5, ink.line(.075 * show)); g.addColorStop(1, ink.line(0));
        ctx.fillStyle = g; ctx.fillRect(view.x0 - 40, y - h, spanX + 80, h * 2);
      }
    }
    if (this.kind === 'storm' && !calm) {     // now and then, lightning
      this.nextBolt -= dt;
      if (this.nextBolt < 0) {
        this.nextBolt = 7 + Math.random() * 9;
        const pts = []; let x = lerp(view.x0, view.x1, .15 + Math.random() * .7), y = view.y0;
        while (y < 520) { pts.push(x, y); x += (Math.random() - .5) * 90; y += 24 + Math.random() * 50; }
        this.bolt = { pts, age: 0 };
      }
      if (this.bolt) {
        const b = this.bolt; b.age += dt; const a = b.age < .09 ? 1 : smooth(1 - (b.age - .09) / .5);
        ctx.strokeStyle = ink.hot(a); ctx.lineWidth = 2.6; ctx.beginPath(); ctx.moveTo(b.pts[0], b.pts[1]); for (let i = 2; i < b.pts.length; i += 2) ctx.lineTo(b.pts[i], b.pts[i + 1]); ctx.stroke();
        ctx.fillStyle = ink.line(.07 * a); ctx.fillRect(view.x0 - 40, view.y0 - 40, spanX + 80, spanY + 80);
        if (b.age > .6) this.bolt = null;
      }
    }
    // The temperature, what the sky is doing, and one more line that changes: how it feels now, then what the day brings.
    const size = 330, figure = [[String(w.temp), size], ['°', size]];
    words(figure, 800 + K.width('°', size) * .16, 500, size, { align: 'center', weight: .062, p: inked(life, .2, 2.4) });
    words(K.plain(w.words), 800, 622, 60, { align: 'center', weight: .095, a: .95, p: inked(life, 1.5, 1.6), track: 22 });
    const calmAir = w.wind < 3, feels = Math.abs(w.feels - w.temp) >= 3 ? `FEELS ${w.feels}°` : '';
    const windy = calmAir ? 'STILL AIR' : `WIND ${COMPASS[Math.round(w.wind_from / 45) % 8]} ${w.wind} ${K.plain(w.speed_unit)}`;
    const ahead = w.day ? `${K.plain(w.day.label)} ${w.day.high}° / ${w.day.low}°${w.day.chance >= 25 ? ` · ${K.plain(w.day.falling)} ${w.day.chance}%` : ''}` : '';
    const lines = [[feels, windy].filter(Boolean).join(' · '), ahead].filter(Boolean), turn = 8, at = Math.max(0, life - 3);
    const which = Math.floor(at / turn) % lines.length, into = at % turn;
    words(lines[which], 800, 716, 42, { align: 'center', weight: .095, a: .85 * smooth((turn - into) / .7), p: lines.length > 1 || at < turn ? clamp(into / 1.4) : 1, track: 20 });
  },
};

/* ---------- Jarvis ---------- */
const orbPlate = {
  id: 'orb', dur: 24, stars: .6, awake: 0, rings: [], breath: 0, yaw: 0,
  ready: () => true,
  enter() { this.rings = []; },
  line() {
    const doing = busy(), j = data.jobs || {}, n = (count, word) => `${count} ${word}${count === 1 ? '' : 'S'}`;
    if (doing) return [doing.toUpperCase()];
    if (!reachable()) return ["CAN'T REACH JARVIS"];
    const night = wall(nowMs()).h < 12 ? 'OVERNIGHT' : 'THIS EVENING', out = [];
    if (j.done) out.push(`${n(j.done, 'JOB')} FINISHED ${night}`);
    if (j.failed) out.push(`${n(j.failed, 'JOB')} ${j.failed === 1 ? 'NEEDS' : 'NEED'} A LOOK`);
    if (j.running) out.push(`${n(j.running, 'JOB')} STILL RUNNING`);
    return out.length ? out : ['STANDING WATCH'];
  },
  draw(life, left, ms, t, dt) {
    const doing = busy(), level = performance.now() - jarvis.levelAt < 400 ? jarvis.level : 0;
    this.awake += ((doing ? 1 : 0) - this.awake) * (1 - Math.exp(-dt / .5));
    const pace = lerp(.32, 1, this.awake), show = smooth(life / 2.2);
    this.breath += dt * TAU / 5.4; this.yaw += dt * .06 * pace;
    const breath = Math.sin(this.breath), unit = 258 * (1 + .018 * breath * (1 - this.awake)), cx = 800, cy = 392;
    // A ring of light leaves him with every breath out.
    if (!calm && Math.sin(this.breath - dt * TAU / 5.4) < .95 && breath >= .95) this.rings.push(0);
    ctx.lineWidth = 1.4;
    this.rings = this.rings.filter(age => age < 6).map(age => {
      const k = age / 6; ctx.strokeStyle = ink.line(.3 * (1 - k) * (1 - k) * show);
      ctx.beginPath(); ctx.arc(cx, cy, unit * (.95 + .9 * easeOut(k)), 0, TAU); ctx.stroke();
      return age + dt;
    });
    halo(cx, cy, unit * 1.45, (.05 + .03 * breath + .08 * this.awake) * show);
    K.orbBudget.scale = scale; K.orbBudget.max = Math.min(1100, Math.max(320, Math.round(H * .8)));
    ctx.save(); ctx.translate(cx, cy);
    const glowed = lerp(.4 + .1 * breath, .85, this.awake) * show;
    const drew = window.J.shellOrb && window.J.shellOrb.draw(ctx, unit, { dt: dt * pace, listening: doing === 'listening' ? 1 : 0, thinking: doing === 'thinking' ? 1 : 0,
      speaking: doing === 'speaking' ? 1 : 0, level, color: ink.rgb.map(v => v * ink.gain), yaw: this.yaw, pitch: .2, density: 1, alpha: glowed, still: calm });
    ctx.restore();
    if (!drew) {                              // no 3D here: three plain rings stand in for him
      ctx.lineWidth = 2;
      for (const [r, a] of [[.82, .8], [.6, .45], [.36, .25]]) { ctx.strokeStyle = ink.line(a * glowed); ctx.beginPath(); ctx.arc(cx, cy, unit * r, 0, TAU); ctx.stroke(); }
    }
    const lines = this.line(), turn = 7, at = Math.max(0, life - 1.6), which = Math.floor(at / turn) % lines.length, into = at % turn;
    const single = lines.length === 1 && at >= turn;
    words(fit([[lines[which], 50]], 1300), 800, 800, 50, { align: 'center', weight: .095, a: .9 * (single ? 1 : smooth((turn - into) / .7)), p: single ? 1 : clamp(into / 1.5), track: 24, hot: !!doing });
  },
};

/* ---------- The next launch ---------- */
function padArt() {
  const nose = []; for (let i = 0; i <= 10; i++) { const h = i / 10; nose.push(330 - 28 * (1 - Math.pow(h, 1.75)), 404 - 86 * h); }
  const right = []; for (let i = nose.length - 2; i >= 0; i -= 2) right.push(660 - nose[i], nose[i + 1]);
  const rocket = [[308, 744, 308, 470, 302, 452, ...nose, ...right.slice(2), 358, 452, 352, 470, 352, 744],
    [308, 470, 352, 470], [308, 532, 352, 532], [302, 404, 358, 404],
    [308, 688, 288, 744, 308, 744], [352, 688, 372, 744, 352, 744], [308, 506, 296, 506], [352, 506, 364, 506]];
  const zig = [404, 770]; for (let y = 730, side = 1; y >= 372; y -= 40, side ^= 1) zig.push(side ? 432 : 404, Math.max(372, y));
  const tank = []; for (let i = 0; i <= 28; i++) tank.push(214 + 22 * Math.cos(i / 28 * TAU), 738 + 22 * Math.sin(i / 28 * TAU));
  const pad = [[96, 770, 664, 770], [296, 770, 306, 744, 354, 744, 364, 770], [404, 770, 404, 372, 432, 372, 432, 770], zig,
    [404, 486, 360, 486], [404, 622, 354, 622], [418, 372, 418, 322],
    [150, 770, 150, 340], [588, 770, 588, 340], [308, 716, 352, 716],
    tank, [202, 757, 198, 770], [226, 757, 230, 770], [480, 770, 480, 736, 546, 736, 546, 770], [498, 736, 498, 722, 528, 722, 528, 736]];
  return { rocket: K.drawing(rocket), pad: K.drawing(pad) };
}
const launchPlate = {
  id: 'launch', dur: 30, stars: .8, art: null, vapour: [], fire: [],
  ready: () => !!data.launch && data.launch.net * 1000 > nowMs() - 100000,
  enter() { this.art = this.art || padArt(); this.vapour = []; this.fire = []; },
  draw(life, left, ms, t, dt) {
    const l = data.launch; if (!l) return;
    const T = l.net - ms / 1000, flying = l.exact && T <= 0, up = flying ? Math.min(1500, 14 * T * T) : 0;   // it leaves the pad on the second
    halo(330, 560 - up, 300, .09 * smooth(life / 2), false);
    ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.lineWidth = 2; ctx.strokeStyle = ink.line(.62);
    K.trace(ctx, this.art.pad, inked(life, 0, 3), 4);
    ctx.save(); ctx.translate(0, -up); ctx.strokeStyle = ink.line(1); ctx.lineWidth = 2.3;
    K.trace(ctx, this.art.rocket, inked(life, 1, 2.4), 3); ctx.restore();
    if (Math.floor(t * .7) % 2 === 0) { ctx.fillStyle = ink.hot(inked(life, 2.6, .5)); ctx.beginPath(); ctx.arc(418, 316, 3.4, 0, TAU); ctx.fill(); }
    // Cold oxygen boiling off the tanks drifts away from the rocket while it waits.
    if (!calm && !flying && life > 3 && Math.random() < dt * 26) this.vapour.push({ x: 354, y: 540 + Math.random() * 120, vx: 10 + Math.random() * 22, vy: -3 - Math.random() * 12, age: 0, life: 2.5 + Math.random() * 3.5, r: .8 + Math.random() * 1.5 });
    if (flying && !calm) for (let i = 0; i < 5; i++) this.fire.push({ x: 318 + Math.random() * 24, y: 748 - up, vx: (Math.random() - .5) * 60, vy: 240 + Math.random() * 200, age: 0, life: .5 + Math.random() * .7, r: 3 + Math.random() * 6 });
    for (const [list, hot] of [[this.vapour, false], [this.fire, true]]) {
      ctx.fillStyle = hot ? ink.hot(1) : ink.line(1);
      for (let i = list.length - 1; i >= 0; i--) {
        const b = list[i]; b.age += dt; if (b.age > b.life) { list.splice(i, 1); continue; }
        b.x += b.vx * dt; b.y += b.vy * dt;
        ctx.globalAlpha = (hot ? .8 : .34) * smooth(b.age / .5) * (1 - b.age / b.life);
        ctx.beginPath(); ctx.arc(b.x, b.y, b.r * (1 + b.age * (hot ? 1.5 : .5)), 0, TAU); ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    // The count, the mission, and where and when in this room's own time.
    const x = 716, most = 800;
    let count;
    if (flying) count = [['LIFTOFF', 150]];
    else if (!l.exact) { const d = Math.max(1, Math.round(T / 86400)); count = [['T-', 84], [String(d), 170], [d === 1 ? ' DAY' : ' DAYS', 84]]; }
    else if (T < 86400) count = [['T-', 84], [`${Math.floor(T / 3600)}:${two(Math.floor(T % 3600 / 60))}:${two(Math.floor(T % 60))}`, 170]];
    else count = [['T-', 84], [String(Math.floor(T / 86400)), 170], ['D ', 80], [String(Math.floor(T % 86400 / 3600)), 170], ['H ', 80], [two(Math.floor(T % 3600 / 60)), 170], ['M', 80]];
    words(fit(count, most), x, 436, 170, { weight: .07, p: inked(life, .4, 2.2), hot: flying });
    words(fit([[K.plain(l.mission || l.name), 62]], most), x, 548, 62, { weight: .095, a: .95, p: inked(life, 1.6, 1.6), track: 20 });
    const place = K.plain(String(l.site || '').split(',')[0]);
    words(fit([[[K.plain(l.rocket), place].filter(Boolean).join(' · '), 32]], most), x, 626, 34, { weight: .1, a: .8, p: inked(life, 2.2, 1.4), track: 22 });
    const w = wall(l.net * 1000), when = l.exact ? `${DAYS[w.day]} ${hourWords(l.net * 1000)} ${w.h < 12 ? 'AM' : 'PM'}` : `${MONTHS[w.month]} ${w.date}`;
    words(fit([[when + (l.status === 'Go' ? ' · GO FOR LAUNCH' : ''), 32]], most), x, 688, 34, { weight: .1, a: .8, p: inked(life, 2.6, 1.4), track: 22 });
  },
};

/* ---------- The space station, over the Earth as it is lit right now ---------- */
const vec = (lat, lon) => { const p = lat * RAD, l = lon * RAD, c = Math.cos(p); return [c * Math.cos(l), c * Math.sin(l), Math.sin(p)]; };
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const unit = a => { const n = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / n, a[1] / n, a[2] / n]; };
const EARTH = 3958.8;   // miles
const stationPlate = {
  id: 'station', dur: 32, stars: .8, land: null, mesh: null, look: null,
  ready() { return !!this.at(nowMs() / 1000) && !!window.NIGHT_LAND; },
  // Where the station is at a moment (seconds): a point on the unit sphere, and how high. null outside what was fetched.
  at(when) {
    const track = data.iss && data.iss.track; if (!track || when < track[0][0] || when > track[track.length - 1][0]) return null;
    let i = 1; while (i < track.length - 1 && track[i][0] < when) i++;
    const a = track[i - 1], b = track[i], k = (when - a[0]) / (b[0] - a[0] || 1), va = vec(a[1], a[2]), vb = vec(b[1], b[2]);
    return { v: unit([lerp(va[0], vb[0], k), lerp(va[1], vb[1], k), lerp(va[2], vb[2], k)]), up: lerp(a[3], b[3], k), speed: lerp(a[4] || 0, b[4] || 0, k) };
  },
  enter() {
    if (!this.land) {
      this.land = window.NIGHT_LAND.map(flat => { const out = []; for (let i = 0; i < flat.length; i += 2) out.push(vec(flat[i + 1], flat[i])); return out; });
      this.mesh = [];
      for (let lon = -180; lon < 180; lon += 30) { const l = []; for (let lat = -84; lat <= 84; lat += 4) l.push(vec(lat, lon)); this.mesh.push(l); }
      for (let lat = -60; lat <= 60; lat += 30) { const l = []; for (let lon = -180; lon <= 180; lon += 4) l.push(vec(lat, lon)); this.mesh.push(l); }
    }
    this.look = null;
  },
  draw(life, left, ms, t, dt) {
    const here = this.at(ms / 1000); if (!here) return;
    const cx = 500, cy = 452, R = 318, v = here.v;
    // Look at the globe from above a point a little ahead of the station, so its road ahead is in view.
    const lat = Math.asin(v[2]) / RAD, lon = Math.atan2(v[1], v[0]) / RAD, want = vec(lat * .5, lon + 22);
    this.look = this.look ? unit(this.look.map((c, i) => c + (want[i] - c) * Math.min(1, dt * .6))) : want;
    const f = this.look, east = unit([-f[1], f[0], 0]), north = [f[1] * east[2] - f[2] * east[1], f[2] * east[0] - f[0] * east[2], f[0] * east[1] - f[1] * east[0]];
    const sunAt = K.sun(ms, 0, 0), sunV = vec(sunAt.dec, sunAt.sublon), show = smooth(life / 2);
    const px = p => cx + R * dot(p, east), py = p => cy - R * dot(p, north);
    // Draws the parts of each line that face us; `pick` says which points belong to this pass (day side, night side).
    const strokes = (lines, pick) => { ctx.beginPath(); for (const l of lines) { let pen = false; for (const p of l) { if (dot(p, f) > .02 && (!pick || pick(p))) { ctx[pen ? 'lineTo' : 'moveTo'](px(p), py(p)); pen = true; } else pen = false; } } ctx.stroke(); };
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    halo(cx, cy, R * 1.5, .1 * show);
    ctx.fillStyle = '#000'; ctx.beginPath(); ctx.arc(cx, cy, R, 0, TAU); ctx.fill();          // the globe hides the stars behind it
    const g = ctx.createRadialGradient(cx + R * dot(sunV, east), cy - R * dot(sunV, north), R * .1, cx + R * dot(sunV, east), cy - R * dot(sunV, north), R * 1.35);
    g.addColorStop(0, ink.line(.2 * show * Math.max(0, dot(sunV, f) + .35))); g.addColorStop(1, ink.line(0));
    ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, R, 0, TAU); ctx.clip(); ctx.fillStyle = g; ctx.fillRect(cx - R, cy - R, R * 2, R * 2); ctx.restore();   // daylight
    ctx.lineWidth = 1; ctx.strokeStyle = ink.line(.16 * show); strokes(this.mesh);
    ctx.lineWidth = 1.5; ctx.strokeStyle = ink.line(.5 * show); strokes(this.land, p => dot(p, sunV) <= 0);
    ctx.lineWidth = 1.8; ctx.strokeStyle = ink.line(.95 * show); strokes(this.land, p => dot(p, sunV) > 0);
    ctx.lineWidth = 2.2; ctx.strokeStyle = ink.line(.85); ctx.beginPath(); ctx.arc(cx, cy, R, -Math.PI / 2, -Math.PI / 2 + TAU * easeInOut(inked(life, 0, 2))); ctx.stroke();
    // Home.
    const place = data.place, home = place && vec(place.lat, place.lon);
    if (home && dot(home, f) > .02) {
      ctx.strokeStyle = ink.hot(.9 * show); ctx.lineWidth = 1.8; ctx.beginPath(); ctx.arc(px(home), py(home), 8, 0, TAU); ctx.stroke();
      ctx.fillStyle = ink.hot(.9 * show); ctx.beginPath(); ctx.arc(px(home), py(home), 2.4, 0, TAU); ctx.fill();
    }
    // Its path: fading behind it, dotted ahead of it.
    const road = (from, to, step) => { const l = []; for (let s = from; s <= to; s += step) { const q = this.at(ms / 1000 + s); if (q) l.push(q.v); } return [l]; };
    ctx.lineWidth = 2; ctx.strokeStyle = ink.line(.5 * show); strokes(road(-540, 0, 30));
    ctx.setLineDash([2, 10]); ctx.strokeStyle = ink.hot(.8 * show * inked(life, 1.5, 2)); strokes(road(0, 3300, 30)); ctx.setLineDash([]);
    const sx = px(v), sy = py(v), beat = (t % 2.4) / 2.4;
    ctx.strokeStyle = ink.hot(.7 * (1 - beat) * show); ctx.lineWidth = 1.6; ctx.beginPath(); ctx.arc(sx, sy, 8 + 26 * easeOut(beat), 0, TAU); ctx.stroke();
    halo(sx, sy, 46, .5 * show, true);
    ctx.fillStyle = ink.hot(show); ctx.beginPath(); ctx.arc(sx, sy, 5.5, 0, TAU); ctx.fill();
    // How far it is from this room, counted as it moves.
    const x = 930, metric = data.weather && data.weather.unit === 'C', k = metric ? 1.609344 : 1, far = home ? Math.acos(clamp(dot(v, home), -1, 1)) * EARTH : here.up;
    const overhead = home && dot(v, home) > EARTH / (EARTH + here.up);
    words('SPACE STATION', x, 300, 56, { p: inked(life, .4, 1.8), track: 22 });
    words(fit([[Math.round(far * k).toLocaleString('en-US'), 160], [metric ? ' KM' : ' MI', 72]], 600), x, 506, 160, { weight: .07, p: inked(life, 1, 2), hot: overhead });
    words(fit([[!home ? 'ABOVE THE GROUND' : overhead ? 'AWAY · ABOVE YOUR HORIZON NOW' : 'FROM THIS ROOM', 40]], 620), x, 580, 40, { weight: .095, a: .85, p: inked(life, 2, 1.5), track: 22, hot: overhead });
    const fast = here.speed ? ` · ${(Math.round(here.speed * k / 100) * 100).toLocaleString('en-US')} ${metric ? 'KM/H' : 'MPH'}` : '';
    if (home) words(`${Math.round(here.up * k)} ${metric ? 'KM' : 'MI'} UP${fast}`, x, 654, 32, { weight: .1, a: .72, p: inked(life, 2.5, 1.5), track: 22 });
  },
};

/* ---------- Which plate has the screen ---------- */
const PLATES = { clock: clockPlate, horizon: horizonPlate, weather: weatherPlate, orb: orbPlate, launch: launchPlate, station: stationPlate };
const ORDER = ['horizon', 'weather', 'orb', 'launch', 'station'];
const stageNow = { plate: clockPlate, since: 0, dur: clockPlate.dur, next: 0, held: 0 };
function take(plate, t) {
  if (plate !== clockPlate) releaseAll();   // however the clock was left, its stars go home
  stageNow.plate = plate; stageNow.since = t; stageNow.dur = plate.dur; plate.enter(); sky.wanted = plate.stars;
}
function direct(t) {
  const s = stageNow, doing = busy();
  if (pinned && PLATES[pinned]) {          // ?plate=...: that plate as soon as it has its data, and nothing else
    const want = PLATES[pinned];
    if (s.plate !== want && want.ready()) take(want, t);
    if (s.plate === want) s.dur = t - s.since + 1e6; else if (t - s.since >= s.dur) take(clockPlate, t);
    return;
  }
  if (doing && s.plate !== orbPlate) { s.dur = Math.min(s.dur, t - s.since + .8); s.jump = true; }      // he is talking: the orb comes forward
  if (doing && s.plate === orbPlate) s.dur = Math.max(s.dur, t - s.since + 5);
  if (t - s.since < s.dur) return;
  if (stale && !doing) return location.reload();
  if (s.jump) { s.jump = false; return take(orbPlate, t); }
  if (s.plate !== clockPlate) return take(clockPlate, t);
  for (let i = 0; i < ORDER.length; i++) {
    const plate = PLATES[ORDER[(s.next + i) % ORDER.length]];
    if (plate.ready()) { s.next = (s.next + i + 1) % ORDER.length; return take(plate, t); }
  }
  take(clockPlate, t);
}

/* ---------- Drawing a frame ---------- */
function resize() {
  const ratio = Math.min(window.devicePixelRatio || 1, 2200 / Math.max(1, innerWidth));
  W = cv.width = Math.round(innerWidth * ratio); H = cv.height = Math.round(innerHeight * ratio);
  scale = Math.min(W / SW, H / SH);
  const ox = (W - SW * scale) / 2, oy = (H - SH * scale) / 2;
  view = { x0: -ox / scale, y0: -oy / scale, x1: (W - ox) / scale, y1: (H - oy) / scale, ox, oy };
  glowA.width = Math.ceil(W / 4); glowA.height = Math.ceil(H / 4); glowB.width = Math.ceil(W / 10); glowB.height = Math.ceil(H / 10);
  seedSky();
}
const canBlur = typeof ctx.filter === 'string';
function bloom() {   // light spreads: a tight glow round every line and a wide soft one behind it
  if (!canBlur) return;
  gA.filter = `blur(${Math.max(1.5, 2.6 * scale)}px)`; gA.globalCompositeOperation = 'copy'; gA.drawImage(cv, 0, 0, glowA.width, glowA.height);
  gB.filter = `blur(${Math.max(2, 4.5 * scale)}px)`; gB.globalCompositeOperation = 'copy'; gB.drawImage(glowA, 0, 0, glowB.width, glowB.height);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'lighter';
  ctx.globalAlpha = .55; ctx.drawImage(glowA, 0, 0, W, H);
  ctx.globalAlpha = .42; ctx.drawImage(glowB, 0, 0, W, H);
  ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
}
let last = performance.now(), drawnAt = 0, clock = 0, hintUntil = 0, black = false, said = '', frames = 0, cost = 0;
function frame(stamp) {
  requestAnimationFrame(frame);
  const rate = cost > 26 ? 20 : cost > 16 ? 30 : FPS;      // a frame that takes long to draw: draw fewer of them
  if (stamp - drawnAt < 1000 / rate - 3 || document.hidden) return;
  const dt = Math.min(.1, (stamp - last) / 1000); last = drawnAt = stamp; clock += dt;
  const ms = nowMs();
  feel(ms, dt);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
  if (mood.dark >= 1) { if (!black) { ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H); black = true; } drawnAt = stamp + 400; return; }   // nobody here: a black screen, checked twice a second
  black = false; frames++;
  ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
  direct(clock);
  // Nothing sits still for long: the whole picture wanders a few pixels, slowly, so no line rests on the same dots all night.
  const dx = calm ? 0 : Math.sin(clock / 97) * 10, dy = calm ? 0 : Math.cos(clock / 131) * 7;
  ctx.setTransform(scale, 0, 0, scale, view.ox + dx * scale, view.oy + dy * scale);
  drawSky(clock, dt);
  const s = stageNow, life = clock - s.since, left = s.dur - life;
  ctx.save(); ctx.globalAlpha = smooth(left / 1.1);
  s.plate.draw(life, left, ms, clock, dt);
  ctx.restore();
  if (clock < hintUntil) words('CLICK FOR THE AGENT BOARD', 800, 872, 18, { align: 'center', a: .7 * smooth((hintUntil - clock) / .8), track: 26 });
  bloom();
  if (mood.dark > 0) { ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.fillStyle = `rgba(0,0,0,${smooth(mood.dark)})`; ctx.fillRect(0, 0, W, H); }
  const saying = clockWords(ms);
  if (saying !== said) { said = saying; document.getElementById('say').textContent = `${saying} ${wall(ms).h < 12 ? 'AM' : 'PM'}`; }
  cost += (performance.now() - stamp - cost) * .04;
}

/* ---------- Leaving, staying awake, starting ---------- */
function leave() {
  try { localStorage.setItem('jarvis-night-hold', String(Date.now())); } catch (error) { /* private window */ }
  location.assign('/board');
}
document.getElementById('leave').addEventListener('click', leave);
let moved = 0;
addEventListener('pointermove', () => { if (++moved > 3) { hintUntil = clock + 3.5; document.body.classList.add('pointing'); clearTimeout(leave.timer); leave.timer = setTimeout(() => { document.body.classList.remove('pointing'); moved = 0; }, 3500); } });
async function stayAwake() {
  try { const lock = await navigator.wakeLock.request('screen'); lock.addEventListener('release', () => { if (!document.hidden) stayAwake(); }); } catch (error) { /* the laptop's own settings decide */ }
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) { last = performance.now(); stayAwake(); } });
addEventListener('resize', resize);
resize(); take(clockPlate, 0);
refresh(); listen(); stayAwake(); checkVersion(); setInterval(checkVersion, 180000);
requestAnimationFrame(frame);
window.nightDisplay = { get data() { return data; }, get frames() { return frames; }, mood, sky, jarvis, stage: stageNow };   // for the browser check
})();
