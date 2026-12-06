"""One answer to "is someone in the bedroom?", from every sensor, and the lights and fan automations moved onto it.

Until 2026-12-01 the lights, the fan and the manual-off hold all followed one sensor, the Aqara FP1E. Measured that
evening: it lost the owner lying in bed three times in two hours (lights off on him, then back on when he moved),
and every ten-second flicker released the manual-off hold. The second sensor (FP300) kept him each time, but holds
"occupied" for about fifteen minutes after he leaves.

This creates, in Home Assistant, so it works with the PC off:
  - input_datetime.bedroom_vouched_until: Jarvis sets it when the room camera shows a person the sensors have
    lost (room_sense.py). It runs out by itself, so a stopped Jarvis can't hold the room "occupied".
  - binary_sensor.bedroom_occupied: on when the FP1E, the FP300 or the camera's own person detection sees someone,
    or Jarvis has vouched. It waits a minute before going off, which swallows the flickers, and is "unavailable"
    (so nothing is switched) when neither presence sensor can be read.
and rewrites the three automations to follow it: lights off after 3 clear minutes (was 5), fan off after 10 (was
15), and a light switched off by hand stays off until the room has really been empty for 3 minutes.

Default: preview only. --apply backs up the automations, saves, checks, reloads and reads everything back.
"""
import argparse
import asyncio
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OLD = 'binary_sensor.bedroom_presence_occupancy'
SECOND = 'binary_sensor.bedroom_presence_fp300_occupancy'
CAMERA = 'binary_sensor.e1_pro_person'
VOUCH = 'input_datetime.bedroom_vouched_until'
ROOM = 'binary_sensor.bedroom_occupied'
VOUCHED = f"as_timestamp(states('{VOUCH}'), 0) > as_timestamp(now())"
# The FP300 counts only while its "occupied" is younger than 14 hours: from 2026-12-02 16:32 it sat on "occupied"
# for more than three days (its presence reports stop under ZHA), and the room never emptied for the lights, the
# fan or Jarvis's greeting. Same rule as room_sense.stuck.
FRESH = "(is_state('" + SECOND + "', 'on') and now() - states." + SECOND + ".last_changed < timedelta(hours=14))"
STATE = ("{{ is_state('" + OLD + "', 'on') or " + FRESH + " or is_state('" + CAMERA + "', 'on') "
         "or " + VOUCHED + " }}")
AVAILABLE = ("{{ states('" + OLD + "') in ['on', 'off'] or states('" + SECOND + "') in ['on', 'off'] or "
             + VOUCHED + " }}")
HELPER = {'name': 'Bedroom Occupied', 'state': STATE, 'device_class': 'occupancy',
          'additional_options': {'availability': AVAILABLE, 'delay_off': {'hours': 0, 'minutes': 1, 'seconds': 0}}}
LIGHTS_ID, FAN_ID, HOLD_ID = 'bedroom_lights_presence', 'bedroom_fan_on_when_back', 'bedroom_lights_manual_off_hold'
MINUTES = {LIGHTS_ID: (5, 3), FAN_ID: (15, 10)}   # clear minutes before switching off: was, now
NOTE = (' Follows binary_sensor.bedroom_occupied since 2026-12-01: both presence sensors, the room camera and '
        "Jarvis's own look together (scripts/bedroom_room_sense.py).")


def _swap(node, was, now):
    """Every `was` clear-minutes in this automation becomes `now`, and every mention of the old sensor the room."""
    if isinstance(node, dict):
        return {key: ({'minutes': now} if key == 'for' and value == {'minutes': was} else _swap(value, was, now))
                for key, value in node.items()}
    if isinstance(node, list):
        return [_swap(item, was, now) for item in node]
    return ROOM if node == OLD else node


def _describe(config, replacements):
    text = config.get('description', '')
    for was, now in replacements:
        text = text.replace(was, now)
    config['description'] = text + ('' if NOTE in text else NOTE)


def lights_config(original):
    if original.get('id') != LIGHTS_ID:
        raise ValueError('Unexpected automation ID; no change made.')
    result = _swap(deepcopy(original), *MINUTES[LIGHTS_ID])
    _describe(result, [('Five continuous minutes clear', 'Three continuous minutes clear'),
                       ('07:10 rechecks five clear minutes', '07:10 rechecks three clear minutes')])
    return result


def fan_config(original):
    if original.get('id') != FAN_ID:
        raise ValueError('Unexpected automation ID; no change made.')
    result = _swap(deepcopy(original), *MINUTES[FAN_ID])
    _describe(result, [('Empty 15 min', 'Empty 10 min'), ('recheck 15 continuous', 'recheck 10 continuous')])
    return result


def hold_config(original):
    """A light switched off by hand stays off through a flicker: only three clear minutes release the hold."""
    if original.get('id') != HOLD_ID:
        raise ValueError('Unexpected automation ID; no change made.')
    result = _swap(deepcopy(original), 0, 0)
    clears = [t for t in result['triggers'] if t.get('id') == 'clear']
    if len(clears) != 1:
        raise ValueError('Expected one clear trigger in the manual-off hold; no change made.')
    clears[0]['for'] = {'minutes': MINUTES[LIGHTS_ID][1]}
    _describe(result, [('Any clear state releases it', 'Three clear minutes release it')])
    return result


PATCHES = ((LIGHTS_ID, lights_config), (FAN_ID, fan_config), (HOLD_ID, hold_config))


def _mentions(node):
    return json.dumps(node).count(OLD)


def _create_vouch(ha):
    """The date-and-time helper, made over Home Assistant's websocket (helpers have no REST call)."""
    import aiohttp
    url, token = ha._config()

    async def ask():
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=20)) as session:
            async with session.ws_connect(url.replace('http', 'ws', 1) + '/api/websocket') as socket:
                await socket.receive_json()
                await socket.send_json({'type': 'auth', 'access_token': token})
                await socket.receive_json()
                await socket.send_json({'id': 1, 'type': 'input_datetime/create', 'name': 'Bedroom vouched until',
                                        'has_date': True, 'has_time': True, 'icon': 'mdi:cctv'})
                return await socket.receive_json()
    answer = asyncio.run(ask())
    if not answer.get('success'):
        raise RuntimeError(f'Home Assistant refused the helper: {answer}')


def _create_room(ha):
    flow = ha._api('POST', '/api/config/config_entries/flow', {'handler': 'template'})
    address = f"/api/config/config_entries/flow/{flow['flow_id']}"
    ha._api('POST', address, {'next_step_id': 'binary_sensor'})
    done = ha._api('POST', address, HELPER)
    if done.get('type') != 'create_entry':
        raise RuntimeError(f'Home Assistant refused the combined sensor: {done}')


def _update_room(ha):
    """The combined sensor exists: give it the template above (its edit form, as in Settings > Helpers)."""
    import aiohttp
    url, token = ha._config()

    async def entry():
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=20)) as session:
            async with session.ws_connect(url.replace('http', 'ws', 1) + '/api/websocket') as socket:
                await socket.receive_json()
                await socket.send_json({'type': 'auth', 'access_token': token})
                await socket.receive_json()
                await socket.send_json({'id': 1, 'type': 'config_entries/get', 'domain': 'template'})
                return [e['entry_id'] for e in (await socket.receive_json())['result'] if e['title'] == HELPER['name']]
    found = asyncio.run(entry())
    if len(found) != 1:
        raise RuntimeError(f'Expected one template helper named {HELPER["name"]}, found {len(found)}.')
    flow = ha._api('POST', '/api/config/config_entries/options/flow', {'handler': found[0]})
    was = next((f.get('description') or {}).get('suggested_value') for f in flow['data_schema'] if f.get('name') == 'state')
    done = ha._api('POST', f"/api/config/config_entries/options/flow/{flow['flow_id']}",
                   {key: value for key, value in HELPER.items() if key != 'name'})
    if done.get('type') != 'create_entry':
        raise RuntimeError(f'Home Assistant refused the new template: {done}')
    return was


def _exists(ha, entity):
    try:
        return isinstance(ha._api('GET', f'/api/states/{entity}'), dict)
    except Exception:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    from dotenv import load_dotenv
    import home_assistant as ha
    load_dotenv(ROOT / '.env')
    changes = []
    for automation_id, patch in PATCHES:
        endpoint = '/api/config/automation/config/' + automation_id
        before = ha._api('GET', endpoint)
        after = patch(before)
        if _mentions(after):
            raise ValueError(f'{automation_id} would still mention the old sensor; no change made.')
        changes.append((automation_id, endpoint, before, after))   # all three validated before any is saved
    missing = [entity for entity in (VOUCH, ROOM) if not _exists(ha, entity)]
    if not args.apply:
        print(json.dumps({'to create': missing, 'combined sensor': HELPER, 'automations': [c[3] for c in changes]},
                         indent=2))
        return
    folder = ROOT / 'data/reports' / ('bedroom-room-sense-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
    folder.mkdir(parents=True)
    for automation_id, _, before, _after in changes:
        (folder / f'{automation_id}-before.json').write_text(json.dumps(before, indent=2), encoding='utf-8')
    if VOUCH in missing:
        _create_vouch(ha)
    if ROOM in missing:
        _create_room(ha)
    else:
        was = _update_room(ha)
        (folder / 'bedroom_occupied-template-before.txt').write_text(str(was), encoding='utf-8')
    for entity in (VOUCH, ROOM):
        if not _exists(ha, entity):
            raise RuntimeError(f'{entity} was not created; the automations were left as they were.')
    for _, endpoint, _before, after in changes:
        ha._api('POST', endpoint, after)
    check = ha._api('POST', '/api/config/core/check_config', {})
    if check.get('result') != 'valid':
        raise RuntimeError(f'HA config check failed: {check}. Backups are in {folder}.')
    ha._api('POST', '/api/services/automation/reload', {})
    for automation_id, endpoint, _before, after in changes:
        if ha._api('GET', endpoint) != after:
            raise RuntimeError(f'{automation_id} read back differently. Backups are in {folder}.')
    print(f"Saved, valid and reloaded. {ROOM} is {ha._api('GET', '/api/states/' + ROOM)['state']}. Backups: {folder}")


if __name__ == '__main__':
    main()
