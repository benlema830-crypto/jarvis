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
// The whole app is this one page. It opens with a short sweep of lines. Tap the temple: talk. Tap again (or pause): send. Swipe: turn the page of a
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
const BOOT_MS = 1800;       // the starting-up sweep, once, when the app opens (its timing is in the styles)
const ORB_LINES = 3;        // while working, the large ring shows under the wearer's words if they are this few lines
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
    hear: false,            // listening with nothing heard yet: the large ring in the middle, with waves
    work: false,            // working: the large ring lower down, turning fast
    talking: false,         // reading the answer out: bars beside the name
    cascade: 'x',           // 'a' or 'b': what Jarvis says comes in line after line (the letter changes each
                            // time, which is what starts it again); 'x': the words just show
    boot: true,             // the starting-up sweep covers the display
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
    this.flip = 'b';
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
      // The starting-up sweep plays over the app, which is already listening underneath.
      this.bootTimer = setTimeout(() => this.booted(), BOOT_MS);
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

  // Take the starting-up layer away (it has faded by now; this also ends it early if the app is put away).
  booted() {
    if (this.bootTimer != null) clearTimeout(this.bootTimer);
    this.bootTimer = null;
    if (this.bootDone) return;
    this.bootDone = true;
    this.setData({ boot: false });
  },

  quiet() {
    this.visible = false;
    this.booted();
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
    this.setData(Object.assign({ status, hint: hint == null ? this.idleHint() : hint },
      this.face(page ? page.length : 0),
      lines(page), pips(0, 0)));
  },

  render() {
    this.look = 'answer';
    this.setData(Object.assign({ status: TITLE, hint: this.idleHint() }, this.face(this.pages[this.at].length),
      lines(this.pages[this.at]), pips(this.pages.length, this.at)));
  },

  // How the screen is dressed for what is going on. Nothing moves while it only waits: the ring turns while it
  // works and beats while it listens or talks, and stands still the rest of the time, to spare the battery.
  // `count`: how many lines of words there are.
  face(count) {
    const look = this.look;
    const own = look === 'listen' || look === 'think' || look === 'look';   // the wearer's own words
    this.ring = this.ringNow();
    if (!own) this.flip = this.flip === 'a' ? 'b' : 'a';
    return {
      state: look === 'listen' ? 'Listening' : look === 'think' ? 'Thinking' : look === 'look' ? 'Looking' : '',
      ring: this.ring,
      talking: this.ring === 'talk',
      text: own ? 'draft' : 'said',
      cascade: own ? 'x' : this.flip,
      hear: look === 'listen' && !count,
      work: look === 'think' && count <= ORB_LINES,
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
    this.setData({ ring, talking: ring === 'talk' });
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
      <view ink:if="{{talking}}" class="voice">
        <view class="vb vb-a"></view>
        <view class="vb vb-b"></view>
        <view class="vb vb-c"></view>
        <view class="vb vb-d"></view>
        <view class="vb vb-e"></view>
      </view>
      <view class="gap"></view>
      <text class="clock">{{clock}}</text>
    </view>
    <view class="rule">
      <view class="edge edge-l"></view>
      <view class="edge edge-r"></view>
      <view class="cap cap-l"></view>
      <view class="cap cap-r"></view>
      <view ink:if="{{scan}}" class="scan"></view>
    </view>
    <view class="body">
      <view ink:if="{{hear}}" class="orb orb-hear">
        <view class="wave wave-a"></view>
        <view class="wave wave-b"></view>
        <view class="halo halo-slow"></view>
        <view class="arcs arcs-slow"></view>
        <view class="arc arc-slow"></view>
        <view class="core"><view class="seed"></view></view>
      </view>
      <view ink:if="{{work}}" class="orb orb-work">
        <view class="halo halo-fast"></view>
        <view class="arcs arcs-fast"></view>
        <view class="arc arc-fast"></view>
        <view class="core"></view>
      </view>
      <view ink:if="{{frame}}" class="corner corner-tl"></view>
      <view ink:if="{{frame}}" class="corner corner-tr"></view>
      <view ink:if="{{frame}}" class="corner corner-bl"></view>
      <view ink:if="{{frame}}" class="corner corner-br"></view>
      <view class="lines lines-{{fit}}">
        <text class="line {{text}} in0-{{cascade}}">{{l0}}</text>
        <text class="line {{text}} in1-{{cascade}}">{{l1}}</text>
        <text class="line {{text}} in2-{{cascade}}">{{l2}}</text>
        <text class="line {{text}} in3-{{cascade}}">{{l3}}</text>
        <text class="line {{text}} in4-{{cascade}}">{{l4}}</text>
        <text class="line {{text}} in5-{{cascade}}">{{l5}}</text>
        <text class="line {{text}} in6-{{cascade}}">{{l6}}</text>
        <text class="line {{text}} in7-{{cascade}}">{{l7}}</text>
      </view>
    </view>
    <view class="rule rule-foot">
      <view class="edge edge-l"></view>
      <view class="edge edge-r"></view>
      <view class="cap cap-l cap-up"></view>
      <view class="cap cap-r cap-up"></view>
    </view>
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
    <view ink:if="{{boot}}" class="boot">
      <view class="st sa0"></view>
      <view class="st sa1"></view>
      <view class="st sa2"></view>
      <view class="st sa3"></view>
      <view class="st sa4"></view>
      <view class="st sa5"></view>
      <view class="st sa6"></view>
      <view class="st sa7"></view>
      <view class="st sa8"></view>
      <view class="st sa9"></view>
      <view class="st sa10"></view>
      <view class="st sa11"></view>
      <view class="st sa12"></view>
      <view class="st sa13"></view>
      <view class="st sv0"></view>
      <view class="st sv1"></view>
      <view class="st sv2"></view>
      <view class="st sv3"></view>
      <view class="st sv4"></view>
      <view class="st sv5"></view>
      <view class="wipe"></view>
      <view class="mark">
        <view class="mark-halo"></view>
        <view class="mark-arcs"></view>
        <view class="mark-core"></view>
      </view>
      <view class="mark-row"><text class="mark-name">J A R V I S</text></view>
      <view class="mark-line mark-line-l"></view>
      <view class="mark-line mark-line-r"></view>
    </view>
  </view>
</page>

<style>
/* A green display 480 wide. Black is see-through on the glasses, so everything is green on nothing, and
   brightness is the only colour there is: full for what Jarvis says, less for everything around it.
   Tried in Rokid's own runtime (0.21.1). It draws: borders, round corners, see-through greens, glow on boxes,
   turning and scaling, and keyframes on left, top, width, height and opacity. It does not draw: glow on letters,
   gradients, letter spacing, translate, scaleX, or anything that begins off the display or with no size (it is
   never started; a piece that must come in from outside begins a few pixels inside the edge, unseen). */
@keyframes turn { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
@keyframes back { from { transform: rotate(360deg); } to { transform: rotate(0deg); } }
@keyframes beat { 0% { opacity: 1; } 50% { opacity: 0.25; } 100% { opacity: 1; } }
@keyframes sweep { from { left: 0px; } to { left: 408px; } }
@keyframes swell { 0% { transform: scale(0.35); opacity: 0.9; } 100% { transform: scale(1); opacity: 0; } }
@keyframes talk { 0% { height: 3px; } 50% { height: 14px; } 100% { height: 3px; } }
@keyframes rise-a { from { opacity: 0; } to { opacity: 1; } }
@keyframes rise-b { from { opacity: 0; } to { opacity: 1; } }
/* starting up */
@keyframes sa0 { 0% { left: -186px; opacity: 0; } 8% { opacity: 1; } 100% { left: 480px; opacity: 1; } }
@keyframes sa1 { 0% { left: 476px; opacity: 0; } 8% { opacity: 1; } 100% { left: -90px; opacity: 1; } }
@keyframes sa2 { 0% { left: -276px; opacity: 0; } 8% { opacity: 0.6; } 100% { left: 480px; opacity: 0.6; } }
@keyframes sa3 { 0% { left: -56px; opacity: 0; } 8% { opacity: 1; } 100% { left: 480px; opacity: 1; } }
@keyframes sa4 { 0% { left: 476px; opacity: 0; } 8% { opacity: 0.6; } 100% { left: -150px; opacity: 0.6; } }
@keyframes sa5 { 0% { left: -56px; opacity: 0; } 8% { opacity: 1; } 100% { left: 480px; opacity: 1; } }
@keyframes sa6 { 0% { left: 476px; opacity: 0; } 8% { opacity: 1; } 100% { left: -320px; opacity: 1; } }
@keyframes sa7 { 0% { left: -106px; opacity: 0; } 8% { opacity: 1; } 100% { left: 480px; opacity: 1; } }
@keyframes sa8 { 0% { left: -226px; opacity: 0; } 8% { opacity: 0.6; } 100% { left: 480px; opacity: 0.6; } }
@keyframes sa9 { 0% { left: 476px; opacity: 0; } 8% { opacity: 0.6; } 100% { left: -220px; opacity: 0.6; } }
@keyframes sa10 { 0% { left: -76px; opacity: 0; } 8% { opacity: 1; } 100% { left: 480px; opacity: 1; } }
@keyframes sa11 { 0% { left: 476px; opacity: 0; } 8% { opacity: 1; } 100% { left: -170px; opacity: 1; } }
@keyframes sa12 { 0% { left: 476px; opacity: 0; } 8% { opacity: 1; } 100% { left: -260px; opacity: 1; } }
@keyframes sa13 { 0% { left: -146px; opacity: 0; } 8% { opacity: 1; } 100% { left: 480px; opacity: 1; } }
@keyframes sv0 { 0% { top: -126px; opacity: 0; } 8% { opacity: 1; } 100% { top: 352px; opacity: 1; } }
@keyframes sv1 { 0% { top: 348px; opacity: 0; } 8% { opacity: 0.6; } 100% { top: -70px; opacity: 0.6; } }
@keyframes sv2 { 0% { top: -106px; opacity: 0; } 8% { opacity: 0.6; } 100% { top: 352px; opacity: 0.6; } }
@keyframes sv3 { 0% { top: -166px; opacity: 0; } 8% { opacity: 1; } 100% { top: 352px; opacity: 1; } }
@keyframes sv4 { 0% { top: 348px; opacity: 0; } 8% { opacity: 0.6; } 100% { top: -90px; opacity: 0.6; } }
@keyframes sv5 { 0% { top: -116px; opacity: 0; } 8% { opacity: 1; } 100% { top: 352px; opacity: 1; } }
@keyframes wipe { 0% { left: 0px; opacity: 0; } 8% { opacity: 1; } 100% { left: 560px; opacity: 1; } }
@keyframes arrive { 0% { transform: scale(0.3); opacity: 0; } 100% { transform: scale(1); opacity: 1; } }
@keyframes appear { from { opacity: 0; } to { opacity: 1; } }
@keyframes reach { 0% { width: 4px; opacity: 0; } 10% { opacity: 1; } 100% { width: 150px; opacity: 1; } }
@keyframes leave { from { opacity: 1; } to { opacity: 0; } }

.screen {
  position: relative;
  display: flex;
  flex-direction: column;
  width: 100%;
  padding: 8px 8px 0;
  box-sizing: border-box;
  background-color: #000000;
}

/* Header: the ring, the name, what it is doing, the time. */
.head {
  display: flex;
  flex-direction: row;
  align-items: center;
  height: 26px;
  padding: 0 8px;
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

/* While he reads the answer out: five bars beside the name. */
.voice {
  display: flex;
  flex-direction: row;
  align-items: center;
  height: 26px;
  margin-left: 10px;
}
.vb { width: 2px; height: 3px; margin-right: 3px; border-radius: 1px; background-color: #40ff5e; animation: talk 0.9s ease-in-out infinite; }
.vb-b { animation-delay: 0.15s; animation-duration: 0.7s; }
.vb-c { animation-delay: 0.3s; }
.vb-d { animation-delay: 0.1s; animation-duration: 0.6s; }
.vb-e { animation-delay: 0.45s; animation-duration: 0.8s; }

/* The lines above and below the words. Their ends are bright and turn in, so the two make a frame.
   While Jarvis works, a mark runs along the top one. */
.rule {
  position: relative;
  height: 1px;
  margin-top: 4px;
  margin-bottom: 7px;
  background-color: rgba(64, 255, 94, 0.28);
}
.rule-foot { margin-top: 7px; margin-bottom: 3px; }
.edge { position: absolute; top: 0px; width: 26px; height: 1px; background-color: #40ff5e; }
.edge-l { left: 0px; }
.edge-r { right: 0px; }
.cap { position: absolute; top: 0px; width: 1px; height: 7px; background-color: #40ff5e; }
.cap-l { left: 0px; }
.cap-r { right: 0px; }
.cap-up { top: -6px; }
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

/* The words: eight lines. An answer comes in line after line. */
.body {
  position: relative;
  height: 208px;
  padding: 0 8px;
}
.lines {
  display: flex;
  flex-direction: column;
}
.lines-framed { padding: 30px 28px 0; }
.line {
  height: 26px;
  line-height: 26px;
  font-size: 18px;
  color: #40ff5e;
  white-space: nowrap;
  overflow: hidden;
}
.draft { color: rgba(64, 255, 94, 0.7); }
.in0-a { animation: rise-a 0.3s ease-out 0s both; }
.in1-a { animation: rise-a 0.3s ease-out 0.05s both; }
.in2-a { animation: rise-a 0.3s ease-out 0.1s both; }
.in3-a { animation: rise-a 0.3s ease-out 0.15s both; }
.in4-a { animation: rise-a 0.3s ease-out 0.2s both; }
.in5-a { animation: rise-a 0.3s ease-out 0.25s both; }
.in6-a { animation: rise-a 0.3s ease-out 0.3s both; }
.in7-a { animation: rise-a 0.3s ease-out 0.35s both; }
.in0-b { animation: rise-b 0.3s ease-out 0s both; }
.in1-b { animation: rise-b 0.3s ease-out 0.05s both; }
.in2-b { animation: rise-b 0.3s ease-out 0.1s both; }
.in3-b { animation: rise-b 0.3s ease-out 0.15s both; }
.in4-b { animation: rise-b 0.3s ease-out 0.2s both; }
.in5-b { animation: rise-b 0.3s ease-out 0.25s both; }
.in6-b { animation: rise-b 0.3s ease-out 0.3s both; }
.in7-b { animation: rise-b 0.3s ease-out 0.35s both; }

/* The large ring: rings inside rings, each turning its own way. In the middle while it listens, with waves
   going out; lower down, and faster, while Jarvis works. */
.orb { position: absolute; width: 120px; height: 120px; }
.orb-hear { left: 172px; top: 44px; }
.orb-work { left: 172px; top: 84px; }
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
.halo {
  position: absolute;
  left: 4px;
  top: 4px;
  width: 112px;
  height: 112px;
  box-sizing: border-box;
  border: 1px dashed rgba(64, 255, 94, 0.55);
  border-radius: 56px;
}
.halo-slow { animation: turn 14s linear infinite; }
.halo-fast { animation: turn 5s linear infinite; }
.arcs {
  position: absolute;
  left: 16px;
  top: 16px;
  width: 88px;
  height: 88px;
  box-sizing: border-box;
  border: 2px solid transparent;
  border-top-color: #40ff5e;
  border-bottom-color: #40ff5e;
  border-radius: 44px;
}
.arcs-slow { animation: back 5s linear infinite; }
.arcs-fast { animation: back 1.6s linear infinite; }
.arc {
  position: absolute;
  left: 28px;
  top: 28px;
  width: 64px;
  height: 64px;
  box-sizing: border-box;
  border: 3px solid rgba(64, 255, 94, 0.18);
  border-right-color: #40ff5e;
  border-radius: 32px;
}
.arc-slow { animation: turn 3s linear infinite; }
.arc-fast { animation: turn 0.9s linear infinite; }
.core {
  position: absolute;
  left: 42px;
  top: 42px;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  box-sizing: border-box;
  border: 2px solid #40ff5e;
  border-radius: 18px;
  box-shadow: 0 0 12px rgba(64, 255, 94, 0.6);
}
.seed { width: 10px; height: 10px; border-radius: 5px; background-color: #40ff5e; animation: beat 1s ease-in-out infinite; }

/* Taking a photo: the corners of a viewfinder. */
.corner { position: absolute; width: 22px; height: 22px; }
.corner-tl { left: 12px; top: 6px; border-left: 2px solid #40ff5e; border-top: 2px solid #40ff5e; }
.corner-tr { right: 12px; top: 6px; border-right: 2px solid #40ff5e; border-top: 2px solid #40ff5e; }
.corner-bl { left: 12px; bottom: 6px; border-left: 2px solid #40ff5e; border-bottom: 2px solid #40ff5e; }
.corner-br { right: 12px; bottom: 6px; border-right: 2px solid #40ff5e; border-bottom: 2px solid #40ff5e; }

/* Footer: one mark per page, and what a tap or swipe does. */
.foot {
  display: flex;
  flex-direction: row;
  align-items: center;
  height: 22px;
  padding: 0 8px;
}
.pip { width: 16px; height: 3px; margin-right: 5px; border-radius: 2px; background-color: rgba(64, 255, 94, 0.3); }
.pip-on { background-color: #40ff5e; box-shadow: 0 0 6px rgba(64, 255, 94, 0.7); }
.pip-none { width: 0px; height: 0px; }
.hint {
  line-height: 22px;
  font-size: 13px;
  color: rgba(64, 255, 94, 0.7);
}

/* Starting up, once, when the app opens: lines race across the whole display, a bright bar wipes over it, the
   ring and the name arrive, and it clears to show the app, which has been listening all along. Every piece
   is unseen before its run and off the display after it, so if nothing here moved on the real glasses the worst
   is a blank moment: the app takes this layer away itself after BOOT_MS. The lines are made by a script (each
   needs its own keyframes, because one that began off the display would never start): to change them, change
   the numbers here by hand, keeping each start at 4 minus its length. */
.boot {
  position: absolute;
  left: 0px;
  top: 0px;
  width: 480px;
  height: 352px;
  background-color: #000000;
  animation: leave 0.3s ease-in 1.45s both;
}
.st { position: absolute; left: 0px; top: 0px; opacity: 0; background-color: #40ff5e; }
.sa0 { top: 14px; width: 190px; height: 2px; animation: sa0 0.5s linear 0s both; }
.sa1 { top: 37px; width: 90px; height: 1px; animation: sa1 0.6s linear 0.08s both; }
.sa2 { top: 63px; width: 280px; height: 1px; animation: sa2 0.45s linear 0.18s both; }
.sa3 { top: 88px; width: 60px; height: 3px; animation: sa3 0.65s linear 0.04s both; }
.sa4 { top: 112px; width: 150px; height: 1px; animation: sa4 0.5s linear 0.4s both; }
.sa5 { top: 139px; width: 60px; height: 2px; animation: sa5 0.4s linear 0.5s both; }
.sa6 { top: 163px; width: 320px; height: 2px; box-shadow: 0 0 8px rgba(64, 255, 94, 0.8); animation: sa6 0.5s linear 0.22s both; }
.sa7 { top: 186px; width: 110px; height: 1px; animation: sa7 0.55s linear 0.3s both; }
.sa8 { top: 209px; width: 230px; height: 1px; animation: sa8 0.42s linear 0.56s both; }
.sa9 { top: 233px; width: 220px; height: 2px; animation: sa9 0.48s linear 0.12s both; }
.sa10 { top: 258px; width: 80px; height: 1px; animation: sa10 0.6s linear 0.36s both; }
.sa11 { top: 282px; width: 170px; height: 3px; animation: sa11 0.45s linear 0.48s both; }
.sa12 { top: 305px; width: 260px; height: 1px; animation: sa12 0.5s linear 0.26s both; }
.sa13 { top: 331px; width: 150px; height: 2px; animation: sa13 0.5s linear 0.42s both; }
.sv0 { left: 38px; width: 1px; height: 130px; animation: sv0 0.55s linear 0.1s both; }
.sv1 { left: 117px; width: 2px; height: 70px; animation: sv1 0.5s linear 0.24s both; }
.sv2 { left: 201px; width: 1px; height: 110px; animation: sv2 0.45s linear 0.44s both; }
.sv3 { left: 263px; width: 1px; height: 170px; animation: sv3 0.5s linear 0.02s both; }
.sv4 { left: 352px; width: 1px; height: 90px; animation: sv4 0.6s linear 0.34s both; }
.sv5 { left: 431px; width: 2px; height: 120px; animation: sv5 0.5s linear 0.2s both; }
.wipe {
  position: absolute;
  left: 0px;
  top: 0px;
  width: 3px;
  height: 352px;
  opacity: 0;
  background-color: #40ff5e;
  box-shadow: 0 0 16px rgba(64, 255, 94, 0.9);
  animation: wipe 0.5s ease-in-out 0.5s both;
}
.mark {
  position: absolute;
  left: 195px;
  top: 92px;
  width: 90px;
  height: 90px;
  opacity: 0;
  animation: arrive 0.4s ease-out 0.75s both;
}
.mark-halo {
  position: absolute;
  left: 0px;
  top: 0px;
  width: 90px;
  height: 90px;
  box-sizing: border-box;
  border: 1px dashed rgba(64, 255, 94, 0.6);
  border-radius: 45px;
  animation: turn 6s linear infinite;
}
.mark-arcs {
  position: absolute;
  left: 10px;
  top: 10px;
  width: 70px;
  height: 70px;
  box-sizing: border-box;
  border: 2px solid transparent;
  border-top-color: #40ff5e;
  border-bottom-color: #40ff5e;
  border-radius: 35px;
  animation: back 1.4s linear infinite;
}
.mark-core {
  position: absolute;
  left: 27px;
  top: 27px;
  width: 36px;
  height: 36px;
  box-sizing: border-box;
  border: 3px solid #40ff5e;
  border-radius: 18px;
  box-shadow: 0 0 14px rgba(64, 255, 94, 0.7);
}
.mark-row {
  position: absolute;
  left: 0px;
  top: 198px;
  display: flex;
  flex-direction: row;
  justify-content: center;
  width: 480px;
  height: 36px;
  opacity: 0;
  animation: appear 0.3s ease-out 0.95s both;
}
.mark-name {
  line-height: 36px;
  font-size: 26px;
  font-weight: 700;
  color: #40ff5e;
}
.mark-line { position: absolute; top: 246px; width: 150px; height: 1px; opacity: 0; background-color: #40ff5e; animation: reach 0.35s ease-out 1s both; }
.mark-line-l { right: 244px; }
.mark-line-r { left: 244px; }
</style>
