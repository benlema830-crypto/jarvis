"""Build Night Work Mode in Home Assistant (see night_work.py for the whole picture). Dry run by default; --apply writes.

Asked for 2026-12-07: "a mode for my room called night work mode where it turns off everything projector, lights,
monitor lights but DONT sleep the computer to allow the agents to finish running".

Home Assistant's share is the part that must hold whatever Jarvis is doing: the switch itself, the room lights
and the morning. Creates, if missing: input_boolean.night_work_mode (put in the same area as night mode's switch,
so the phone shows the two together), script.night_work_mode (for the phone) and automation
bedroom_night_work_mode. Edits automation bedroom_lights_presence so presence doesn't switch the room lights
back on while the mode is on. Everything it replaces is saved under data/reports first.

The projector, the desk's lights, the screens and keeping the PC awake are Jarvis's (night_work.py), who looks at
the switch every few seconds.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = 'input_boolean.night_work_mode'
NIGHT = 'input_boolean.night_mode'
ROOM_LIGHTS = ['light.ceiling_light', 'light.bedroom_lamp']
GUARD = {'condition': 'state', 'entity_id': WORK, 'state': 'off'}

AUTOMATION = {
    'id': 'bedroom_night_work_mode',
    'alias': 'Bedroom - Night Work Mode',
    'description': "Night work mode on: ceiling lights and lamp off (presence leaves them off while it lasts). "
                   "Jarvis, who watches the switch, turns off the projector, the monitor strips, the PC's own "
                   "lights and the screens, and keeps the PC awake so running agents finish; he puts them back "
                   "when the switch goes off, and switches it off himself five minutes before the morning alarm. "
                   "When the work is done he switches night mode on, and the PC sleeps. "
                   "9:30 ends it if nothing ended it earlier. Built by scripts/bedroom_night_work_mode.py.",
    'triggers': [
        {'trigger': 'state', 'entity_id': WORK, 'from': 'off', 'to': 'on', 'id': 'start'},
        {'trigger': 'time', 'at': '09:30:00', 'id': 'morning'},
    ],
    'conditions': [],
    'actions': [{'choose': [
        {'conditions': [{'condition': 'trigger', 'id': 'start'}],
         'sequence': [{'action': 'light.turn_off', 'target': {'entity_id': ROOM_LIGHTS}, 'continue_on_error': True}]},
        {'conditions': [{'condition': 'trigger', 'id': 'morning'},
                        {'condition': 'state', 'entity_id': WORK, 'state': 'on'}],
         'sequence': [{'action': 'input_boolean.turn_off', 'target': {'entity_id': WORK}}]},
    ]}],
    'mode': 'queued',
    'max': 10,
}

SCRIPT = {
    'alias': 'Night Work Mode',
    'icon': 'mdi:briefcase-clock',
    'mode': 'single',
    'description': "Turn on bedroom Night Work Mode: room lights off, and Jarvis (within a few seconds) turns off "
                   "the projector, the desk lights and the screens while the PC stays awake for running agents. "
                   "Night mode takes over when the work is done. Ends five minutes before the morning alarm, at 9:30, "
                   "or when switched off.",
    'sequence': [{'action': 'input_boolean.turn_on', 'target': {'entity_id': WORK}}],
}


def _same_area(night, ha, entity, like):
    """Put `entity` in the area `like` is in. What was done, in words."""
    found = night._ws(ha, {'type': 'config/entity_registry/get', 'entity_id': like})
    area = (found.get('result') or {}).get('area_id')
    if not area:
        return f'{like} is in no area, so {entity} was left without one'
    moved = night._ws(ha, {'type': 'config/entity_registry/update', 'entity_id': entity, 'area_id': area})
    return f'{entity} is in the area "{area}"' if moved.get('success') else f'{entity} was NOT put in the area "{area}": {moved}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / 'scripts'))
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    import bedroom_night_mode as night      # the same helper-making and presence guard, pointed at this switch
    import home_assistant as ha
    presence = ha._api('GET', '/api/config/automation/config/bedroom_lights_presence')
    plan = {'presence': night.guard_presence(presence, GUARD, 'Night work mode'), 'automation': AUTOMATION,
            'script': SCRIPT}
    if not args.apply:
        print(json.dumps(plan, indent=1))
        return
    backup = ROOT / 'data' / 'reports' / f"bedroom-night-work-mode-{time.strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(parents=True, exist_ok=True)
    (backup / 'bedroom_lights_presence.json').write_text(json.dumps(presence, indent=1), encoding='utf-8')
    for old, path in (('bedroom_night_work_mode', '/api/config/automation/config/bedroom_night_work_mode'),
                      ('script_night_work_mode', '/api/config/script/config/night_work_mode')):
        found = night._exists(ha, path)
        if found:
            (backup / f'{old}.json').write_text(json.dumps(found, indent=1), encoding='utf-8')
    if not night._exists(ha, f'/api/states/{WORK}'):
        night._helper(ha, 'Night work mode', 'mdi:briefcase-clock')
        if not night._exists(ha, f'/api/states/{WORK}'):
            raise RuntimeError(f'{WORK} was not created; nothing else was written.')
        print(f'created {WORK}')
        print(_same_area(night, ha, WORK, NIGHT))
    ha._api('POST', '/api/config/script/config/night_work_mode', SCRIPT)
    ha._api('POST', '/api/config/automation/config/bedroom_night_work_mode', AUTOMATION)
    ha._api('POST', '/api/config/automation/config/bedroom_lights_presence', plan['presence'])
    check = ha._api('POST', '/api/config/core/check_config', {})
    if check.get('result') != 'valid':
        raise RuntimeError(f'Home Assistant says its configuration is not valid: {check}. Backups: {backup}')
    for path, wanted in (('/api/config/automation/config/bedroom_night_work_mode', AUTOMATION),
                         ('/api/config/automation/config/bedroom_lights_presence', plan['presence'])):
        if ha._api('GET', path) != wanted:
            raise RuntimeError(f'{path} read back differently. Backups: {backup}')
    print(f"applied; {WORK} is {ha._api('GET', '/api/states/' + WORK)['state']}; backups in {backup}")


if __name__ == '__main__':
    main()
