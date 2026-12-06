import os
import json
import tempfile
from pathlib import Path
import unittest
from unittest import mock

import home_assistant as ha

STATES = [
    {'entity_id': 'media_player.lg_webos_tv_oled65c4pua', 'state': 'on',
     'attributes': {'friendly_name': '[LG] webOS TV OLED65C4PUA', 'volume_level': 0.2, 'supported_features': 152461}},
    {'entity_id': 'media_player.living_room_living_room', 'state': 'playing',
     'attributes': {'friendly_name': 'Living Room', 'media_title': 'Dune', 'volume_level': 0.5,
                    'supported_features': 450487,
                    'source_list': ['App Store', 'Netflix', 'Prime Video', 'YouTube', 'YouTube TV']}},
    {'entity_id': 'media_player.nightstand_speaker', 'state': 'off',
     'attributes': {'friendly_name': 'Nightstand Speaker', 'supported_features': 152461}},
    {'entity_id': 'remote.living_room_living_room', 'state': 'on', 'attributes': {'friendly_name': 'Living Room'}},
    {'entity_id': 'light.desk_lamp', 'state': 'on', 'attributes': {'friendly_name': 'Desk Lamp', 'brightness': 128}},
    {'entity_id': 'light.ceiling', 'state': 'off', 'attributes': {'friendly_name': 'Ceiling'}},
    {'entity_id': 'switch.amazon_plug', 'state': 'off', 'attributes': {'friendly_name': 'Amazon Plug'}},
    {'entity_id': 'lock.front_door', 'state': 'locked', 'attributes': {'friendly_name': 'Front Door'}},
    {'entity_id': 'sensor.temperature', 'state': '70', 'attributes': {'friendly_name': 'Temperature'}},
]
INFO = ('media_player.lg_webos_tv_oled65c4pua||LGE OLED65C4PUA\n'
        'media_player.living_room_living_room|Living Room|Apple Apple TV 4K (gen 2)\n'
        'remote.living_room_living_room|Living Room|Apple Apple TV 4K (gen 2)\n'
        'light.desk_lamp|Bedroom|IKEA TRADFRI\nlight.ceiling|Bedroom|Hue\n')


class HomeAssistantTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        default_patch = mock.patch.object(ha, 'DEFAULTS_PATH', Path(temp.name) / 'defaults.json')
        default_patch.start()
        self.addCleanup(default_patch.stop)
        self.calls = []
        self.woken_state = 'on'
        def api(method, path, payload=None):
            self.calls.append((method, path, payload))
            if path == '/api/states':
                return STATES
            if path == '/api/template':
                return INFO
            if path.startswith('/api/states/'):
                return {'state': self.woken_state}
            return []
        patcher = mock.patch.object(ha, '_api', side_effect=api)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ('CONFIRM_SECONDS', 'SLOW_CONFIRM_SECONDS'):  # read back once rather than waiting
            limit = mock.patch.object(ha, name, 0)
            limit.start()
            self.addCleanup(limit.stop)
        ha._info = (0.0, {})

    def ids(self, query):
        return [d['id'] for d in ha.find(query)]

    def tv_defaults(self):
        target = {'domain': 'media_player', 'name': 'LG webOS TV OLED65C4PUA', 'area': 'Living Room'}
        ha.DEFAULTS_PATH.write_text(json.dumps({'lg': target, 'lg tv': target}), encoding='utf-8')
        original = ha.devices()[0]
        chosen = dict(original, id='media_player.test_living_room_lg', name=target['name'])
        return original, chosen

    def test_persistent_lg_default_uses_exact_name_and_area(self):
        bracketed, chosen = self.tv_defaults()
        areas = bracketed['id'] + '|Living Room\n' + chosen['id'] + '|Living Room\n'
        with mock.patch.object(ha, '_api', return_value=areas) as api:
            for query in ('LG', 'LG TV', 'the LG TV', ' lg   tv '):
                self.assertEqual(ha.find(query, [bracketed, chosen]), [chosen])
            self.assertTrue(all(c.args[:2] == ('POST', '/api/template') for c in api.call_args_list))
        # No cached defaults: a newly saved preference takes effect on the next resolution.
        saved = json.loads(ha.DEFAULTS_PATH.read_text())
        saved['lg']['area'] = 'Bedroom'
        ha.DEFAULTS_PATH.write_text(json.dumps(saved))
        with mock.patch.object(ha, '_api', return_value=areas), self.assertRaises(ha.HomeError):
            ha.find('LG', [bracketed, chosen])

    def test_full_names_and_entity_ids_distinguish_brackets(self):
        bracketed, chosen = self.tv_defaults()
        for query, expected in ((bracketed['name'], bracketed), (chosen['name'], chosen), (bracketed['id'], bracketed)):
            with mock.patch.object(ha, '_api', side_effect=AssertionError('No fuzzy metadata lookup')):
                self.assertEqual(ha.find(query, [bracketed, chosen]), [expected])

    def test_default_missing_moved_or_duplicate_never_falls_back(self):
        bracketed, chosen = self.tv_defaults()
        duplicate = dict(chosen, id='media_player.test_duplicate')
        for pool, areas in (([bracketed], ''), ([bracketed, chosen], chosen['id'] + '|Bedroom'),
                            ([bracketed, chosen, duplicate], chosen['id'] + '|Living Room\n' + duplicate['id'] + '|Living Room')):
            with mock.patch.object(ha, '_api', return_value=areas) as api, self.assertRaisesRegex(ha.HomeError, 'no device was selected'):
                ha.find('LG TV', pool)
            self.assertFalse(any('/api/services/' in c.args[1] for c in api.call_args_list))

    def test_unavailable_default_does_not_send_a_service(self):
        bracketed, chosen = self.tv_defaults()
        chosen['state'] = 'unavailable'
        with mock.patch.object(ha, 'devices', return_value=[bracketed, chosen]), \
             mock.patch.object(ha, '_api', return_value=chosen['id'] + '|Living Room') as api:
            with self.assertRaisesRegex(ha.HomeError, "isn't responding"):
                ha.control('LG', 'turn_on')
            self.assertFalse(any('/api/services/' in c.args[1] for c in api.call_args_list))

    def test_control_and_status_share_the_saved_default(self):
        bracketed, chosen = self.tv_defaults()
        with mock.patch.object(ha, 'devices', return_value=[bracketed, chosen]), \
             mock.patch.object(ha, '_api', return_value=chosen['id'] + '|Living Room') as api:
            ha.control('LG TV', 'set_volume', '25')  # entirely mocked, never calls HA
            api.assert_any_call('POST', '/api/services/media_player/volume_set',
                                {'volume_level': .25, 'entity_id': chosen['id']})
            self.assertTrue(ha.status('LG').startswith(chosen['name'] + ':'))

    def test_exact_duplicate_name_is_not_silently_collapsed(self):
        _, chosen = self.tv_defaults()
        with self.assertRaisesRegex(ha.HomeError, 'Which one'):
            ha.find(chosen['name'], [chosen, dict(chosen, id='media_player.another')])

    def test_malformed_or_unsafe_default_fails_closed(self):
        for contents in ('{', '[]', '{"lg":{"domain":"lock","name":"Front Door","area":"Hall"}}'):
            ha.DEFAULTS_PATH.write_text(contents)
            with self.assertRaises(ha.HomeError):
                ha.find('LG', [])

    def test_names_resolve_to_the_right_device(self):
        self.assertEqual(self.ids('the TV'), ['media_player.lg_webos_tv_oled65c4pua'])
        self.assertEqual(self.ids('LG TV'), ['media_player.lg_webos_tv_oled65c4pua'])
        self.assertEqual(self.ids('Apple TV'), ['media_player.living_room_living_room'])  # the player, not the remote
        self.assertEqual(self.ids('living room'), ['media_player.living_room_living_room'])
        self.assertEqual(self.ids('desk lamp'), ['light.desk_lamp'])
        self.assertEqual(self.ids('the plug'), ['switch.amazon_plug'])

    def test_lights_and_rooms_mean_every_matching_light(self):
        self.assertEqual(set(self.ids('the lights')), {'light.desk_lamp', 'light.ceiling'})
        self.assertEqual(set(self.ids('bedroom lights')), {'light.desk_lamp', 'light.ceiling'})

    def test_unknown_ambiguous_and_unsafe_devices_are_refused(self):
        with self.assertRaisesRegex(ha.HomeError, "couldn't find"):
            ha.find('garage')
        with self.assertRaisesRegex(ha.HomeError, "couldn't find"):
            ha.find('front door')  # locks are never controllable
        with self.assertRaisesRegex(ha.HomeError, 'Which one'):
            ha.find('bedroom')

    def reads_back(self, state, attributes=None):
        """Make the device report this state when it is read back after a command."""
        self.woken_state = state
        original = ha._api.side_effect

        def api(method, path, payload=None):
            if path.startswith('/api/states/'):
                self.calls.append((method, path, payload))
                return {'state': state, 'attributes': attributes or {}}
            return original(method, path, payload)
        ha._api.side_effect = api

    def test_success_is_only_claimed_when_the_device_reports_it(self):
        self.reads_back('on')
        self.assertEqual(ha.control('ceiling', 'turn_on'), 'Confirmed: Ceiling is on.')
        self.reads_back('off')
        result = ha.control('ceiling', 'turn_on')  # the 11-03 failure: command accepted, device stayed off
        self.assertIn('NOT CONFIRMED', result)
        self.assertIn('Ceiling should be on but reports off', result)
        self.assertIn('Do not say it worked', result)
        self.assertNotIn('Confirmed:', result)

    def test_a_device_already_in_that_state_is_not_reported_as_changed(self):
        result = ha.control('TV', 'turn_on')  # the 11-03 "LG TV turned on" when it was on all along
        self.assertIn('was already on', result)
        self.assertIn('nothing changed', result)
        self.assertNotIn('Confirmed', result)

    def test_brightness_volume_and_app_are_read_back_not_assumed(self):
        self.reads_back('on', {'brightness': 102})
        self.assertEqual(ha.control('desk lamp', 'set_brightness', '40'), 'Confirmed: Desk Lamp is at 40%.')
        self.reads_back('on', {'brightness': 250})
        self.assertIn('NOT CONFIRMED', ha.control('desk lamp', 'set_brightness', '40'))
        self.reads_back('playing', {'source': 'Netflix'})
        self.assertEqual(ha.control('Apple TV', 'open_app', 'netflix'), 'Confirmed: Living Room is showing Netflix.')
        self.reads_back('idle', {'source': 'App Store'})  # the 10-28 "Netflix opened" when nothing opened
        self.assertIn('NOT CONFIRMED', ha.control('Apple TV', 'open_app', 'netflix'))

    def test_commands_that_cannot_be_read_back_say_only_that_they_were_sent(self):
        result = ha.control('Apple TV', 'next')
        self.assertIn('say it was sent, not that it happened', result)
        self.assertNotIn('Confirmed', result)

    def test_some_devices_confirming_never_hides_one_that_did_not(self):
        original = ha._api.side_effect

        def api(method, path, payload=None):
            if path == '/api/states/light.ceiling':
                return {'state': 'on', 'attributes': {}}  # the ceiling light ignored the command
            if path == '/api/states/light.desk_lamp':
                return {'state': 'off', 'attributes': {}}
            return original(method, path, payload)
        ha._api.side_effect = api
        STATES[5]['state'] = 'on'
        self.addCleanup(STATES[5].__setitem__, 'state', 'off')
        result = ha.control('lights', 'turn_off')
        self.assertIn('Confirmed: Desk Lamp is off', result)
        self.assertIn('NOT CONFIRMED', result)
        self.assertIn('Ceiling should be off but reports on', result)

    def test_control_calls_the_matching_services(self):
        ha.control('desk lamp', 'set_brightness', '40%')
        ha.control('lights', 'turn_off')
        ha.control('TV', 'set_volume', '30')
        ha.control('Apple TV', 'pause')
        ha.control('desk lamp', 'set_color', 'Blue')
        services = [(p, d) for m, p, d in self.calls if p.startswith('/api/services/')]
        self.assertEqual(services, [
            ('/api/services/light/turn_on', {'brightness_pct': 40, 'entity_id': 'light.desk_lamp'}),
            ('/api/services/light/turn_off', {'entity_id': 'light.desk_lamp'}),
            ('/api/services/light/turn_off', {'entity_id': 'light.ceiling'}),
            ('/api/services/media_player/volume_set', {'volume_level': 0.3, 'entity_id': 'media_player.lg_webos_tv_oled65c4pua'}),
            ('/api/services/media_player/media_pause', {'entity_id': 'media_player.living_room_living_room'}),
            ('/api/services/light/turn_on', {'color_name': 'blue', 'entity_id': 'light.desk_lamp'}),
        ])

    def test_open_app_launches_the_named_app(self):
        ha.control('Apple TV', 'open_app', 'netflix')
        ha.control('Apple TV', 'open_app', 'YouTube')
        ha.control('Apple TV', 'open_app', 'prime')
        ha.control('Apple TV', 'open_app', 'app store')
        sources = [d['source'] for m, p, d in self.calls if p == '/api/services/media_player/select_source']
        self.assertEqual(sources, ['Netflix', 'YouTube', 'Prime Video', 'App Store'])

    def test_wrong_action_for_device_does_nothing(self):
        for device, action, value in [('the plug', 'pause', ''), ('TV', 'set_brightness', '50'),
                                      ('desk lamp', 'set_brightness', 'bright'), ('TV', 'unlock', ''),
                                      ('Apple TV', 'open_app', 'Max Payne'), ('Apple TV', 'open_app', ''),
                                      ('Apple TV', 'mute', ''),  # the Apple TV reports no mute support
                                      ('TV', 'open_app', 'Netflix'),  # the LG reports no app list
                                      ('nightstand speaker', 'set_volume', '20')]:  # it's off
            with self.assertRaises(ha.HomeError, msg=(device, action)):
                ha.control(device, action, value)
        self.assertFalse([c for c in self.calls if c[1].startswith('/api/services/')])

    def test_open_app_wakes_a_sleeping_player_first(self):
        STATES[1]['state'] = 'off'
        self.addCleanup(STATES[1].__setitem__, 'state', 'playing')
        with mock.patch.object(ha.time, 'sleep') as sleep:
            ha.control('Apple TV', 'open_app', 'Netflix')
        self.assertTrue(sleep.called)  # waits for the player to report on before opening the app
        services = [p.rsplit('/', 1)[1] for m, p, d in self.calls if p.startswith('/api/services/')]
        self.assertEqual(services, ['turn_on', 'select_source'])
        with self.assertRaisesRegex(ha.HomeError, 'is off'):
            ha.control('Apple TV', 'pause')

    def test_open_app_reports_a_tv_that_never_wakes(self):
        STATES[1]['state'] = 'off'
        self.addCleanup(STATES[1].__setitem__, 'state', 'playing')
        self.woken_state = 'off'
        clock = iter(range(10, 1000, 5))
        with mock.patch.object(ha.time, 'sleep'), mock.patch.object(ha.time, 'monotonic', lambda: next(clock)):
            with self.assertRaisesRegex(ha.HomeError, "didn't wake"):
                ha.control('Apple TV', 'open_app', 'Netflix')
        services = [p.rsplit('/', 1)[1] for m, p, d in self.calls if p.startswith('/api/services/')]
        self.assertEqual(services, ['turn_on'])  # no app is opened on a TV that is still off

    def test_light_group_is_commanded_once_not_with_its_bulbs(self):
        group = {'id': 'light.ceiling_group', 'domain': 'light', 'state': 'on', 'name': 'Ceiling Light',
                 'attributes': {'entity_id': ['light.ceiling']}}
        found = [d['id'] for d in ha.find('lights', ha.devices() + [group])]
        self.assertEqual(set(found), {'light.desk_lamp', 'light.ceiling_group'})

    def test_lamp_means_the_lamp_and_television_means_tv(self):
        self.assertEqual(self.ids('the lamp'), ['light.desk_lamp'])
        self.assertEqual(ha._words('the television'), {'the', 'tv'})

    def test_off_device_can_still_be_turned_on(self):
        ha.control('nightstand speaker', 'turn_on')
        self.assertIn(('POST', '/api/services/media_player/turn_on', {'entity_id': 'media_player.nightstand_speaker'}), self.calls)
        with self.assertRaisesRegex(ha.HomeError, 'is off'):
            ha.control('nightstand speaker', 'pause')

    def test_status_describes_devices(self):
        text = ha.status()
        self.assertIn('Desk Lamp: on, brightness 50%', text)
        self.assertIn('Living Room: playing, playing Dune, volume 50%', text)
        self.assertNotIn('Front Door', text)
        self.assertEqual(ha.status('TV'), '[LG] webOS TV OLED65C4PUA: on, volume 20%')


class ApiTest(unittest.TestCase):
    def test_needs_configuration(self):
        with mock.patch.dict(os.environ, {'HA_URL': '', 'HA_TOKEN': ''}):
            with self.assertRaisesRegex(ha.HomeError, 'HA_URL and HA_TOKEN'):
                ha._api('GET', '/api/states')

    def test_token_never_goes_through_a_proxy(self):
        session = mock.Mock()
        session.request.return_value = mock.Mock(status_code=200, headers={'Content-Type': 'application/json'},
                                                 json=lambda: [])
        with mock.patch.dict(os.environ, {'HA_URL': 'http://192.168.1.118/', 'HA_TOKEN': 'secret'}), \
             mock.patch.object(ha.requests, 'Session', return_value=session):
            ha._api('GET', '/api/states')
        self.assertFalse(session.trust_env)
        args, kwargs = session.request.call_args
        self.assertEqual(args, ('GET', 'http://192.168.1.118/api/states'))
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer secret'})
        self.assertFalse(kwargs['allow_redirects'])

    def test_rejected_token_is_explained(self):
        session = mock.Mock()
        session.request.return_value = mock.Mock(status_code=401, headers={})
        with mock.patch.dict(os.environ, {'HA_URL': 'http://x', 'HA_TOKEN': 'bad'}), \
             mock.patch.object(ha.requests, 'Session', return_value=session):
            with self.assertRaisesRegex(ha.HomeError, 'rejected the access token'):
                ha._api('GET', '/api/states')

    def test_the_second_address_is_used_when_the_first_does_not_answer(self):
        asked = []

        def request(method, address, **kwargs):
            asked.append(address)
            if address.startswith('http://home'):
                raise ha.requests.ConnectTimeout()
            return mock.Mock(status_code=200, headers={'Content-Type': 'application/json'}, json=lambda: {'state': 'on'})
        session = mock.Mock()
        session.request.side_effect = request
        env = {'HA_URL': 'http://home', 'HA_TOKEN': 'secret', 'HA_FALLBACK_URL': 'http://tailnet/'}
        with mock.patch.dict(os.environ, env), mock.patch.object(ha.requests, 'Session', return_value=session), \
             mock.patch.object(ha, '_fallback_until', [0.0]):
            self.assertEqual(ha._api('GET', '/api/states/x'), {'state': 'on'})
            self.assertEqual(asked, ['http://home/api/states/x', 'http://tailnet/api/states/x'])
            ha._api('GET', '/api/states/x')         # and it stays on the second for a while: no wait each time
            self.assertEqual(asked[-1], 'http://tailnet/api/states/x')
            self.assertEqual(len(asked), 3)
            ha._fallback_until[0] = 1.0              # the while is over: the home address is tried first again
            ha._api('GET', '/api/states/x')
            self.assertEqual(asked[3], 'http://home/api/states/x')

    def test_no_second_address_means_the_old_answer(self):
        session = mock.Mock()
        session.request.side_effect = ha.requests.ConnectTimeout()
        with mock.patch.dict(os.environ, {'HA_URL': 'http://home', 'HA_TOKEN': 'secret', 'HA_FALLBACK_URL': ''}), \
             mock.patch.object(ha.requests, 'Session', return_value=session), \
             mock.patch.object(ha, '_fallback_until', [0.0]):
            with self.assertRaisesRegex(ha.HomeError, "couldn't reach Home Assistant"):
                ha._api('GET', '/api/states')
        self.assertEqual(session.request.call_count, 1)


if __name__ == '__main__':
    unittest.main()
