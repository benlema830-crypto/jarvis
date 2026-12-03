/* The glasses app (glasses/jarvis-aiui) run on this PC against stand-ins for the glasses: a fake recogniser,
   camera, player and network. It proves the app's own logic, not that the real glasses behave as documented.
   Node: node tests/check_glasses_app.mjs */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const source = path.join(root, 'glasses', 'jarvis-aiui');
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-glasses-'));
fs.cpSync(source, work, { recursive: true });
fs.writeFileSync(path.join(work, 'config.js'),
  "export default { origin: 'https://pc.example.ts.net/', key: 'glasses-key', lang: 'en-US' };\n");

// The glasses' runtime throws on clearTimeout(null) ("Error converting from js 'null' into type 'i32'", seen in
// Rokid's own preview, 2026-12-02), where Node shrugs. Be as strict here, so the app never relies on it.
const clearSoftly = globalThis.clearTimeout;
globalThis.clearTimeout = (timer) => {
  if (timer == null) throw new TypeError("Error converting from js 'null' into type 'i32'");
  clearSoftly(timer);
};

// ---- the package itself
const app =JSON.parse(fs.readFileSync(path.join(work, 'app.json'), 'utf8'));
assert.deepEqual(app.pages, ['pages/index/index']);
for (const name of ['INTERNET', 'RECORD_AUDIO', 'CAMERA']) assert.ok(app.permissions.includes(name), name);
const ink = fs.readFileSync(path.join(work, 'pages', 'index', 'index.ink'), 'utf8');
const block = (tag) => {
  const found = ink.match(new RegExp('<' + tag + '>([\\s\\S]*?)</' + tag.split(' ')[0] + '>'));
  assert.ok(found, 'the page has a ' + tag + ' block');
  return found[1];
};
const def = JSON.parse(block('script def'));
assert.equal(def.schema.data.properties.prompt.type, 'string');
const markup = block('page');
const setup = block('script setup');
fs.writeFileSync(path.join(work, 'pages', 'index', 'index.setup.mjs'), setup);

// ---- stand-ins for the glasses
const made = { recognisers: [], players: [], spoken: [], photos: [], calls: [] };
let routes = {};

class FakeRecognition {
  constructor() { made.recognisers.push(this); this.state = 'new'; }
  start() { this.state = 'on'; }
  stop() { this.state = 'stopped'; setTimeout(() => this.onend && this.onend(), 0); }
  abort() { this.state = 'aborted'; }
  hear(words, final) {
    this.onresult({ resultIndex: 0, results: [Object.assign([{ transcript: words }], { isFinal: final })] });
  }
  end() { this.onend(); }
}
class FakePlayer {
  constructor() { made.players.push(this); this.state = 'new'; }
  onError(callback) { this.fail = callback; }
  setBuffer(bytes, hint) { this.bytes = bytes; this.hint = hint; }
  play() { this.state = 'playing'; }
  stop() { this.state = 'stopped'; }
  destroy() { this.state = 'destroyed'; }
}
globalThis.SpeechRecognition = FakeRecognition;
globalThis.AudioPlayer = FakePlayer;
globalThis.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
let speechEnds = false;   // whether the built-in voice says when it has finished (the real one may not)
globalThis.speechSynthesis = { speak: (words, mode) => {
  made.spoken.push([words.text, words.voice, mode]);
  if (speechEnds) setTimeout(() => words.onend && words.onend(), 0);
} };
globalThis.wx = { media: { createCameraContext: () => ({
  takePhoto: async (options) => { made.photos.push(options); return { data: new Uint8Array([1, 2, 3]).buffer, mimeType: 'image/webp' }; },
}) } };
globalThis.fetch = async (url, options) => {
  const route = url.replace('https://pc.example.ts.net', '');
  made.calls.push({ route, options });
  assert.equal(options.headers.Authorization, 'Bearer glasses-key', 'every request carries the glasses key');
  const reply = routes[options.method + ' ' + route.split('?')[0]];
  if (!reply) throw new Error('network down');
  const made_reply = typeof reply === 'function' ? reply(options, route) : reply;
  const status = made_reply.status || 200;
  return {
    status, ok: status < 400,
    json: async () => made_reply.body,
    arrayBuffer: async () => new Uint8Array([79, 103, 103, 83]).buffer,
  };
};

const page = (await import(pathToFileURL(path.join(work, 'pages', 'index', 'index.setup.mjs')).href)).default;

function open(query) {
  const view = Object.create(page);
  view.data = { ...page.data };
  view.setData = (patch) => { view.data = { ...view.data, ...patch }; };
  view.onLoad(query);
  view.onShow();
  return view;
}
const shown = (view) => Array.from({ length: 8 }, (_, i) => view.data['l' + i]).filter(Boolean);
const settle = (ms = 20) => new Promise((resolve) => setTimeout(resolve, ms));
const tap = (view) => { view.pressed = {}; view.onKeyDown({ code: 'Enter' }); };
const swipe = (view, code = 'ArrowDown') => { view.pressed = {}; view.onKeyDown({ code }); };
// How the screen is dressed: the word beside the name, the ring, the words' weight, the large ring, the
// viewfinder, the running mark; and the page marks that show.
const look = (view) => ['state', 'ring', 'text', 'hear', 'frame', 'scan'].map((name) => view.data[name]);
const marks = (view) => Array.from({ length: 8 }, (_, i) => view.data['p' + i]).filter((mark) => mark !== 'pip-none');
const answer = (text, extra = {}) => ({ body: { reply: text, pages: [[text]], say: text, tts: 'English_radiant_girl', last: 4, ...extra } });

// ---- every name the page shows is one the app sets, and the tap handler exists
for (const [, name] of markup.matchAll(/\{\{\s*(\w+)\s*\}\}/g)) assert.ok(name in page.data, 'data has ' + name);
assert.equal(typeof page[markup.match(/bindtap="(\w+)"/)[1]], 'function');

// 1. Opened with nothing to ask: it listens at once. Words, a breath, more words, quiet: one request is sent.
routes = { 'POST /glasses': answer('The fan is on.') };
let view = open({});
assert.equal(view.data.boot, true, 'it opens with the starting-up sweep, and listens underneath');
assert.equal(view.data.status, 'Listening');
assert.deepEqual(look(view), ['Listening', 'live', 'draft', true, false, false], 'the large ring until something is heard');
made.recognisers[0].hear('is the', false);
assert.deepEqual(shown(view), ['is the']);
assert.equal(view.data.hear, false, 'words take the place of the large ring');
assert.equal(view.data.cascade, 'x', 'the wearer\'s own words just show');
made.recognisers[0].hear('is the fan', true);
made.recognisers[0].end();                    // the recogniser stops at the pause
assert.equal(made.recognisers.length, 2, 'it keeps listening in case they only paused');
made.recognisers[1].hear('on right now', true);
made.recognisers[1].end();
made.recognisers[2].end();                    // then nothing more is said
await settle();
assert.equal(JSON.parse(made.calls[0].options.body).text, 'is the fan on right now');
assert.deepEqual(shown(view), ['The fan is on.']);
assert.equal(view.data.hint, 'Tap to talk');
assert.deepEqual(look(view), ['', 'talk', 'said', false, false, false], 'the ring beats while the answer is read out');
assert.deepEqual(marks(view), [], 'one page: no page marks');
assert.deepEqual([view.data.talking, view.data.cascade], [true, 'a'], 'bars beside the name, and the answer comes in line by line');
assert.equal(view.data.clock, '', 'no time until the PC has said its time zone');
view.news({ items: [], last: 4, utc_minutes: -360 });
assert.equal(view.data.clock, new Date(Date.now() - 360 * 60000).toISOString().slice(11, 16)
  .replace(/^(\d\d):(\d\d)$/, (_, h, m) => ((h % 12) || 12) + ':' + m + (h < 12 ? ' AM' : ' PM')), 'the time at home');
assert.deepEqual(made.spoken.at(-1), ['The fan is on.', 'English_radiant_girl', 'immediate'], 'no voice file: the built-in voice, in English');
view.onHide();
assert.equal(view.data.boot, false, 'putting the app away ends the sweep');
view = open({});
await settle(1900);
assert.equal(view.data.boot, false, 'the sweep clears by itself');
view.onHide();

// 2. "What does this say": the PC asks for a photo, the app takes it and sends it with the same words;
//    the answer has two pages and is played in Jarvis's own voice.
made.calls.length = 0;
routes = {
  'POST /glasses': { body: { photo: true, mode: 'telephoto', quality: 'normal' } },
  'POST /glasses/photo': { body: { reply: 'x', pages: [['Page one'], ['Page two']], say: 'It says exit.', voice: '/glasses/voice/abc', last: 9 } },
  'GET /glasses/voice/abc': { body: null },
  'GET /glasses/feed': { body: { items: [], last: 9 } },
};
view = open({ prompt: 'what does this say' });
assert.equal(view.mode, 'waiting', 'a request that came with the opening words is sent without listening');
assert.deepEqual(look(view), ['Thinking', 'spin', 'draft', false, false, true], 'working: the ring turns, a mark runs');
assert.equal(view.data.work, true, 'and the large ring turns under the few words');
await settle();
assert.deepEqual(made.photos, [{ quality: 'normal', mode: 'telephoto', enableSystemPreview: true }]);
const sent = made.calls.find((call) => call.route === '/glasses/photo').options;
assert.equal(decodeURIComponent(sent.headers['X-Jarvis-Text']), 'what does this say');
assert.equal(sent.headers['Content-Type'], 'image/webp');
assert.equal(new Uint8Array(sent.body).length, 3);
assert.deepEqual(shown(view), ['Page one']);
assert.equal(view.data.hint, '1/2  swipe for more');
assert.deepEqual(marks(view), ['pip pip-on', 'pip'], 'a mark for each page, the first one lit');
assert.deepEqual([made.players.at(-1).hint, made.players.at(-1).state], ['ogg', 'playing']);
swipe(view);
assert.deepEqual(shown(view), ['Page two']);
assert.deepEqual(marks(view), ['pip', 'pip pip-on']);
assert.deepEqual([view.data.talking, view.data.cascade], [false, 'b'], 'the next page comes in afresh');
assert.notEqual(made.players.at(-1).state, 'playing', 'turning the page stops the voice');
assert.equal(view.data.ring, 'idle', 'and the ring stands still');
swipe(view);
assert.deepEqual(shown(view), ['Page two'], 'no page after the last');
swipe(view, 'ArrowUp');
assert.deepEqual(shown(view), ['Page one']);

// 3. The voice file won't play: the built-in voice reads the same words.
made.spoken.length = 0;
view.present({ pages: [['Hello.']], say: 'Hello.', voice: '/glasses/voice/abc', tts: 'English_radiant_girl' });
await settle();
made.players.at(-1).fail();
await settle();
assert.deepEqual(made.spoken, [['Hello.', 'English_radiant_girl', 'immediate']]);

// 4. Tap to talk, swipe to cancel; tap, say something, tap to send at once.
tap(view);
assert.equal(view.data.status, 'Listening');
swipe(view);
assert.deepEqual([view.mode, shown(view)], ['idle', ['Cancelled.']]);
routes['POST /glasses'] = answer('Lights off.');
made.calls.length = 0;
tap(view);
made.recognisers.at(-1).hear('lights off', false);
tap(view);
await settle();
assert.equal(JSON.parse(made.calls[0].options.body).text, 'lights off');
assert.deepEqual(shown(view), ['Lights off.']);

// 5. No camera: the words are sent again, marked so the PC answers them as they are.
globalThis.wx.media.createCameraContext = () => undefined;
made.calls.length = 0;
routes['POST /glasses'] = (options) => (JSON.parse(options.body).camera === false
  ? answer('I have no picture to go on.') : { body: { photo: true } });
view.send('what is this');
await settle();
assert.deepEqual(made.calls.map((call) => JSON.parse(call.options.body).camera), [undefined, false]);
assert.deepEqual(shown(view), ['I have no picture to go on.']);

// 6. Problems are said in plain words.
routes['POST /glasses'] = { status: 401, body: { error: 'x', reply: 'x' } };
view.send('hi');
await settle();
assert.match(shown(view).join(' '), /refused the key/);
delete routes['POST /glasses'];
view.send('hi');
await settle();
assert.match(shown(view).join(' '), /Can't reach Jarvis/);
assert.equal(view.data.hint, 'Tap to try again');
assert.deepEqual(look(view), ['', 'err', 'said', false, false, false], 'a problem: the broken ring, the words bright');
routes['POST /glasses/photo'] = { status: 400, body: { reply: "Jarvis couldn't read that picture." } };

// 7. While it is open: a late answer shows by itself, and a yes/no question is shown once.
view.last = 9;
view.news({ items: [{ id: 11, ...answer('Research is done.').body, last: 11 }], last: 11 });
assert.deepEqual([shown(view), view.last], [['Research is done.'], 11]);
const question = { reply: 'Jarvis needs your OK. Send it?', pages: [['Jarvis needs your OK.', 'Send it?']], say: 'Send it?' };
view.news({ items: [], last: 11, question });
assert.deepEqual(shown(view), ['Jarvis needs your OK.', 'Send it?']);
view.paint('JARVIS', ['something else'], '');
view.news({ items: [], last: 11, question });
assert.deepEqual(shown(view), ['something else'], 'the same question is not shown again');
made.calls.length = 0;
view.poll(0);
await settle();
assert.equal(made.calls.at(-1).route, '/glasses/feed?after=11');

// 8. Opening words that are not a request start listening instead of being sent.
view.onUnload();
for (const words of ['open Jarvis', 'Hey Jarvis.', '', 'talk to Jarvis']) {
  view = open({ prompt: words });
  assert.equal(view.mode, 'listening', words);
  view.onUnload();
}
// and going away while listening drops what was being said
view = open({});
view.onHide();
assert.equal(view.mode, 'idle');
assert.equal(made.recognisers.at(-1).state, 'aborted');

// 9. Keep listening. The PC says it is on with an answer: from then on one session stays open, and "Jarvis"
//    works like a tap. It hears nothing while Jarvis talks, so its own voice saying "Jarvis" doesn't wake it.
view.onUnload();
const on = { on: true, minutes: 10, names: ['jarvis', 'friday'] };
routes = {
  'POST /glasses': (options) => answer('Done: ' + JSON.parse(options.body).text + '. Jarvis out.', { wake: on }),
  'GET /glasses/feed': { body: { items: [], last: 4, wake: on } },
};
speechEnds = true;
made.calls.length = 0;
view = open({ prompt: 'what time is it' });
await settle(800);                            // answered, read out, then a short pause
let ear = made.recognisers.at(-1);
assert.equal(ear.continuous, true, 'one session that stays open');
assert.equal(ear.state, 'on');
assert.equal(view.data.hint, 'Say "Jarvis", or tap');
assert.equal(view.data.ring, 'armed', 'the ring shows it is waiting for the name');
let sessions = made.recognisers.length;
ear.hear('so anyway I told him', true);
assert.equal(view.mode, 'idle', 'talk without the name is ignored');
ear.hear('hey Jarvis turn the', false);
assert.deepEqual([view.mode, shown(view)], ['listening', ['turn the']]);
ear.hear('hey Jarvis turn the fan off', true);
assert.deepEqual(shown(view), ['turn the fan off']);
speechEnds = false;                           // this answer goes on being read out
await settle(1300);                           // the quiet moment ends the request
assert.equal(JSON.parse(made.calls.filter((c) => c.route === '/glasses').at(-1).options.body).text, 'turn the fan off');
assert.deepEqual(shown(view), ['Done: turn the fan off. Jarvis out.']);
ear.hear('Jarvis out', true);                 // its own voice
assert.equal(view.mode, 'idle', 'muted while Jarvis talks');
// a tap still works, and stops the voice
made.calls.length = 0;
tap(view);
assert.equal(view.mode, 'listening');
ear.hear('lights on', true);
tap(view);
await settle();
assert.equal(JSON.parse(made.calls.at(-1).options.body).text, 'lights on');
assert.equal(made.recognisers.length, sessions, 'the same session the whole time');
// a swipe cancels and it goes back to waiting for the name
view.hush();
view.arm();
ear.hear('Friday', true);
assert.equal(view.mode, 'listening', "the phone persona's name works too");
swipe(view);
assert.deepEqual([view.mode, shown(view), ear.state], ['idle', ['Cancelled.'], 'on']);
assert.equal(view.ear.state, 'watching');
// the glasses close the session by themselves: it opens again; if they keep closing it at once, a tap is needed
ear.end();
assert.equal(made.recognisers.length, sessions + 1);
for (let i = 0; i < 4; i += 1) made.recognisers.at(-1).end();
assert.equal(view.ear.running, false);
assert.equal(view.data.hint, 'Tap to talk');
assert.equal(view.data.ring, 'idle');
tap(view);
assert.deepEqual([view.ear.running, view.ear.state, view.mode], [true, 'hearing', 'listening'], 'a tap opens it again');
for (let i = 0; i < 4; i += 1) made.recognisers.at(-1).end();   // and it fails in the middle of a request
assert.deepEqual([view.mode, view.data.status, shown(view)], ['idle', 'JARVIS', ["The glasses couldn't listen. Tap to", 'try again.']]);
tap(view);
swipe(view);
// after the quiet minutes it closes to spare the battery
view.setWake({ on: true, minutes: 0.001, names: ['jarvis'] });
view.arm();
await settle(150);
assert.equal(view.ear.running, false);
assert.equal(made.recognisers.at(-1).state, 'aborted');
// turned off on the PC: it closes, and the hint goes back
view.setWake(on);
view.arm();
assert.equal(view.ear.running, true);
view.news({ items: [], last: 4, wake: { on: false } });
assert.deepEqual([view.ear.running, made.recognisers.at(-1).state, view.data.hint], [false, 'aborted', 'Tap to talk']);
// and the app going away closes it
view.setWake(on);
view.arm();
view.onHide();
assert.deepEqual([view.ear.running, made.recognisers.at(-1).state], [false, 'aborted']);
view.onUnload();

fs.rmSync(work, { recursive: true, force: true });
console.log('glasses app: ok');
process.exit(0);
