/* The wall's painted screens (wall.js runs them and hands each frame a 1920 x 1080 canvas).
     sky       the sky over the house right now, looking straight up: the real stars and constellations for this
               hour, the moon, the sun by day, aircraft within forty miles where they really are, and the space
               station when it is above the horizon
     sunrise   the wake-up light: from twenty minutes before the alarm the wall goes from a deep red glow to
               full daylight, with the time across it
     art       slow drawings for an idle wall: threads of colour following a field that never repeats */
'use strict';
(() => {
const { el, fmt, clamp, lerp, smooth, keyed } = Wall, K = window.NightKit;
const TAU = Math.PI * 2, RAD = Math.PI / 180;
const mix = (a, b, t) => a.map((v, i) => Math.round(lerp(v, b[i], t)));
const css = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
const COMPASS = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];
const compass = az => COMPASS[Math.round(((az % 360) + 360) % 360 / 45) % 8];

/* ---------- Where things are in the sky ---------- */
const j2000 = ms => ms / 86400000 - 10957.5;                         // days since noon on 1 Jan 2000
const sidereal = (ms, lon) => (280.46061837 + 360.98564736629 * j2000(ms) + lon) * RAD;   // the local star time, as an angle
// Right ascension and declination (degrees) -> how high (alt) and which way (az, from north through east).
function horizon(ra, dec, lst, lat) {
  const h = lst - ra * RAD, d = dec * RAD, p = lat * RAD;
  const alt = Math.asin(Math.sin(p) * Math.sin(d) + Math.cos(p) * Math.cos(d) * Math.cos(h));
  const az = Math.atan2(-Math.sin(h) * Math.cos(d), Math.sin(d) * Math.cos(p) - Math.cos(d) * Math.sin(p) * Math.cos(h));
  return { alt: alt / RAD, az: (az / RAD + 360) % 360 };
}
function moon(ms) {       // good to a degree or two, which is a moon's width on this map
  const d = j2000(ms), L = (218.316 + 13.176396 * d) * RAD, M = (134.963 + 13.064993 * d) * RAD, F = (93.272 + 13.22935 * d) * RAD;
  const lon = L + 6.289 * RAD * Math.sin(M), lat = 5.128 * RAD * Math.sin(F), eps = 23.439 * RAD;
  const ra = Math.atan2(Math.sin(lon) * Math.cos(eps) - Math.tan(lat) * Math.sin(eps), Math.cos(lon));
  const dec = Math.asin(Math.sin(lat) * Math.cos(eps) + Math.cos(lat) * Math.sin(eps) * Math.sin(lon));
  const g = (357.528 + .9856003 * d) * RAD, sunLon = (280.46 + .9856474 * d) * RAD + 1.915 * RAD * Math.sin(g);
  return { ra: ((ra / RAD) + 360) % 360, dec: dec / RAD, lit: (1 - Math.cos(lon - sunLon)) / 2, waxing: Math.sin(lon - sunLon) > 0 };
}
// Something at a latitude, longitude and height (km), seen from home: how high, which way, how far along the ground (km).
function seenFrom(home, lat, lon, km) {
  const p1 = home.lat * RAD, p2 = lat * RAD, dl = (lon - home.lon) * RAD;
  const c = Math.acos(clamp(Math.sin(p1) * Math.sin(p2) + Math.cos(p1) * Math.cos(p2) * Math.cos(dl), -1, 1));
  const az = Math.atan2(Math.sin(dl) * Math.cos(p2), Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl));
  const R = 6371, alt = Math.atan2(Math.cos(c) - R / (R + km), Math.sin(c));
  return { alt: alt / RAD, az: (az / RAD + 360) % 360, ground: c * R };
}

/* ---------- The sky right now ---------- */
const DOME = { x: 640, y: 592, r: 436 };
// Looking up with north at the top, east is on the left.
const place = (alt, az) => { const r = DOME.r * (90 - alt) / 90, a = az * RAD; return [DOME.x - r * Math.sin(a), DOME.y - r * Math.cos(a)]; };
const NIGHT = [[8, 13, 34], [20, 32, 72]], DAY = [[46, 108, 190], [150, 200, 240]], DUSK = [[26, 30, 74], [196, 112, 84]];
const skyScreen = {
  title: 'The sky right now',
  sub: d => d.place ? `${d.place.city || 'Home'} · looking straight up, north at the top` : '',
  paint: true, stars: null, placedAt: 0, lines: null, names: null,
  ready: d => !!(d.place && window.WALL_STARS),
  mount(root) {
    const side = el('aside', 'sky-side');
    side.append(el('h2', '', 'Overhead now'), el('div', 'sky-planes'), el('h2', '', 'Space station'), el('p', 'sky-line'), el('h2', '', 'Sun and moon'), el('p', 'sky-line'));
    root.append(side);
    this.placedAt = 0;
  },
  // Where every star is, worked out afresh every few seconds (they move a degree in four minutes).
  arrange(ms, home) {
    const S = window.WALL_STARS, lst = sidereal(ms, home.lon), flat = S.stars;
    this.stars = [];
    for (let i = 0; i < flat.length; i += 4) {
      const at = horizon(flat[i], flat[i + 1], lst, home.lat); if (at.alt < 0) continue;
      const [x, y] = place(at.alt, at.az), mag = flat[i + 2], bv = flat[i + 3];
      this.stars.push({ x, y, size: Math.max(.9, 4.4 - mag * .82), glow: clamp(1.25 - mag * .19, .22, 1), low: smooth(at.alt / 9),
        tint: bv > 1.1 ? '#ffd2a1' : bv > .6 ? '#fff3d6' : bv < .1 ? '#cfe0ff' : '#ffffff', ph: i * 1.7 });
    }
    this.lines = S.lines.map(run => { const out = []; for (let i = 0; i < run.length; i += 2) { const at = horizon(run[i], run[i + 1], lst, home.lat); out.push(at.alt > 0 ? place(at.alt, at.az) : null); } return out; });
    this.names = S.names.map(([ra, dec, name]) => ({ at: horizon(ra, dec, lst, home.lat), name })).filter(n => n.at.alt > 8).map(n => ({ name: n.name, xy: place(n.at.alt, n.at.az) }))
      .filter((n, i, all) => !all.slice(0, i).some(o => Math.abs(o.xy[0] - n.xy[0]) < 110 && Math.abs(o.xy[1] - n.xy[1]) < 26));   // brightest first: a name too close to a brighter star's is left out
    this.placedAt = ms;
  },
  planes(d, ms) {      // each aircraft where it is this second: its last report carried forward along its heading
    const list = d.planes && d.planes.items || [], age = d.planes && d.planes.at ? clamp(ms / 1000 - d.planes.at, 0, 90) : 0;
    return list.map(p => {
      const ahead = seconds => { const km = p.knots * .000514444 * seconds, a = p.track * RAD; return [p.lat + km * Math.cos(a) / 110.57, p.lon + km * Math.sin(a) / (111.32 * Math.cos(p.lat * RAD))]; };
      const here = ahead(age), was = ahead(age - 45), seen = seenFrom(d.place, here[0], here[1], p.feet * .0003048), before = seenFrom(d.place, was[0], was[1], p.feet * .0003048);
      return { ...p, seen, xy: place(seen.alt, seen.az), tail: place(before.alt, before.az), miles: seen.ground * .621371 };
    }).filter(p => p.seen.alt > 1).sort((a, b) => b.seen.alt - a.seen.alt);
  },
  station(d, ms) {
    const track = d.iss && d.iss.track, s = ms / 1000; if (!track || s < track[0][0] || s > track[track.length - 1][0]) return null;
    const at = when => { let i = 1; while (i < track.length - 1 && track[i][0] < when) i++; const a = track[i - 1], b = track[i], k = (when - a[0]) / (b[0] - a[0] || 1);
      let dl = b[2] - a[2]; if (dl > 180) dl -= 360; if (dl < -180) dl += 360;
      return seenFrom(d.place, lerp(a[1], b[1], k), a[2] + dl * k, lerp(a[3], b[3], k) * 1.609344); };
    const path = []; for (let when = Math.max(track[0][0], s - 600); when <= Math.min(track[track.length - 1][0], s + 1500); when += 20) { const p = at(when); path.push(p.alt > 0 ? place(p.alt, p.az) : null); }
    return { now: at(s), path };
  },
  update(d, root) {
    if (!d.place) return;
    const ms = Wall.now(), [, planes, , station, , lights] = root.firstChild.children, flying = this.planes(d, ms).slice(0, 6);
    keyed(planes, flying, p => p.id, () => { const row = el('div', 'plane'); row.append(el('b'), el('span', 'plane-what'), el('span', 'plane-where')); return row; }, (row, p) => {
      row.children[0].textContent = p.flight || 'Unnamed';
      row.children[1].textContent = [p.type, `${(Math.round(p.feet / 100) * 100).toLocaleString('en-US')} ft`, p.climb > 400 ? 'climbing' : p.climb < -400 ? 'descending' : ''].filter(Boolean).join(' · ');
      row.children[2].textContent = `${Math.round(p.miles)} mi ${compass(p.seen.az)}, ${Math.round(p.seen.alt)}° up`;
    });
    if (!flying.length) planes.replaceChildren(el('p', 'sky-line', d.planes ? 'No aircraft in sight.' : 'Listening for aircraft…'));
    const iss = this.station(d, ms);
    station.textContent = !iss ? 'No track for it right now.' : iss.now.alt > 0 ? `Above your horizon now: ${Math.round(iss.now.alt)}° up in the ${compass(iss.now.az)}.`
      : `Below the horizon, ${(Math.round(iss.now.ground * .621371 / 100) * 100).toLocaleString('en-US')} miles away over the ground.`;
    const sun = K.sun(ms, d.place.lat, d.place.lon), times = K.sunTimes(ms, d.place.lat, d.place.lon), m = moon(ms), mAt = horizon(m.ra, m.dec, sidereal(ms, d.place.lon), d.place.lat);
    const next = sun.alt > K.RISE ? times.nextSet && `Sunset at ${fmt.clock(times.nextSet)} ${fmt.ampm(times.nextSet)}` : times.nextRise && `Sunrise at ${fmt.clock(times.nextRise)} ${fmt.ampm(times.nextRise)}`;
    lights.textContent = [next, `The moon is ${Math.round(m.lit * 100)}% lit and ${mAt.alt > 0 ? `${Math.round(mAt.alt)}° up in the ${compass(mAt.az)}` : 'below the horizon'}`].filter(Boolean).join('. ') + '.';
  },
  frame(c, t, dt, d) {
    const W = 1920, H = 1080; if (!d || !d.place) return;
    const ms = Wall.now(), home = d.place, sun = K.sun(ms, home.lat, home.lon);
    if (!this.stars || Math.abs(ms - this.placedAt) > 8000) this.arrange(ms, home);
    const day = smooth((sun.alt + 6) / 12), dusk = smooth(1 - Math.abs(sun.alt + 4) / 9), dark = 1 - smooth((sun.alt + 12) / 9);
    // Around the dome: the room's own dark blue, a little lighter under it, so the frame is filled.
    const back = c.createLinearGradient(0, 0, 0, H); back.addColorStop(0, '#060a15'); back.addColorStop(1, '#0c1424');
    c.fillStyle = back; c.fillRect(0, 0, W, H);
    // The dome: darkest overhead, paler at the horizon, warm towards the sun at dusk and dawn.
    const top = mix(mix(NIGHT[0], DUSK[0], dusk), DAY[0], day), rim = mix(mix(NIGHT[1], DUSK[1], dusk * .5), DAY[1], day);
    const g = c.createRadialGradient(DOME.x, DOME.y, DOME.r * .1, DOME.x, DOME.y, DOME.r);
    g.addColorStop(0, css(top)); g.addColorStop(.72, css(mix(top, rim, .45))); g.addColorStop(1, css(rim));
    c.save(); c.beginPath(); c.arc(DOME.x, DOME.y, DOME.r, 0, TAU); c.clip();
    c.fillStyle = g; c.fillRect(DOME.x - DOME.r, DOME.y - DOME.r, DOME.r * 2, DOME.r * 2);
    if (sun.alt > -14) {       // the sun's own light, even from under the horizon
      const [sx, sy] = place(Math.max(sun.alt, -6), sun.az), warm = c.createRadialGradient(sx, sy, 0, sx, sy, DOME.r * lerp(.9, .5, day));
      warm.addColorStop(0, css(mix([255, 170, 96], [255, 248, 226], smooth(sun.alt / 12)), lerp(.8, .6, day) * Math.max(day, dusk))); warm.addColorStop(1, 'rgba(255,170,96,0)');
      c.fillStyle = warm; c.fillRect(DOME.x - DOME.r, DOME.y - DOME.r, DOME.r * 2, DOME.r * 2);
      if (sun.alt > -1) { const [x, y] = place(sun.alt, sun.az); c.fillStyle = '#fffbe8'; c.beginPath(); c.arc(x, y, 15, 0, TAU); c.fill(); }
    }
    if (dark > .02) {
      c.lineWidth = 1.3; c.strokeStyle = `rgba(150,175,230,${.34 * dark})`; c.lineJoin = 'round';
      c.beginPath(); for (const run of this.lines) { let pen = false; for (const p of run) { if (p) { c[pen ? 'lineTo' : 'moveTo'](p[0], p[1]); pen = true; } else pen = false; } } c.stroke();
      for (const s of this.stars) {
        c.globalAlpha = s.glow * dark * (.35 + .65 * s.low) * (Wall.calm ? 1 : .82 + .18 * Math.sin(t * 1.7 + s.ph));
        c.fillStyle = s.tint; c.beginPath(); c.arc(s.x, s.y, s.size, 0, TAU); c.fill();
      }
      c.globalAlpha = 1; c.font = '400 19px Bahnschrift, "Segoe UI", sans-serif'; c.fillStyle = `rgba(190,205,235,${.8 * dark})`; c.textBaseline = 'middle';
      for (const n of this.names) c.fillText(n.name, n.xy[0] + 11, n.xy[1] - 9);
    }
    const m = moon(ms), mAt = horizon(m.ra, m.dec, sidereal(ms, home.lon), home.lat);
    if (mAt.alt > 0) {
      const [x, y] = place(mAt.alt, mAt.az), r = 15, edge = Math.cos(m.lit * Math.PI) * r, side = m.waxing ? 1 : -1;
      c.fillStyle = `rgba(40,52,84,${.9 * (1 - .85 * day)})`; c.beginPath(); c.arc(x, y, r, 0, TAU); c.fill();
      c.fillStyle = '#f4f0e2'; c.beginPath(); c.arc(x, y, r, -Math.PI / 2, Math.PI / 2, side < 0); c.ellipse(x, y, Math.abs(edge), r, 0, Math.PI / 2, -Math.PI / 2, (edge > 0) === (side > 0)); c.fill();
      c.fillStyle = 'rgba(230,236,250,.9)'; c.font = '400 19px Bahnschrift, "Segoe UI", sans-serif'; c.fillText('Moon', x + 22, y);
    }
    // The space station's road across this sky, and the station on it.
    const iss = this.station(d, ms);
    if (iss) {
      c.strokeStyle = 'rgba(255,214,150,.75)'; c.lineWidth = 2; c.setLineDash([3, 9]); c.beginPath();
      let pen = false; for (const p of iss.path) { if (p) { c[pen ? 'lineTo' : 'moveTo'](p[0], p[1]); pen = true; } else pen = false; } c.stroke(); c.setLineDash([]);
      if (iss.now.alt > 0) { const [x, y] = place(iss.now.alt, iss.now.az), beat = (t % 2) / 2; c.strokeStyle = `rgba(255,214,150,${1 - beat})`; c.beginPath(); c.arc(x, y, 8 + 24 * beat, 0, TAU); c.stroke();
        c.fillStyle = '#ffe2b0'; c.beginPath(); c.arc(x, y, 7, 0, TAU); c.fill(); c.font = '600 21px Bahnschrift, "Segoe UI", sans-serif'; c.fillText('Space station', x + 16, y - 14); }
    }
    // Aircraft: a short trail behind each, and its flight number.
    const flying = this.planes(d, ms);
    c.lineCap = 'round'; c.font = '600 19px Bahnschrift, "Segoe UI", sans-serif';
    flying.forEach((p, i) => {
      const [x, y] = p.xy, dx = x - p.tail[0], dy = y - p.tail[1], len = Math.hypot(dx, dy) || 1, ux = dx / len, uy = dy / len;
      // A plane passing close overhead crosses the dome fast: its trail is kept short, so it can't stripe the sky.
      const reach = Math.min(len, 90), tx = x - ux * reach, ty = y - uy * reach;
      const trail = c.createLinearGradient(tx, ty, x, y); trail.addColorStop(0, 'rgba(94,234,212,0)'); trail.addColorStop(1, 'rgba(94,234,212,.9)');
      c.strokeStyle = trail; c.lineWidth = 2.5; c.beginPath(); c.moveTo(tx, ty); c.lineTo(x, y); c.stroke();
      c.fillStyle = '#5eead4'; c.beginPath(); c.moveTo(x + ux * 11, y + uy * 11); c.lineTo(x - ux * 7 - uy * 7, y - uy * 7 + ux * 7); c.lineTo(x - ux * 7 + uy * 7, y - uy * 7 - ux * 7); c.closePath(); c.fill();
      if (i < 6 && p.flight) { c.fillStyle = day > .5 ? 'rgba(6,20,40,.9)' : 'rgba(225,250,245,.95)'; c.fillText(p.flight, x + 14, y + 16); }
    });
    c.restore();
    // The horizon ring and its four directions.
    c.strokeStyle = 'rgba(170,195,225,.35)'; c.lineWidth = 2; c.beginPath(); c.arc(DOME.x, DOME.y, DOME.r, 0, TAU); c.stroke();
    c.fillStyle = '#a3b1c2'; c.font = '600 24px Bahnschrift, "Segoe UI", sans-serif'; c.textAlign = 'center'; c.textBaseline = 'middle';
    for (const [name, az] of [['N', 0], ['E', 90], ['S', 180], ['W', 270]]) c.fillText(name, DOME.x - (DOME.r + 26) * Math.sin(az * RAD), DOME.y - (DOME.r + 26) * Math.cos(az * RAD));
    c.textAlign = 'start';
  },
};
Wall.add('sky', skyScreen);

/* ---------- The wake-up light ---------- */
const BEFORE = 20 * 60, RAMP = 150;      // seconds: how long before the alarm it starts, and the fastest it may brighten
// The sky from the last of the night to full daylight: [how far along, top, middle, bottom].
const DAWN = [[0, [6, 3, 10], [26, 5, 8], [58, 9, 6]], [.3, [22, 10, 30], [112, 28, 26], [214, 78, 30]], [.6, [54, 78, 132], [236, 150, 96], [255, 198, 120]],
  [.85, [150, 196, 240], [255, 232, 196], [255, 240, 214]], [1, [226, 240, 255], [255, 250, 240], [255, 252, 246]]];
function dawn(level) {
  let i = 1; while (i < DAWN.length - 1 && DAWN[i][0] < level) i++;
  const a = DAWN[i - 1], b = DAWN[i], k = clamp((level - a[0]) / (b[0] - a[0]));
  return [mix(a[1], b[1], k), mix(a[2], b[2], k), mix(a[3], b[3], k)];
}
Wall.add('sunrise', {
  bare: true, paint: true, level: 0, since: 0,
  ready: () => true,
  mount(root) { root.append(el('p', 'rise-time'), el('p', 'rise-words')); this.since = performance.now() / 1000; this.level = 0; },
  // How bright it should be: nothing twenty minutes out, most of the way by the alarm, everything a minute after.
  wanted(d, ms) {
    const wake = d && d.wake || {}, s = ms / 1000;
    if (Wall.params.get('level')) { this.level = Number(Wall.params.get('level')); return this.level; }     // ?level=.8: that brightness, for a look
    if (wake.prev && s - wake.prev < 25 * 60 && !(wake.next && wake.next - s <= BEFORE)) return lerp(.86, 1, smooth((s - wake.prev) / 60));
    if (wake.next && wake.next - s <= BEFORE) return .86 * smooth(1 - (wake.next - s) / BEFORE);
    return Wall.params.get('screen') === 'sunrise' ? .5 + .5 * Math.sin(performance.now() / 9000) : 0;     // held on it for a look: it breathes
  },
  update(d, root) {
    const ms = Wall.now(), wake = d.wake || {}, s = ms / 1000, [time, words] = root.children;
    time.textContent = fmt.clock(ms);
    words.textContent = wake.next && wake.next - s <= BEFORE && wake.next > s ? `Alarm in ${fmt.span(wake.next - s)}` : wake.prev && s - wake.prev < 25 * 60 ? 'Good morning' : '';
  },
  frame(c, t, dt, d) {
    const W = 1920, H = 1080, want = this.wanted(d, Wall.now());
    // It never jumps: waking the PC five minutes before the alarm still brings the light up over a couple of minutes.
    this.level = clamp(this.level + clamp(want - this.level, -dt / RAMP, dt / RAMP));
    const L = this.level, [top, mid, low] = dawn(L), g = c.createLinearGradient(0, 0, 0, H);
    g.addColorStop(0, css(top)); g.addColorStop(.58, css(mid)); g.addColorStop(1, css(low));
    c.fillStyle = g; c.fillRect(0, 0, W, H);
    const y = lerp(1260, 560, smooth(L)), r = lerp(170, 240, L), glow = c.createRadialGradient(W / 2, y, r * .4, W / 2, y, r * 5.5);
    glow.addColorStop(0, `rgba(255,236,190,${.25 + .6 * L})`); glow.addColorStop(.3, `rgba(255,170,90,${.3 * (.4 + L)})`); glow.addColorStop(1, 'rgba(255,150,70,0)');
    c.fillStyle = glow; c.fillRect(0, 0, W, H);
    c.fillStyle = css(mix([255, 150, 80], [255, 252, 236], L)); c.beginPath(); c.arc(W / 2, y, r, 0, TAU); c.fill();
    const root = Wall.held.root;
    if (root) { root.classList.toggle('bright', L > .72); if (Math.floor(t) !== this.tick) { this.tick = Math.floor(t); this.update(d, root); } }
  },
});

/* ---------- Slow drawings ---------- */
const INKS = [[[94, 234, 212], [56, 140, 237]], [[251, 179, 21], [240, 85, 74]], [[152, 135, 239], [226, 77, 139]], [[75, 227, 160], [94, 234, 212]]];
Wall.add('art', {
  title: '', sub: '', paint: true, bits: null, began: 0, piece: 0, layer: null,
  ready: () => !Wall.calm,
  mount() { this.bits = null; this.piece = Math.floor(Math.random() * INKS.length); },
  // The threads are drawn on a clear sheet of their own, so as old ones fade they keep their colour instead of
  // going grey, and the sheet is laid over a lit background each frame.
  frame(c, t, dt) {
    const W = 1920, H = 1080, main = c.canvas;
    if (!this.layer || this.layer.width !== main.width || this.layer.height !== main.height) {
      this.layer = document.createElement('canvas'); this.layer.width = main.width; this.layer.height = main.height; this.bits = null;
    }
    const ink = this.layer.getContext('2d');
    ink.setTransform(Wall.view.k, 0, 0, Wall.view.k, 0, 0);
    if (!this.bits || t - this.began > 90) {             // a new drawing every minute and a half
      ink.clearRect(0, 0, W, H);
      this.began = t; this.piece = (this.piece + 1) % INKS.length; this.seed = Math.random() * 500;
      this.bits = Array.from({ length: 1300 }, () => ({ x: Math.random() * W, y: Math.random() * H, age: Math.random() * 9, k: Math.random() }));
    }
    const life = t - this.began, [a, b] = INKS[this.piece], drift = life * .012;
    ink.globalCompositeOperation = 'destination-out';      // old threads thin out, slowly; faster as the piece ends
    ink.fillStyle = `rgba(0,0,0,${life > 82 ? .08 : .018})`; ink.fillRect(0, 0, W, H);
    ink.globalCompositeOperation = 'lighter'; ink.lineWidth = 1.6; ink.lineCap = 'round';
    for (const p of this.bits) {
      const angle = K.noise(p.x * .0016 + this.seed, p.y * .0016 + drift) * TAU * 2.2, speed = 46 + 60 * p.k;
      const nx = p.x + Math.cos(angle) * speed * dt, ny = p.y + Math.sin(angle) * speed * dt;
      ink.strokeStyle = css(mix(a, b, clamp(p.y / H + (p.k - .5) * .5)), .5 * smooth(p.age / 1.5) * smooth(life / 3));
      ink.beginPath(); ink.moveTo(p.x, p.y); ink.lineTo(nx, ny); ink.stroke();
      p.x = nx; p.y = ny; p.age += dt;
      if (p.age > 9 + p.k * 6 || nx < -20 || nx > W + 20 || ny < -20 || ny > H + 20) { p.x = Math.random() * W; p.y = Math.random() * H; p.age = 0; }
    }
    const back = c.createLinearGradient(0, 0, W, H); back.addColorStop(0, css(mix([7, 11, 22], a, .1))); back.addColorStop(1, css(mix([7, 11, 22], b, .16)));
    c.fillStyle = back; c.fillRect(0, 0, W, H);
    c.save(); c.setTransform(1, 0, 0, 1, 0, 0); c.drawImage(this.layer, 0, 0); c.restore();
  },
});
})();
