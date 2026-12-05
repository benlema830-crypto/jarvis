/* More of the wall's screens (wall.js runs them; wall.py and wall_dash.py have what they show).
     film       a video file or a YouTube video playing full frame; a film in a page of its own leaves this black
     page       a document put up to read, one page at a time
     morning    the morning briefing to look at while Jarvis says it: the weather, the day, the markets
     music      what Spotify is playing: the cover, the song, and the sound itself as moving bars
     fire       a fireplace
     earth      the Earth, live from the space station
     timelapse  the last timelapse of the room */
'use strict';
(() => {
const { el, fmt, clamp, lerp, dir, arrow } = Wall;

/* ---------- A film ---------- */
const tube = (id, more = '') => `https://www.youtube-nocookie.com/embed/${id}?autoplay=1&playsinline=1&rel=0&enablejsapi=1${more}`;
const tell = (frame, func) => frame.contentWindow && frame.contentWindow.postMessage(JSON.stringify({ event: 'command', func, args: [] }), '*');
Wall.add('film', {
  bare: true, title: '', sub: '',
  ready: d => !!d.want.film,
  mount(root, d) {
    const film = d.want.film; this.key = ''; this.paused = false; this.again = film ? film.again : 0;
    root.append(el('div', 'film-frame'), el('p', 'film-name'));
  },
  update(d, root) {
    const film = d.want.film, [frame, name] = root.children; if (!film) return;
    const key = `${film.kind}:${film.id || ''}:${film.at}`;
    if (key !== this.key) {
      this.key = key; this.paused = false; this.again = film.again;
      frame.replaceChildren();
      if (film.kind === 'file') {
        const video = el('video'); video.src = `/wall-film?at=${film.at}`; video.autoplay = true; video.playsInline = true;
        video.addEventListener('error', () => { name.textContent = 'This video’s format can’t be played here.'; name.classList.add('stay'); });
        frame.append(video);
      } else if (film.kind === 'youtube') {
        const player = el('iframe'); player.src = tube(film.id); player.allow = 'autoplay; encrypted-media; fullscreen'; player.title = 'Video';
        frame.append(player);
      }
      name.classList.remove('stay'); name.textContent = film.kind === 'web' ? '' : film.title || '';
      name.style.animation = 'none'; void name.offsetWidth; name.style.animation = '';
    }
    const video = frame.querySelector('video'), player = frame.querySelector('iframe');
    if (film.again !== this.again) { this.again = film.again; if (video) video.currentTime = 0; if (player) player.src = tube(film.id); }
    if (film.paused !== this.paused) {
      this.paused = film.paused;
      if (video) film.paused ? video.pause() : video.play().catch(() => {});
      if (player) tell(player, film.paused ? 'pauseVideo' : 'playVideo');
    }
    root.classList.toggle('paused', !!film.paused && film.kind !== 'web');
  },
});

/* ---------- A document to read ---------- */
Wall.add('page', {
  title: d => d.want.doc ? d.want.doc.title : '',
  sub: d => { const doc = d.want.doc; return doc ? [doc.head, doc.pages > 1 ? `page ${doc.page + 1} of ${doc.pages}` : ''].filter(Boolean).join(' · ') : ''; },
  ready: d => !!d.want.doc,
  mount(root) { root.append(el('div', 'doc')); this.key = ''; },
  update(d, root) {
    const doc = d.want.doc; if (!doc) return;
    const key = `${doc.at}:${doc.page}`; if (key === this.key) return;
    this.key = key;
    const body = root.firstChild, long = doc.lines.join(' ').length;
    body.classList.toggle('short', long < 520); body.classList.toggle('one', long < 260);
    body.replaceChildren(...doc.lines.map(line => {
      const listed = line.startsWith('- '), words = listed ? line.slice(2) : line;
      const node = el('p', listed ? 'doc-item' : words.endsWith('?') ? 'doc-ask' : words.length < 60 && words.endsWith(':') || words.length < 46 && !/[.!?,;]$/.test(words) && doc.lines.length > 1 ? 'doc-label' : '');
      const mark = /^([^:]{2,32}):\s+(.+)$/.exec(words);          // "Label: the rest" reads better with the label set apart
      if (mark && !words.endsWith('?')) node.append(el('b', '', mark[1] + ': '), mark[2]); else node.textContent = words;
      return node;
    }));
    body.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 500 });
  },
});

/* ---------- The morning ---------- */
const HOURS = 12 * 3600;
Wall.add('morning', {
  title: () => { const h = new Date(Wall.now()).getHours(); return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'; },
  sub: () => new Date(Wall.now()).toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' }),
  ready: () => true,
  mount(root) { root.append(el('section', 'am-weather'), el('section', 'am-day'), el('section', 'am-side')); },
  update(d, root) {
    const [weather, day, side] = root.children, w = d.weather;
    if (w) {
      const today = w.day || {}, chance = today.chance >= 20 ? ` · ${today.chance}% ${today.falling || 'rain'}` : '';
      weather.replaceChildren(el('p', 'am-temp', `${w.temp}°`), el('p', 'am-words', w.words),
        el('p', 'am-more', `Feels like ${w.feels}° · wind ${w.wind} ${w.speed_unit}`),
        el('p', 'am-more', today.high != null ? `${today.label === 'tomorrow' ? 'Tomorrow' : 'Today'}: ${today.words}, ${today.high}° / ${today.low}°${chance}` : ''));
    }
    const plan = d.want.morning && d.now - d.want.morning.at < HOURS ? d.want.morning : { calendar: [], reminders: [] };
    const list = (head, lines, none) => {
      const box = el('div', 'am-list'); box.append(el('h2', '', head));
      if (lines.length) lines.forEach(line => {
        const cut = /^(.{3,26}?(?:AM|PM|\(all day\))):\s*(.+)$/i.exec(line), row = el('p', 'am-row');
        if (cut) row.append(el('span', 'am-when', cut[1]), el('span', '', cut[2])); else row.append(el('span', '', line));
        box.append(row);
      }); else box.append(el('p', 'am-none', none));
      return box;
    };
    day.replaceChildren(list('On the calendar', plan.calendar, 'Nothing on the calendar.'), ...(plan.reminders.length ? [list('Reminders', plan.reminders, '')] : []));
    const rows = [];
    const market = d.market, phase = market && market.session ? market.session.phase : 'closed';
    const board = el('div', 'am-list'); board.append(el('h2', '', phase === 'open' ? 'Markets' : 'Before the bell'));
    for (const q of ((market && (phase === 'open' ? market.strip : market.futures)) || []).slice(0, 4)) {
      const row = el('p', 'am-row am-quote'); row.dataset.dir = dir(q.pct);
      row.append(el('span', '', q.label), el('b', '', `${arrow(q.pct)} ${fmt.pct(q.pct)}`));
      board.append(row);
    }
    if (board.children.length > 1) rows.push(board);
    const next = el('div', 'am-list'); next.append(el('h2', '', 'Coming up'));
    if (d.launch && d.launch.net - d.now < 3 * 86400 && d.launch.net > d.now) next.append(el('p', 'am-row', `Launch: ${d.launch.mission || d.launch.name}, ${fmt.weekday(d.launch.net * 1000)} ${fmt.clock(d.launch.net * 1000)} ${fmt.ampm(d.launch.net * 1000)}`));
    const c = d.agents && d.agents.counts;
    if (c && c.working) next.append(el('p', 'am-row', `${c.working} agent${c.working === 1 ? '' : 's'} still working`));
    const fresh = d.agents && d.agents.agents ? d.agents.agents.filter(a => !a.live && d.agents.now - a.updated_at < HOURS) : [];
    if (fresh.length) next.append(el('p', 'am-row', `${fresh.length} agent job${fresh.length === 1 ? '' : 's'} finished overnight`));
    if (d.wake && d.wake.next) next.append(el('p', 'am-row', `Next alarm: ${fmt.weekday(d.wake.next * 1000)} ${fmt.clock(d.wake.next * 1000)} ${fmt.ampm(d.wake.next * 1000)}`));
    if (next.children.length > 1) rows.push(next);
    side.replaceChildren(...rows);
  },
});

/* ---------- What is playing ---------- */
const sound = { bars: [], shown: [], asked: 0, busy: false, live: false };
async function listen(stamp) {       // the PC's sound as bars, asked for about fifteen times a second while the screen is up
  if (sound.busy || stamp - sound.asked < 66) return;
  sound.busy = true; sound.asked = stamp;
  try { const got = await (await fetch('/wall-levels', { cache: 'no-store' })).json(); sound.live = !!got.live; if (got.live) sound.bars = got.bars; } catch (error) { sound.live = false; }
  sound.busy = false;
}
const rgb = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
const span = ms => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
Wall.add('music', {
  title: 'Now playing', sub: d => d.music && d.music.album ? d.music.album : '', paint: true,
  ready: d => !!(d.music && d.music.playing && d.music.title),
  mount(root) {
    const art = el('img', 'music-art'); art.alt = '';
    const words = el('div', 'music-words'), bar = el('div', 'music-bar'); bar.append(el('i'));
    const times = el('p', 'music-times'); times.append(el('span'), el('span'));
    words.append(el('p', 'music-title'), el('p', 'music-artist'), bar, times);
    root.append(art, words); this.art = '';
  },
  update(d, root) {
    const m = d.music; if (!m || !m.title) return;
    const [art, words] = root.children, [title, artist] = words.children;
    if (m.art !== this.art) { this.art = m.art; art.src = m.art || ''; art.hidden = !m.art; }
    title.textContent = m.title; artist.textContent = m.artist;
    title.classList.toggle('long', m.title.length > 34);
    this.m = m; this.heard = performance.now();
  },
  frame(c, t) {
    const W = 1920, H = 1080, m = this.m || {}, cols = m.colours && m.colours.length ? m.colours : [[94, 234, 212], [40, 60, 110], [20, 24, 40]];
    listen(t * 1000);
    // Behind everything: the cover's colours, drifting.
    c.fillStyle = '#05070c'; c.fillRect(0, 0, W, H);
    cols.slice(0, 3).forEach((col, i) => {
      const x = W * (.25 + .5 * i / 2) + 260 * Math.sin(t * .11 + i * 2.1), y = H * (.45 + .25 * Math.cos(t * .09 + i * 1.7));
      const g = c.createRadialGradient(x, y, 0, x, y, 900); g.addColorStop(0, rgb(col, .34)); g.addColorStop(1, rgb(col, 0));
      c.fillStyle = g; c.fillRect(0, 0, W, H);
    });
    // The sound: bars along the bottom, easing towards what was last heard so they move between answers.
    const n = sound.bars.length || 40, gap = 10, left = 96, wide = (W - left * 2 - gap * (n - 1)) / n, floor = H - 84, tall = 300;
    const main = cols[0].map(v => Math.round(lerp(v, 255, .35)));
    for (let i = 0; i < n; i++) {
      const want = sound.live ? sound.bars[i] || 0 : .04 + .03 * Math.sin(t * 1.3 + i * .5);
      const was = sound.shown[i] || 0; sound.shown[i] = want > was ? lerp(was, want, .55) : lerp(was, want, .14);
      const h = Math.max(6, sound.shown[i] * tall), x = left + i * (wide + gap);
      const g = c.createLinearGradient(0, floor - h, 0, floor); g.addColorStop(0, rgb(main, .95)); g.addColorStop(1, rgb(cols[Math.min(1, cols.length - 1)], .35));
      c.fillStyle = g; c.beginPath(); c.roundRect(x, floor - h, wide, h, Math.min(8, wide / 2)); c.fill();
    }
    // Where the song is, moved on between looks at Spotify.
    const root = Wall.held.root;
    if (root && m.length) {
      const at = Math.min(m.length, m.ms + (m.playing ? performance.now() - this.heard : 0));
      const bar = root.querySelector('.music-bar i'), times = root.querySelector('.music-times');
      if (bar) bar.style.transform = `scaleX(${clamp(at / m.length)})`;
      if (times && times.firstChild.textContent !== span(at)) { times.firstChild.textContent = span(at); times.lastChild.textContent = span(m.length); }
    }
  },
});

/* ---------- A fireplace ---------- */
// The old demo-scene fire: a small grid of heat that rises, cools and drifts, coloured from embers to white, then
// stretched soft over the hearth. Under it the logs; around it the glow it throws on the floor and the wall.
const FW = 192, FH = 96;
const fire = { heat: new Float32Array(FW * (FH + 1)), next: new Float32Array(FW * (FH + 1)), seed: new Float32Array(FW), cv: null, pal: null, sparks: [], last: 0 };
function firePalette() {
  const stops = [[0, [0, 0, 0, 0]], [.12, [60, 6, 2, 150]], [.3, [170, 28, 6, 235]], [.5, [236, 92, 12, 255]], [.7, [252, 170, 40, 255]], [.88, [255, 226, 130, 255]], [1, [255, 250, 225, 255]]];
  const pal = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const p = i / 255; let k = 0; while (k < stops.length - 2 && p > stops[k + 1][0]) k++;
    const [a, ca] = stops[k], [b, cb] = stops[k + 1], f = clamp((p - a) / (b - a));
    for (let j = 0; j < 4; j++) pal[i * 4 + j] = lerp(ca[j], cb[j], f);
  }
  return pal;
}
Wall.add('fire', {
  bare: true, paint: true, title: '', sub: '', ready: () => true,
  frame(c, t) {
    const W = 1920, H = 1080;
    if (!fire.cv) { fire.cv = document.createElement('canvas'); fire.cv.width = FW; fire.cv.height = FH; fire.pal = firePalette(); }
    if (t - fire.last > 1 / 30) {
      fire.last = t;
      const heat = fire.heat, next = fire.next, seed = fire.seed;
      for (let x = 0; x < FW; x++) {       // the bed of the fire: hot in the middle, cold at the ends, each spot flaring and dying back
        const u = x / (FW - 1), bed = Math.max(0, 1 - Math.pow(Math.abs(u - .5) * 2.2, 2.4));
        if (Math.random() < .22) seed[x] = Math.random();
        const sway = .75 + .25 * Math.sin(t * 1.7 + x * .13) * Math.sin(t * .9 + x * .05);
        heat[FH * FW + x] = heat[(FH - 1) * FW + x] = 300 * bed * (.4 + .6 * seed[x]) * sway;
      }
      for (let y = 0; y < FH - 1; y++) for (let x = 0; x < FW; x++) {      // each cell: the heat under it, spread and a little cooler
        const below = (y + 1) * FW, l = x ? x - 1 : x, r = x < FW - 1 ? x + 1 : x;
        const u = Math.abs(x / (FW - 1) - .5) * 2;
        next[y * FW + x] = (heat[below + l] + heat[below + x] + heat[below + r] + heat[below + FW + x]) * .25 * (.981 - .03 * u * u - Math.random() * .014);
      }
      next.copyWithin((FH - 1) * FW, (FH - 1) * FW, (FH + 1) * FW); next.set(heat.subarray((FH - 1) * FW), (FH - 1) * FW);
      fire.heat = next; fire.next = heat;
      const fc = fire.cv.getContext('2d'), img = fc.createImageData(FW, FH), px = img.data, pal = fire.pal;
      for (let i = 0; i < FW * FH; i++) { const v = Math.min(255, (fire.heat[i] * Math.min(1, i / FW / 14)) | 0) * 4; px[i * 4] = pal[v]; px[i * 4 + 1] = pal[v + 1]; px[i * 4 + 2] = pal[v + 2]; px[i * 4 + 3] = pal[v + 3]; }
      fc.putImageData(img, 0, 0);
      if (Math.random() < .5) fire.sparks.push({ x: W / 2 + (Math.random() - .5) * 620, y: 820, vx: (Math.random() - .5) * 60, vy: -160 - Math.random() * 220, life: 1 });
    }
    const flick = .82 + .1 * Math.sin(t * 7.3) + .08 * Math.sin(t * 13.1 + 1.7);
    c.fillStyle = '#060404'; c.fillRect(0, 0, W, H);
    // The glow on the wall behind and the floor in front.
    let g = c.createRadialGradient(W / 2, 760, 60, W / 2, 760, 1150); g.addColorStop(0, `rgba(255,128,40,${.34 * flick})`); g.addColorStop(.45, `rgba(150,48,14,${.16 * flick})`); g.addColorStop(1, 'rgba(0,0,0,0)');
    c.fillStyle = g; c.fillRect(0, 0, W, H);
    c.fillStyle = '#0b0706'; c.fillRect(0, 900, W, 180);
    g = c.createRadialGradient(W / 2, 905, 20, W / 2, 905, 820); g.addColorStop(0, `rgba(255,140,50,${.4 * flick})`); g.addColorStop(1, 'rgba(0,0,0,0)');
    c.save(); c.beginPath(); c.rect(0, 900, W, 180); c.clip(); c.scale(1, .32); c.fillStyle = g; c.fillRect(0, 900 / .32 - 900, W, 2400); c.restore();
    // The flames, then the logs they rise from.
    c.save(); c.imageSmoothingEnabled = true; c.imageSmoothingQuality = 'high'; c.filter = 'blur(5px)'; c.globalCompositeOperation = 'lighter';
    c.drawImage(fire.cv, 0, 0, FW, FH, W / 2 - 640, 130, 1280, 770); c.restore();
    for (const [x, y, w, tilt] of [[W / 2 - 330, 868, 560, -.05], [W / 2 - 180, 880, 560, .07], [W / 2 - 250, 842, 470, .02]]) {
      c.save(); c.translate(x + w / 2, y); c.rotate(tilt);
      const log = c.createLinearGradient(0, -34, 0, 34); log.addColorStop(0, `rgba(${Math.round(120 * flick)},42,12,1)`); log.addColorStop(.35, '#2a140b'); log.addColorStop(1, '#0c0605');
      c.fillStyle = log; c.beginPath(); c.roundRect(-w / 2, -34, w, 68, 30); c.fill(); c.restore();
    }
    c.globalCompositeOperation = 'lighter';
    fire.sparks = fire.sparks.filter(s => s.life > 0);
    for (const s of fire.sparks) {
      s.x += s.vx / 60 + Math.sin(t * 5 + s.y * .02) * .6; s.y += s.vy / 60; s.life -= .011;
      c.fillStyle = `rgba(255,${Math.round(150 + 80 * s.life)},70,${s.life * .9})`; c.beginPath(); c.arc(s.x, s.y, 2.6, 0, 6.3); c.fill();
    }
    c.globalCompositeOperation = 'source-over';
  },
});

/* ---------- The Earth, live ---------- */
Wall.add('earth', {
  bare: true, title: '', sub: '', ready: d => !!d.earth,
  mount(root) { root.append(el('div', 'film-frame'), el('p', 'film-name stay', 'Finding the live picture from the space station…')); this.id = ''; },
  update(d, root) {
    const [frame, name] = root.children;
    if (!d.earth || d.earth.id === this.id) return;
    this.id = d.earth.id;
    const player = el('iframe'); player.src = tube(d.earth.id, '&mute=1&controls=0'); player.allow = 'autoplay; encrypted-media'; player.title = 'The Earth from the space station';
    frame.replaceChildren(player); name.textContent = 'Live from the International Space Station';
  },
});

/* ---------- The room's last timelapse ---------- */
Wall.add('timelapse', {
  bare: true, title: '', sub: '', ready: d => !!d.timelapse,
  mount(root, d) {
    const frame = el('div', 'film-frame'), video = el('video'); video.src = `/wall-clip?at=${d.timelapse ? d.timelapse.at : 0}`;
    video.autoplay = true; video.muted = true; video.loop = true; video.playsInline = true; frame.append(video);
    root.append(frame, el('p', 'film-name stay', d.timelapse ? d.timelapse.name : 'No timelapse of the room yet.'));
  },
});
})();
