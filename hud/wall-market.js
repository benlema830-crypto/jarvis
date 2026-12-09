/* The wall's money screens (wall.js runs them; wall_dash.py has the data).
     market   the six watchlists as a heat map: one column a list, best at the top, each tile as tall as its move
     ticker   one symbol: today's line against yesterday's close, three longer views, the numbers, headlines
     brief    before the bell (or after it): futures, the biggest movers on the lists, earnings coming
     lab      the trading lab's scoreboard: what each strategy ended with against simply holding
   Up is green and down is red because every market screen is; the sign, the arrow and the order say it too. */
'use strict';
(() => {
const { el, svg, spark, keyed, glide, flash, fmt, dir, arrow, clamp } = Wall;
const FULL = 5;        // a move of this many percent wears the full colour
const strength = pct => Math.pow(clamp(Math.abs(pct) / FULL), .7);
// Every price is the latest trade in any session; the move is the day's, or since the last close at night and before the bell.
const basisWords = { pre: 'Since yesterday’s close', open: 'Today so far', post: 'Today, with after hours', night: 'Overnight, since the close', closed: 'The last session', always: 'Today' };
const everything = d => { const seen = new Map(); for (const list of d.market.lists) for (const q of list.items) if (q.s !== 'VIX' && !seen.has(q.s)) seen.set(q.s, q); return [...seen.values()]; };
function move(node, pct, text) {     // "▲ +1.47%" in the colour of its direction
  node.dataset.dir = dir(pct);
  node.replaceChildren(el('i', 'arrow', arrow(pct)), document.createTextNode(' ' + (text ?? fmt.pct(pct))));
}

/* ---------- The heat map ---------- */
Wall.add('market', {
  title: 'Markets',
  sub: d => d.market ? basisWords[d.market.session.phase] || '' : '',
  chip: d => d.market ? Wall.sessionWords(d.market.session, Wall.now()) : '',
  ready: d => !!(d.market && d.market.lists.some(list => list.items.length)),
  mount(root) { root.append(el('div', 'strip'), el('div', 'lists')); },
  update(d, root) {
    if (!d.market) return;
    const [strip, lists] = root.children, early = ['pre', 'night'].includes(d.market.session.phase);
    // Overnight and before the bell the index futures say more than the indexes' last closes.
    const top = early && d.market.futures.length >= 4 ? [...d.market.futures.slice(0, 4), ...d.market.strip.slice(4)] : d.market.strip;
    keyed(strip, top, q => q.label, () => {
      const node = el('div', 'stat');
      node.append(el('p', 'stat-name'), el('p', 'stat-price'), el('p', 'stat-move'), el('div', 'stat-line'));
      return node;
    }, (node, q) => {
      const [name, price, pct, line] = node.children;
      name.textContent = q.label; price.textContent = fmt.price(q.price); flash(price, q.price); move(pct, q.pct);
      line.replaceChildren(spark(q.spark, dir(q.pct), q.basis === 'pre' ? q.close : q.prev));
    });
    const columns = keyed(lists, d.market.lists, list => list.name, list => {
      const node = el('section', 'list'), head = el('header', 'list-head');
      head.append(el('h2', '', list.name), el('p', 'list-tally'));
      node.append(head, el('div', 'tiles'));
      return node;
    }, () => {});
    const tiles = () => [...lists.querySelectorAll('.tile')];
    glide(tiles, () => d.market.lists.forEach((list, i) => {
      const items = [...list.items].sort((a, b) => b.pct - a.pct), [head, box] = columns[i].children;
      const up = items.filter(q => q.pct > .004).length, down = items.filter(q => q.pct < -.004).length;
      head.lastChild.replaceChildren(el('span', 'tally-up', `${arrow(1)} ${up}`), el('span', 'tally-down', `${arrow(-1)} ${down}`));
      keyed(box, items, q => q.s, () => {
        const node = el('div', 'tile'), inner = el('div', 'tile-in');
        inner.append(el('b', 'tile-sym'), el('span', 'tile-move'), el('span', 'tile-price'), el('div', 'tile-line'));
        node.append(inner);
        return node;
      }, (node, q) => {
        const [sym, pct, price, line] = node.firstChild.children;
        node.dataset.dir = dir(q.pct);
        node.style.setProperty('--t', strength(q.pct).toFixed(3));
        node.style.setProperty('--w', (1 + Math.min(Math.abs(q.pct), 8) * .5).toFixed(2));
        sym.textContent = q.s;
        pct.replaceChildren(el('i', 'arrow', arrow(q.pct)), document.createTextNode(' ' + fmt.pct(q.pct)));
        price.textContent = fmt.price(q.price);
        flash(node, q.price, true);      // the whole tile, since its price only shows on the taller ones
        line.replaceChildren(spark(q.spark));
      });
    }));
  },
});

/* ---------- One symbol ---------- */
// A line chart drawn at the size of its box. o: { base (a level to rule and compare against), from, to (seconds:
// the chart's own span, so a day fills in as it goes), shade ([from, to] seconds to dim, e.g. before the bell),
// hours (true: an hour mark for every hour or two), label (words for the base line) }.
// The box may not have its size yet (or may change it): the chart is drawn again whenever the box's size is known.
const sized = new ResizeObserver(entries => { for (const entry of entries) if (entry.target.chartOf) draw(entry.target, ...entry.target.chartOf); });
function chart(box, points, o = {}) {
  if (!box.chartOf) sized.observe(box);
  box.chartOf = [points, o];
  draw(box, points, o);
}
function draw(box, points, o) {
  if (box.clientWidth < 8 || box.clientHeight < 8) return;
  const w = box.clientWidth, h = box.clientHeight, padR = o.axis ? w * .085 : 0, padB = o.hours ? h * .075 : 0, padT = h * .06;
  const pic = svg('svg', { viewBox: `0 0 ${w} ${h}`, class: 'chart', role: 'img', 'aria-label': o.say || 'price chart' });
  box.replaceChildren(pic);
  if (!points || points.length < 2) return;
  const values = points.map(p => p[1]), all = o.base == null ? values : [...values, o.base];
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo || hi * .01 || 1) * .08; lo -= pad; hi += pad;
  const t0 = o.from ?? points[0][0], t1 = Math.max(o.to ?? 0, points[points.length - 1][0]);
  const x = t => (t - t0) / (t1 - t0 || 1) * (w - padR), y = v => padT + (hi - v) / (hi - lo) * (h - padT - padB);
  const last = points[points.length - 1], way = dir(o.base == null ? last[1] - points[0][1] : last[1] - o.base);
  if (o.shade && o.shade[1] > t0) pic.append(svg('rect', { x: x(Math.max(t0, o.shade[0])), y: 0, width: x(Math.min(t1, o.shade[1])) - x(Math.max(t0, o.shade[0])), height: h - padB, class: 'chart-shade' }));
  if (o.axis) {
    for (let i = 0; i < 4; i++) {
      const v = lo + (hi - lo) * (i + .5) / 4, text = svg('text', { x: w - padR + w * .012, y: y(v), class: 'chart-tick', 'dominant-baseline': 'middle' });
      text.textContent = fmt.price(v);
      pic.append(svg('line', { x1: 0, x2: w - padR, y1: y(v), y2: y(v), class: 'chart-grid' }), text);
    }
  }
  if (o.hours) {
    const first = Math.ceil(t0 / 3600) * 3600, step = (t1 - t0) / 3600 > 9 ? 7200 : 3600;
    for (let t = first; t <= t1; t += step) {
      const text = svg('text', { x: x(t), y: h - padB * .2, class: 'chart-tick', 'text-anchor': x(t) < 30 ? 'start' : 'middle' });
      text.textContent = `${fmt.clock(t * 1000)}`;
      if (x(t) < w - padR - 20) pic.append(text);
    }
  }
  if (o.base != null) {
    pic.append(svg('line', { x1: 0, x2: w - padR, y1: y(o.base), y2: y(o.base), class: 'chart-base' }));
    if (o.label) { const text = svg('text', { x: 6, y: y(o.base) + (last[1] >= o.base ? h * .045 : -h * .02), class: 'chart-note' }); text.textContent = o.label; pic.append(text); }
  }
  const path = points.map((p, i) => `${i ? 'L' : 'M'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join('');
  const floor = o.base != null ? y(o.base) : h - padB;
  pic.append(svg('path', { d: `${path}L${x(last[0]).toFixed(1)},${floor}L${x(points[0][0]).toFixed(1)},${floor}Z`, class: `chart-fill ${way}` }));
  pic.append(svg('path', { d: path, class: `chart-line ${way}` }));
  if (o.axis) {
    pic.append(svg('circle', { cx: x(last[0]), cy: y(last[1]), r: Math.max(4, w * .006), class: `chart-end ${way}` }));
  }
}
const rangeBar = (low, high, at) => {      // where a price sits between a low and a high
  const bar = el('div', 'range'), dot = el('i');
  dot.style.left = clamp((at - low) / (high - low || 1)) * 100 + '%';
  bar.append(el('span', 'range-low', fmt.price(low)), el('div', 'range-track'), el('span', 'range-high', fmt.price(high)));
  bar.children[1].append(dot);
  return bar;
};
Wall.add('ticker', {
  title: d => d.ticker && !d.ticker.missing ? d.ticker.s : (d.want.symbol || 'Ticker'),
  sub: d => d.ticker && d.ticker.name ? [d.ticker.name, d.ticker.exchange, d.ticker.industry || d.ticker.sector].filter(Boolean).join(' · ') : '',
  chip: d => d.market ? Wall.sessionWords(d.market.session, Wall.now()) : '',
  ready: () => true,
  mount(root) {
    const left = el('div', 'tk-charts'), right = el('div', 'tk-facts');
    left.append(el('div', 'tk-main'), el('div', 'tk-minis'));
    right.append(el('div', 'tk-price'), el('div', 'tk-moves'), el('dl', 'tk-stats'), el('div', 'tk-news'));
    root.append(left, right, el('p', 'waiting', 'Fetching the numbers…'));
  },
  update(d, root) {
    const t = d.ticker, [left, right, waiting] = root.children;
    waiting.hidden = !!t; left.hidden = right.hidden = !t || !!t.missing;
    if (!t) return;
    if (t.missing) { waiting.hidden = false; waiting.textContent = `No prices found for ${t.s}.`; return; }
    const [main, minis] = left.children, [price, moves, stats, news] = right.children;
    const today = t.charts.find(c => c.label === 'Today'), rest = t.charts.filter(c => c !== today);
    if (today) chart(main, today.points, { base: today.base, from: today.points[0] && today.points[0][0], to: t.phase === 'always' ? 0 : today.close,
      shade: today.open ? [0, today.open] : null, hours: true, axis: true, label: `Yesterday’s close ${fmt.price(today.base)}`, say: `${t.s} today` });
    keyed(minis, rest, c => c.label, () => { const node = el('div', 'mini'); node.append(el('p', 'mini-name'), el('p', 'mini-move'), el('div', 'mini-chart')); return node; },
      (node, c) => {
        const first = c.points[0][1], lastPrice = c.points[c.points.length - 1][1];
        node.children[0].textContent = c.label; move(node.children[1], (lastPrice / first - 1) * 100);
        chart(node.children[2], c.points, { say: `${t.s}, ${c.label}` });
      });
    price.replaceChildren(el('span', 'tk-cur', t.currency === 'USD' ? '$' : ''), document.createTextNode(fmt.price(t.price)));
    flash(price, t.price);
    const lines = [];
    if (t.basis === 'pre' && t.phase === 'night') lines.push([t.pct, `${fmt.pct(t.pct)} overnight`], [t.day, `${fmt.pct(t.day)} at the close`]);
    else if (t.basis === 'pre') lines.push([t.pct, `${fmt.pct(t.pct)} before the bell`], [t.day, `${fmt.pct(t.day)} yesterday`]);
    else { lines.push([t.day, `${fmt.pct(t.day)} ${t.phase === 'open' || t.phase === 'always' ? 'today' : 'at the close'}`]); if (t.ext) lines.push([t.ext.pct, `${fmt.pct(t.ext.pct)} ${t.ext.label}`]); }
    keyed(moves, lines, (line, i) => lines.indexOf(line), () => el('p', 'tk-move'), (node, line) => move(node, line[0], line[1]));
    const facts = [];
    if (t.low && t.high && t.high > t.low) facts.push(['Day range', rangeBar(t.low, t.high, t.close)]);
    if (t.year_low && t.year_high) facts.push(['52-week range', rangeBar(t.year_low, t.year_high, t.price)]);
    if (t.volume) facts.push(['Volume', el('span', 'tk-num', fmt.big(t.volume))]);
    stats.replaceChildren(...facts.flatMap(([name, value]) => { const dd = el('dd'); dd.append(value); return [el('dt', '', name), dd]; }));
    const nowS = Wall.now() / 1000;
    news.replaceChildren(el('h2', '', 'Headlines'), ...t.news.slice(0, 4).map(item => {
      const row = el('article', 'news');
      row.append(el('p', 'news-title', item.title), el('p', 'news-by', [item.by, item.at ? fmt.ago(nowS - item.at) : ''].filter(Boolean).join(' · ')));
      return row;
    }));
    news.hidden = !t.news.length;
  },
});

/* ---------- Before the bell ---------- */
// A row with a bar that grows left or right of a centre line by how far it moved.
function moverRow(q, most, name) {
  const row = el('div', 'mv'), bar = el('div', 'mv-bar'), fill = el('i');
  row.dataset.dir = dir(q.pct);
  fill.style.width = clamp(Math.abs(q.pct) / most) * 50 + '%';
  bar.append(fill);
  const pct = el('span', 'mv-move'); move(pct, q.pct);
  row.append(el('b', 'mv-sym', name || q.s), el('span', 'mv-price', fmt.price(q.price)), bar, pct);
  return row;
}
const dateWords = (iso, nowMs) => {
  const day = new Date(iso + 'T12:00'), days = Math.round((day - new Date(nowMs).setHours(12, 0, 0, 0)) / 86400000);
  return days === 0 ? 'Today' : days === 1 ? 'Tomorrow' : fmt.day(day.getTime());
};
Wall.add('brief', {
  title: d => ({ pre: 'Before the bell', open: 'The day so far', post: 'After the bell', night: 'Overnight' })[d.market && d.market.session.phase] || 'Markets, in brief',
  sub: d => d.market ? basisWords[d.market.session.phase] || '' : '',
  chip: d => d.market ? Wall.sessionWords(d.market.session, Wall.now()) : '',
  ready: d => !!(d.market && d.market.futures.length && d.market.lists.length),
  mount(root) {
    for (const [cls, title] of [['bf-world', 'Futures and the wider picture'], ['bf-movers', 'Biggest moves on your lists'], ['bf-next', 'Earnings on your lists']]) {
      const col = el('section', 'bf ' + cls); col.append(el('h2', '', title), el('div', 'bf-body')); root.append(col);
    }
  },
  update(d, root) {
    if (!d.market) return;
    const [world, movers, next] = [...root.children].map(col => col.lastChild);
    const wide = [...d.market.futures, ...d.market.strip.filter(q => ['VIX', '10-year yield', 'Bitcoin'].includes(q.label))];
    world.replaceChildren(...wide.map(q => moverRow(q, Math.max(2, ...wide.map(w => Math.abs(w.pct))), q.label)));
    const all = everything(d).sort((a, b) => b.pct - a.pct), most = Math.max(3, ...all.map(q => Math.abs(q.pct)));
    const ups = all.filter(q => q.pct > 0).slice(0, 5), downs = all.filter(q => q.pct < 0).slice(-5).reverse();
    movers.replaceChildren(el('h3', '', 'Up'), ...(ups.length ? ups.map(q => moverRow(q, most)) : [el('p', 'bf-none', 'Nothing is up.')]),
      el('h3', '', 'Down'), ...(downs.length ? downs.map(q => moverRow(q, most)) : [el('p', 'bf-none', 'Nothing is down.')]));
    const coming = (d.earnings && d.earnings.items || []).filter(item => item.date >= new Date(Wall.now()).toLocaleDateString('en-CA')).slice(0, 7);
    const today = [];
    if (d.weather) today.push(['Outside', `${d.weather.temp}° and ${d.weather.words}` + (d.weather.day ? `, ${d.weather.day.high}° / ${d.weather.day.low}° ${d.weather.day.label}` : '')]);
    if (d.wake && d.wake.next) today.push(['Next alarm', `${fmt.weekday(d.wake.next * 1000)} at ${fmt.clock(d.wake.next * 1000)} ${fmt.ampm(d.wake.next * 1000)}`]);
    if (d.launch && d.launch.net * 1000 > Wall.now()) today.push(['Next launch', `${d.launch.mission || d.launch.name}, in ${fmt.span(d.launch.net - Wall.now() / 1000)}`]);
    const also = el('div', 'bf-also');
    for (const [name, words] of today) { const row = el('p', 'also'); row.append(el('span', 'also-name', name), el('span', 'also-words', words)); also.append(row); }
    next.replaceChildren(...(coming.length ? coming.slice(0, 5).map(item => {
      const row = el('div', 'er');
      row.append(el('b', 'er-sym', item.s), el('span', 'er-name', item.name), el('span', 'er-when', [dateWords(item.date, Wall.now()), item.when].filter(Boolean).join(', ')));
      return row;
    }) : [el('p', 'bf-none', d.earnings ? 'None in the next two weeks.' : 'Looking them up…')]), also);
  },
});

/* ---------- The trading lab ---------- */
// What is on paper trading now: the lab's own daily run writes it and lab_paper.py reads it. Simulated fills only.
function paperLines(lab) {
  const p = lab.paper;
  if (!p) return [el('h2', '', 'Earned paper trading'), el('p', 'lab-count', lab.passed ? `${lab.passed}` : 'None yet')];
  const since = fmt.day(new Date(p.first + 'T12:00').getTime());
  const total = p.trades && p.r != null ? ` ${p.r < 0 ? '−' : '+'}${Math.abs(p.r).toFixed(1)}R` : '';
  const reading = p.reading ? ` ${p.reading.charAt(0).toUpperCase()}${p.reading.slice(1)}.` : '';
  const money = p.account == null ? '' : ` ${fmt.money(p.account)}${p.held == null ? '' : ` against ${fmt.money(p.held)} for holding QQQ`}.`;
  const note = p.state === 'stopped' ? `Stopped. ${p.stopped}`
    : !p.sessions ? `First session ${since}. Simulated fills, no real money.`
    : `${p.trades} ${p.trades === 1 ? 'trade' : 'trades'} since ${since}, ${p.wins} won.${money}${reading}${p.ok ? '' : ' The last daily run failed.'}`;
  return [el('h2', '', 'On paper now'), el('p', 'lab-count', p.id + total), el('p', 'lab-note', note)];
}
Wall.add('lab', {
  title: 'Trading lab',
  sub: d => d.lab ? `Paper only · every strategy started with ${fmt.money(d.lab.start)}, the notch in each bar` : '',
  ready: d => !!(d.lab && d.lab.strategies.length),
  mount(root) { root.append(el('div', 'lab-rows'), el('aside', 'lab-side')); },
  update(d, root) {
    const lab = d.lab; if (!lab) return;
    const [rows, side] = root.children, top = Math.max(...lab.strategies.flatMap(s => [s.final, s.baseline, s.spy].filter(Boolean)));
    const bar = (cls, label, value) => {
      const row = el('div', 'lab-bar ' + cls), track = el('div', 'lab-track'), fill = el('i');
      fill.style.width = value / top * 100 + '%'; track.append(fill);
      row.append(el('span', 'lab-what', label), track, el('span', 'lab-value', fmt.money(value)));
      return row;
    };
    rows.style.setProperty('--start', lab.start / top * 100 + '%');
    rows.replaceChildren(...lab.strategies.map(s => {
      const row = el('article', 'lab-row'), head = el('header'), passed = s.verdict === 'pass';
      const verdict = el('span', 'lab-verdict ' + (passed ? 'pass' : 'fail'), (passed ? '✓ ' : '✕ ') + (s.verdict_words || (passed ? 'Passed' : 'Did not beat holding')));
      head.append(el('h2', '', s.name), el('span', 'lab-id', s.id), verdict);
      row.append(head, el('p', 'lab-rule', s.what.charAt(0).toUpperCase() + s.what.slice(1)));
      row.append(bar('mine', s.mine_label || 'The strategy', s.final));
      if (s.baseline) row.append(bar('base', s.baseline_label || (s.outside ? 'Holding the same coins' : 'Its matched baseline'), s.baseline));
      if (s.spy) row.append(bar('spy', 'Just holding SPY', s.spy));
      return row;
    }));
    const pips = el('div', 'lab-pips');
    for (let i = 0; i < lab.trials.cap; i++) pips.append(el('i', i < lab.trials.used ? 'used' : ''));
    const left = lab.trials.cap - lab.trials.used;
    side.replaceChildren(el('h2', '', 'Trials on real prices'), pips,
      el('p', 'lab-count', `${lab.trials.used} of ${lab.trials.cap} used`), el('p', 'lab-note', `${left} left, for life. Every look at real prices counts, and none can be undone.`),
      ...paperLines(lab),
      el('p', 'lab-note', lab.early.tested ? `Before these, ${lab.early.tested} intraday breakout variants were tested. ${lab.early.passed ? lab.early.passed + ' passed.' : 'None passed.'}` : ''),
      el('p', 'lab-note', 'Prices from October 2025 on stay locked away as the final exam.'));
  },
});
})();
