/* The wall's Jarvis screens (wall.js runs them; wall_dash.py has the data).
     jarvis   what his agents are doing: the job and its stages, a card for each agent working, what finished
     answer   what he put up to go with something he is saying: a headline, cards and perhaps a picture
     room     the bedroom drawn from its LiDAR measurements, with the lights, fan and sensors as they are now
     launch   the next rocket: the count, the mission, and the webcast when one is on */
'use strict';
(() => {
const { el, svg, keyed, fmt, clamp, lerp, smooth } = Wall;
const span = seconds => seconds < 90 ? `${Math.round(seconds)} s` : seconds < 5400 ? `${Math.round(seconds / 60)} min` : seconds < 172800 ? `${(seconds / 3600).toFixed(1)} h` : `${Math.round(seconds / 86400)} days`;
// An agent's words for the wall: its report or brief without the marks it was written with.
const plain = text => String(text || '').replace(/\*+|`+|(^|\s)[#>]+(?=\s)/g, '$1').replace(/\s+/g, ' ').trim();
// What an agent is on, in a line: the job's own short name when it has one, else the first sentence of its brief.
const gist = a => (plain(a.project).includes(' ') && plain(a.project)) || (plain(a.task).match(/^.{20,140}?[.!?](?=\s|$)/) || [plain(a.task).slice(0, 140)])[0];

/* ---------- What the agents are doing ---------- */
const STATUS = { running: 'Working', waiting: 'Waiting', completed: 'Finished', failed: 'Failed', stopped: 'Stopped' };
Wall.add('jarvis', {
  title: 'Jarvis',
  sub: d => {
    const c = d.agents && d.agents.counts; if (!c) return 'Not reachable right now';
    const parts = [c.working ? `${c.working} agent${c.working === 1 ? '' : 's'} working` : 'No agents working'];
    if (c.done) parts.push(`${c.done} finished`); if (c.failed) parts.push(`${c.failed} failed`);
    return parts.join(' · ');
  },
  ready: d => !!(d.agents && d.agents.agents && d.agents.agents.length),
  mount(root) { root.append(el('div', 'job'), el('div', 'agents'), el('aside', 'earlier')); },
  update(d, root) {
    const board = d.agents; if (!board) return;
    const [job, live, done] = root.children;
    job.hidden = !board.job;
    if (board.job) {
      const stages = el('ol', 'stages');
      for (const stage of board.job.stages) { const li = el('li', stage.state, stage.label); stages.append(li); }
      job.replaceChildren(el('p', 'job-goal', board.job.goal), stages);
    }
    const working = board.agents.filter(a => a.live).slice(0, 6), finished = board.agents.filter(a => !a.live).slice(0, 5);
    root.dataset.count = working.length;
    keyed(live, working, a => a.name, () => {
      const node = el('article', 'agent'), head = el('header');
      head.append(el('h2'), el('span', 'agent-time'));
      node.append(head, el('p', 'agent-model'), el('p', 'agent-task'), el('p', 'agent-doing'));
      return node;
    }, (node, a) => {
      const [head, model, task, doing] = node.children;
      head.firstChild.textContent = a.name; head.lastChild.textContent = span(a.seconds);
      node.dataset.status = a.status;
      model.textContent = [a.role === 'lead' ? 'Leading the job' : STATUS[a.status] || a.status, a.model].filter(Boolean).join(' · ');
      task.textContent = gist(a);
      const step = a.steps && a.steps.length ? a.steps[a.steps.length - 1].text : '';
      doing.textContent = plain(a.doing || step); doing.hidden = !doing.textContent;
    });
    live.hidden = !working.length;
    done.replaceChildren(el('h2', '', working.length ? 'Finished earlier' : 'Nothing is running. Finished earlier:'), ...finished.map(a => {
      const row = el('article', 'was'), ok = a.status === 'completed';
      row.dataset.status = a.status;
      const name = el('p', 'was-name', `${ok ? '✓' : a.status === 'failed' ? '✕' : '–'} ${a.name}`), since = board.now - a.updated_at;
      if (since > 0) name.append(el('span', 'was-when', `${span(since)} ago`));
      const named = plain(a.project).includes(' ') || !a.report;      // a job's own name is worth a line; a brief is not, once there is a report
      row.append(name, ...(named ? [el('p', 'was-task', gist(a))] : []), el('p', 'was-report', plain(a.report) || STATUS[a.status] || ''));
      return row;
    }));
    done.hidden = !finished.length;
  },
});

/* ---------- An answer on the wall ---------- */
// "1998 - Founded in Menlo Park" -> ['1998', 'Founded in Menlo Park'] (explain_cards.split_label)
function label(item, limit = 28) {
  for (const mark of [' — ', ' – ', ' - ', ': ']) {
    const at = item.indexOf(mark);
    if (at > 0 && at <= limit && item.slice(at + mark.length).trim()) return [item.slice(0, at).trim(), item.slice(at + mark.length).trim()];
  }
  return ['', item];
}
const KINDS = { facts: 'Key facts', timeline: 'Timeline', steps: 'Steps', flow: 'How it fits', summary: 'In short' };
function card(c) {
  const node = el('article', `card card-${c.kind}`), body = el(c.kind === 'steps' ? 'ol' : 'div', 'card-body');
  node.append(el('h2', '', c.title || KINDS[c.kind] || ''), body);
  if (c.items.length > 4) node.classList.add('many');
  for (const item of c.items) {
    if (c.kind === 'facts' || c.kind === 'timeline') {
      const [key, value] = label(item), row = el('div', 'row');
      if (key) row.append(el('span', 'row-key', key));
      row.append(el('span', 'row-value', value));
      body.append(row);
    } else body.append(el(c.kind === 'steps' ? 'li' : 'p', c.kind === 'flow' ? 'box' : '', item));
  }
  return node;
}
Wall.add('answer', {
  title: d => d.want.answer ? d.want.answer.title : '',
  sub: '',
  ready: d => !!d.want.answer,
  mount(root, d) {
    const a = d.want.answer; if (!a) return;
    root.dataset.cards = a.cards.length; root.classList.toggle('pictured', !!a.picture);
    if (a.picture) { const pic = el('img', 'answer-picture'); pic.alt = ''; pic.src = `/wall-picture?name=${encodeURIComponent(a.picture)}`; root.append(pic); }
    const cards = el('div', 'cards'); cards.append(...a.cards.map(card)); root.append(cards);
  },
});

/* ---------- The bedroom, live ---------- */
// The room in metres, as measured by the LiDAR scan (the Fusion model's coordinates: X along the closet wall from
// the desk wall, Y along the desk wall from the closet wall, Z up). Seen from the bed's corner, so the desk wall
// and the closet wall are the two walls at the back.
const ROOM = { x: 3.99, y: 3.14, z: 2.4 };
const K = 150, COS = Math.cos(Math.PI / 6), SIN = .5;
const iso = (x, y, z = 0) => [(y - x) * COS * K, (x + y) * SIN * K - z * K];
const pts = list => list.map(p => iso(...p).map(v => v.toFixed(1)).join(',')).join(' ');
function box(group, [x0, y0, z0], [x1, y1, z1], cls) {      // a block: the three faces that show from the bed's corner
  const g = svg('g', { class: 'room-part ' + cls });
  g.append(svg('polygon', { class: 'face top', points: pts([[x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]) }),
    svg('polygon', { class: 'face side-x', points: pts([[x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [x1, y0, z1]]) }),
    svg('polygon', { class: 'face side-y', points: pts([[x0, y1, z0], [x1, y1, z0], [x1, y1, z1], [x0, y1, z1]]) }));
  group.append(g);
  return g;
}
function glow(group, at, radius, cls) {       // a pool of light on the floor
  const [cx, cy] = iso(at[0], at[1], 0), g = svg('ellipse', { cx, cy, rx: radius * K * 1.2, ry: radius * K * .7, class: 'pool ' + cls });
  group.append(g);
  return g;
}
const rgb = (state, fallback) => state && state.rgb ? `rgb(${state.rgb.join(',')})` : fallback;
Wall.add('room', {
  title: 'The bedroom',
  sub: d => d.home && d.home.occupied ? (d.home.occupied.on ? 'Someone is in' : d.home.occupied.on === false ? 'Empty' : '') : '',
  ready: () => true,
  mount(root) {
    const [left, top] = iso(ROOM.x, 0, 0), [right] = iso(0, ROOM.y, 0), [, bottom] = iso(ROOM.x, ROOM.y, 0), [, ceiling] = iso(0, 0, ROOM.z);
    const pic = svg('svg', { viewBox: `${left - 30} ${ceiling - 40} ${right - left + 60} ${bottom - ceiling + 80}`, class: 'room', role: 'img', 'aria-label': 'The bedroom' });
    const defs = svg('defs');
    for (const [id, stop] of [['warm', '#ffd6aa'], ['cool', '#5eead4']]) {
      const g = svg('radialGradient', { id: 'pool-' + id });
      g.append(svg('stop', { offset: '0', 'stop-color': stop, 'stop-opacity': '.5' }), svg('stop', { offset: '1', 'stop-color': stop, 'stop-opacity': '0' }));
      defs.append(g);
    }
    pic.append(defs);
    // The floor and the two back walls, with the closet and the way in cut into the closet wall.
    pic.append(svg('polygon', { class: 'floor', points: pts([[0, 0, 0], [ROOM.x, 0, 0], [ROOM.x, ROOM.y, 0], [0, ROOM.y, 0]]) }),
      svg('polygon', { class: 'wall', points: pts([[0, 0, 0], [0, ROOM.y, 0], [0, ROOM.y, ROOM.z], [0, 0, ROOM.z]]) }),
      svg('polygon', { class: 'wall dim', points: pts([[0, 0, 0], [ROOM.x, 0, 0], [ROOM.x, 0, ROOM.z], [0, 0, ROOM.z]]) }),
      svg('polygon', { class: 'opening', points: pts([[1.34, 0, 0], [2.89, 0, 0], [2.89, 0, 2.06], [1.34, 0, 2.06]]) }),
      svg('polygon', { class: 'opening door', points: pts([[.1, 0, 0], [.94, 0, 0], [.94, 0, 2.03], [.1, 0, 2.03]]) }),
      svg('polyline', { class: 'window', points: pts([[.99, ROOM.y, 0], [2.44, ROOM.y, 0]]) }),
      svg('polyline', { class: 'window', points: pts([[ROOM.x, .33, 0], [ROOM.x, .98, 0]]) }));
    this.pools = { ceiling: glow(pic, [2, 1.57], 1.5, 'warm'), lamp: glow(pic, [3.7, 1.42], .7, 'warm'), strips: glow(pic, [.5, 1.8], .85, 'cool') };
    // Furniture, drawn back to front.
    box(pic, [0, .6, 0], [.4, 1.15, 2], 'shelf');
    box(pic, [0, 1.19, .7], [.78, 2.41, .74], 'desk');
    this.screens = [box(pic, [.12, 1.24, .86], [.15, 1.84, 1.22], 'monitor'), box(pic, [.12, 1.9, .86], [.15, 2.5, 1.22], 'monitor')];
    box(pic, [.25, 2.1, .74], [.71, 2.33, 1.24], 'tower');
    box(pic, [0, 2.45, 0], [.4, 3, 2], 'shelf');
    this.camera = box(pic, [.12, 2.62, 2], [.26, 2.76, 2.12], 'cam');
    box(pic, [3.44, .12, 0], [3.99, 1.19, .92], 'dresser');
    this.fan = box(pic, [3.56, .66, .92], [3.72, 1.14, 1.4], 'fan');
    this.lamp = box(pic, [3.62, 1.34, 0], [3.78, 1.5, 1.45], 'lamp');
    box(pic, [1.96, 1.62, 0], [3.99, 3.14, .55], 'bed');
    box(pic, [3.45, 1.78, .55], [3.9, 2.98, .68], 'pillow');
    // The ceiling light, and the two presence sensors with the patch of floor each one watches.
    const [lx, ly] = iso(2, 1.57, ROOM.z);
    this.light = svg('circle', { cx: lx, cy: ly, r: 13, class: 'fixture' });
    this.sensors = { sensor_bed: svg('g', { class: 'sensor' }), sensor_door: svg('g', { class: 'sensor' }) };
    for (const [key, at, reach] of [['sensor_bed', [3.86, 2.12, 1.88], [2.2, 2.2]], ['sensor_door', [1.14, .02, 2.2], [1.6, 1.3]]]) {
      const [sx, sy] = iso(...at), [fx, fy] = iso(reach[0], reach[1], 0), g = this.sensors[key];
      g.append(svg('ellipse', { cx: fx, cy: fy, rx: 1.1 * K * 1.2 * .8, ry: 1.1 * K * .7 * .8, class: 'sensor-patch' }),
        svg('line', { x1: sx, y1: sy, x2: fx, y2: fy, class: 'sensor-ray' }), svg('circle', { cx: sx, cy: sy, r: 7, class: 'sensor-dot' }));
      pic.append(g);
    }
    pic.append(this.light);
    const side = el('aside', 'room-list');
    root.append(pic, side);
  },
  update(d, root) {
    const home = d.home, side = root.lastChild;
    if (!home) { side.replaceChildren(el('p', 'room-none', 'Asking Home Assistant…')); return; }
    const on = key => !!(home[key] && home[key].on), level = key => home[key] && home[key].level != null ? home[key].level / 100 : 1;
    this.pools.ceiling.style.opacity = on('ceiling') ? .35 + .65 * level('ceiling') : 0;
    this.pools.lamp.style.opacity = on('lamp') ? .35 + .65 * level('lamp') : 0;
    const strips = on('strip_left') || on('strip_right');
    this.pools.strips.style.opacity = strips ? .9 : 0;
    this.pools.strips.style.fill = rgb(home.strip_left, '#5eead4');
    this.pools.strips.style.fillOpacity = strips ? .22 : 0;
    this.light.classList.toggle('lit', on('ceiling')); this.lamp.classList.toggle('lit', on('lamp'));
    this.fan.classList.toggle('lit', on('fan')); this.camera.classList.toggle('lit', on('camera'));
    this.screens.forEach((screen, i) => { screen.classList.toggle('lit', on(i ? 'strip_right' : 'strip_left')); screen.style.setProperty('--strip', rgb(home[i ? 'strip_right' : 'strip_left'], '#5eead4')); });
    for (const key of Object.keys(this.sensors)) this.sensors[key].classList.toggle('lit', on(key));
    const say = (key, yes, no) => home[key] == null || home[key].on == null ? 'no answer' : home[key].on ? yes : no;
    const dim = key => home[key] && home[key].on && home[key].level != null ? `on, ${home[key].level}%` : 'on';
    const rows = [['Ceiling light', say('ceiling', dim('ceiling'), 'off'), on('ceiling')], ['Lamp', say('lamp', dim('lamp'), 'off'), on('lamp')],
      ['Monitor lights', home.strip_left == null && home.strip_right == null ? 'no answer' : strips ? 'on' : 'off', strips], ['Fan', say('fan', 'running', 'off'), on('fan')],
      ['Bed sensor', say('sensor_bed', 'sees someone', 'quiet'), on('sensor_bed')], ['Door sensor', say('sensor_door', 'sees someone', 'quiet'), on('sensor_door')],
      ['Camera', say('camera', 'sees a person', 'sees no one'), on('camera')], ['Night mode', say('night_mode', 'on', 'off'), on('night_mode')]];
    keyed(side, rows, row => row[0], () => { const node = el('p', 'room-row'); node.append(el('span', 'room-name'), el('b')); return node; },
      (node, row) => { node.firstChild.textContent = row[0]; node.lastChild.textContent = row[1]; node.classList.toggle('lit', row[2]); });
  },
});

/* ---------- The next launch ---------- */
const two = n => String(n).padStart(2, '0');
function youtube(url) {     // a YouTube address of any shape -> the address that plays it inside the page
  const found = /(?:youtube\.com\/(?:watch\?(?:.*&)?v=|live\/|embed\/)|youtu\.be\/)([\w-]{11})/.exec(String(url || ''));
  return found ? `https://www.youtube-nocookie.com/embed/${found[1]}?autoplay=1&mute=1&controls=0&playsinline=1` : '';
}
const sky = { stars: null };
Wall.add('launch', {
  title: 'Next launch',
  sub: d => d.launch ? [d.launch.provider, String(d.launch.site || '').split(',')[0]].filter(Boolean).join(' · ') : '',
  paint: true,
  ready: d => !!(d.launch && d.launch.net * 1000 > Wall.now() - 1800000),
  mount(root) {
    const words = el('div', 'launch-words');
    words.append(el('p', 'launch-count'), el('p', 'launch-name'), el('p', 'launch-what'), el('p', 'launch-when'));
    root.append(words, el('div', 'launch-cast'));
    this.cast = '';
  },
  update(d, root) {
    const l = d.launch; if (!l) return;
    const [words, cast] = root.children, [, name, what, when] = words.children;
    name.textContent = l.mission || l.name; what.textContent = l.rocket;
    const at = l.net * 1000;
    when.textContent = l.exact ? `${fmt.weekday(at)} at ${fmt.clock(at)} ${fmt.ampm(at)}${l.status === 'Go' ? ' · go for launch' : ''}` : `Around ${fmt.day(at)}`;
    // The webcast, from a quarter of an hour before to half an hour after, when the launch has one.
    const T = l.net - Wall.now() / 1000, want = l.webcast && T < 900 && T > -1800 ? youtube(l.webcast) : '';
    if (want !== this.cast) {
      this.cast = want; cast.replaceChildren();
      if (want) { const frame = el('iframe'); frame.src = want; frame.allow = 'autoplay; encrypted-media'; frame.title = 'Launch webcast'; cast.append(frame); }
      root.classList.toggle('casting', !!want);
    }
    this.count(d, root);
  },
  count(d, root) {
    const l = d.launch, T = l.net - Wall.now() / 1000, node = root.querySelector('.launch-count');
    let text;
    if (l.exact && T <= 0) text = T > -600 ? 'Liftoff' : `T+ ${Math.floor(-T / 60)}:${two(Math.floor(-T % 60))}`;
    else if (!l.exact) { const days = Math.max(1, Math.round(T / 86400)); text = `T− ${days} day${days === 1 ? '' : 's'}`; }
    else if (T < 86400) text = `T− ${Math.floor(T / 3600)}:${two(Math.floor(T % 3600 / 60))}:${two(Math.floor(T % 60))}`;
    else text = `T− ${Math.floor(T / 86400)}d ${Math.floor(T % 86400 / 3600)}h ${two(Math.floor(T % 3600 / 60))}m`;
    if (node.textContent !== text) node.textContent = text;
  },
  // Behind the words: the hour before dawn at the pad. A sky that pales towards the horizon, stars, and the
  // rocket on its stand with the tanks breathing.
  frame(c, t, dt, d) {
    const root = Wall.held.root; if (root && d && d.launch) this.count(d, root);
    const W = 1920, H = 1080, ground = 930;
    const g = c.createLinearGradient(0, 0, 0, ground);
    g.addColorStop(0, '#050a1c'); g.addColorStop(.55, '#122250'); g.addColorStop(.86, '#7a3f55'); g.addColorStop(1, '#f08a4b');
    c.fillStyle = g; c.fillRect(0, 0, W, H);
    if (!sky.stars) { const r = NightKit.rng(5); sky.stars = Array.from({ length: 260 }, () => ({ x: r() * W, y: r() * r() * ground * .8, s: .6 + r() * 1.6, p: r() * 6.3, v: .5 + r() * 1.5 })); }
    c.fillStyle = '#fff';
    for (const s of sky.stars) { c.globalAlpha = (1 - s.y / (ground * .8)) * (.45 + .3 * Math.sin(t * s.v + s.p)); c.beginPath(); c.arc(s.x, s.y, s.s, 0, 6.3); c.fill(); }
    c.globalAlpha = 1;
    c.fillStyle = '#060912'; c.fillRect(0, ground, W, H - ground);
    const x = 1520, T = d && d.launch ? d.launch.net - Wall.now() / 1000 : 1e6, flying = d && d.launch && d.launch.exact && T <= 0;
    const up = flying ? Math.min(1400, 13 * T * T) : 0;
    // The tower, then the rocket.
    c.fillStyle = '#0a0f1c'; c.fillRect(x + 78, ground - 560, 26, 560); c.fillRect(x + 20, ground - 380, 60, 10); c.fillRect(x + 20, ground - 240, 60, 10);
    c.strokeStyle = '#0a0f1c'; c.lineWidth = 4; c.beginPath(); for (let y = 0; y < 560; y += 56) { c.moveTo(x + 78, ground - y); c.lineTo(x + 104, ground - y - 56); } c.stroke();
    c.save(); c.translate(0, -up);
    if (flying) { const f = c.createLinearGradient(0, ground, 0, ground + 420); f.addColorStop(0, 'rgba(255,236,190,.95)'); f.addColorStop(.3, 'rgba(255,150,60,.6)'); f.addColorStop(1, 'rgba(255,120,40,0)'); c.fillStyle = f; c.beginPath(); c.moveTo(x - 26, ground); c.lineTo(x + 26, ground); c.lineTo(x + 60 + 20 * Math.sin(t * 31), ground + 420); c.lineTo(x - 60 + 20 * Math.sin(t * 27), ground + 420); c.closePath(); c.fill(); }
    const body = c.createLinearGradient(x - 30, 0, x + 30, 0); body.addColorStop(0, '#e9eef5'); body.addColorStop(.55, '#b9c3d1'); body.addColorStop(1, '#6f7c8e');
    c.fillStyle = body; c.beginPath(); c.moveTo(x - 30, ground); c.lineTo(x - 30, ground - 430); c.quadraticCurveTo(x - 28, ground - 510, x, ground - 560); c.quadraticCurveTo(x + 28, ground - 510, x + 30, ground - 430); c.lineTo(x + 30, ground); c.closePath(); c.fill();
    c.fillStyle = '#1b2233'; c.fillRect(x - 30, ground - 200, 60, 8); c.fillRect(x - 30, ground - 432, 60, 6);
    c.beginPath(); c.moveTo(x - 30, ground - 70); c.lineTo(x - 56, ground); c.lineTo(x - 30, ground); c.closePath(); c.fill();
    c.beginPath(); c.moveTo(x + 30, ground - 70); c.lineTo(x + 56, ground); c.lineTo(x + 30, ground); c.closePath(); c.fill();
    c.restore();
    if (!flying && !Wall.calm) {      // cold oxygen boiling off, drifting downwind
      for (let i = 0; i < 5; i++) {
        const age = (t * .22 + i / 5) % 1, vx = x - 40 - age * 260, vy = ground - 330 - age * 60 + 14 * Math.sin(t + i * 2);
        const v = c.createRadialGradient(vx, vy, 0, vx, vy, 40 + age * 110); v.addColorStop(0, `rgba(255,255,255,${.2 * (1 - age)})`); v.addColorStop(1, 'rgba(255,255,255,0)');
        c.fillStyle = v; c.fillRect(vx - 160, vy - 160, 320, 320);
      }
    }
    // Light where the words sit, so they read on any sky.
    const shade = c.createLinearGradient(0, 0, 1100, 0); shade.addColorStop(0, 'rgba(4,7,16,.55)'); shade.addColorStop(1, 'rgba(4,7,16,0)');
    c.fillStyle = shade; c.fillRect(0, 0, 1100, ground);
  },
});
})();
