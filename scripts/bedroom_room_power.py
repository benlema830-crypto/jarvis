"""Build, in Home Assistant, the parts of "the PC follows the room" that must work while the PC is asleep (see
room_power.py for the whole picture). Dry run by default; --apply writes.

Asked for 2026-12-05: "when i walk in the room the computer wakes up", and "i want to be able to just text jarvis
and the computer turns on out of sleep".

Creates, if missing:
  - input_boolean.pc_wake_on_entry: Jarvis switches it on as he puts the PC to sleep for an empty room.
  - automation bedroom_pc_wake_on_entry: with that switch on, night mode and nap mode off and the owner's phone
    home, the door-side presence sensor or the camera seeing someone sends the PC its wake packets (script.wake_pc).
  - sensor.jarvis_texts_waiting: how many messages are waiting for Jarvis's Telegram bot, read from Telegram's own
    getWebhookInfo. While Jarvis is up he takes every message at once, so it reads 0; a number above 0 means
    nobody is listening. Asking this does not take the messages, so Jarvis still gets them when he wakes.
    It is a "scrape" entry because that is the only web reader this Home Assistant can add without editing files;
    the page is JSON, so the whole of it is selected and the number cut out of it. The entry's address holds the
    bot token (it has to); its title is changed so the token is not shown in the integrations list.
  - automation jarvis_texts_waiting_poll: reads that sensor every 15 seconds (a scrape entry by itself reads
    every 10 minutes).
  - automation jarvis_text_wakes_pc: a message waiting: wake packets to the PC, up to three times 40 seconds apart
    while it is still waiting.
Anyone who messages the bot makes a message wait, so a stranger's message wakes the PC too; Jarvis still answers
only the owner's chat.
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARMED = 'input_boolean.pc_wake_on_entry'
WAITING = 'sensor.jarvis_texts_waiting'
DOOR = 'binary_sensor.bedroom_presence_occupancy'
CAMERA = 'binary_sensor.e1_pro_person'
PERSON = 'person.benjamin_lema'
NIGHT, NAP = 'input_boolean.night_mode', 'input_boolean.nap_mode'
WAKE = {'action': 'script.wake_pc'}
ENTRY_TITLE = 'Jarvis: Telegram texts waiting'
COUNT = "{{ value | regex_findall_index('pending_update_count\\\\D+(\\\\d+)') | int(0) }}"
POLL_SECONDS = 15

ENTRY = {
    'id': 'bedroom_pc_wake_on_entry',
    'alias': 'Bedroom: walking in wakes the PC',
    'description': "Jarvis puts the PC to sleep (and the projector dark) after an hour and a half with nobody in "
                   "the room, and switches input_boolean.pc_wake_on_entry on as he does. With it on, the door-side "
                   "presence sensor or the camera seeing someone wakes the PC, if night mode and nap mode are off "
                   "and the owner's phone is home (it waits up to three minutes for the phone to arrive). Jarvis "
                   "switches it off when he finds the PC awake, then lights the screens and the projector. Built "
                   "by scripts/bedroom_room_power.py.",
    'triggers': [{'trigger': 'state', 'entity_id': [DOOR, CAMERA], 'from': 'off', 'to': 'on'}],
    'conditions': [{'condition': 'state', 'entity_id': ARMED, 'state': 'on'},
                   {'condition': 'state', 'entity_id': NIGHT, 'state': 'off'},
                   {'condition': 'state', 'entity_id': NAP, 'state': 'off'}],
    'actions': [{'wait_template': "{{ is_state('" + PERSON + "', 'home') }}", 'timeout': {'minutes': 3},
                 'continue_on_timeout': False},
                {'condition': 'state', 'entity_id': ARMED, 'state': 'on'},
                {'condition': 'state', 'entity_id': NIGHT, 'state': 'off'},
                WAKE],
    'mode': 'single',
    'max_exceeded': 'silent',
}

STILL_WAITING = "{{ states('" + WAITING + "') | int(0) > 0 }}"
TEXT = {
    'id': 'jarvis_text_wakes_pc',
    'alias': 'Jarvis: a text wakes the PC',
    'description': "A message is waiting for Jarvis's Telegram bot (sensor.jarvis_texts_waiting above 0), which "
                   "only happens while Jarvis isn't listening: the PC is asleep. Wake packets to the PC, again "
                   "after 40 seconds while the message still waits, three times at most. Jarvis answers the "
                   "message once he is up. Harmless if the PC is already awake. Built by "
                   "scripts/bedroom_room_power.py.",
    'triggers': [{'trigger': 'state', 'entity_id': WAITING}],
    'conditions': [{'condition': 'template', 'value_template': STILL_WAITING}],
    'actions': [{'repeat': {'while': [{'condition': 'template',
                                      'value_template': "{{ repeat.index <= 3 and states('" + WAITING + "') | int(0) > 0 }}"}],
                            'sequence': [WAKE, {'delay': {'seconds': 40}}]}}],
    'mode': 'single',
    'max_exceeded': 'silent',
}

POLL = {
    'id': 'jarvis_texts_waiting_poll',
    'alias': 'Jarvis: look for waiting texts every 15 seconds',
    'description': "Keeps sensor.jarvis_texts_waiting fresh: it asks Telegram every 15 seconds, for as long as "
                   "Home Assistant runs. Started when Home Assistant starts and when automations are reloaded; "
                   "the half-hourly trigger only restarts it if it has stopped. Built by "
                   "scripts/bedroom_room_power.py.",
    'triggers': [{'trigger': 'homeassistant', 'event': 'start'},
                 {'trigger': 'event', 'event_type': 'automation_reloaded'},
                 {'trigger': 'time_pattern', 'minutes': '/30'}],
    'conditions': [],
    'actions': [{'repeat': {'while': [{'condition': 'template', 'value_template': '{{ true }}'}],
                            'sequence': [{'action': 'homeassistant.update_entity', 'target': {'entity_id': WAITING},
                                          'continue_on_error': True},
                                         {'delay': {'seconds': POLL_SECONDS}}]}}],
    'mode': 'single',
    'max_exceeded': 'silent',
}

AUTOMATIONS = (ENTRY, TEXT, POLL)


def _ws(ha, *messages):
    import aiohttp
    url, token = ha._config()

    async def ask():
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=20)) as session:
            async with session.ws_connect(url.replace('http', 'ws', 1) + '/api/websocket') as socket:
                await socket.receive_json()
                await socket.send_json({'type': 'auth', 'access_token': token})
                await socket.receive_json()
                answers = []
                for number, message in enumerate(messages, 1):
                    await socket.send_json({'id': number, **message})
                    answers.append(await socket.receive_json())
                return answers
    return asyncio.run(ask())


def _exists(ha, path):
    try:
        found = ha._api('GET', path)
        return found if isinstance(found, dict) and found else None
    except Exception:
        return None


def _create_waiting(ha):
    """The scrape entry and its one sensor. The bot token goes to Home Assistant only, as part of the address."""
    import telegram_bridge
    token = telegram_bridge.load_token()
    if not token:
        raise RuntimeError("Jarvis has no Telegram bot token saved (scripts/setup_telegram.py).")
    flow = ha._api('POST', '/api/config/config_entries/flow', {'handler': 'scrape'})
    made = ha._api('POST', f"/api/config/config_entries/flow/{flow['flow_id']}",
                   {'resource': f'https://api.telegram.org/bot{token}/getWebhookInfo', 'method': 'GET', 'auth': {},
                    'additional': {'timeout': 10}})
    if made.get('type') != 'create_entry':
        raise RuntimeError(f"Home Assistant refused the entry: {made.get('errors') or made.get('reason')}")
    entry = made['result']['entry_id']
    renamed = _ws(ha, {'type': 'config_entries/update', 'entry_id': entry, 'title': ENTRY_TITLE})[0]
    if not renamed.get('success'):
        raise RuntimeError('The new entry still shows the bot token as its title; rename it in Home Assistant.')
    sensor = made.get('next_flow') or [None, ha._api('POST', '/api/config/config_entries/subentries/flow',
                                                     {'handler': [entry, 'entity']})['flow_id']]
    done = ha._api('POST', f'/api/config/config_entries/subentries/flow/{sensor[1]}',
                   {'name': 'Jarvis texts waiting', 'select': 'html', 'index': 0, 'additional': {'value_template': COUNT}})
    if done.get('type') != 'create_entry':
        raise RuntimeError(f"Home Assistant refused the sensor: {done.get('errors') or done.get('reason')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    from dotenv import load_dotenv
    import home_assistant as ha
    load_dotenv(ROOT / '.env')
    missing = [entity for entity in (ARMED, WAITING) if not _exists(ha, f'/api/states/{entity}')]
    if not args.apply:
        print(json.dumps({'to create': missing, 'automations': AUTOMATIONS}, indent=1))
        return
    backup = ROOT / 'data' / 'reports' / f"bedroom-room-power-{time.strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(parents=True, exist_ok=True)
    for automation in AUTOMATIONS:
        found = _exists(ha, f"/api/config/automation/config/{automation['id']}")
        if found:
            (backup / f"{automation['id']}.json").write_text(json.dumps(found, indent=1), encoding='utf-8')
    if ARMED in missing:
        answer = _ws(ha, {'type': 'input_boolean/create', 'name': 'PC wake on entry', 'icon': 'mdi:door-open'})[0]
        if not answer.get('success'):
            raise RuntimeError(f'Home Assistant refused the switch: {answer}')
        print(f'created {ARMED}')
    if WAITING in missing:
        _create_waiting(ha)
        print(f'created {WAITING}')
    for entity in (ARMED, WAITING):
        if not _exists(ha, f'/api/states/{entity}'):
            raise RuntimeError(f'{entity} was not created; no automation was written.')
    for automation in AUTOMATIONS:
        ha._api('POST', f"/api/config/automation/config/{automation['id']}", automation)
    check = ha._api('POST', '/api/config/core/check_config', {})
    if check.get('result') != 'valid':
        raise RuntimeError(f'Home Assistant says its configuration is not valid: {check}. Backups: {backup}')
    for automation in AUTOMATIONS:
        if ha._api('GET', f"/api/config/automation/config/{automation['id']}") != automation:
            raise RuntimeError(f"{automation['id']} read back differently. Backups: {backup}")
    registry = _ws(ha, {'type': 'config/entity_registry/list'})[0]['result']
    poll = next(e['entity_id'] for e in registry if e['platform'] == 'automation' and e['unique_id'] == POLL['id'])
    if ha._api('GET', '/api/states/' + poll)['attributes'].get('current', 0) == 0:     # not looping yet: start it
        ha._api('POST', '/api/services/automation/trigger', {'entity_id': poll, 'skip_condition': True})
    time.sleep(3)
    print(f"applied; {WAITING} reads {ha._api('GET', '/api/states/' + WAITING)['state']}, "
          f"{ARMED} is {ha._api('GET', '/api/states/' + ARMED)['state']}; backups in {backup}")


if __name__ == '__main__':
    main()
