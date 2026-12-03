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
  data: Object.assign({ status: TITLE, hint: 'Tap to talk' }, lines([])),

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
        this.paint(TITLE, wrap(sentence, COLS), null);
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
          this.paint(TITLE, wrap('The microphone is not allowed for this app. Allow it on the glasses, then tap.', COLS), null);
        } else if (cut) {
          this.paint(TITLE, wrap("The glasses couldn't listen. Tap to try again.", COLS), null);
        } else if (this.mode === 'idle') {
          this.setData({ hint: this.idleHint() });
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

  quiet() {
    this.visible = false;
    this.still();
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

  // `hint` null: the usual one for the screen (page count, or how to talk).
  paint(status, page, hint) {
    this.pages = [];
    this.at = 0;
    this.setData(Object.assign({ status, hint: hint == null ? this.idleHint() : hint }, lines(page)));
  },

  render() {
    this.setData(Object.assign({ status: TITLE, hint: this.idleHint() }, lines(this.pages[this.at])));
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
    this.setData({ hint: this.idleHint() });
  },

  // After some quiet minutes keep listening closes, to spare the battery. A tap opens it again.
  nap() {
    this.unnap();
    this.napTimer = setTimeout(() => {
      this.napTimer = null;
      if (this.mode !== 'idle' || !this.ear.running) return;
      this.ear.stop();
      this.setData({ hint: this.idleHint() });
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
        this.setData({ hint: this.idleHint() });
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
    this.speaking = false;
  },

  // Read an answer out. Keep listening hears nothing meanwhile, so Jarvis's own voice can't wake it.
  speak(answer) {
    this.hush();
    this.ear.mute();
    this.speaking = true;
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
      this.paint(TITLE, wrap(explain(error), COLS).slice(0, LINES), 'Tap to try again');
      this.arm();
    }
  },

  // Show an answer from the PC ({pages, say, voice, tts, last}) and read it aloud.
  present(answer) {
    if (typeof answer.last === 'number') this.last = Math.max(this.last, answer.last);
    this.pages = Array.isArray(answer.pages) && answer.pages.length ? answer.pages : [wrap(answer.reply, COLS)];
    this.at = 0;
    this.active = Date.now();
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
    <text class="status">{{status}}</text>
    <view class="lines">
      <text class="line">{{l0}}</text>
      <text class="line">{{l1}}</text>
      <text class="line">{{l2}}</text>
      <text class="line">{{l3}}</text>
      <text class="line">{{l4}}</text>
      <text class="line">{{l5}}</text>
      <text class="line">{{l6}}</text>
      <text class="line">{{l7}}</text>
    </view>
    <text class="hint">{{hint}}</text>
  </view>
</page>

<style>
/* A green display about 480 wide. Black is see-through on the glasses, so everything is green on nothing. */
.screen {
  display: flex;
  flex-direction: column;
  width: 100%;
  padding: 6px 16px;
  box-sizing: border-box;
  background-color: #000000;
}
.status {
  height: 22px;
  line-height: 22px;
  font-size: 13px;
  font-weight: 600;
  color: rgba(64, 255, 94, 0.6);
}
.lines {
  display: flex;
  flex-direction: column;
}
.line {
  height: 26px;
  line-height: 26px;
  font-size: 18px;
  color: #40ff5e;
  white-space: nowrap;
  overflow: hidden;
}
.hint {
  height: 20px;
  line-height: 20px;
  font-size: 13px;
  color: rgba(64, 255, 94, 0.6);
}
</style>
