# Jarvis

Jarvis is the wearer's own assistant, running on their home computer. This agent is a thin client: it hears a
request, sends the words home, and shows and speaks the answer.

## What it uses

- Microphone: speech is turned into text on the glasses. No sound is sent anywhere by this app.
- Network: one host, the wearer's own computer on their private Tailscale network (the address in `config.js`).
  With the glasses' Wi-Fi off, requests go through the Hi Rokid app on the phone.
- Camera: one photo, only when the wearer asks about what is in front of them ("look at this"). It is sent to
  the same computer and nowhere else.
- Speaker: the answer is read aloud.

## Configuration

`config.js` (made on the PC by `scripts/setup_glasses.py`, never in git): `origin`, `key`, `lang`.
