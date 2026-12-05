/* The night display's kit (hud/night.html): everything the plates in night.js draw with.
   - Lettering: one alphabet of single pen strokes, so words, numbers and drawings are all the same line of light.
     Every glyph is a few strokes on a 100-unit cap height; the browser measures the curves once at start-up and
     from then on a glyph is plain points, which is what lets a word write itself on and stars settle along it.
   - The sun: where it is for a place and a time, and when it next crosses the horizon.
   - The ink: one colour that runs from deep red at night to amber as morning comes.
   Written for an old browser too: the projector's own web view is Chrome 66, which has no ?? and no ?. */
'use strict';
(() => {
const TAU = Math.PI * 2, RAD = Math.PI / 180;
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const lerp = (a, b, t) => a + (b - a) * t;
const or = (value, other) => value == null ? other : value;   // value ?? other, for the projector's old browser
const smooth = t => { t = clamp(t); return t * t * (3 - 2 * t); };
const easeOut = t => 1 - Math.pow(1 - clamp(t), 3);
const easeInOut = t => { t = clamp(t); return t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; };
const wrap180 = d => ((d + 180) % 360 + 360) % 360 - 180;
const rng = seed => () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };

/* ---------- Lettering ---------- */
// [width, strokes]. y runs down: 0 is the top of a capital, 100 the baseline. M starts a stroke, L is a line,
// A an arc (rx,ry rotation large-arc sweep x,y), C a curve, Z closes back to the stroke's start.
const O = (cx, rx, cy = 50, ry = 50) => `M${cx},${cy - ry} A${rx},${ry} 0 1 0 ${cx},${cy + ry} A${rx},${ry} 0 1 0 ${cx},${cy - ry} Z`;
const GLYPHS = {
  A: [76, 'M2,100 L38,0 L74,100 M15,66 L61,66'],
  B: [68, 'M6,100 L6,0 L32,0 A24,24 0 0 1 32,48 L6,48 M32,48 L36,48 A26,26 0 0 1 36,100 L6,100'],
  C: [76, 'M68.7,16.5 A36,50 0 1 0 68.7,83.5'],
  D: [74, 'M6,0 L6,100 L28,100 A40,50 0 0 0 28,0 Z'],
  E: [58, 'M52,0 L6,0 L6,100 L52,100 M6,48 L44,48'],
  F: [56, 'M52,0 L6,0 L6,100 M6,48 L42,48'],
  G: [82, 'M68.7,16.5 A36,50 0 1 0 74.4,71.9 L74.4,54 L48,54'],
  H: [72, 'M6,0 L6,100 M66,0 L66,100 M6,48 L66,48'],
  I: [12, 'M6,0 L6,100'],
  J: [48, 'M42,0 L42,70 A19,30 0 0 1 4,74'],
  K: [66, 'M6,0 L6,100 M62,0 L6,60 M27,38 L64,100'],
  L: [52, 'M6,0 L6,100 L50,100'],
  M: [88, 'M6,100 L6,0 L44,70 L82,0 L82,100'],
  N: [74, 'M6,100 L6,0 L68,100 L68,0'],
  O: [84, O(42, 36)],
  P: [62, 'M6,100 L6,0 L32,0 A26,26 0 0 1 32,52 L6,52'],
  Q: [84, O(42, 36) + ' M52,74 L78,104'],
  R: [66, 'M6,100 L6,0 L32,0 A26,26 0 0 1 32,52 L6,52 M32,52 L62,100'],
  S: [62, 'M54,18 C50,6 40,0 30,0 C16,0 6,10 6,24 C6,40 18,45 31,50 C44,55 57,60 57,76 C57,90 46,100 31,100 C18,100 8,93 4,80'],
  T: [62, 'M2,0 L60,0 M31,0 L31,100'],
  U: [72, 'M6,0 L6,66 A30,34 0 0 0 66,66 L66,0'],
  V: [72, 'M2,0 L36,100 L70,0'],
  W: [104, 'M2,0 L28,100 L52,24 L76,100 L102,0'],
  X: [68, 'M4,0 L64,100 M64,0 L4,100'],
  Y: [68, 'M2,0 L34,52 L66,0 M34,52 L34,100'],
  Z: [64, 'M6,0 L58,0 L6,100 L60,100'],
  0: [68, O(34, 28)],
  1: [40, 'M8,22 L28,0 L28,100'],
  2: [64, 'M8,27 A25,26 0 1 1 50.7,44.4 L6,100 L60,100'],
  3: [62, 'M6.4,19.8 A24,24 0 1 1 30,48 M22,48 L30,48 A26,26 0 1 1 5.6,82.9'],
  4: [68, 'M50,100 L50,0 L4,70 L64,70'],
  5: [62, 'M54,0 L14,0 L9,44 C16,38 24,35 32,35 C48,35 58,49 58,67 C58,86 46,100 30,100 C18,100 9,94 4,82'],
  6: [66, 'M52,8 C46,2 40,0 34,0 C16,0 6,24 6,68 A27,32 0 1 0 60,68 A27,32 0 1 0 6,68'],
  7: [60, 'M4,0 L56,0 L22,100'],
  8: [64, 'M32,48 A23,24 0 1 1 32,0 A23,24 0 1 1 32,48 A27,26 0 1 0 32,100 A27,26 0 1 0 32,48'],
  9: [66, 'M14,92 C20,98 26,100 32,100 C50,100 60,76 60,32 A27,32 0 1 0 6,32 A27,32 0 1 0 60,32'],
  ':': [20, 'M10,30 L10,30.2 M10,74 L10,74.2'],
  '.': [16, 'M8,99 L8,99.2'],
  ',': [18, 'M10,98 L6,109'],
  "'": [14, 'M7,0 L7,18'],
  '°': [34, O(17, 11, 13, 11)],
  '%': [78, 'M62,0 L16,100 ' + O(17, 12, 16, 14) + ' ' + O(61, 12, 84, 14)],
  '/': [44, 'M40,0 L4,100'],
  '-': [44, 'M6,52 L38,52'],
  '+': [56, 'M6,52 L50,52 M28,30 L28,74'],
  '·': [28, 'M14,52 L14,52.2'],
  ' ': [34, ''],
};
const SAME = { '–': '-', '—': '-', '−': '-', '&': '+', '|': '/', '’': "'", '‘': "'", '•': '·' };
const STEP = 2.5;   // glyph units between measured points on a curve
let ruler = null;

function flatten(d) {
  const NS = 'http://www.w3.org/2000/svg';
  if (!ruler) {
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('width', '0'); svg.setAttribute('height', '0'); svg.setAttribute('aria-hidden', 'true');
    svg.style.position = 'absolute';
    ruler = document.createElementNS(NS, 'path'); svg.append(ruler); document.body.append(svg);
  }
  const strokes = []; let cur = null, start = null, pts = null;
  const done = () => {
    if (pts && pts.length >= 4) {
      const cum = new Float32Array(pts.length / 2);
      for (let i = 1; i < cum.length; i++) cum[i] = cum[i - 1] + Math.hypot(pts[i * 2] - pts[i * 2 - 2], pts[i * 2 + 1] - pts[i * 2 - 1]);
      const len = cum[cum.length - 1];
      strokes.push({ pts: Float32Array.from(pts), cum, len, dot: len < 1 });   // a dot: a colon's, a full stop
    }
    pts = null;
  };
  for (const step of d.match(/[MLACZ][^MLACZ]*/g) || []) {   // not matchAll: the projector's browser has none
    const cmd = step[0], args = step.slice(1);
    const n = (args.match(/-?[\d.]+/g) || []).map(Number);
    if (cmd === 'M') { done(); cur = start = [n[0], n[1]]; pts = [n[0], n[1]]; }
    else if (cmd === 'L') { pts.push(n[0], n[1]); cur = [n[0], n[1]]; }
    else if (cmd === 'Z') { pts.push(start[0], start[1]); cur = start; }
    else {                                   // an arc or a curve: let the browser measure it
      ruler.setAttribute('d', `M${cur[0]},${cur[1]} ${cmd}${args}`);
      const total = ruler.getTotalLength(), count = Math.max(2, Math.ceil(total / STEP));
      for (let i = 1; i <= count; i++) { const p = ruler.getPointAtLength(total * i / count); pts.push(p.x, p.y); }
      cur = [pts[pts.length - 2], pts[pts.length - 1]];
    }
  }
  done();
  return strokes;
}
const font = {};
function glyph(ch) {
  if (!(ch in font)) {
    const [w, d] = GLYPHS[ch];
    const strokes = flatten(d);
    font[ch] = { w, strokes, len: strokes.reduce((sum, s) => sum + s.len, 0) };
  }
  return font[ch];
}
// Whatever arrives (a mission name, a city) in the letters this alphabet has.
function plain(text) {
  let out = '';
  for (let ch of String(or(text, '')).normalize('NFD').replace(/[̀-ͯ]/g, '').toUpperCase()) {
    ch = SAME[ch] || ch;
    out += ch in GLYPHS ? ch : ' ';
  }
  return out.replace(/\s+/g, ' ').trim();
}

// A line of lettering is a list of runs, [text, cap height], so "5H 12M" can set its units smaller on one baseline.
const asRuns = (runs, size) => typeof runs === 'string' ? [[runs, size]] : runs;
const TRACK = 14;   // glyph units of air between letters
function layout(runs, size, track = TRACK) {
  const placed = []; let x = 0;
  for (const [text, cap] of asRuns(runs, size)) {
    const k = cap / 100;
    for (const ch of text) {
      if (!(ch in GLYPHS)) continue;
      const g = glyph(ch);
      placed.push({ g, x, k });
      x += (g.w + track) * k;
    }
  }
  const last = placed[placed.length - 1];
  return { placed, width: last ? last.x + last.g.w * last.k : 0 };
}
const width = (runs, size, track) => layout(runs, size, track).width;

/* Draws a line of lettering with its baseline at y. o: align ('left' | 'center' | 'right'), weight (pen width as a share
   of the cap height), dot (a colon's or full stop's radius as a share of the pen width), alpha, color, track, and progress 0..1: below 1 the line is still being written, one letter
   starting as the one before it is a third done, with a bright point where the pen is (head: a colour, or none). */
function write(ctx, runs, x, y, size, o = {}) {
  const { placed, width: w } = layout(runs, size, o.track);
  if (!placed.length) return w;
  const progress = or(o.progress, 1), weight = or(o.weight, .085), overlap = .34;
  if (progress <= 0) return w;
  let left = x - (o.align === 'center' ? w / 2 : o.align === 'right' ? w : 0);
  const span = 1 + overlap * (placed.length - 1), at = progress * span;
  ctx.save();
  ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  ctx.strokeStyle = o.color || '#fff'; ctx.globalAlpha *= or(o.alpha, 1);
  const heads = [], dots = [];
  placed.forEach((item, index) => {
    const local = progress >= 1 ? 1 : clamp(at - index * overlap);
    if (local <= 0) return;
    const { g, k } = item, gx = left + item.x, gy = y - 100 * k;
    ctx.lineWidth = Math.max(.6, weight * 100 * k);
    let ink = local * g.len;
    ctx.beginPath();
    for (const s of g.strokes) {
      if (ink <= 0) break;
      const p = s.pts;
      if (s.dot) { dots.push(gx + p[0] * k, gy + p[1] * k, ctx.lineWidth * or(o.dot, .82)); ink -= s.len; continue; }
      ctx.moveTo(gx + p[0] * k, gy + p[1] * k);
      if (ink >= s.len) { for (let i = 2; i < p.length; i += 2) ctx.lineTo(gx + p[i] * k, gy + p[i + 1] * k); }
      else {
        let i = 1;
        for (; i < s.cum.length && s.cum[i] <= ink; i++) ctx.lineTo(gx + p[i * 2] * k, gy + p[i * 2 + 1] * k);
        if (i < s.cum.length) {
          const t = (ink - s.cum[i - 1]) / (s.cum[i] - s.cum[i - 1] || 1);
          const hx = gx + lerp(p[i * 2 - 2], p[i * 2], t) * k, hy = gy + lerp(p[i * 2 - 1], p[i * 2 + 1], t) * k;
          ctx.lineTo(hx, hy); heads.push(hx, hy, ctx.lineWidth);
        }
      }
      ink -= s.len;
    }
    ctx.stroke();
  });
  if (dots.length) {
    ctx.fillStyle = o.color || '#fff';
    for (let i = 0; i < dots.length; i += 3) { ctx.beginPath(); ctx.arc(dots[i], dots[i + 1], dots[i + 2], 0, TAU); ctx.fill(); }
  }
  if (o.head && heads.length) {
    ctx.fillStyle = o.head;
    for (let i = 0; i < heads.length; i += 3) { ctx.beginPath(); ctx.arc(heads[i], heads[i + 1], Math.max(1.6, heads[i + 2] * .95), 0, TAU); ctx.fill(); }
  }
  ctx.restore();
  return w;
}

/* Points every `gap` pixels along a line of lettering, for stars to settle on. end marks where a stroke starts,
   stops or turns a corner, which is where a constellation would have its brighter stars. */
function along(runs, x, y, size, gap, o = {}) {
  const { placed, width: w } = layout(runs, size, o.track), out = [];
  const left = x - (o.align === 'center' ? w / 2 : o.align === 'right' ? w : 0);
  for (const { g, x: ox, k } of placed) {
    const gx = left + ox, gy = y - 100 * k;
    for (const s of g.strokes) {
      if (s.dot) { out.push({ x: gx + s.pts[0] * k, y: gy + s.pts[1] * k, end: true }); continue; }
      const p = s.pts, len = s.len * k, count = Math.max(1, Math.round(len / gap)), closed = Math.hypot(p[0] - p[p.length - 2], p[1] - p[p.length - 1]) < 1 && len > gap;
      let i = 1;
      for (let n = 0; n <= count - (closed ? 1 : 0); n++) {
        const want = s.len * n / count;
        while (i < s.cum.length - 1 && s.cum[i] < want) i++;
        const t = (want - s.cum[i - 1]) / (s.cum[i] - s.cum[i - 1] || 1);
        const px = lerp(p[i * 2 - 2], p[i * 2], t), py = lerp(p[i * 2 - 1], p[i * 2 + 1], t);
        let end = !closed && (n === 0 || n === count);
        if (!end && i < s.cum.length - 1 && Math.abs(want - s.cum[i]) * k < gap * .5) {       // a corner between two straight runs
          const ax = p[i * 2] - p[i * 2 - 2], ay = p[i * 2 + 1] - p[i * 2 - 1], bx = p[i * 2 + 2] - p[i * 2], by = p[i * 2 + 3] - p[i * 2 + 1];
          end = (ax * bx + ay * by) / ((Math.hypot(ax, ay) * Math.hypot(bx, by)) || 1) < .7 && Math.hypot(ax, ay) > 8 && Math.hypot(bx, by) > 8;
        }
        out.push({ x: gx + px * k, y: gy + py * k, end });
      }
    }
  }
  return out;
}

/* A drawing made the same way as the lettering: `lines` are flat [x, y, x, y...] strokes, written on in order. */
function drawing(lines) {
  const strokes = lines.map(pts => {
    const cum = new Float32Array(pts.length / 2);
    for (let i = 1; i < cum.length; i++) cum[i] = cum[i - 1] + Math.hypot(pts[i * 2] - pts[i * 2 - 2], pts[i * 2 + 1] - pts[i * 2 - 1]);
    return { pts, cum, len: cum[cum.length - 1] };
  });
  return { strokes, len: strokes.reduce((sum, s) => sum + s.len, 0) };
}
function trace(ctx, art, progress = 1, together = 3) {   // `together`: how many strokes are being drawn at once
  if (progress <= 0) return;
  const n = art.strokes.length, overlap = 1 / together, span = 1 + overlap * (n - 1), at = progress * span;
  ctx.beginPath();
  art.strokes.forEach((s, index) => {
    const local = progress >= 1 ? 1 : clamp(at - index * overlap);
    if (local <= 0) return;
    const p = s.pts, ink = local * s.len;
    ctx.moveTo(p[0], p[1]);
    let i = 1;
    for (; i < s.cum.length && s.cum[i] <= ink; i++) ctx.lineTo(p[i * 2], p[i * 2 + 1]);
    if (i < s.cum.length) { const t = (ink - s.cum[i - 1]) / (s.cum[i] - s.cum[i - 1] || 1); ctx.lineTo(lerp(p[i * 2 - 2], p[i * 2], t), lerp(p[i * 2 - 1], p[i * 2 + 1], t)); }
  });
  ctx.stroke();
}

/* ---------- The sun ---------- */
// Where the sun is for a place and a moment (ms since 1970). Good to a few hundredths of a degree, which is far finer
// than anything drawn here. alt and az in degrees; dec and sublon say where on Earth it is straight overhead.
function sun(ms, lat, lon) {
  const d = ms / 86400000 - 10957.5;                       // days since noon on 1 Jan 2000
  const g = (357.528 + .9856003 * d) * RAD;
  const lambda = (280.460 + .9856474 * d + 1.915 * Math.sin(g) + .020 * Math.sin(2 * g)) * RAD;
  const eps = (23.439 - .0000004 * d) * RAD;
  const ra = Math.atan2(Math.cos(eps) * Math.sin(lambda), Math.cos(lambda));
  const dec = Math.asin(Math.sin(eps) * Math.sin(lambda));
  const gmst = ((18.697374558 + 24.06570982441908 * d) % 24 + 24) % 24 * 15;   // degrees
  const ha = (gmst + lon) * RAD - ra, la = lat * RAD;
  const alt = Math.asin(Math.sin(la) * Math.sin(dec) + Math.cos(la) * Math.cos(dec) * Math.cos(ha));
  const az = Math.atan2(-Math.sin(ha), Math.tan(dec) * Math.cos(la) - Math.sin(la) * Math.cos(ha));
  return { alt: alt / RAD, az: (az / RAD + 360) % 360, dec: dec / RAD, sublon: wrap180(ra / RAD - gmst) };
}
const RISE = -.833;   // the sun's top edge on the horizon, through the air's bending of its light
// The horizon crossings around a moment: the last and next sunrise and sunset (ms), any of them null near the poles.
function sunTimes(ms, lat, lon) {
  const out = { rise: [null, null], set: [null, null] }, step = 240000;
  let before = sun(ms - 30 * 3600000, lat, lon).alt - RISE;
  for (let t = ms - 30 * 3600000 + step; t <= ms + 30 * 3600000; t += step) {
    const here = sun(t, lat, lon).alt - RISE;
    if (before < 0 !== here < 0) {
      let a = t - step, b = t;
      for (let i = 0; i < 12; i++) { const m = (a + b) / 2; if ((sun(m, lat, lon).alt - RISE < 0) === (before < 0)) a = m; else b = m; }
      const list = here >= 0 ? out.rise : out.set, when = (a + b) / 2;
      if (when <= ms) list[0] = when; else if (list[1] === null) list[1] = when;
    }
    before = here;
  }
  return { lastRise: out.rise[0], nextRise: out.rise[1], lastSet: out.set[0], nextSet: out.set[1] };
}

/* ---------- The ink ---------- */
// warm 0 = deep night (red only, easy on eyes used to the dark), 1 = morning (amber). gain scales every brightness.
const NIGHT = { ink: [240, 30, 20], hot: [255, 132, 92] }, DAWN = { ink: [255, 170, 66], hot: [255, 242, 214] };
const ink = { warm: 0, gain: 1, rgb: [240, 30, 20], hotRgb: [255, 132, 92],
  set(warm, gain) {
    this.warm = clamp(warm); this.gain = clamp(gain);
    this.rgb = NIGHT.ink.map((v, i) => Math.round(lerp(v, DAWN.ink[i], this.warm)));
    this.hotRgb = NIGHT.hot.map((v, i) => Math.round(lerp(v, DAWN.hot[i], this.warm)));
  },
  line(a = 1) { return `rgba(${this.rgb[0]},${this.rgb[1]},${this.rgb[2]},${clamp(a * this.gain)})`; },
  hot(a = 1) { return `rgba(${this.hotRgb[0]},${this.hotRgb[1]},${this.hotRgb[2]},${clamp(a * this.gain)})`; },
};

/* ---------- Smooth noise, for wind that wanders ---------- */
const hash2 = (x, y) => { const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453; return s - Math.floor(s); };
function noise(x, y) {
  const xi = Math.floor(x), yi = Math.floor(y), u = smooth(x - xi), v = smooth(y - yi);
  return lerp(lerp(hash2(xi, yi), hash2(xi + 1, yi), u), lerp(hash2(xi, yi + 1), hash2(xi + 1, yi + 1), u), v);
}

window.NightKit = { TAU, RAD, clamp, lerp, or, smooth, easeOut, easeInOut, wrap180, rng, plain, width, write, along, drawing, trace,
  sun, sunTimes, RISE, ink, noise, GLYPHS };
})();
