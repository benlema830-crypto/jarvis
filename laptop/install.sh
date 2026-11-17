#!/usr/bin/env bash
# Set up this Fedora laptop for Jarvis: his dashboard (the agent board), talking to the PC over Tailscale.
# The room microphone is off for good (owner, 2026-11-17); a re-run switches off one an older setup left running.
# Run:  curl -fsSL __JARVIS_URL__/laptop | bash
# and type the 6-digit code from the PC (tray icon > "Set up the laptop"). Nothing here needs root except
# installing an audio recorder if the laptop has none. Run it again any time to update or re-pair.
set -euo pipefail

URL="__JARVIS_URL__"
HOME_DIR="$HOME/.local/share/jarvis-laptop"
CONF_DIR="$HOME/.config/jarvis-laptop"
BIN="$HOME/.local/bin"

say() { printf '\n\033[1;36m%s\033[0m\n' "$*"; }

say "Jarvis laptop setup"
if ! curl -fsS --max-time 10 -o /dev/null "$URL/login"; then
  echo "Can't reach Jarvis at $URL. Turn Tailscale on (sudo tailscale up), make sure the PC is awake, and try again."
  exit 1
fi

if [ -f "$CONF_DIR/config.json" ] && [ "${1:-}" != "--pair" ] && ! [[ "${1:-}" =~ ^[0-9]{6}$ ]]; then
  echo "Already paired; updating the programs. (Run with --pair to pair again.)"
else
  # The code can also come on the command line (curl ... | bash -s -- 123456), so nothing has to be typed blind.
  KEY=""; CODE=""
  for word in "$@"; do [[ "$word" =~ ^[0-9]{6}$ ]] && CODE="$word"; done
  for _ in 1 2 3; do
    [ -n "$CODE" ] || read -rp "Pairing code shown on the PC: " CODE < /dev/tty
    CODE="${CODE//[^0-9]/}"
    if [ "${#CODE}" -ne 6 ]; then
      echo "That came through as \"$CODE\", and the code is 6 digits. Use the number row, not the number pad."
      CODE=""; continue
    fi
    echo "Sending code $CODE"
    KEY=$(curl -sS -X POST -H 'Content-Type: application/json' -d "{\"code\": \"$CODE\"}" "$URL/laptop/pair" \
          | python3 -c 'import json, sys; print(json.load(sys.stdin).get("key") or "")') || KEY=""
    [ -n "$KEY" ] && break
    echo "The PC refused code $CODE. Check it against the PC."
    CODE=""
  done
  [ -n "$KEY" ] || { echo "Pairing didn't work. Make a new code on the PC and run this again."; exit 1; }
  mkdir -p "$CONF_DIR"
  ( umask 077; printf '{"url": "%s", "key": "%s"}\n' "$URL" "$KEY" > "$CONF_DIR/config.json" )
  echo "Paired."
fi

mkdir -p "$HOME_DIR" "$BIN" "$HOME/.config/systemd/user" "$HOME/.local/share/applications"
curl -fsS "$URL/laptop/icon.png" -o "$HOME_DIR/jarvis.png" || true

# The room microphone is off: stop and remove the service an older setup installed
if [ -f "$HOME/.config/systemd/user/jarvis-room.service" ]; then
  systemctl --user disable --now jarvis-room 2>/dev/null || true
  rm -f "$HOME/.config/systemd/user/jarvis-room.service" "$BIN/jarvis-room" "$HOME_DIR/satellite.py"
  systemctl --user daemon-reload
  echo "Room microphone switched off and removed."
fi

cat > "$BIN/jarvis-dashboard" <<'SCRIPT'
#!/usr/bin/env bash
# Jarvis's page full screen in its own Firefox profile (Alt+F4 closes it). The key goes in after the #, which the
# browser never sends; the page swaps it for a cookie and removes it from the address.
set -eu
CONF="$HOME/.config/jarvis-laptop/config.json"
read -r URL KEY < <(python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); print(c["url"], c["key"])' "$CONF")
PROFILE="$HOME/.local/share/jarvis-laptop/firefox"
mkdir -p "$PROFILE"
cat > "$PROFILE/user.js" <<'PREFS'
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("startup.homepage_welcome_url", "");
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("browser.tabs.warnOnClose", false);
user_pref("media.autoplay.default", 0);
PREFS
exec firefox --no-remote --profile "$PROFILE" --kiosk "$URL/login#key=$KEY"
SCRIPT
chmod +x "$BIN/jarvis-dashboard"

cat > "$HOME/.local/share/applications/jarvis.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Jarvis
Comment=Jarvis's dashboard (full screen; Alt+F4 closes it)
Exec=$BIN/jarvis-dashboard
Icon=$HOME_DIR/jarvis.png
Categories=Utility;
DESKTOP

say "Done"
cat <<DONE
  Dashboard:  open "Jarvis" from the app grid (Alt+F4 closes it). Pin it to the dash for one click.
  The laptop's microphone is not used.
DONE
