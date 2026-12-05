/* The night display's clock faces (hud/night.html). The time comes round between every two plates, and each time
   it wears the next of these:
     stars    the sky's own stars pull together into the numerals, a constellation joined by a thin line
     drums    numerals on turning drums, the neighbours dim above and below, the seconds rolling
     dial     a dial of light: hands, and the seconds as a comet round the rim
     sand     grains pour from the top of the screen and pile into the numerals, then drain away
     words    the time written out by hand: TWO TEN, AT NIGHT
     tunnel   the numerals echoing away into the distance
     blinds   heavy numerals seen through slats that open from the top
   night.js hands over its tools (T) and decides which face is up. A face is { id, dur, stars, enter(), draw() }:
   dur is how long it holds the screen, stars how bright the sky stays behind it. */
'use strict';
window.NightClocks = T => {
const K = window.NightKit, { TAU, clamp, lerp, or, smooth, easeOut, easeInOut, ink } = K;
const { ctx, words, line, halo, inked, wall, calm, gather, releaseAll, LET_GO, DAYS, MONTHS, clockWords } = T;
const CX = 800;
const dateWords = ms => { const w = wall(ms); return `${DAYS[w.day]} · ${MONTHS[w.month]} ${w.date}`; };
// Lettering somewhere between the ink and its hot highlight (heat 0..1): big numerals that stand out without going pale.
const mixed = (heat, a) => { const c = ink.rgb.map((v, i) => Math.round(lerp(v, ink.hotRgb[i], heat))); return `rgba(${c[0]},${c[1]},${c[2]},${clamp(a * ink.gain)})`; };
const warm = (runs, x, y, size, o = {}) => K.write(ctx, runs, x, y, size, { ...o, color: mixed(or(o.heat, .5), or(o.a, 1)), head: ink.hot(1), progress: or(o.p, 1) });
const dateLine = (ms, life, a, delay = 2.2) => words(dateWords(ms), CX, 776, 42, { align: 'center', weight: .095, a: .78 * a, p: inked(life, delay, 1.8) });

/* ---------- Stars ---------- */
const stars = {
  id: 'stars', dur: 11, stars: .8, shown: '', formed: 0, gone: false,
  enter() { this.shown = ''; this.gone = false; },
  reform() { this.shown = ''; },                 // the screen changed size: gather again
  draw(life, left, ms) {
    const text = clockWords(ms), leaving = left < LET_GO + .2, size = 380, base = 600;
    if (text !== this.shown && !leaving) {
      this.formed = this.shown ? life - 1.2 : life; this.shown = text;
      if (!calm) gather(K.along(text, CX, base, size, 21, { align: 'center' }));
    }
    if (leaving && !this.gone) { this.gone = true; releaseAll(); }
    const since = life - this.formed, out = smooth(left / 1.5);
    // Once the stars are in place the figure is drawn through them, the way a star chart joins a constellation.
    words(this.shown, CX, base, size, { align: 'center', weight: calm ? .05 : .03, a: (calm ? .9 : .66) * out, p: calm ? 1 : inked(since, 1.7, 1.9) });
    dateLine(ms, life, out);
  },
};

/* ---------- Drums ---------- */
// Every figure is on its own drum. A drum follows a count that only ever goes up (minutes since 1970, say) and
// shows that count's figure, so it always turns the same way and never has to wrap.
const STEP = 34 * K.RAD, DRUM = 560;             // the angle between neighbours, and the radius of the big drums
const digit = cycle => k => String((k % cycle + cycle) % cycle);
const drums = {
  id: 'drums', dur: 12, stars: .42, pos: null,
  enter() { this.pos = null; },
  draw(life, left, ms, t, dt) {
    const sec = Math.floor(T.local(ms) / 1000), min = Math.floor(sec / 60), big = 300, small = 104, cy = 440;
    const cols = [
      { n: Math.floor(min / 60), name: k => String((k + 11) % 12 + 1), size: big, spin: 3 },
      { colon: true, w: 20 * big / 100 },
      { n: Math.floor(min / 10), name: digit(6), size: big, spin: 5 },
      { n: min, name: digit(10), size: big, spin: 8 },
      { n: Math.floor(sec / 10), name: digit(6), size: small, spin: 0, before: 52 },
      { n: sec, name: digit(10), size: small, spin: 0, before: 16 },
    ];
    if (!this.pos) this.pos = cols.map(c => c.colon ? 0 : c.n - (calm ? 0 : c.spin));
    let total = 0;
    cols.forEach((c, i) => {
      if (!c.colon) c.w = c.spin ? Math.max(68 * c.size / 100, K.width(c.name(c.n), c.size)) : 68 * c.size / 100;
      total += c.w + (i ? or(c.before, 44) : 0);
    });
    const show = smooth(life / .9), half = total / 2 + 70, rule = easeOut(inked(life, .3, 1.4));
    // The reading line: a rule above and below the row that counts, and a notch at each end pointing at it.
    for (const y of [cy - 176, cy + 176]) { line(CX, y, CX - half, y, .42, 1.8, rule); line(CX, y, CX + half, y, .42, 1.8, rule); }
    for (const side of [-1, 1]) {
      const x = CX + side * (half + 26), a = .8 * inked(life, 1.2, .8);
      line(x + side * 16, cy - 11, x, cy, a, 2.2); line(x, cy, x + side * 16, cy + 11, a, 2.2);
    }
    let x = CX - total / 2;
    cols.forEach((c, i) => {
      x += i ? or(c.before, 44) : 0;
      const mid = x + c.w / 2; x += c.w;
      if (c.colon) return warm(':', mid, cy + big / 2, big, { align: 'center', weight: .066, dot: 1, heat: .5, a: .9 * show });
      const rate = calm ? 60 : life < 2.4 && c.spin ? 2.5 : 9;
      let pos = this.pos[i] + (c.n - this.pos[i]) * (1 - Math.exp(-dt * rate));
      if (Math.abs(c.n - pos) < .002) pos = c.n;
      this.pos[i] = pos;
      const radius = DRUM * c.size / big, axis = cy + big / 2 - c.size / 2, dim = c.spin ? 1 : .8;   // the seconds sit on the big figures' baseline
      ctx.save();
      if (!c.spin) { ctx.beginPath(); ctx.rect(mid - c.w, axis - c.size * .62, c.w * 2, c.size * 1.24); ctx.clip(); }   // the seconds: one figure at a time, through a window
      for (let k = Math.floor(pos) - 2; k <= Math.ceil(pos) + 2; k++) {
        const angle = (k - pos) * STEP, turn = Math.cos(angle);
        if (turn < .08) continue;
        const near = smooth(1 - Math.abs(k - pos));           // 1 on the reading line
        ctx.save(); ctx.translate(mid, axis + radius * Math.sin(angle)); ctx.scale(1, turn);   // the next figure waits below and rolls up
        warm(c.name(k), 0, c.size / 2, c.size, { align: 'center', weight: c.spin ? .066 : .09, heat: .5 * near, a: lerp(.2 * turn, 1, near) * show * dim });
        ctx.restore();
      }
      ctx.restore();
    });
  },
};

/* ---------- Dial ---------- */
const dial = {
  id: 'dial', dur: 12, stars: .5,
  enter() {},
  draw(life, left, ms, t) {
    const cx = CX, cy = 396, R = 318, w = wall(ms), part = T.local(ms) % 60000 / 60000;   // how far through the minute
    const set = calm ? 1 : easeOut(inked(life, .7, 1.9));     // the hands sweep round from twelve to the time
    const secA = part * TAU, minA = (w.m + part) / 60 * TAU * set, hourA = (w.h % 12 + (w.m + part) / 60) / 12 * TAU * set;
    const at = (angle, r) => [cx + Math.sin(angle) * r, cy - Math.cos(angle) * r];
    const on = inked(life, .1, 1.7), show = smooth(life / .8);
    for (let i = 0; i < 60; i++) {               // the marks, written on clockwise; the comet lights the ones it has just passed
      if (i / 60 > on) break;
      const a = i / 60 * TAU, hour = i % 5 === 0, quarter = i % 15 === 0, behind = ((secA - a) % TAU + TAU) % TAU;
      const lit = calm ? 0 : Math.pow(clamp(1 - behind / 1.1), 2), [x0, y0] = at(a, R - (quarter ? 48 : hour ? 30 : 11)), [x1, y1] = at(a, R);
      const base = hour ? .92 : i <= w.m ? .78 : .3;           // the minutes this hour has used up stand brighter than the ones to come
      ctx.strokeStyle = lit > .25 ? ink.hot(clamp(base + lit)) : ink.line(clamp(base + lit));
      ctx.lineWidth = quarter ? 6 : hour ? 3.8 : 2; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
    }
    [['12', 0], ['3', 3], ['6', 6], ['9', 9]].forEach(([name, h]) => {
      const [x, y] = at(h / 12 * TAU, R - 102);
      words(name, x, y + 25, 50, { align: 'center', weight: .09, a: .62, p: inked(life, .5 + h * .11, 1) });
    });
    // The seconds: a comet on its own thin track outside the marks.
    const track = R + 30;
    ctx.strokeStyle = ink.line(.16 * show); ctx.lineWidth = 1.4; ctx.beginPath(); ctx.arc(cx, cy, track, 0, TAU); ctx.stroke();
    ctx.lineCap = 'butt';
    for (let i = 0; i < 26 && !calm; i++) {
      const a0 = secA - (i + 1) * .045, a1 = secA - i * .045 + .004;
      ctx.strokeStyle = ink.hot(.85 * Math.pow(1 - i / 26, 1.7) * show); ctx.lineWidth = lerp(4.4, 1.2, i / 26);
      ctx.beginPath(); ctx.arc(cx, cy, track, a0 - TAU / 4, a1 - TAU / 4); ctx.stroke();
    }
    const [hx, hy] = at(secA, track);
    halo(hx, hy, 34, .55 * show, true);
    ctx.fillStyle = ink.hot(show); ctx.beginPath(); ctx.arc(hx, hy, 6, 0, TAU); ctx.fill();
    // The hands: the hour hand short and heavy, the minute hand long and bright, a point of light at its tip.
    ctx.lineCap = 'round';
    const hand = (angle, from, to, width, color) => {
      const [x0, y0] = at(angle, from), [x1, y1] = at(angle, to);
      ctx.strokeStyle = color; ctx.lineWidth = width; ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
    };
    hand(hourA, -36, 168, 15, ink.line(.95 * show));
    hand(minA, -46, 270, 7, ink.hot(.95 * show));
    const [mx, my] = at(minA, 270);
    halo(mx, my, 40, .4 * show, true);
    ctx.fillStyle = '#000'; ctx.beginPath(); ctx.arc(cx, cy, 11, 0, TAU); ctx.fill();
    ctx.strokeStyle = ink.hot(show); ctx.lineWidth = 3.4; ctx.beginPath(); ctx.arc(cx, cy, 11, 0, TAU); ctx.stroke();
    words(`${clockWords(ms)} · ${dateWords(ms)}`, CX, 838, 38, { align: 'center', weight: .095, a: .78, p: inked(life, 2, 1.8) });
  },
};

/* ---------- Sand ---------- */
const CELL = 14, FALL = 2600;                    // a grain's square of the screen; how hard the grains fall (stage px/s²)
const sand = {
  id: 'sand', dur: 13, stars: .5, shown: '', grains: new Map(), draining: false, mask: null,
  enter() { this.shown = ''; this.grains = new Map(); this.draining = false; },
  // Which squares of a fine grid the numerals cover: drawn small with a heavy pen, then read back two samples a square.
  cells(text) {
    const cols = Math.ceil(1600 / CELL), rows = Math.ceil(900 / CELL), c = this.mask || (this.mask = document.createElement('canvas'));
    c.width = cols * 2; c.height = rows * 2;
    const m = c.getContext('2d', { willReadFrequently: true });
    m.setTransform(2 / CELL, 0, 0, 2 / CELL, 0, 0);
    K.write(m, text, CX, 600, 380, { align: 'center', weight: .165, dot: .62, color: '#fff' });
    const px = m.getImageData(0, 0, c.width, c.height).data, row = c.width * 4, out = [];
    for (let r = 0; r < rows; r++) for (let q = 0; q < cols; q++) {
      const i = r * 2 * row + q * 8 + 3;
      if (px[i] + px[i + 4] + px[i + row] + px[i + row + 4] > 500) out.push([q, r]);
    }
    return out;
  },
  pour(text, life) {
    const first = !this.shown, want = this.cells(text), keys = new Set(want.map(([q, r]) => q * 1000 + r));
    for (const [key, g] of this.grains) if (!keys.has(key) && !g.out) g.out = life + Math.random() * .4;   // no longer part of the time
    let top = 1e9, foot = 0;
    for (const [, r] of want) { top = Math.min(top, r); foot = Math.max(foot, r); }
    const y0 = T.view().y0 - 30;
    for (const [q, r] of want) {
      const key = q * 1000 + r, old = this.grains.get(key);
      if (old && !old.out) continue;
      const up = (foot - r) / Math.max(1, foot - top), ty = (r + .5) * CELL, from = y0 - Math.random() * 140;   // up: 0 at the numerals' feet
      const drop = Math.sqrt(2 * (ty - from) / FALL);
      const land = calm ? life : Math.max(life + drop, life + (first ? .45 + up * 2 : .2 + up * .7) + Math.random() * .45);   // the feet fill first
      this.grains.set(key, { x: (q + .5) * CELL, ty, from, start: land - drop, land, up, sway: (Math.random() - .5) * 46,
                             r: 3.7 + Math.random() * 1.3, sp: 1 + Math.random() * 2, ph: Math.random() * TAU, out: 0 });
    }
    this.shown = text;
  },
  draw(life, left, ms, t) {
    const text = clockWords(ms), floor = T.view().y1 + 20;
    if (text !== this.shown && !this.draining) this.pour(text, life);
    if (left < 1.9 && !this.draining && !calm) {             // the floor opens: the feet go first
      this.draining = true;
      for (const g of this.grains.values()) if (!g.out) g.out = life + g.up * .45 + Math.random() * .3;
    }
    const cool = new Path2D(), bright = new Path2D();
    for (const [key, g] of this.grains) {
      let x = g.x, y = g.ty, hot = false, r = g.r;
      if (g.out && life >= g.out) {
        const fell = life - g.out; y = g.ty + .5 * FALL * fell * fell;
        if (y > floor) { this.grains.delete(key); continue; }
      } else if (life < g.start) continue;
      else if (life < g.land) {
        const fell = life - g.start, togo = 1 - fell / (g.land - g.start);
        y = g.from + .5 * FALL * fell * fell; x += g.sway * togo * togo; hot = true;
      } else {
        const since = life - g.land;
        if (since < .32) { y -= Math.sin(since / .32 * Math.PI) * 5 * (1 - since / .32); hot = true; }   // it lands, and settles
        else if (!calm) r *= 1 + .13 * Math.sin(t * g.sp + g.ph);                                       // and glints
      }
      const path = hot ? bright : cool;
      path.moveTo(x + r, y); path.arc(x, y, r, 0, TAU);
    }
    ctx.fillStyle = ink.line(.92); ctx.fill(cool);
    ctx.fillStyle = ink.hot(1); ctx.fill(bright);
    const out = smooth((left - 1.5) / .8), half = K.width(text, 380) / 2 + 70;
    line(CX, 650, CX - half, 650, .5 * out, 2, easeOut(inked(life, .1, 1.2)));   // the ledge they pile up on
    line(CX, 650, CX + half, 650, .5 * out, 2, easeOut(inked(life, .1, 1.2)));
    dateLine(ms, life, smooth(left / 1.5), 2.6);
  },
};

/* ---------- Words ---------- */
const NAMES = ['', 'ONE', 'TWO', 'THREE', 'FOUR', 'FIVE', 'SIX', 'SEVEN', 'EIGHT', 'NINE', 'TEN', 'ELEVEN', 'TWELVE', 'THIRTEEN',
               'FOURTEEN', 'FIFTEEN', 'SIXTEEN', 'SEVENTEEN', 'EIGHTEEN', 'NINETEEN'];
const TENS = ['', '', 'TWENTY', 'THIRTY', 'FORTY', 'FIFTY'];
function spoken(ms) {
  const w = wall(ms), m = w.m;
  return { hour: NAMES[(w.h + 11) % 12 + 1],
           minute: !m ? "O'CLOCK" : m < 10 ? `OH ${NAMES[m]}` : m < 20 ? NAMES[m] : TENS[Math.floor(m / 10)] + (m % 10 ? ` ${NAMES[m % 10]}` : ''),
           part: w.h < 5 || w.h >= 21 ? 'AT NIGHT' : w.h < 12 ? 'IN THE MORNING' : w.h < 17 ? 'IN THE AFTERNOON' : 'IN THE EVENING' };
}
const wordsFace = {
  id: 'words', dur: 12, stars: .6, minute: '', since: 0,
  enter() { this.minute = ''; },
  draw(life, left, ms) {
    const say = spoken(ms);
    if (say.minute !== this.minute) { this.since = this.minute ? life : life + 1.1; this.minute = say.minute; }   // a new minute is written afresh
    const fitted = (word, size, most) => Math.min(size, size * most / K.width(word, size));
    warm(say.hour, CX, 380, fitted(say.hour, 260, 1300), { align: 'center', weight: .068, heat: .5, p: calm ? 1 : inked(life, .2, 1.5) });
    words(say.minute, CX, 584, fitted(say.minute, 158, 1300), { align: 'center', weight: .078, a: .95, p: calm ? 1 : inked(life, this.since, 1.6) });
    const half = K.width(say.part, 38, 30) / 2 + 44, rule = easeOut(inked(life, 2.4, 1));
    line(CX - half, 668, CX - half - 150, 668, .55, 2.2, rule); line(CX + half, 668, CX + half + 150, 668, .55, 2.2, rule);
    words(say.part, CX, 682, 38, { align: 'center', weight: .1, a: .82, p: inked(life, 2.6, 1.3), track: 30 });
    words(`${clockWords(ms)} · ${dateWords(ms)}`, CX, 796, 36, { align: 'center', weight: .1, a: .6, p: inked(life, 3.1, 1.6), track: 20 });
  },
};

/* ---------- Tunnel ---------- */
const tunnel = {
  id: 'tunnel', dur: 12, stars: .34,
  enter() {},
  draw(life, left, ms, t) {
    const text = clockWords(ms), size = 340, base = 592, echoes = 12, shrink = .845;
    // The far end of the tunnel wanders, so the echoes lean one way and then the other.
    const vx = CX + (calm ? 0 : Math.sin(t * .21) * 190), vy = 400 + (calm ? 0 : Math.cos(t * .16) * 80), flow = calm ? 0 : t * .2 % 1;
    for (let i = echoes - 1; i >= 0; i--) {      // the farthest first; each one is on its way further in
      const deep = i + flow, s = Math.pow(shrink, deep);
      const a = .62 * Math.pow(.8, deep) * clamp(echoes - 1 - deep) * smooth(deep / .5) * inked(life, .7 + deep * .13, .9);
      if (a > .01) words(text, vx + (CX - vx) * s, vy + (base - vy) * s, size * s, { align: 'center', weight: .034, a });
    }
    warm(text, CX, base, size, { align: 'center', weight: .062, heat: .62, p: calm ? 1 : inked(life, .15, 1.6) });
    dateLine(ms, life, 1, 2.4);
  },
};

/* ---------- Blinds ---------- */
const blinds = {
  id: 'blinds', dur: 12, stars: .4,
  enter() {},
  draw(life, left, ms, t) {
    const text = clockWords(ms), size = 390, base = 610, top = base - size - 46, foot = base + 46, pitch = 30, v = T.view();
    const open = calm ? 1 : easeInOut(inked(life, .15, 2.1)) * smooth((left - .1) / 1.3), slide = calm ? 0 : t * 8 % pitch;
    ctx.save(); ctx.beginPath();
    for (let y = top - pitch + slide; y < foot; y += pitch) {
      const down = clamp((y - top) / (foot - top));          // 0 at the numerals' tops, 1 at their feet
      const h = pitch * lerp(.84, .26, down) * clamp(open * 1.7 - down * .7);   // wide slats above, thin ones below; they open from the top
      if (h > .4) ctx.rect(v.x0 - 40, y, v.x1 - v.x0 + 80, h);
    }
    ctx.clip();
    const g = ctx.createLinearGradient(0, top, 0, foot);
    g.addColorStop(0, ink.hot(.86)); g.addColorStop(.5, ink.line(.92)); g.addColorStop(1, ink.line(.74));
    K.write(ctx, text, CX, base, size, { align: 'center', weight: .2, dot: .56, color: g });
    ctx.restore();
    dateLine(ms, life, 1, 2.2);
  },
};

return { stars, drums, dial, sand, words: wordsFace, tunnel, blinds };
};
