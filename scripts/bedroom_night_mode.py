"""Build Night Mode in Home Assistant (see night_mode.py for the whole picture). Dry run by default; --apply writes.

Creates, if missing: input_boolean.night_mode, input_boolean.pc_asleep, script.night_mode (for the phone) and
automation bedroom_night_mode. Edits automation bedroom_lights_presence so presence doesn't switch the room
lights back on while night mode is on. Everything it replaces is saved under data/reports first.
"""
import argparse
import asyncio
import json
import sys
import time
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NIGHT = 'input_boolean.night_mode'
ASLEEP = 'input_boolean.pc_asleep'
ROOM_LIGHTS = ['light.ceiling_light', 'light.bedroom_lamp']
STRIPS = ['light.monitor_1_oled', 'light.monitor_2']
BEFORE = 'scene.night_mode_backlights_before'
# 2026-12-09, asked for: red, 5%, WLED's Candle effect whenever night mode is on (was plain red at 8% while the
# PC slept). WLED's live override is released first, or a strip set from the phone app ignores the effect.
OVERRIDES = ['select.monitor_1_oled_live_override', 'select.monitor_2_live_override']
RED = [{'action': 'select.select_option', 'target': {'entity_id': OVERRIDES}, 'data': {'option': '0'},
        'continue_on_error': True},
       {'action': 'light.turn_on', 'target': {'entity_id': STRIPS},
        'data': {'rgb_color': [255, 0, 0], 'brightness_pct': 5, 'effect': 'Candle'}, 'continue_on_error': True}]
SAVED = "{{ states.scene | selectattr('entity_id', 'eq', '" + BEFORE + "') | list | count > 0 }}"


def _restore():
    return {'if': [{'condition': 'template', 'value_template': SAVED}],
            'then': [{'action': 'scene.turn_on', 'target': {'entity_id': BEFORE}, 'continue_on_error': True},
                     {'action': 'scene.delete', 'target': {'entity_id': BEFORE}, 'continue_on_error': True}]}


def _redden():
    return [
        {'if': [{'condition': 'template', 'value_template': '{{ not (' + SAVED[3:-3] + ') }}'}],
         'then': [{'action': 'scene.create', 'data': {'scene_id': BEFORE.split('.')[1], 'snapshot_entities': STRIPS}}]},
        *RED,
        {'delay': {'seconds': 15}},    # HyperHDR's own sleep handling (or Jarvis stopping it) may change them after
        {'condition': 'state', 'entity_id': NIGHT, 'state': 'on'},
        *RED,
    ]


AUTOMATION = {
    'id': 'bedroom_night_mode',
    'alias': 'Bedroom - Night Mode',
    'description': "Night mode on: ceiling lights and lamp off (presence leaves them off while it lasts), and "
                   "Jarvis, who watches the switch, puts the PC to sleep. While night mode is on the "
                   "monitor strips glow red at 5% on WLED's Candle effect (set as it goes on, again as the PC sleeps, "
                   "input_boolean.pc_asleep; Jarvis keeps screen sync stopped); their earlier look is kept in a "
                   "scene and put back when night mode ends. 9:30 ends night mode if nothing ended it earlier. Jarvis's night_mode.py does the PC's "
                   "own lights; built by scripts/bedroom_night_mode.py.",
    'triggers': [
        {'trigger': 'state', 'entity_id': NIGHT, 'from': 'off', 'to': 'on', 'id': 'start'},
        {'trigger': 'state', 'entity_id': NIGHT, 'from': 'on', 'to': 'off', 'id': 'end'},
        {'trigger': 'state', 'entity_id': ASLEEP, 'from': 'off', 'to': 'on', 'id': 'asleep'},
        {'trigger': 'state', 'entity_id': ASLEEP, 'from': 'on', 'to': 'off', 'id': 'awake'},
        {'trigger': 'time', 'at': '09:30:00', 'id': 'morning'},
    ],
    'conditions': [],
    'actions': [{'choose': [
        {'conditions': [{'condition': 'trigger', 'id': 'start'}],
         'sequence': [
             {'action': 'light.turn_off', 'target': {'entity_id': ROOM_LIGHTS}, 'continue_on_error': True},
             *_redden()]},
        {'conditions': [{'condition': 'trigger', 'id': 'asleep'},
                        {'condition': 'state', 'entity_id': NIGHT, 'state': 'on'}],
         'sequence': _redden()},
        {'conditions': [{'condition': 'trigger', 'id': 'end'}],
         'sequence': [_restore()]},
        {'conditions': [{'condition': 'trigger', 'id': 'awake'},       # a wake after night mode ended (9:30)
                        {'condition': 'state', 'entity_id': NIGHT, 'state': 'off'}],
         'sequence': [_restore()]},
        {'conditions': [{'condition': 'trigger', 'id': 'morning'},
                        {'condition': 'state', 'entity_id': NIGHT, 'state': 'on'}],
         'sequence': [{'action': 'input_boolean.turn_off', 'target': {'entity_id': NIGHT}}]},
    ]}],
    'mode': 'queued',
    'max': 10,
}

SCRIPT = {
    'alias': 'Night Mode',
    'icon': 'mdi:weather-night',
    'mode': 'single',
    'description': "Turn on bedroom Night Mode: room lights off, the PC goes to sleep (Jarvis does that within "
                   "about 20 seconds), monitor strips on a dim red candle flicker, night display on the laptop. Ends when "
                   "the PC wakes in the morning or at 9:30.",
    'sequence': [{'action': 'input_boolean.turn_on', 'target': {'entity_id': NIGHT}}],
}

GUARD = {'condition': 'state', 'entity_id': NIGHT, 'state': 'off'}


def guard_presence(config, guard=GUARD, name='Night mode'):
    """bedroom_lights_presence with a mode's switch added to its arrive branch: night mode's, unless another is
    given (night work mode has the same need, scripts/bedroom_night_work_mode.py)."""
    result = deepcopy(config)
    branches = [b for b in result['actions'][0]['choose']
                if {'condition': 'trigger', 'id': 'arrive'} in b['conditions']]
    if len(branches) != 1:
        raise ValueError('Expected exactly one arrival branch.')
    if guard not in branches[0]['conditions']:
        branches[0]['conditions'].append(guard)
    if guard['entity_id'] not in result['description']:
        result['description'] += f" {name} ({guard['entity_id']}) also keeps presence from switching them on."
    return result


def _ws(ha, message):
    """One question over Home Assistant's websocket (helpers and the entity registry are only there)."""
    import aiohttp
    url, token = ha._config()

    async def ask():
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=20)) as session:
            async with session.ws_connect(url.replace('http', 'ws', 1) + '/api/websocket') as socket:
                await socket.receive_json()
                await socket.send_json({'type': 'auth', 'access_token': token})
                await socket.receive_json()
                await socket.send_json({'id': 1, **message})
                return await socket.receive_json()
    return asyncio.run(ask())


def _helper(ha, name, icon):
    answer = _ws(ha, {'type': 'input_boolean/create', 'name': name, 'icon': icon})
    if not answer.get('success'):
        raise RuntimeError(f'Home Assistant refused the helper {name}: {answer}')


def _exists(ha, path):
    try:
        found = ha._api('GET', path)
        return isinstance(found, dict) and found
    except Exception:
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    import home_assistant as ha
    presence = ha._api('GET', '/api/config/automation/config/bedroom_lights_presence')
    plan = {'presence': guard_presence(presence), 'automation': AUTOMATION, 'script': SCRIPT}
    if not args.apply:
        print(json.dumps(plan, indent=1))
        return
    backup = ROOT / 'data' / 'reports' / f"bedroom-night-mode-{time.strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(parents=True, exist_ok=True)
    (backup / 'bedroom_lights_presence.json').write_text(json.dumps(presence, indent=1), encoding='utf-8')
    for old, path in (('bedroom_night_mode', '/api/config/automation/config/bedroom_night_mode'),
                      ('script_night_mode', '/api/config/script/config/night_mode')):
        found = _exists(ha, path)
        if found:
            (backup / f'{old}.json').write_text(json.dumps(found, indent=1), encoding='utf-8')
    for entity, name, icon in ((NIGHT, 'Night mode', 'mdi:weather-night'), (ASLEEP, 'PC asleep', 'mdi:sleep')):
        if not _exists(ha, f'/api/states/{entity}'):
            _helper(ha, name, icon)
            print(f'created {entity}')
    ha._api('POST', '/api/config/script/config/night_mode', SCRIPT)
    ha._api('POST', '/api/config/automation/config/bedroom_night_mode', AUTOMATION)
    ha._api('POST', '/api/config/automation/config/bedroom_lights_presence', plan['presence'])
    print(f'applied; backups in {backup}')


if __name__ == '__main__':
    main()
