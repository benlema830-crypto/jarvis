<script def>
{
  "navigationBarTitleText": "Jarvis",
  "description": "Jarvis is the user's own personal assistant, running on their home computer. Open this page whenever the user says Jarvis, or wants to talk to, ask or tell Jarvis something. Jarvis controls their home (lights, fan, camera), their computer, calendar, reminders and agents, and can look at what is in front of them through the glasses camera.",
  "disableScroll": true,
  "schema": {
    "data": {
      "type": "object",
      "properties": {
        "prompt": {
          "type": "string",
          "description": "What the user wants to ask or tell Jarvis, in their own words. Leave it empty when they only asked to open Jarvis."
        }
      }
    }
  }
}
</script>

<script setup>
// The whole app is this one page. Tap the temple: talk. Tap again (or pause): send. Swipe: turn the page of a
// long answer, or cancel while listening. Double tap: back out (the glasses' own Back).
// The PC decides how answers look and when a photo is needed (glasses.py), so most changes need no new build.
// Keep listening (off unless turned on; the PC says, with every answer and feed): while the app is open, saying
// "Jarvis" works like a tap. It stops by itself after some quiet minutes; a tap starts it again.
import { ask, sendPhoto, feed, voiceBytes, explain } from '../../lib/jarvis.js';
import { Listener } from '../../lib/listen.js';
import { Speaker } from '../../lib/speak.js';
import { Ear } from '../../lib/ear.js';

const LINES = 8;            // text lines on the page (the PC sends at most this many per page)
const COLS = 38;            // letters per line for the app's own messages; answers arrive already cut
const FEED_MS = 8000;       // how often to look for late answers while the app is open and in use
const FEED_IDLE_MS = 30000; // and after five quiet minutes
const TITLE = 'JARVIS';
const PIPS = 8;             // page markers in the footer; an answer with more pages shows only the count
const CLOCK_MS = 15000;
const WAKE_HINT = 'Say "Jarvis", or tap';
// How long an answer may take to read out, if the glasses never say it finished: then keep listening resumes.
const SPEAK_WORD_MS = 450;
const SPEAK_EXTRA_MS = 6000;    // fetching the voice file first
const SPEAK_MOST_MS = 120000;
const TAIL_MS = 600;            // after the voice stops, before listening again
// Opening words that are not a request ("open Jarvis", "hey Jarvis").
const LAUNCH_ONLY = /^(?:(?:hey|hi|ok|okay|please|open|launch|start|run|talk to|ask)\s+)*(?:jarvis|friday)?[\s.!?,]*$/i;

function wrap(text, cols) {
  const out = [];
  let line = '';
  for (const word of String(text || '').split(/\s+/)) {
    if (!word) continue;
    if (line && (line + ' ' + word).length > cols) {
      out.push(line);
      line = word;
    } else {
      line = line ? line + ' ' + word : word;
    }
    while (line.length > cols) {
      out.push(line.slice(0, cols));
      line = line.slice(cols);
    }
  }
  if (line) out.push(line);
  return out;
}

function lines(page) {
  const out = {};
  for (let i = 0; i < LINES; i += 1) out['l' + i] = (page && page[i]) || '';
  return out;
}

// What the screen is doing, from the word in the status line: it picks the ring, the frame and the text's weight.
function lookOf(status) {
  if (status === 'Listening') return 'listen';
  if (status === 'Thinking') return 'think';
  if (status === 'Looking') return 'look';
  return 'note';
}

// The time at home. The glasses' own clock may not know the time zone (Rokid's runtime gave UTC), so the PC
// says how many minutes it is ahead of UTC with every answer and feed; until it has, no time is shown.
function clockNow(aheadMinutes) {
  if (typeof aheadMinutes !== 'number') return '';
  const now = new Date(Date.now() + aheadMinutes * 60000);
  const hour = now.getUTCHours();
  const minute = now.getUTCMinutes();
  return ((hour % 12) || 12) + ':' + (minute < 10 ? '0' : '') + minute + (hour < 12 ? ' AM' : ' PM');
}

function pips(count, at) {
  const out = {};
  for (let i = 0; i < PIPS; i += 1) {
    out['p' + i] = count > 1 && count <= PIPS && i < count ? (i === at ? 'pip pip-on' : 'pip') : 'pip-none';
  }
  return out;
}

async function takePhoto(want) {
  if (typeof wx === 'undefined' || !wx.media || !wx.media.createCameraContext) return null;
  const camera = wx.media.createCameraContext();
  if (!camera) return null;
  const photo = await camera.takePhoto({
    quality: want.quality || 'normal',
    mode: want.mode || 'telephoto',
    enableSystemPreview: true,
  });
  return photo && photo.data ? photo : null;
}

export default {
  data: Object.assign({
    status: TITLE, hint: 'Tap to talk',
    state: '',              // the word beside the name: Listening, Thinking, Looking
    ring: 'idle',           // the small ring in the header: idle | armed | live | spin | talk | err
    text: 'said',           // what Jarvis says is bright ('said'), the wearer's own words dimmer ('draft')
    big: false,             // listening with nothing heard yet: the large ring in the middle
    frame: false,           // taking a photo: viewfinder corners,
    fit: 'open',            // and the words move inside them ('framed')
    scan: false,            // working: a mark runs along the header line
    clock: '',
  }, lines([]), pips(0, 0)),

  onLoad(query) {
    this.mode = 'idle';       // idle | listening | waiting
    this.turn = 0;            // each request has a number, so a late answer to an old one is dropped
    this.pages = [];
    this.at = 0;
    this.last = -1;           // where the PC's feed stood when last asked
    this.asked = '';          // the yes/no question already shown
    this.visible = false;
    this.opened = false;
    this.pressed = {};
    this.active = Date.now();
    this.speaker = new Speaker();
    this.speaking = false;
    this.look = 'note';       // listen | think | look | answer | error | note
    this.ahead = null;        // minutes the PC's clock is ahead of UTC, once it has said
    this.clock = '';
    this.said = 0;            // each reading out has a number, so a late "finished" from an old one is dropped
    this.wake = { on: false, minutes: 10, names: ['jarvis'] };
    const onText = (words) => {
      if (this.mode === 'listening') this.paint('Listening', wrap(words, COLS).slice(-LINES), 'Tap to send');
    };
    this.listener = new Listener({
      onText,
      onDone: (words) => this.heard(words),
      onError: (sentence) => {
        this.mode = 'idle';
        this.paint(TITLE, wrap(sentence, COLS), null, 'error');
        this.arm();
      },
    });
    this.ear = new Ear({
      onWake: () => {
        if (this.mode !== 'idle') return;   // a tap already said it is listening
        this.hush();
        this.mode = 'listening';
        this.paint('Listening', [], 'Tap to send, swipe to cancel');
        this.nap();
      },
      onText,
      onDone: (words) => this.heard(words),
      onEnd: (why) => {
        this.unnap();
        const cut = this.mode === 'listening' && !this.listener.active;   // it was hearing a request
        if (cut) this.mode = 'idle';
        if (why === 'mic' && this.mode === 'idle') {
          this.paint(TITLE, wrap('The microphone is not allowed for this app. Allow it on the glasses, then tap.', COLS), null, 'error');
        } else if (cut) {
          this.paint(TITLE, wrap("The glasses couldn't listen. Tap to try again.", COLS), null, 'error');
        } else if (this.mode === 'idle') {
          this.touch();
        }
      },
    });
    const prompt = query && typeof query.prompt === 'string' ? query.prompt.trim() : '';
    this.first = LAUNCH_ONLY.test(prompt) ? '' : prompt;
  },

  onShow() {
    this.visible = true;
    this.active = Date.now();
    if (!this.opened) {
      this.opened = true;
      if (this.first) {
        const words = this.first;
        this.first = '';
        this.send(words);
      } else {
        this.listen();
      }
    }
    this.arm();
    this.poll(0);
    this.tick();
  },

  onHide() {
    this.quiet();
  },

  onUnload() {
    this.quiet();
    this.turn += 1;
  },

  // The glasses refuse clearTimeout on a timer that was never set, so only one that exists is cleared.
  still() {
    if (this.timer != null) clearTimeout(this.timer);
    this.timer = null;
  },

  // The clock in the header. It only repaints when the minute changes.
  tick() {
    if (this.clockTimer != null) clearTimeout(this.clockTimer);
    this.clockTimer = null;
    if (!this.visible) return;
    const clock = clockNow(this.ahead);
    if (clock !== this.clock) {
      this.clock = clock;
      this.setData({ clock });
    }
    this.clockTimer = setTimeout(() => this.tick(), CLOCK_MS);
  },

  setZone(aheadMinutes) {
    if (typeof aheadMinutes !== 'number' || aheadMinutes === this.ahead) return;
    this.ahead = aheadMinutes;
    this.tick();
  },

  quiet() {
    this.visible = false;
    this.still();
    if (this.clockTimer != null) clearTimeout(this.clockTimer);
    this.clockTimer = null;
    this.unnap();
    this.hush();
    this.ear.stop();
    if (this.mode === 'listening') {
      this.listener.cancel();
      this.mode = 'idle';
      this.paint(TITLE, [], null);
    }
  },

  onKeyDown(event) {
    const code = event && event.code;
    if (code === 'Enter') this.press('tap');
    else if (code === 'ArrowDown' || code === 'ArrowRight') this.press('next');
    else if (code === 'ArrowUp' || code === 'ArrowLeft') this.press('back');
  },

  onKeyUp(event) {
    // Keep the glasses from scrolling the page or entering their own navigation: the app handles these keys.
    const code = event && event.code;
    if (code === 'Enter' || code === 'ArrowDown' || code === 'ArrowUp') {
      if (event.preventDefault) event.preventDefault();
    }
  },

  onTap() {
    this.press('tap');
  },

  press(kind) {
    const now = Date.now();
    // One touch can arrive twice (a key and a tap; a swipe as two arrows).
    if (now - (this.pressed[kind] || 0) < (kind === 'tap' ? 600 : 300)) return;
    this.pressed[kind] = now;
    this.active = now;
    if (kind === 'tap') {
      if (this.mode === 'listening') return this.ear.hearing ? this.ear.send() : this.listener.stop();
      if (this.mode === 'waiting') return undefined;
      return this.listen();
    }
    if (this.mode === 'listening') {
      if (this.ear.hearing) this.ear.cancel();
      else this.listener.cancel();
      this.mode = 'idle';
      this.paint(TITLE, ['Cancelled.'], null);
      this.arm();
      return undefined;
    }
    if (this.mode !== 'idle' || this.pages.length < 2) return undefined;
    this.at = Math.min(this.pages.length - 1, Math.max(0, this.at + (kind === 'next' ? 1 : -1)));
    this.hush();           // reading on: the voice would be a page behind
    this.render();
    this.arm();
    return undefined;
  },

  // `hint` null: the usual one for the screen (page count, or how to talk). `look`: 'error' for a problem;
  // otherwise it follows from the status word.
  paint(status, page, hint, look) {
    this.pages = [];
    this.at = 0;
    this.look = look || lookOf(status);
    const empty = !(page && page.length);
    this.setData(Object.assign({ status, hint: hint == null ? this.idleHint() : hint }, this.face(empty),
      lines(page), pips(0, 0)));
  },

  render() {
    this.look = 'answer';
    this.setData(Object.assign({ status: TITLE, hint: this.idleHint() }, this.face(false),
      lines(this.pages[this.at]), pips(this.pages.length, this.at)));
  },

  // How the screen is dressed for what is going on. Nothing moves while it only waits: the ring turns while it
  // works and beats while it listens or talks, and stands still the rest of the time, to spare the battery.
  face(empty) {
    const look = this.look;
    this.ring = this.ringNow();
    return {
      state: look === 'listen' ? 'Listening' : look === 'think' ? 'Thinking' : look === 'look' ? 'Looking' : '',
      ring: this.ring,
      text: look === 'listen' || look === 'think' || look === 'look' ? 'draft' : 'said',
      big: look === 'listen' && Boolean(empty),
      frame: look === 'look',
      fit: look === 'look' ? 'framed' : 'open',
      scan: look === 'think' || look === 'look',
    };
  },

  ringNow() {
    const look = this.look;
    let ring = this.ear && this.ear.running ? 'armed' : 'idle';
    if (look === 'listen') ring = 'live';
    else if (look === 'think' || look === 'look') ring = 'spin';
    else if (look === 'error') ring = 'err';
    else if (this.speaking) ring = 'talk';
    return ring;
  },

  // The ring alone, and only when it changed (keep listening or the voice started or stopped).
  reRing() {
    const ring = this.ringNow();
    if (ring === this.ring) return;
    this.ring = ring;
    this.setData({ ring });
  },

  // The hint and the ring, after keep listening or the voice started or stopped.
  touch() {
    if (this.mode === 'idle') this.setData({ hint: this.idleHint() });
    this.reRing();
  },

  idleHint() {
    const count = this.pages.length;
    if (count > 1) return (this.at + 1) + '/' + count + '  swipe for more';
    return this.ear.running ? WAKE_HINT : 'Tap to talk';
  },

  listen() {
    this.hush();
    // A tap is when the glasses let keep listening open (again); it then hears this request too.
    if (this.wake.on && !this.ear.running) this.ear.start();
    this.mode = 'listening';
    this.paint('Listening', [], 'Tap to send, swipe to cancel');
    if (this.ear.running) {
      this.ear.wake();
      this.nap();
      return;
    }
    this.listener.start();
  },

  // A request has been heard (by a tap or after "Jarvis"): send it.
  heard(words) {
    if (this.mode !== 'listening') return;
    if (!words) {
      this.mode = 'idle';
      this.paint(TITLE, ["I didn't catch that."], null);
      this.arm();
      return;
    }
    this.send(words);
  },

  // Keep listening, when it is on and nothing else is going on: wait for "Jarvis" again.
  arm() {
    if (!this.wake.on || !this.visible || this.mode !== 'idle' || this.speaking) return;
    if (this.ear.running) this.ear.listen();
    else this.ear.start();
    if (this.ear.running) this.nap();
    this.touch();
  },

  // After some quiet minutes keep listening closes, to spare the battery. A tap opens it again.
  nap() {
    this.unnap();
    this.napTimer = setTimeout(() => {
      this.napTimer = null;
      if (this.mode !== 'idle' || !this.ear.running) return;
      this.ear.stop();
      this.touch();
    }, this.wake.minutes * 60000);
  },

  unnap() {
    if (this.napTimer != null) clearTimeout(this.napTimer);
    this.napTimer = null;
  },

  setWake(wake) {
    if (!wake || typeof wake !== 'object') return;
    const was = this.wake.on;
    this.wake = {
      on: Boolean(wake.on),
      minutes: typeof wake.minutes === 'number' && wake.minutes > 0 ? wake.minutes : 10,
      names: Array.isArray(wake.names) && wake.names.length ? wake.names.map(String) : ['jarvis'],
    };
    this.ear.names = this.wake.names;
    if (!this.wake.on && this.ear.running) {
      this.ear.stop();
      this.unnap();
      if (this.mode === 'listening' && !this.listener.active) {
        this.mode = 'idle';
        this.paint(TITLE, [], null);
      } else if (this.mode === 'idle') {
        this.touch();
      }
    } else if (this.wake.on && !was) {
      this.arm();
    }
  },

  // Stop reading out (a tap, a page turn, the app going away).
  hush() {
    this.said += 1;
    this.speaker.stop();
    if (this.speakTimer != null) clearTimeout(this.speakTimer);
    this.speakTimer = null;
    if (this.speaking) {
      this.speaking = false;
      this.reRing();
    }
  },

  // Read an answer out. Keep listening hears nothing meanwhile, so Jarvis's own voice can't wake it.
  speak(answer) {
    this.hush();
    this.ear.mute();
    this.speaking = true;
    this.reRing();
    const turn = this.said;
    const done = () => {
      if (turn !== this.said) return;
      this.hush();
      this.arm();
    };
    const words = String(answer.say || '').split(/\s+/).filter(Boolean).length;
    this.speakTimer = setTimeout(done, Math.min(SPEAK_MOST_MS, words * SPEAK_WORD_MS + SPEAK_EXTRA_MS));
    this.speaker.say(answer, voiceBytes, () => {
      if (turn !== this.said) return;
      if (this.speakTimer != null) clearTimeout(this.speakTimer);
      this.speakTimer = setTimeout(done, TAIL_MS);
    });
  },

  async send(words, camera) {
    this.ear.mute();
    this.mode = 'waiting';
    this.turn += 1;
    const turn = this.turn;
    const said = wrap('"' + words + '"', COLS).slice(0, LINES);
    this.paint('Thinking', said, '');
    try {
      let answer = await ask(words, camera);
      if (turn !== this.turn) return;
      if (answer.photo) {
        this.paint('Looking', said, 'Hold still');
        let photo = null;
        try {
          photo = await takePhoto(answer);
        } catch (error) {
          photo = null;
        }
        if (turn !== this.turn) return;
        this.paint('Thinking', said, '');
        answer = photo ? await sendPhoto(photo.data, photo.mimeType, words) : await ask(words, false);
        if (turn !== this.turn) return;
      }
      this.mode = 'idle';
      this.present(answer);
    } catch (error) {
      if (turn !== this.turn) return;
      this.mode = 'idle';
      this.paint(TITLE, wrap(explain(error), COLS).slice(0, LINES), 'Tap to try again', 'error');
      this.arm();
    }
  },

  // Show an answer from the PC ({pages, say, voice, tts, last}) and read it aloud.
  present(answer) {
    if (typeof answer.last === 'number') this.last = Math.max(this.last, answer.last);
    this.pages = Array.isArray(answer.pages) && answer.pages.length ? answer.pages : [wrap(answer.reply, COLS)];
    this.at = 0;
    this.active = Date.now();
    this.setZone(answer.utc_minutes);
    this.setWake(answer.wake);
    this.render();
    if (this.visible) this.speak(answer);
  },

  // While the app is open: answers that came after it stopped waiting, and a question waiting for a yes or no.
  poll(delay) {
    this.still();
    if (!this.visible) return;
    const quietFor = Date.now() - this.active;
    const wait = delay === 0 ? 0 : (quietFor < 300000 ? FEED_MS : FEED_IDLE_MS);
    this.timer = setTimeout(async () => {
      if (this.visible && this.mode === 'idle') {
        try {
          const news = await feed(this.last);
          if (this.visible && this.mode === 'idle') this.news(news);
        } catch (error) {
          // not reachable just now: the next look may be
        }
      }
      this.poll();
    }, wait);
  },

  news(news) {
    this.setZone(news.utc_minutes);
    this.setWake(news.wake);
    const items = Array.isArray(news.items) ? news.items : [];
    if (typeof news.last === 'number') this.last = Math.max(this.last, news.last);
    if (items.length) {
      this.asked = '';
      this.present(items[items.length - 1]);
      return;
    }
    const question = news.question;
    if (!question) {
      this.asked = '';
    } else if (question.reply !== this.asked) {
      this.asked = question.reply;
      this.present(question);
    }
  },
};
</script>

<page>
  <view class="screen" bindtap="onTap">
    <view class="head">
      <view class="ring ring-{{ring}}"><view class="dot dot-{{ring}}"></view></view>
      <text class="name">JARVIS</text>
      <text class="state">{{state}}</text>
      <view class="gap"></view>
      <text class="clock">{{clock}}</text>
    </view>
    <view class="rule">
      <view class="rule-lead"></view>
      <view ink:if="{{scan}}" class="scan"></view>
    </view>
    <view class="body">
      <view ink:if="{{big}}" class="orb">
        <view class="wave wave-a"></view>
        <view class="wave wave-b"></view>
        <view class="core"></view>
      </view>
      <view ink:if="{{frame}}" class="corner corner-tl"></view>
      <view ink:if="{{frame}}" class="corner corner-tr"></view>
      <view ink:if="{{frame}}" class="corner corner-bl"></view>
      <view ink:if="{{frame}}" class="corner corner-br"></view>
      <view class="lines lines-{{fit}}">
        <text class="line {{text}}">{{l0}}</text>
        <text class="line {{text}}">{{l1}}</text>
        <text class="line {{text}}">{{l2}}</text>
        <text class="line {{text}}">{{l3}}</text>
        <text class="line {{text}}">{{l4}}</text>
        <text class="line {{text}}">{{l5}}</text>
        <text class="line {{text}}">{{l6}}</text>
        <text class="line {{text}}">{{l7}}</text>
      </view>
    </view>
    <view class="rule rule-foot"></view>
    <view class="foot">
      <view class="{{p0}}"></view>
      <view class="{{p1}}"></view>
      <view class="{{p2}}"></view>
      <view class="{{p3}}"></view>
      <view class="{{p4}}"></view>
      <view class="{{p5}}"></view>
      <view class="{{p6}}"></view>
      <view class="{{p7}}"></view>
      <view class="gap"></view>
      <text class="hint">{{hint}}</text>
    </view>
  </view>
</page>

<style>
/* A green display 480 wide. Black is see-through on the glasses, so everything is green on nothing, and
   brightness is the only colour there is: full for what Jarvis says, less for everything around it.
   Tried in Rokid's own runtime (0.21.1): borders, round corners, see-through greens, glow on boxes, turning,
   and keyframes work; glow on letters, gradients and letter spacing do not, so none are used. */
@keyframes turn { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
@keyframes beat { 0% { opacity: 1; } 50% { opacity: 0.25; } 100% { opacity: 1; } }
@keyframes sweep { from { left: 0px; } to { left: 392px; } }
@keyframes swell { 0% { transform: scale(0.35); opacity: 0.9; } 100% { transform: scale(1); opacity: 0; } }

.screen {
  display: flex;
  flex-direction: column;
  width: 100%;
  padding: 8px 16px 0;
  box-sizing: border-box;
  background-color: #000000;
}

/* Header: the ring, the name, what it is doing, the time. */
.head {
  display: flex;
  flex-direction: row;
  align-items: center;
  height: 26px;
}
.gap { flex: 1; }
.name {
  margin-left: 9px;
  line-height: 26px;
  font-size: 14px;
  font-weight: 700;
  color: #40ff5e;
}
.state {
  margin-left: 10px;
  line-height: 26px;
  font-size: 14px;
  color: rgba(64, 255, 94, 0.7);
}
.clock {
  line-height: 26px;
  font-size: 14px;
  color: rgba(64, 255, 94, 0.7);
}

/* The ring. Still while it waits; it turns while Jarvis works and beats while he listens or talks. */
.ring {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  box-sizing: border-box;
  border: 2px solid rgba(64, 255, 94, 0.55);
  border-radius: 9px;
}
.ring-armed { border-color: #40ff5e; }
.ring-live { border-color: #40ff5e; }
.ring-talk { border-color: #40ff5e; animation: beat 1.4s ease-in-out infinite; }
.ring-spin { border-color: rgba(64, 255, 94, 0.25); border-top-color: #40ff5e; animation: turn 0.9s linear infinite; }
.ring-err { border: 2px dashed rgba(64, 255, 94, 0.8); }
.dot { width: 6px; height: 6px; border-radius: 3px; }
.dot-armed { background-color: #40ff5e; }
.dot-live { background-color: #40ff5e; animation: beat 1s ease-in-out infinite; }
.dot-talk { background-color: #40ff5e; }

/* The lines above and below the words. While Jarvis works, a mark runs along the top one. */
.rule {
  position: relative;
  height: 1px;
  margin-top: 4px;
  margin-bottom: 7px;
  background-color: rgba(64, 255, 94, 0.28);
}
.rule-lead { position: absolute; left: 0px; top: 0px; width: 18px; height: 1px; background-color: #40ff5e; }
.rule-foot { margin-top: 7px; margin-bottom: 3px; }
.scan {
  position: absolute;
  top: -1px;
  left: 0px;
  width: 56px;
  height: 3px;
  border-radius: 2px;
  background-color: #40ff5e;
  box-shadow: 0 0 8px rgba(64, 255, 94, 0.8);
  animation: sweep 1.1s ease-in-out infinite alternate;
}

/* The words: eight lines. */
.body {
  position: relative;
  height: 208px;
}
.lines {
  display: flex;
  flex-direction: column;
}
.lines-framed { padding: 24px 22px 0; }
.line {
  height: 26px;
  line-height: 26px;
  font-size: 18px;
  color: #40ff5e;
  white-space: nowrap;
  overflow: hidden;
}
.draft { color: rgba(64, 255, 94, 0.7); }

/* Listening, nothing heard yet: the ring, large, with waves going out. */
.orb {
  position: absolute;
  left: 164px;
  top: 44px;
  width: 120px;
  height: 120px;
}
.wave {
  position: absolute;
  left: 0px;
  top: 0px;
  width: 120px;
  height: 120px;
  box-sizing: border-box;
  border: 2px solid #40ff5e;
  border-radius: 60px;
  opacity: 0;
  animation: swell 2.2s ease-out infinite;
}
.wave-b { animation-delay: 1.1s; }
.core {
  position: absolute;
  left: 39px;
  top: 39px;
  width: 42px;
  height: 42px;
  box-sizing: border-box;
  border: 3px solid #40ff5e;
  border-radius: 21px;
  box-shadow: 0 0 12px rgba(64, 255, 94, 0.6);
}

/* Taking a photo: the corners of a viewfinder. */
.corner { position: absolute; width: 22px; height: 22px; }
.corner-tl { left: -6px; top: -2px; border-left: 2px solid #40ff5e; border-top: 2px solid #40ff5e; }
.corner-tr { right: -6px; top: -2px; border-right: 2px solid #40ff5e; border-top: 2px solid #40ff5e; }
.corner-bl { left: -6px; bottom: -2px; border-left: 2px solid #40ff5e; border-bottom: 2px solid #40ff5e; }
.corner-br { right: -6px; bottom: -2px; border-right: 2px solid #40ff5e; border-bottom: 2px solid #40ff5e; }

/* Footer: one mark per page, and what a tap or swipe does. */
.foot {
  display: flex;
  flex-direction: row;
  align-items: center;
  height: 22px;
}
.pip { width: 16px; height: 3px; margin-right: 5px; border-radius: 2px; background-color: rgba(64, 255, 94, 0.3); }
.pip-on { background-color: #40ff5e; }
.pip-none { width: 0px; height: 0px; }
.hint {
  line-height: 22px;
  font-size: 13px;
  color: rgba(64, 255, 94, 0.7);
}
</style>
