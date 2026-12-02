// Hears one request and hands back the words. Speech becomes text on the glasses (SpeechRecognition); no sound
// leaves them. The recogniser stops at the first pause, so it is started again while the wearer may only be
// drawing breath, and the pieces are joined. The request ends after a quiet moment, on a tap (stop: send what
// was heard) or a swipe (cancel: drop it).
import config from '../config.js';

const PAUSE_MS = 1200;      // quiet after speech that ends the request
const NOTHING_MS = 9000;    // nothing said at all
const LONGEST_MS = 60000;
const STUCK_MS = 1500;      // how long a stop may take before the request is ended without it

export class Listener {
  // handlers: onText(words so far), onDone(words; '' when nothing was said), onError(a plain sentence)
  constructor(handlers) {
    this.handlers = handlers;
    this.active = false;
    this.recognition = null;
    this.heard = '';
    this.timer = null;
    this.lang = (config && config.lang) || 'en-US';
  }

  start() {
    if (this.active) return;
    if (typeof SpeechRecognition === 'undefined') {
      this.handlers.onError("These glasses can't turn speech into words in this app.");
      return;
    }
    this.active = true;
    this.heard = '';
    this.began = Date.now();
    this.ending = false;
    this.empty = 0;
    this.segment();
    this.wait(NOTHING_MS);
  }

  // Tap: send what was heard so far.
  stop() {
    if (!this.active) return;
    this.close();
  }

  // Swipe, or the app went away: drop it.
  cancel() {
    if (!this.active) return;
    this.active = false;
    this.quiet();
    const recognition = this.recognition;
    this.recognition = null;
    try {
      if (recognition) recognition.abort();
    } catch (error) {
      // already stopped
    }
  }

  text(piece) {
    return (this.heard + ' ' + (piece || '')).replace(/\s+/g, ' ').trim();
  }

  // The glasses refuse clearTimeout(null) with an error, so only a timer that exists is cleared.
  quiet() {
    if (this.timer != null) clearTimeout(this.timer);
    this.timer = null;
  }

  wait(ms) {
    this.quiet();
    this.timer = setTimeout(() => this.close(), ms);
  }

  // End the request: ask the recogniser for its last words, and don't wait for them for ever.
  close() {
    if (!this.active || this.ending) return;
    this.ending = true;
    this.quiet();
    this.timer = setTimeout(() => this.finish(this.current), STUCK_MS);
    try {
      this.recognition.stop();
    } catch (error) {
      this.finish(this.current);
    }
  }

  finish(piece) {
    if (!this.active) return;
    const words = this.text(piece);
    this.active = false;
    this.quiet();
    this.recognition = null;
    this.handlers.onDone(words);
  }

  fail(sentence) {
    if (!this.active) return;
    this.active = false;
    this.quiet();
    this.recognition = null;
    this.handlers.onError(sentence);
  }

  segment() {
    const recognition = new SpeechRecognition();
    this.recognition = recognition;
    this.current = '';
    const opened = Date.now();
    let settled = '';
    let problem = '';
    recognition.interimResults = true;
    recognition.continuous = false;
    if (this.lang) recognition.lang = this.lang;

    recognition.onresult = (event) => {
      if (recognition !== this.recognition || !this.active) return;
      const result = event && event.results ? event.results[event.resultIndex || 0] : null;
      const words = result && result[0] ? String(result[0].transcript || '') : '';
      if (result && result.isFinal) {
        settled = (settled + ' ' + words).trim();
        this.current = settled;
      } else {
        this.current = (settled + ' ' + words).trim();
      }
      if (this.current && !this.ending) this.wait(PAUSE_MS + 2500);  // still talking: the pause is timed from the end
      this.handlers.onText(this.text(this.current));
    };

    recognition.onerror = (event) => {
      problem = String((event && event.error) || 'error');
    };

    recognition.onend = () => {
      if (recognition !== this.recognition || !this.active) return;
      if (problem === 'language-not-supported' && this.lang) {
        this.lang = '';        // fall back to whatever the glasses listen for by default
        return this.segment();
      }
      if (problem === 'not-allowed' || problem === 'service-not-allowed') {
        return this.fail('The microphone is not allowed for this app. Allow it on the glasses, then tap.');
      }
      const piece = this.current;
      if (this.ending || Date.now() - this.began > LONGEST_MS) return this.finish(piece);
      if (problem && problem !== 'no-speech' && problem !== 'aborted' && !piece && !this.heard) {
        return this.fail("The glasses couldn't listen (" + problem + '). Tap to try again.');
      }
      if (!piece) {
        // A stretch with no words: after speech that is the end of the request; before any, keep waiting.
        if (this.heard) return this.finish('');
        this.empty = Date.now() - opened < 300 ? this.empty + 1 : 0;
        if (this.empty > 4) return this.fail("The glasses stopped listening straight away. Tap to try again.");
        return this.segment();
      }
      this.heard = this.text(piece);
      this.segment();          // they may only have paused
      this.wait(PAUSE_MS);
    };

    try {
      recognition.start();
    } catch (error) {
      this.fail("The glasses couldn't start listening. Tap to try again.");
    }
  }
}
