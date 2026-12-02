// The real file is config.js, written by scripts/setup_glasses.py on the PC and kept out of git.
//   origin: the PC's Tailscale address, the one `tailscale serve` publishes the phone bridge on.
//   key:    the glasses key. It opens only the /glasses routes of the phone bridge.
//   lang:   the language the glasses listen for.
export default {
  origin: 'https://your-pc.your-tailnet.ts.net',
  key: '',
  lang: 'en-US',
};
