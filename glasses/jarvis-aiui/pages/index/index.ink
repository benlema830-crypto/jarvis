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
import { ask, sendPhoto, feed, voiceBytes, explain } from '../../lib/jarvis.js';
import { Listener } from '../../lib/listen.js';
import { Speaker } from '../../lib/speak.js';

const LINES = 8;            // text lines on the page (the PC sends at most this many per page)
const COLS = 38;            // letters per line for the app's own messages; answers arrive already cut
const FEED_MS = 8000;       // how often to look for late answers while the app is open and in use
const FEED_IDLE_MS = 30000; // and after five quiet minutes
const TITLE = 'JARVIS';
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
    this.listener = new Listener({
      onText: (words) => {
        if (this.mode === 'listening') this.paint('Listening', wrap(words, COLS).slice(-LINES), 'Tap to send');
      },
      onDone: (words) => {
        if (this.mode !== 'listening') return;
        if (!words) {
          this.mode = 'idle';
          this.paint(TITLE, ["I didn't catch that."], 'Tap to talk');
          return;
        }
        this.send(words);
      },
      onError: (sentence) => {
        this.mode = 'idle';
        this.paint(TITLE, wrap(sentence, COLS), 'Tap to talk');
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
    this.speaker.stop();
    if (this.mode === 'listening') {
      this.listener.cancel();
      this.mode = 'idle';
      this.paint(TITLE, [], 'Tap to talk');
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
      if (this.mode === 'listening') return this.listener.stop();
      if (this.mode === 'waiting') return undefined;
      return this.listen();
    }
    if (this.mode === 'listening') {
      this.listener.cancel();
      this.mode = 'idle';
      this.paint(TITLE, ['Cancelled.'], 'Tap to talk');
      return undefined;
    }
    if (this.mode !== 'idle' || this.pages.length < 2) return undefined;
    this.at = Math.min(this.pages.length - 1, Math.max(0, this.at + (kind === 'next' ? 1 : -1)));
    this.speaker.stop();   // reading on: the voice would be a page behind
    this.render();
    return undefined;
  },

  paint(status, page, hint) {
    this.pages = [];
    this.at = 0;
    this.setData(Object.assign({ status, hint: hint || '' }, lines(page)));
  },

  render() {
    const count = this.pages.length;
    const hint = count > 1 ? (this.at + 1) + '/' + count + '  swipe for more' : 'Tap to talk';
    this.setData(Object.assign({ status: TITLE, hint }, lines(this.pages[this.at])));
  },

  listen() {
    this.speaker.stop();
    this.mode = 'listening';
    this.paint('Listening', [], 'Tap to send, swipe to cancel');
    this.listener.start();
  },

  async send(words, camera) {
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
    }
  },

  // Show an answer from the PC ({pages, say, voice, tts, last}) and read it aloud.
  present(answer) {
    if (typeof answer.last === 'number') this.last = Math.max(this.last, answer.last);
    this.pages = Array.isArray(answer.pages) && answer.pages.length ? answer.pages : [wrap(answer.reply, COLS)];
    this.at = 0;
    this.active = Date.now();
    this.render();
    if (this.visible) this.speaker.say(answer, voiceBytes);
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
