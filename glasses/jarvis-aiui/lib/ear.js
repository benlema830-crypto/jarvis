// "Keep listening": one recognition session left open while the app is open, waiting for the wake name
// ("Jarvis"). What follows the name is the request; it ends after a quiet moment, like a tapped one.
// Rokid's docs say start() must come from a user action, so the session is opened once (on opening the app or a
// tap) and then kept open across requests: while Jarvis is thinking or talking it is muted (what it hears is
// dropped, so Jarvis's own voice saying "Jarvis" doesn't wake it), never closed. If the glasses close it anyway
// and won't let it open again by itself, onEnd('tap') says a tap is needed.
import config from '../config.js';

const PAUSE_MS = 1200;      // quiet after speech that ends the request (as in listen.js)
const NOTHING_MS = 9000;    // woken, then nothing said
const LONGEST_MS = 60000;
const QUICK_MS = 3000;      // a session that ends sooner than this ended by itself straight away
const QUICK_LIMIT = 4;      // that many quick ends in a row: stop trying

function escape(word) {
  return word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// Words after the first wake name in `text`, or null when no name is in it. "Hey Jarvis, lights off" -> "lights off".
export function afterWake(text, names) {
  const list = (names && names.length ? names : ['jarvis']).map((name) => escape(String(name).toLowerCase()));
  const found = new RegExp('\\b(?:' + list.join('|') + ")(?:'s)?\\b", 'i').exec(String(text || ''));
  if (!found) return null;
  return text.slice(found.index + found[0].length).replace(/^[\s,.!?;:-]+/, '').trim();
}

export class Ear {
  // handlers: onWake(), onText(words so far), onDone(words; '' when nothing was said), onEnd(why: 'tap' | 'mic')
  constructor(handlers) {
    this.handlers = handlers;
    this.running = false;
    this.state = 'off';          // off | watching | hearing | muted
    this.names = ['jarvis'];
    this.recognition = null;
    this.timer = null;
    this.quick = 0;
    this.lang = (config && config.lang) || 'en-US';
  }

  get hearing() {
    return this.state === 'hearing';
  }

  // Open the session (call it from a tap or on opening). It starts watching for the name.
  start() {
    if (typeof SpeechRecognition === 'undefined') return this.end('mic');
    this.running = true;
    this.quick = 0;
    this.state = 'watching';
    return this.open();
  }

  // Close it for good (the app went away, keep-listening was turned off, or it timed out).
  stop() {
    this.running = false;
    this.state = 'off';
    this.quiet();
    const recognition = this.recognition;
    this.recognition = null;
    try {
      if (recognition) recognition.abort();
    } catch (error) {
      // already stopped
    }
  }

  // Back to waiting for the name (after an answer has been read out, a cancel, or nothing heard).
  listen() {
    if (!this.running) return;
    this.quiet();
    this.state = 'watching';
  }

  // Drop whatever is heard until listen() (while Jarvis thinks and talks).
  mute() {
    if (!this.running) return;
    this.quiet();
    this.state = 'muted';
  }

  // A tap while watching: as if the name had been said.
  wake() {
    if (!this.running) return;
    this.begin(false);
  }

  // A tap while hearing: send what was heard so far.
  send() {
    if (this.state === 'hearing') this.done();
  }

  // A swipe while hearing: drop it and go back to watching.
  cancel() {
    if (this.state === 'hearing') this.listen();
  }

  quiet() {
    if (this.timer != null) clearTimeout(this.timer);
    this.timer = null;
  }

  wait(ms) {
    this.quiet();
    this.timer = setTimeout(() => this.done(), ms);
  }

  begin(strip) {
    this.state = 'hearing';
    this.settled = '';
    this.current = '';
    this.strip = strip;          // the words now arriving still start with the name
    this.began = Date.now();
    this.wait(NOTHING_MS);
    this.handlers.onWake();
  }

  done() {
    if (this.state !== 'hearing') return;
    const words = this.current || '';
    this.state = 'muted';        // the page says when to listen again
    this.quiet();
    this.handlers.onDone(words);
  }

  end(why) {
    this.stop();
    this.handlers.onEnd(why);
  }

  heard(text, final) {
    if (this.state === 'watching') {
      const rest = afterWake(text, this.names);
      if (rest === null) return;
      this.begin(true);
    }
    if (this.state !== 'hearing') return;
    let piece = text;
    if (this.strip) {
      const rest = afterWake(text, this.names);
      if (rest !== null) piece = rest;
    }
    if (final) {
      this.settled = (this.settled + ' ' + piece).trim();
      this.strip = false;
      this.current = this.settled;
    } else {
      this.current = (this.settled + ' ' + piece).trim();
    }
    if (!this.current) return;
    this.handlers.onText(this.current);
    if (Date.now() - this.began > LONGEST_MS) return this.done();
    this.wait(final ? PAUSE_MS : PAUSE_MS + 2500);
  }

  open() {
    const recognition = new SpeechRecognition();
    this.recognition = recognition;
    const opened = Date.now();
    let problem = '';
    recognition.continuous = true;
    recognition.interimResults = true;
    if (this.lang) recognition.lang = this.lang;

    recognition.onresult = (event) => {
      if (recognition !== this.recognition || !this.running) return;
      const results = event && event.results;
      if (!results) return;
      for (let i = event.resultIndex || 0; i < results.length; i += 1) {
        const result = results[i];
        if (result && result[0]) this.heard(String(result[0].transcript || ''), Boolean(result.isFinal));
      }
    };

    recognition.onerror = (event) => {
      problem = String((event && event.error) || 'error');
    };

    recognition.onend = () => {
      if (recognition !== this.recognition || !this.running) return;
      if (problem === 'language-not-supported' && this.lang) {
        this.lang = '';
        return this.open();
      }
      if (problem === 'not-allowed' || problem === 'service-not-allowed') return this.end('mic');
      // It closed by itself. Something half heard is sent; then it is opened again, if the glasses allow it.
      if (this.state === 'hearing' && this.current) this.done();
      this.quick = Date.now() - opened < QUICK_MS ? this.quick + 1 : 0;
      if (this.quick >= QUICK_LIMIT) return this.end('tap');
      return this.open();
    };

    try {
      recognition.start();
    } catch (error) {
      return this.end('tap');
    }
    return undefined;
  }
}
