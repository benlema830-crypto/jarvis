"""Save the abliteration.ai API key for Jarvis's "uncensored" agent model (agent_models.py).

Run it yourself, from the Jarvis folder, and paste the key at the prompt (it isn't shown as you type):

  .venv\\Scripts\\python.exe scripts\\save_abliteration_key.py

The key is checked against abliteration.ai, then encrypted for this Windows account in
data/abliteration-key.dpapi. It is never printed, never put in .env and never in Jarvis's environment.
--remove deletes the saved key.
"""
import getpass
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent_models  # noqa: E402


def check(key):
    """"" when abliteration.ai accepts the key and lists the model; otherwise what is wrong, in plain words."""
    try:
        response = requests.get(agent_models.UNCENSORED_URL + "/v1/models",
                                headers={"Authorization": f"Bearer {key}"}, timeout=20)
    except requests.RequestException:
        return "abliteration.ai couldn't be reached. Nothing was saved."
    if response.status_code in (401, 403):
        return "abliteration.ai refused that key. Nothing was saved."
    if response.status_code != 200:
        return f"abliteration.ai answered with an error ({response.status_code}). Nothing was saved."
    if agent_models.UNCENSORED_MODEL not in response.text:
        return f"That key works, but {agent_models.UNCENSORED_MODEL} isn't in its model list. Nothing was saved."
    return ""


def main():
    if "--remove" in sys.argv:
        agent_models.UNCENSORED_STORE.unlink(missing_ok=True)
        print("The saved abliteration.ai key is removed.")
        return 0
    key = getpass.getpass("abliteration.ai API key (starts with ak_): ").strip()
    if not key:
        print("No key entered. Nothing was saved.")
        return 1
    problem = check(key)
    if problem:
        print(problem)
        return 1
    agent_models.save_uncensored_key(key)
    print("Saved. Restart Jarvis, then ask for an agent on the uncensored model.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
