import datetime
import importlib.util
import tempfile
from pathlib import Path
import unittest
from unittest import mock

import morning_wakeup as mw
import presence_greeting as pg

THURSDAY_640 = datetime.datetime(2026, 10, 29, 6, 40, 5).timestamp()


class AlarmTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(mw, 'PATH', Path(self.tmp.name) / 'wake.json')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        Path(self.tmp.name, 'alarm.json').write_text('{"time": "06:40"}', encoding='utf-8')   # these mornings were 6:40
        self.now = THURSDAY_640
        self.queued, self.services = [], []
        self.states = {pg.PERSON: {'state': 'home'}, pg.SENSOR: {'state': 'on'}}
        self.idle, self.last_user = 9999.0, 0.0

    def alarm(self):
        return mw.Alarm(self.queued.append, lambda e: self.states[e],
                        lambda d, s, data: self.services.append((d, s, data)), lambda: 'Weather: 40F',
                        lambda: self.idle, lambda: self.last_user, clock=lambda: self.now)

    def test_due_only_on_weekdays_in_the_window_once_a_day(self):
        at = lambda *a: datetime.datetime(2026, 10, *a)
        self.assertTrue(mw.due(at(29, 6, 40), None))
        self.assertFalse(mw.due(at(29, 6, 39), None))
        self.assertFalse(mw.due(at(29, 7, 15), None))           # PC woke too late: skip
        self.assertFalse(mw.due(at(31, 6, 45), None))           # Saturday
        self.assertFalse(mw.due(at(29, 6, 45), '2026-10-29'))   # already rang today
        self.assertFalse(mw.due(at(29, 6, 45), '2026-10-29', '2026-10-29T06:40:04'))

    def test_an_alarm_set_for_later_the_same_day_still_rings(self):
        # 2026-12-03: the 6:00 alarm had rung, and a test alarm set for 22:10 that evening stayed silent.
        Path(self.tmp.name, 'alarm.json').write_text('{"time": "06:40", "once": {"2026-10-29": "22:10"}}', encoding='utf-8')
        self.now = datetime.datetime(2026, 10, 29, 22, 6).timestamp()
        ready = []
        a = mw.Alarm(self.queued.append, lambda e: self.states[e], lambda *x: None, lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, speaker_ready=lambda: ready.append(1) or True)
        a.saved.update(last_day='2026-10-29', last_run={'at': '2026-10-29T06:40:04'})
        a.prepared = datetime.datetime(2026, 10, 29, 6, 40)   # the speaker was brought up for the morning's alarm
        self.assertTrue(a.prepare())                          # and is again for this one
        self.assertIsNone(a.poll())
        self.now = datetime.datetime(2026, 10, 29, 22, 10, 5).timestamp()
        self.assertEqual(a.poll(), 'woke')
        self.last_user = self.now + 1
        self.now += 10
        self.assertEqual(a.poll(), 'up')
        self.assertIsNone(a.poll())                           # once

    def test_with_the_projector_on_the_wake_up_plays_on_its_speakers_and_the_wall_shows_the_morning(self):
        shown = []
        a = mw.Alarm(self.queued.append, lambda e: self.states[e], lambda *x: None, lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, speaker_ready=lambda: False,
                     wake_output=lambda: 'Dangbei', on_wake=lambda: shown.append(1))
        self.assertEqual(a.poll(), 'woke')
        self.assertEqual(self.queued[0]['output'], 'Dangbei')
        self.assertEqual(shown, [1])
        run = a.saved['last_run']
        self.assertEqual((run['voice'], run['wall']), ('Dangbei', 'morning screen'))
        self.assertNotIn('phone_alert', run)        # the Bose being away doesn't matter: the alarm isn't on it
        self.now += mw.FOLLOWUP_MINUTES * 60 + 1
        self.assertEqual(a.poll(), 'nudged')
        self.assertEqual(self.queued[1]['output'], 'Dangbei')

    def test_with_the_projector_off_the_wake_up_is_on_the_speaker_as_before(self):
        a = mw.Alarm(self.queued.append, lambda e: self.states[e], lambda *x: None, lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, wake_output=lambda: '', on_wake=lambda: 1 / 0)
        self.assertEqual(a.poll(), 'woke')            # a wall that fails doesn't stop the alarm
        self.assertEqual(self.queued[0]['output'], pg.SPEAKER)
        self.assertIn('failed', a.saved['last_run']['wall'])

    def test_wake_rings_on_the_speaker_turns_the_fan_off_and_briefs(self):
        a = self.alarm()
        self.assertEqual(a.poll(), 'woke')
        item = self.queued[0]
        self.assertEqual((item['alarm'], item['alarm_peak'], item['output']), (6, 0.7, pg.SPEAKER))
        self.assertIn('Weather: 40F', item['prompt'])
        self.assertEqual(self.services, [('fan', 'turn_off', {'entity_id': mw.FAN}),
                                         ('light', 'turn_on', {'entity_id': mw.LIGHTS, 'brightness_pct': 100})])
        self.assertIsNone(self.alarm().poll())  # a restart the same morning doesn't ring again
        with mock.patch.object(mw, 'start_music', return_value='started spotify:playlist:x') as music:
            item['after']('Good morning, sir.')
            for t in __import__('threading').enumerate():
                if t.name == 'morning-music':
                    t.join(2)
        music.assert_called_once()
        run = mw._load()['last_run']
        self.assertEqual((run['fan'], run['lights'], run['speaker'], run['music']),
                         ('done', 'done', 'Bose', 'started spotify:playlist:x'))
        self.assertNotIn('phone_alert', run)

    def test_bose_not_connected_still_rings_and_alerts_the_phone(self):
        a = mw.Alarm(self.queued.append, lambda e: self.states[e],
                     lambda d, s, data: self.services.append((d, s, data)), lambda: 'Weather: 40F',
                     lambda: self.idle, lambda: self.last_user, clock=lambda: self.now,
                     speaker_ready=lambda: False)
        self.assertEqual(a.poll(), 'woke')
        self.assertEqual(len(self.queued), 1)  # the alarm still plays, on the default output
        notify = [x for x in self.services if x[0] == 'notify']
        self.assertEqual(notify[0][1], mw.PHONE)
        self.assertEqual(notify[0][2]['data']['push']['sound']['critical'], 1)
        run = mw._load()['last_run']
        self.assertIn('NOT connected', run['speaker'])
        self.assertEqual(run['phone_alert'], 'done')

    def test_a_failed_step_is_recorded_and_the_rest_still_runs(self):
        def service(domain, name, data):
            if domain == 'light':
                raise RuntimeError('Ceiling Light unavailable')
            self.services.append((domain, name, data))
        a = mw.Alarm(self.queued.append, lambda e: self.states[e], service, lambda: '',
                     clock=lambda: self.now)
        self.assertEqual(a.poll(), 'woke')
        run = mw._load()['last_run']
        self.assertEqual(run['lights'], 'failed: Ceiling Light unavailable')
        self.assertEqual(run['fan'], 'done')
        self.assertEqual(len(self.queued), 1)
        text = '\n'.join(mw.describe())
        self.assertIn('lights failed: Ceiling Light unavailable', text)
        self.assertIn('Weekdays (Mon-Fri), at 6:00 unless', text)
        self.assertIn('Next alarm:', text)

    def test_not_home_is_recorded_and_nothing_happens(self):
        self.states[pg.PERSON] = {'state': 'not_home'}
        self.assertEqual(self.alarm().poll(), 'not home')
        self.assertEqual((self.queued, self.services), ([], []))
        self.assertEqual(mw._load()['last_run']['result'], 'skipped: phone not home')

    def test_checks_back_every_three_minutes_until_they_answer(self):
        a = self.alarm()
        a.poll()
        self.now += 2 * 60
        self.assertIsNone(a.poll())
        self.now += 60
        self.assertEqual(a.poll(), 'nudged')
        self.assertEqual((self.queued[-1]['alarm'], self.queued[-1]['alarm_peak']), (2, 0.5))
        self.last_user = self.now + 1
        self.now += 10
        self.assertEqual(a.poll(), 'up')
        self.now += 10 * 60
        self.assertIsNone(a.poll())

    def test_leaving_the_room_or_touching_the_pc_counts_as_up(self):
        a = self.alarm()
        a.poll()
        self.states[pg.SENSOR] = {'state': 'off'}
        self.now += 60
        self.assertIsNone(a.poll())          # first sight of an empty room starts the clock
        self.now += 60
        self.assertIsNone(a.poll())          # empty only a minute: maybe the sensor lost them
        self.now += 60
        self.assertEqual(a.poll(), 'up')

        b = mw.Alarm(self.queued.append, lambda e: {'state': 'on'} if e == pg.SENSOR else {'state': 'home'},
                     lambda *x: None, lambda: '', lambda: 5.0, lambda: 0.0, clock=lambda: self.now)
        b.woke_at = self.now - 120
        self.assertEqual(b.poll(), 'up')

    def test_a_sleeper_the_one_sensor_lost_has_not_left_the_room(self):
        a = self.alarm()
        a.poll()
        self.states[pg.SENSOR] = {'state': 'off'}            # it loses someone lying still
        self.states[pg.ROOM] = {'state': 'on'}               # the other sensors and the camera still have them
        for _ in range(3):
            self.now += 60
            last = a.poll()
        self.assertEqual(last, 'nudged')                     # three minutes on: still in bed, so a nudge
        self.states[pg.ROOM] = {'state': 'off'}              # now the room really is empty
        self.now += 60
        self.assertIsNone(a.poll())
        self.now += 2 * 60
        self.assertEqual(a.poll(), 'up')

    def test_the_room_camera_ends_the_nudges_on_an_empty_bed_and_tells_jarvis_of_a_full_one(self):
        seen = []
        a = mw.Alarm(self.queued.append, lambda e: self.states[e], lambda *x: None, lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, bed_state=lambda: seen.pop(0))
        a.poll()
        self.now += 60
        self.assertIsNone(a.poll())
        seen[:] = ['asleep', None, 'empty']                  # no look before a nudge is due
        self.now += 2 * 60
        self.assertEqual(a.poll(), 'nudged')
        self.assertIn('still lying in bed', self.queued[-1]['prompt'])
        self.now += 3 * 60
        self.assertEqual(a.poll(), 'nudged')                 # the camera couldn't say: nudge as before
        self.assertNotIn('camera', self.queued[-1]['prompt'])
        self.now += 3 * 60
        self.assertEqual(a.poll(), 'up')                     # out of bed, still in the room
        self.assertEqual(len(self.queued), 3)
        self.assertEqual(mw._load()['last_run']['bed'], '06:43 asleep, 06:46 the camera could not say, 06:49 empty')
        self.now += 10 * 60
        self.assertIsNone(a.poll())

    def test_gives_up_after_the_last_check_and_skips_when_away(self):
        a = self.alarm()
        a.poll()
        for _ in range(mw.MAX_FOLLOWUPS):
            self.now += mw.FOLLOWUP_MINUTES * 60
            self.assertEqual(a.poll(), 'nudged')
        self.assertEqual(a.poll(), 'gave up')
        self.states[pg.PERSON] = {'state': 'not_home'}
        self.now += 86400
        self.assertEqual(self.alarm().poll(), 'not home')

    def test_still_asleep_it_carries_on_past_five_louder_with_the_lights_back_on_and_the_phone(self):
        # 2026-12-03: the camera saw the owner asleep at all five nudges and the alarm stopped at 6:15.
        volumes, speaker = [], [0.66]

        def volume(at_least=None, level=None):
            before = speaker[0]
            speaker[0] = max(before, at_least) if at_least is not None else level
            volumes.append(round(speaker[0], 2))
            return before
        a = mw.Alarm(self.queued.append, lambda e: self.states[e],
                     lambda d, s, data: self.services.append((d, s, data)), lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, speaker_ready=lambda: True,
                     bed_state=lambda: 'asleep', speaker_volume=volume)
        a.poll()
        self.assertEqual(volumes, [0.7])                     # the ring itself: turned up from 0.66
        self.services.clear()
        for n in range(mw.MAX_IN_BED):
            self.now += mw.FOLLOWUP_MINUTES * 60
            self.assertEqual(a.poll(), 'nudged', n)
        rings = [(q['alarm'], round(q['alarm_peak'], 1)) for q in self.queued[1:]]
        self.assertEqual(rings[:5], [(2, 0.5), (3, 0.6), (4, 0.7), (5, 0.8), (6, 0.8)])   # each one longer and louder
        self.assertEqual(len(rings), 10)
        self.assertIn('slept through your last call', self.queued[-1]['prompt'])
        lights = [x for x in self.services if x[0] == 'light']
        self.assertEqual(len(lights), 10)                    # switched off half awake: on again every time
        self.assertEqual(len([x for x in self.services if x[0] == 'notify']), 1)   # the phone once, at the third
        self.assertEqual(volumes[:5], [0.7, 0.8, 0.9, 1.0, 1.0])
        run = mw._load()['last_run']
        self.assertEqual((run['phone_alert'], run['lights_again']), ('done', 'done'))
        self.assertEqual(a.poll(), 'gave up')                # half an hour of it is the end
        self.assertEqual(speaker[0], 0.66)                   # and the speaker is back where it was

    def test_getting_up_puts_the_speaker_volume_back(self):
        calls = []
        a = mw.Alarm(self.queued.append, lambda e: self.states[e], lambda *x: None, lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, speaker_ready=lambda: True,
                     speaker_volume=lambda **how: calls.append(how) or 0.4)
        a.poll()
        self.last_user = self.now + 1
        self.now += 10
        self.assertEqual(a.poll(), 'up')
        self.assertEqual(calls, [{'at_least': mw.WAKE_VOLUME}, {'level': 0.4}])

    def listening(self, levels, **more):
        """An alarm with the room camera's microphone giving these readings in turn, its waits skipped."""
        heard = iter(levels)
        a = mw.Alarm(self.queued.append, lambda e: self.states[e],
                     lambda d, s, data: self.services.append((d, s, data)), lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, room_sound=lambda: next(heard, None),
                     pc_sound=lambda: 'Outputs: Speakers (Bose Micro SoundLink) 70%.', **more)
        a.sleep = lambda seconds: None
        self.assertEqual(a.poll(), 'woke')
        a.listener.join(5)
        self.assertFalse(a.listener.is_alive())
        return a, mw._load()['last_run']

    def test_a_room_that_got_louder_after_the_ring_is_recorded_as_heard(self):
        # 2026-12-08: every step was "done" and the owner heard nothing until they unlocked the PC at 8:00.
        # Readings: one to start the stream, the quiet room, one more to restart it, then the ring.
        a, run = self.listening([-70.0, -63.0, -62.0, -61.0, -31.0])
        self.assertTrue(run['heard'].startswith('Confirmed: the room got 32 dB louder'), run['heard'])
        self.assertEqual([x for x in self.services if x[0] == 'notify'], [])
        self.assertNotIn('pc_sound', run)

    def test_a_room_that_stayed_quiet_rings_the_phone_and_keeps_what_the_pc_was_doing(self):
        a, run = self.listening([-70.0, -63.0] + [-62.5] * 20)
        self.assertTrue(run['heard'].startswith('NOT CONFIRMED: the room stayed as quiet'), run['heard'])
        notify = [x for x in self.services if x[0] == 'notify']
        self.assertEqual(len(notify), 1)
        self.assertEqual(notify[0][2]['data']['push']['sound']['critical'], 1)
        self.assertIn("can't hear it", notify[0][2]['message'])
        self.assertEqual((run['heard_alert'], run['pc_sound']), ('done', 'Outputs: Speakers (Bose Micro SoundLink) 70%.'))
        self.assertIn('NOT CONFIRMED', '\n'.join(mw.describe()))      # Jarvis is told when asked how the alarm went

    def test_a_camera_that_gives_no_sound_is_said_and_nobody_is_alerted_on_a_guess(self):
        a, run = self.listening([])
        self.assertTrue(run['heard'].startswith('not checked'), run['heard'])
        self.assertEqual([x for x in self.services if x[0] == 'notify'], [])

    def test_the_end_of_the_wake_up_is_recorded_with_the_volume_the_music_is_left_at(self):
        # The speaker goes back to where it was while the morning's music is still playing on it.
        a = mw.Alarm(self.queued.append, lambda e: self.states[e], lambda *x: None, lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, speaker_ready=lambda: True,
                     speaker_volume=lambda **how: 0.03)
        a.poll()
        self.assertEqual(mw._load()['last_run']['speaker_was'], '3% before the wake-up')
        self.last_user = self.now + 1
        self.now += 10
        self.assertEqual(a.poll(), 'up')
        self.assertEqual(mw._load()['last_run']['ended'],
                         '06:40 up, the speaker back at 3% (the music carries on at that)')

    def test_the_speaker_is_brought_up_in_the_minutes_before_the_alarm(self):
        # 2026-12-03: reconnecting the Bose took 25 s, the alarm waited 24, and the tone went out on a new link.
        tries, ready = [], [False]

        def speaker_ready():
            tries.append(self.now)
            return ready[0]
        a = mw.Alarm(self.queued.append, lambda e: self.states[e], lambda *x: None, lambda: '', lambda: self.idle,
                     lambda: self.last_user, clock=lambda: self.now, speaker_ready=speaker_ready)
        at = lambda h, m, s=0: datetime.datetime(2026, 10, 29, h, m, s).timestamp()
        self.now = at(6, 30)
        self.assertFalse(a.prepare())                        # ten minutes out: too early
        self.now = at(6, 36)
        self.assertTrue(a.prepare())                         # tried, the speaker did not answer
        ready[0] = True
        self.now = at(6, 37)
        self.assertTrue(a.prepare())
        self.now = at(6, 38)
        self.assertFalse(a.prepare())                        # it is up: left alone
        self.assertEqual(len(tries), 2)
        ready[0] = False
        a.prepared = None
        self.now = at(6, 39)
        self.assertFalse(a.prepare())                        # a minute out: nothing that could make the alarm late
        self.now = at(6, 40, 5)
        self.assertEqual(a.poll(), 'woke')
        self.assertFalse(a.prepare())                        # ringing: not now


class MusicTest(unittest.TestCase):
    def test_playlist_link_plays_in_order_and_resume_is_the_default(self):
        import music
        import preferences
        import spotify_mcp
        with mock.patch.object(preferences, 'read', return_value={'morning_music': 'spotify:playlist:abc'}),                 mock.patch.object(music, 'perform', return_value='') as perform,                 mock.patch.object(spotify_mcp, 'api') as api:
            with mock.patch.object(mw, 'spotify_says', return_value='Confirmed: playing'):
                self.assertEqual(mw.start_music(), 'started spotify:playlist:abc; Confirmed: playing')
        perform.assert_called_once_with('play', 'spotify:playlist:abc')
        api.assert_called_once_with('PUT', '/me/player/shuffle', params={'state': 'false'})
        with mock.patch.object(preferences, 'read', return_value={}),                 mock.patch.object(music, 'perform', return_value='') as perform, \
                mock.patch.object(mw, 'spotify_says', return_value='Confirmed: playing'):
            mw.start_music()
        perform.assert_called_once_with('resume')

    def test_a_play_command_that_was_taken_and_plays_nothing_is_sent_once_more_and_said(self):
        import music
        import preferences
        import spotify_mcp
        said = iter(['NOT CONFIRMED: Spotify says nothing is playing', 'Confirmed: playing'])
        with mock.patch.object(preferences, 'read', return_value={'morning_music': 'spotify:playlist:abc'}), \
                mock.patch.object(music, 'perform', return_value='') as perform, \
                mock.patch.object(spotify_mcp, 'api'), \
                mock.patch.object(mw, 'spotify_says', side_effect=lambda: next(said)):
            result = mw.start_music()
        self.assertEqual(perform.call_count, 2)
        self.assertEqual(result, 'started spotify:playlist:abc; Confirmed: playing (after a second try)')

    def test_what_spotify_and_windows_say_after_the_play_command(self):
        import sound
        import spotify_mcp
        playing = {'is_playing': True, 'item': {'name': 'Country Roads'}, 'device': {'name': 'DRACO420'}}
        bose = {'name': 'Speakers (Bose Micro SoundLink)', 'volume': 70, 'muted': False, 'peak': 0.4}
        wait = lambda seconds: None

        def says(playback, outputs):
            with mock.patch.object(spotify_mcp, 'dispatch', side_effect=playback), \
                    mock.patch.object(sound, 'from_program', return_value=outputs):
                return mw.spotify_says(sleep=wait)
        self.assertEqual(says([playing], [bose]), 'Confirmed: Spotify says "Country Roads" is playing on DRACO420, '
                                                  'and its sound is going to Speakers (Bose Micro SoundLink) at 70%')
        self.assertEqual(says([{'is_playing': False}, playing], [bose])[:10], 'Confirmed:')   # just opened: asked twice
        self.assertEqual(says([{'is_playing': False}] * 2, [bose]), 'NOT CONFIRMED: Spotify says nothing is playing')
        silent = says([playing], [dict(bose, peak=0.0)])
        self.assertTrue(silent.startswith('NOT CONFIRMED') and 'no sound from it is reaching' in silent, silent)
        self.assertIn('MUTED', says([playing], [dict(bose, muted=True)]))


class MorningWindowTest(unittest.TestCase):
    """Presence automations must not undo the alarm: no fan on, no lights off, 6:00-7:10 on weekdays."""

    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / 'scripts' / 'bedroom_morning_window.py'
        spec = importlib.util.spec_from_file_location('bedroom_morning_window', path)
        cls.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.script)

    @staticmethod
    def automation(automation_id, trigger_id, action):
        return {'id': automation_id, 'description': 'x', 'triggers': [{'trigger': 'state', 'id': trigger_id}],
                'actions': [{'choose': [
                    {'conditions': [{'condition': 'trigger', 'id': 'other'}], 'sequence': [{'action': 'noop'}]},
                    {'conditions': [{'condition': 'trigger', 'id': trigger_id}], 'sequence': [{'action': action}]},
                ]}]}

    def test_fan_arrival_is_blocked_only_on_its_own_branch_and_applying_twice_changes_nothing(self):
        before = self.automation(self.script.FAN_ID, 'arrive', 'fan.turn_on')
        after = self.script.fan_config(before)
        other, arrive = after['actions'][0]['choose']
        self.assertIn(self.script.OUTSIDE_WINDOW, arrive['conditions'])
        self.assertNotIn(self.script.OUTSIDE_WINDOW, other['conditions'])
        self.assertEqual(self.script.fan_config(after), after)
        self.assertEqual(len(before['actions'][0]['choose'][1]['conditions']), 1)  # original left untouched

    def test_lights_stay_on_in_the_window_and_are_rechecked_at_its_end(self):
        after = self.script.lights_config(self.automation(self.script.LIGHTS_ID, 'empty', 'light.turn_off'))
        self.assertIn(self.script.OUTSIDE_WINDOW, after['actions'][0]['choose'][1]['conditions'])
        self.assertIn(self.script.LIGHTS_RECHECK, after['triggers'])
        self.assertEqual(self.script.lights_config(after), after)

    def test_the_640_window_already_in_home_assistant_is_replaced_not_doubled(self):
        old = self.automation(self.script.LIGHTS_ID, 'empty', 'light.turn_off')
        old['actions'][0]['choose'][1]['conditions'].append(self.script.OLD_WINDOWS[0])
        old['description'] = ("x Weekdays 06:40-07:10 presence never turns the lights off, so a sleeper the sensor "
                              "misses keeps the alarm's lights; 07:10 rechecks three clear minutes. y")
        after = self.script.lights_config(old)
        conditions = after['actions'][0]['choose'][1]['conditions']
        self.assertEqual(self.script.WINDOW['after'], '06:00:00')
        self.assertEqual([c for c in conditions if c.get('condition') == 'not'], [self.script.OUTSIDE_WINDOW])
        self.assertNotIn('06:40', after['description'])
        self.assertEqual(after['description'].count('06:00-07:10'), 1)      # its own later wording is kept, said once
        self.assertIn('three clear minutes', after['description'])
        self.assertEqual(self.script.lights_config(after), after)

    def test_recheck_lands_just_outside_the_window_so_it_can_act(self):
        self.assertEqual(self.script.LIGHTS_RECHECK['at'], self.script.WINDOW['before'])  # "before" excludes it

    def test_an_unexpected_automation_is_refused(self):
        with self.assertRaises(ValueError):
            self.script.fan_config(self.automation('something_else', 'arrive', 'fan.turn_on'))
        with self.assertRaises(ValueError):
            self.script.fan_config(self.automation(self.script.FAN_ID, 'arrive', 'light.turn_on'))


class SettingTest(unittest.TestCase):
    """The owner asks for another time: the routine, the PC's wake-up and the night display all follow.
    2026-12-02 is a Wednesday."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(mw, 'PATH', Path(self.tmp.name) / 'wake.json')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        Path(self.tmp.name, 'alarm.json').write_text('{"time": "06:40"}', encoding='utf-8')   # these mornings were 6:40
        self.home = {'id': mw.PC_WAKE_AUTOMATION, 'actions': [{'action': 'script.wake_pc'}],
                     'triggers': [{'trigger': 'time', 'at': '06:35:00', 'weekday': ['mon', 'tue', 'wed', 'thu', 'fri']}]}
        self.night = datetime.datetime(2026, 12, 2, 23, 40)

    def api(self, method, endpoint, data=None):
        self.assertEqual(endpoint, '/api/config/automation/config/' + mw.PC_WAKE_AUTOMATION)
        if method == 'POST':
            self.home = data
        return dict(self.home)

    def wakes(self):
        return [(t['at'], t['weekday']) for t in self.home['triggers']]

    def test_untouched_it_is_six_on_weekdays(self):
        Path(self.tmp.name, 'alarm.json').unlink()                # nothing saved: the alarm as it comes
        self.assertEqual(mw.wake_time(datetime.date(2026, 12, 3)), datetime.time(6, 0))
        self.assertIsNone(mw.wake_time(datetime.date(2026, 12, 5)))
        self.assertIn('will wake the PC for it (05:55 mon, tue, wed, thu, fri)', mw.sync_pc_wake(self.night, self.api))
        self.assertIn('already wakes the PC', mw.sync_pc_wake(self.night, self.api))

    def test_one_morning_at_six(self):
        said = mw.set_alarm('06:00', 'next', now=self.night, api=self.api)
        self.assertIn('Next alarm: Thursday Dec 3, 6:00 AM. That is a one-day change; weekdays are otherwise 6:40 AM.', said)
        found = mw.around(self.night)
        self.assertEqual((found['next'], found['prev']), (datetime.datetime(2026, 12, 3, 6, 0), datetime.datetime(2026, 12, 2, 6, 40)))
        self.assertEqual(mw.wake_time(datetime.date(2026, 12, 4)), datetime.time(6, 40))
        self.assertTrue(mw.due(datetime.datetime(2026, 12, 3, 6, 0, 5), '2026-12-02'))
        self.assertFalse(mw.due(datetime.datetime(2026, 12, 3, 5, 59), '2026-12-02'))
        self.assertFalse(mw.due(datetime.datetime(2026, 12, 3, 6, 40), '2026-12-03'))      # it rang at six: not again at 6:40
        self.assertTrue(mw.keep_awake_window(datetime.datetime(2026, 12, 3, 5, 52)))
        self.assertEqual(self.wakes(), [('05:55:00', ['thu']), ('06:35:00', ['mon', 'tue', 'wed', 'fri'])])
        # After it has rung, the PC's wake-up goes back to the usual for every day.
        mw.sync_pc_wake(datetime.datetime(2026, 12, 3, 6, 1), self.api)
        self.assertEqual(self.wakes(), [('06:35:00', ['mon', 'tue', 'wed', 'thu', 'fri'])])

    def test_a_new_time_for_good(self):
        said = mw.set_alarm('6am', now=self.night, api=self.api)
        self.assertIn('Next alarm: Thursday Dec 3, 6:00 AM.', said)
        self.assertNotIn('one-day', said)
        self.assertEqual(mw.wake_time(datetime.date(2026, 12, 9)), datetime.time(6, 0))
        self.assertEqual(self.wakes(), [('05:55:00', ['mon', 'tue', 'wed', 'thu', 'fri'])])

    def test_skipping_a_morning_and_a_weekend_alarm(self):
        said = mw.set_alarm(day='next', off=True, now=self.night, api=self.api)
        self.assertIn('Next alarm: Friday Dec 4, 6:40 AM.', said)
        self.assertIn('No alarm on Thursday Dec 3.', said)
        self.assertFalse(mw.due(datetime.datetime(2026, 12, 3, 6, 40), None))
        mw.set_alarm('09:15', '2026-12-05', now=self.night, api=self.api)
        self.assertEqual(mw.wake_time(datetime.date(2026, 12, 5)), datetime.time(9, 15))
        self.assertIn(('09:10:00', ['sat']), self.wakes())
        self.assertEqual(self.wakes(), [('06:35:00', ['mon', 'tue', 'wed', 'fri']), ('09:10:00', ['sat'])])

    def test_what_it_cannot_read_changes_nothing(self):
        for time_of_day, day in (('soon', ''), ('25:00', ''), ('06:00', 'someday'), ('06:00', '2026-12-01')):
            with self.assertRaises(ValueError):
                mw.set_alarm(time_of_day, day, now=self.night, api=self.api)
        self.assertEqual(mw.wake_time(datetime.date(2026, 12, 3)), datetime.time(6, 40))

    def test_home_assistant_down_is_said_and_the_time_still_changes(self):
        def down(*_):
            raise OSError('unreachable')
        said = mw.set_alarm('06:00', 'next', now=self.night, api=down)
        self.assertIn('Home Assistant could not be told', said)
        self.assertEqual(mw.wake_time(datetime.date(2026, 12, 3)), datetime.time(6, 0))

    def test_the_tool_is_offered(self):
        import local_brain
        import tools
        import truth_guard
        self.assertIn(tools.set_alarm, tools.TOOLS)
        self.assertIn('set_alarm', local_brain.TOOLS)
        self.assertIn('set_alarm', truth_guard.MUST_REPORT_FAILURE)


class ReconnectTest(unittest.TestCase):
    def run_connect(self, states):
        import bluetooth_audio
        waits = []
        with mock.patch.object(bluetooth_audio, 'connected', side_effect=states), \
                mock.patch.object(bluetooth_audio, 'request_reconnect') as request:
            result = bluetooth_audio.connect('Bose', sleep=waits.append)
        return result, request.call_count, len(waits)

    def test_already_connected_sends_nothing(self):
        self.assertEqual(self.run_connect([True]), (True, 0, 0))

    def test_stops_as_soon_as_the_speaker_is_up(self):
        self.assertEqual(self.run_connect([False, False, True]), (True, 2, 2))

    def test_gives_up_when_the_speaker_never_answers(self):
        self.assertEqual(self.run_connect([False] * 6), (False, 5, 5))

    def test_a_failed_request_is_retried_not_raised(self):
        import bluetooth_audio
        with mock.patch.object(bluetooth_audio, 'connected', side_effect=[False, True]), \
                mock.patch.object(bluetooth_audio, 'request_reconnect', side_effect=OSError('no driver')):
            self.assertTrue(bluetooth_audio.connect('Bose', sleep=lambda _: None))


if __name__ == '__main__':
    unittest.main()
