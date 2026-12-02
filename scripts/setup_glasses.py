"""Get the Jarvis app for the Rokid glasses ready to build: make the glasses key and write the app's config.

    .venv\\Scripts\\python.exe scripts\\setup_glasses.py          (keeps the key you already have)
    .venv\\Scripts\\python.exe scripts\\setup_glasses.py --new    (a new key; the old one stops working at once)

It writes glasses\\jarvis-aiui\\config.js (kept out of git) with this PC's Tailscale address and the glasses key.
The key is separate from the phone key and opens only the /glasses routes of the phone bridge, because the app
package carries it and the package passes through Rokid's servers on its way to the glasses. It is still useless
to anyone who is not signed in to your tailnet as you. The key is never printed.
Next: docs\\GLASSES.md.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import phone_bridge  # noqa: E402
import phone_app  # noqa: E402

CONFIG = ROOT / "glasses" / "jarvis-aiui" / "config.js"


def write_config(origin: str, key: str, path: Path | None = None, lang: str = "en-US"):
    path = path or CONFIG
    path.write_text("// Written by scripts/setup_glasses.py. Not in git: it holds the glasses key.\n"
                    f"export default {{\n  origin: {json.dumps(origin)},\n  key: {json.dumps(key)},\n"
                    f"  lang: {json.dumps(lang)},\n}};\n", encoding="utf-8", newline="\n")


def main(argv=None, store: Path | None = None, config: Path | None = None) -> str:
    argv = sys.argv[1:] if argv is None else argv
    store = store or phone_bridge.GLASSES_STORE
    if not phone_bridge.load_token():
        sys.exit("The phone bridge isn't set up yet: run scripts\\setup_phone.py first.")
    key = "" if "--new" in argv else phone_bridge.load_token(store)
    fresh = not key
    if fresh:
        key = phone_bridge.new_token(store)
    origin = phone_app.address()
    write_config(origin, key, config)
    print(("Made a new glasses key." if fresh else "Kept the glasses key you already have.")
          + f"\nWrote {config or CONFIG}\nJarvis's address for the glasses: {origin}"
          + "\nNow build the app: see docs\\GLASSES.md (AIUI Studio, Import from local folder: glasses\\jarvis-aiui)."
          + ("\nAn app built with the old key stops working: build it again." if fresh else ""))
    return origin


if __name__ == "__main__":
    main()
