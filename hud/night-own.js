/* The night display by itself (hud/night.html). On the bedroom projector the page runs inside Jarvis's app with the
   PC asleep, so nothing answers /night-data but a note the PC left when it started the display: where the room is,
   the clock's offset and the alarm, with "own": true. Everything else night_dash.py would have fetched is fetched
   here instead, from the same three public services, on the same timetable and in the same shapes:
     weather  Open-Meteo, every 10 minutes
     launch   Launch Library 2, every 30 minutes
     iss      wheretheiss.at, every 45 minutes: its ground track from ten minutes back to 100 ahead
   A failed fetch keeps what was held and tries again sooner. Only a latitude and longitude are sent out.
   Written for the projector's old browser (Chrome 66): no ?? and no ?. here either. */
'use strict';
window.NightOwn = (() => {
const seconds = () => Date.now() / 1000;
const pause = ms => new Promise(done => setTimeout(done, ms));
async function json(address) {
  const response = await fetch(address, { cache: 'no-store' });
  if (!response.ok) throw new Error(response.status);
  return response.json();
}

/* A value fetched in the background and kept (night_dash.Kept): held() never waits. */
const kept = {};
function held(name, every, retry, life, fetcher) {
  const k = kept[name] || (kept[name] = { value: null, at: 0, next: 0, busy: false });
  if (seconds() >= k.next && !k.busy) {
    k.busy = true;
    fetcher().then(value => {
      if (value) { k.value = value; k.at = seconds(); }
      k.next = seconds() + (value ? every : retry);
    }, () => { k.next = seconds() + retry; }).then(() => { k.busy = false; });
  }
  return seconds() - k.at <= life ? k.value : null;
}

/* ---------- The forecast (night_dash.shape_weather) ---------- */
const SKIES = [[[0, 0], 'clear skies'], [[1, 1], 'mostly clear'], [[2, 2], 'partly cloudy'], [[3, 3], 'overcast'], [[45, 45], 'foggy'], [[48, 48], 'foggy'],
  [[51, 57], 'drizzle'], [[61, 67], 'rain'], [[71, 77], 'snow'], [[80, 82], 'rain showers'], [[85, 86], 'snow showers'], [[95, 99], 'thunderstorms']];
function describe(code) {
  for (const [[from, to], text] of SKIES) if (code >= from && code <= to) return text;
  return 'unsettled weather';
}
const number = value => typeof value === 'number' && isFinite(value) ? value : 0;
function shapeWeather(got, fahrenheit) {
  const cur = got.current, day = got.daily;
  // After the evening the plate talks about tomorrow: by then today's high is behind you.
  const hour = cur.time ? Number(String(cur.time).slice(11, 13)) : 0;
  const ahead = hour >= 18 && day.temperature_2m_max.length > 1 ? 1 : 0;
  const code = Math.trunc(number(cur.weather_code)), dayCode = Math.trunc(number(day.weather_code[ahead]));
  const hundredth = value => Math.round(value * 100) / 100;
  return {
    temp: Math.round(number(cur.temperature_2m)), feels: Math.round(number(cur.apparent_temperature)),
    unit: fahrenheit ? 'F' : 'C', speed_unit: fahrenheit ? 'mph' : 'km/h', code, words: describe(code),
    wind: Math.round(number(cur.wind_speed_10m)), gusts: Math.round(number(cur.wind_gusts_10m)),
    wind_from: Math.round(number(cur.wind_direction_10m)),
    rain: hundredth(number(cur.rain) + number(cur.showers)), snow: hundredth(number(cur.snowfall)),
    cloud: Math.round(number(cur.cloud_cover)),
    day: { label: ahead ? 'tomorrow' : 'today', high: Math.round(number(day.temperature_2m_max[ahead])),
      low: Math.round(number(day.temperature_2m_min[ahead])), words: describe(dayCode),
      falling: (dayCode >= 71 && dayCode <= 77) || dayCode === 85 || dayCode === 86 ? 'snow' : 'rain',
      chance: Math.round(number(day.precipitation_probability_max[ahead])) },
  };
}
async function weather(place) {
  const f = !!place.fahrenheit;
  return shapeWeather(await json('https://api.open-meteo.com/v1/forecast?latitude=' + place.lat + '&longitude=' + place.lon
    + '&timezone=auto&forecast_days=2&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m,wind_direction_10m,'
    + 'wind_gusts_10m,precipitation,rain,showers,snowfall,cloud_cover,is_day'
    + '&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code'
    + '&temperature_unit=' + (f ? 'fahrenheit' : 'celsius') + '&wind_speed_unit=' + (f ? 'mph' : 'kmh')), f);
}

/* ---------- The next launch (night_dash.pick_launch) ---------- */
const FLOWN = ['Success', 'Failure', 'Partial Failure', 'In Flight'];
const text = value => value == null ? '' : String(value);
function pickLaunch(results, now) {
  for (const item of results || []) {
    const net = Date.parse(item.net) / 1000, status = text((item.status || {}).abbrev);
    if (!isFinite(net) || net < now - 120 || FLOWN.indexOf(status) >= 0) continue;
    const name = text(item.name), parts = name.split('|'), pad = item.pad || {};
    return { id: text(item.id), name, status, net,
      rocket: text(((item.rocket || {}).configuration || {}).name) || parts[0].trim(),      // "Falcon 9 Block 5 | CHORUS"
      mission: text((item.mission || {}).name) || parts.slice(1).join('|').trim(),
      exact: ['SEC', 'MIN'].indexOf(text((item.net_precision || {}).abbrev)) >= 0,
      pad: text(pad.name), site: text((pad.location || {}).name), provider: text((item.launch_service_provider || {}).name) };
  }
  return null;
}
const launch = async () => pickLaunch((await json('https://ll.thespacedevs.com/2.3.0/launches/upcoming/?limit=6&hide_recent_previous=true')).results, seconds());

/* ---------- The space station (night_dash._iss) ---------- */
const STEP = 120, BACK = 600, AHEAD = 6000, PER_CALL = 10;
async function iss() {
  const start = Math.floor(seconds()) - BACK, stamps = [], track = [];
  for (let at = start; at <= start + BACK + AHEAD; at += STEP) stamps.push(at);
  for (let i = 0; i < stamps.length; i += PER_CALL) {
    if (i) await pause(1200);   // the service allows about one request a second
    const rows = await json('https://api.wheretheiss.at/v1/satellites/25544/positions?units=miles&timestamps=' + stamps.slice(i, i + PER_CALL).join(','));
    for (const row of rows) track.push([Math.trunc(row.timestamp), Math.round(row.latitude * 1000) / 1000, Math.round(row.longitude * 1000) / 1000, Math.round(row.altitude), Math.round(row.velocity || 0)]);
  }
  return track.length >= 2 ? { track } : null;
}

/* What the PC's note leaves out, as it is held right now. now: seconds. An alarm that has rung since the note was
   written becomes the last alarm, as it would have in a fresh answer from the PC. */
function read(note, now) {
  const wake = note.wake || {}, rung = wake.next && wake.next <= now;
  return {
    weather: note.place ? held('weather', 600, 120, 10800, () => weather(note.place)) : null,
    launch: held('launch', 1800, 900, 21600, launch), iss: held('iss', 2700, 300, 5400, iss),
    wake: rung ? { prev: wake.next, next: null } : wake, room: {}, night: true,
  };
}
return { read, shapeWeather, pickLaunch, describe };
})();
