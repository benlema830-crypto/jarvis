// Reads an answer aloud. First choice: Jarvis's own phone voice, made on the PC and played here as an Ogg file.
// If that can't be fetched or played, the glasses' built-in voice reads the same words. stop() silences either.
// `ended` (optional) is called once when the reading finishes by itself; not after stop(). Where the glasses
// can't tell (plain speak() without an end event), it is never called: the page has its own fallback timer.

export class Speaker {
  constructor() {
    this.turn = 0;
    this.player = null;
    this.task = null;
  }

  stop() {
    this.turn += 1;
    const player = this.player;
    const task = this.task;
    this.player = null;
    this.task = null;
    try {
      if (task) task.abort();
    } catch (error) {
      // already finished
    }
    try {
      if (player) {
        player.stop();
        player.destroy();
      }
    } catch (error) {
      // already gone
    }
  }

  // item: {say, voice, tts} from the PC. fetchVoice(path) -> the bytes of the Ogg file.
  async say(item, fetchVoice, ended) {
    this.stop();
    const turn = this.turn;
    let called = false;
    let mine = turn;             // moves on when the voice file fails over to the built-in voice
    const finished = () => {
      if (called || mine !== this.turn) return;
      called = true;
      if (ended) ended();
    };
    if (!item || !item.say) return finished();
    if (item.voice && fetchVoice && typeof AudioPlayer !== 'undefined') {
      try {
        const bytes = await fetchVoice(item.voice);
        if (turn !== this.turn) return;      // stopped, or a newer answer, while it was fetched
        const player = new AudioPlayer();
        this.player = player;
        player.onError(() => {
          if (turn !== this.turn) return;
          this.stop();
          mine = this.turn;
          this.builtin(item, this.turn, finished);
        });
        if (typeof player.onEnded === 'function') player.onEnded(finished);
        player.setBuffer(new Uint8Array(bytes), 'ogg');
        player.play();
        return;
      } catch (error) {
        if (turn !== this.turn) return;
      }
    }
    return this.builtin(item, turn, finished);
  }

  async builtin(item, turn, finished) {
    if (typeof speechSynthesis === 'undefined' || typeof SpeechSynthesisUtterance === 'undefined') return finished();
    const words = new SpeechSynthesisUtterance(item.say);
    words.onend = finished;
    if (item.tts) words.voice = item.tts;    // the default voice on the glasses is a Mandarin one
    // A task with its own player can be stopped; plain speak() cannot, so it is the last resort.
    if (typeof speechSynthesis.synthesize === 'function' && typeof SpeechAudioPlayer !== 'undefined') {
      try {
        const task = await speechSynthesis.synthesize(words);
        if (turn !== this.turn) {
          task.abort();
          return;
        }
        this.task = task;
        this.player = new SpeechAudioPlayer(task);
        if (typeof this.player.onEnded === 'function') this.player.onEnded(finished);
        this.player.play();
        return;
      } catch (error) {
        if (turn !== this.turn) return;
      }
    }
    try {
      speechSynthesis.speak(words, 'immediate');
    } catch (error) {
      finished();   // no voice: the answer is still on the display
    }
  }
}
