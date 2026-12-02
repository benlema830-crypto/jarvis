// Talks to JARVIS on the home PC (phone_bridge.py, the /glasses routes).
// With the glasses' own Wi-Fi off, every request rides through the Hi Rokid app on the phone, and Tailscale on
// the phone carries it home. Nothing here decides how an answer looks: the PC sends it already cut into pages.
import config from '../config.js';

const ASK_MS = 90000;   // the PC answers "still working" well before this
const SMALL_MS = 15000;

function ready() {
  return Boolean(config && config.origin && config.key);
}

async function call(path, options, timeout) {
  if (!ready()) throw new Error('setup');
  let response;
  try {
    response = await fetch(config.origin.replace(/\/+$/, '') + path, Object.assign({ timeout }, options, {
      headers: Object.assign({ Authorization: 'Bearer ' + config.key }, options.headers || {}),
    }));
  } catch (error) {
    throw new Error('offline');
  }
  if (response.status === 401) throw new Error('key');
  return response;
}

async function answer(response) {
  let body = null;
  try {
    body = await response.json();
  } catch (error) {
    body = null;
  }
  if (!response.ok) {
    // The PC says what was wrong in plain words ("Jarvis couldn't read that picture.")
    throw new Error(body && body.reply ? 'said:' + body.reply : 'status:' + response.status);
  }
  if (!body) throw new Error('status:' + response.status);
  return body;
}

// One spoken request. `camera` false tells the PC the glasses can't take a picture, so it answers the words alone.
export async function ask(text, camera) {
  const response = await call('/glasses', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(camera === false ? { text, camera: false } : { text }),
  }, ASK_MS);
  return answer(response);
}

// The picture the glasses just took, with the words that asked for it.
export async function sendPhoto(data, mimeType, text) {
  const response = await call('/glasses/photo', {
    method: 'POST',
    headers: { 'Content-Type': mimeType || 'image/webp', 'X-Jarvis-Text': encodeURIComponent(text || '') },
    body: data,
  }, ASK_MS);
  return answer(response);
}

// Answers that came after the glasses stopped waiting, and the open yes/no question.
export async function feed(after) {
  const response = await call('/glasses/feed?after=' + after, { method: 'GET' }, SMALL_MS);
  return answer(response);
}

// An answer spoken in Jarvis's own phone voice, as the bytes of an Ogg file.
export async function voiceBytes(path) {
  const response = await call(path, { method: 'GET' }, SMALL_MS * 2);
  if (!response.ok) throw new Error('status:' + response.status);
  return response.arrayBuffer();
}

// What to show when a request failed.
export function explain(error) {
  const why = String((error && error.message) || error || '');
  if (why === 'setup') return 'Not set up yet. On the PC run setup_glasses, then build the app again.';
  if (why === 'key') return 'Jarvis refused the key. On the PC run setup_glasses, then build the app again.';
  if (why === 'offline') {
    return "Can't reach Jarvis. Check: glasses Wi-Fi off, Hi Rokid open on the phone, Tailscale on, PC awake.";
  }
  if (why.indexOf('said:') === 0) return why.slice(5);
  if (why.indexOf('status:') === 0) return 'Jarvis answered with an error (' + why.slice(7) + ').';
  return 'Something went wrong on the glasses: ' + why;
}
