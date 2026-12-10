import datetime
import unittest
from unittest import mock

import night_dash
import night_mode


SYNC = {"running": False, "did": []}
MEMORY = {}
KEPT_DARK = []


def setUpModule():
    """The real projector, screen sync, strips and data/ are never touched from here: stand-ins throughout."""
    import pc_lights
    import screen_sync

    def control(action):
        SYNC["did"].append(action)
        SYNC["running"] = action == "on"
        return f"sync {action}"

    def candle():
        SYNC["did"].append("candle")
        SYNC["running"] = False
        return "candle"
    for owner, name, value in ((night_mode, "_projector", lambda lit: ""),
                               (screen_sync, "running", lambda: SYNC["running"]),
                               (screen_sync, "control", control), (pc_lights, "desk_candle", candle),
                               (night_mode, "_keep_dark", lambda on: KEPT_DARK.append(on)),
                               (night_mode, "_read", lambda: dict(MEMORY)),
                               (night_mode, "_write", lambda **c: MEMORY.update(c))):
        patch = mock.patch.object(owner, name, value)
        patch.start()
        unittest.addModuleCleanup(patch.stop)


REAL_PROJECTOR = night_mode._projector


class TheProjectorAtNight(unittest.TestCase):
    def setUp(self):
        import projector
        import room
        self.saved, self.on, self.lit, self.shows, self.display = {}, True, True, "pc", True

        def picture(lit):
            self.lit = lit
            return True

        def night():
            if self.display is None:
                raise RuntimeError("the app hasn't been built")
            if self.display:
                self.shows = "night"
            return self.display

        def show_pc():
            self.lit, self.shows = True, "pc"      # the real one lights a dark picture first
            return True
        for owner, name, value in ((room, "_read", lambda: {k: dict(v) for k, v in self.saved.items()}),
                                   (room, "_write", lambda data: (self.saved.clear(), self.saved.update(data))),
                                   (projector, "answers", lambda tries=2, timeout=1.0: self.on),
                                   (projector, "status", lambda: {"on": True, "picture": self.lit}),
                                   (projector, "picture", picture), (projector, "night", night),
                                   (projector, "show_pc", show_pc)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_night_display_for_the_night_and_the_pc_again_when_it_ends(self):
        self.assertEqual(REAL_PROJECTOR(True), "the night display is on the projector")
        self.assertEqual((self.shows, self.lit), ("night", True))
        self.assertEqual(REAL_PROJECTOR(False), "the projector is back on the PC's picture")
        self.assertEqual(self.shows, "pc")
        self.assertEqual(REAL_PROJECTOR(False), "")      # ended once: a second ending changes nothing

    def test_dark_when_the_display_cannot_be_put_up_and_lit_again_when_it_ends(self):
        for self.display in (False, None):               # not confirmed in front; could not be sent at all
            self.assertIn("its picture is off instead", REAL_PROJECTOR(True))
            self.assertFalse(self.lit)
            self.assertEqual(REAL_PROJECTOR(False), "the projector is back on the PC's picture")
            self.assertTrue(self.lit)

    def test_one_that_was_already_dark_stays_dark_all_night_and_in_the_morning(self):
        self.lit = False
        self.assertEqual(REAL_PROJECTOR(True), "")
        self.assertEqual(REAL_PROJECTOR(False), "")
        self.assertEqual((self.shows, self.lit), ("pc", False))

    def test_in_standby_nothing_is_tried(self):
        self.on = False
        self.assertEqual(REAL_PROJECTOR(True), "")
        self.assertEqual(self.saved, {})


class NightDisplayFollowsNightMode(unittest.TestCase):
    def test_night_mode_means_the_night_display_at_any_hour(self):
        mode = night_dash.Mode()
        afternoon = datetime.datetime(2026, 12, 3, 15, 0)
        self.assertFalse(mode.decide(afternoon, lights=True))
        self.assertTrue(mode.decide(afternoon, lights=True, night_mode=True))

    def test_without_night_mode_nothing_changes(self):
        mode = night_dash.Mode()
        self.assertTrue(mode.decide(datetime.datetime(2026, 12, 3, 22, 0), lights=False, night_mode=False))


class SleepAndWake(unittest.TestCase):
    def setUp(self):
        self.saved = {}
        patches = [mock.patch.object(night_mode, '_read', lambda: dict(self.saved)),
                   mock.patch.object(night_mode, '_write', lambda **c: self.saved.update(c))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        night_mode._cached.update(on=None, at=0)

    def test_night_mode_off_leaves_the_lights_alone(self):
        with mock.patch.object(night_mode, 'is_on', return_value=False), \
                mock.patch.object(night_mode, '_rgb_red') as red, mock.patch.object(night_mode, '_switch') as switch:
            night_mode.before_sleep()
        red.assert_not_called()
        switch.assert_not_called()

    def test_night_mode_on_reddens_and_tells_home_assistant(self):
        with mock.patch.object(night_mode, 'is_on', return_value=True), \
                mock.patch.object(night_mode, '_rgb_red', return_value=(3, 0)), \
                mock.patch.object(night_mode, '_switch') as switch:
            result = night_mode.before_sleep()
        switch.assert_called_once()
        self.assertEqual(switch.call_args[0][:2], (night_mode.ASLEEP, True))
        self.assertIn('red on 3 devices', result)
        self.assertTrue(self.saved['red'])

    def test_a_slow_home_assistant_doesnt_hold_up_sleep(self):
        import time
        with mock.patch.object(night_mode, 'is_on', return_value=True), \
                mock.patch.object(night_mode, '_rgb_red', return_value=(3, 0)), \
                mock.patch.object(night_mode, '_switch', side_effect=lambda *a, **k: time.sleep(3)):
            began = time.monotonic()
            night_mode.before_sleep(budget=.5)
            self.assertLess(time.monotonic() - began, 1.5)

    def test_morning_wake_restores_and_ends_night_mode(self):
        self.saved.update(red=True, asleep_at=1)
        states = {night_mode.ASLEEP: 'on'}
        with mock.patch.object(night_mode, '_state', side_effect=lambda e, timeout=None: states.get(e, 'off')), \
                mock.patch.object(night_mode, '_switch') as switch, \
                mock.patch.object(night_mode, '_restore_pc', return_value='restored') as restore, \
                mock.patch.object(night_mode, 'is_on', return_value=True):
            night_mode.after_wake(datetime.datetime(2026, 12, 4, 5, 55))
        restore.assert_called_once()
        self.assertIn(mock.call(night_mode.ASLEEP, False, timeout=5), switch.call_args_list)
        self.assertIn(mock.call(night_mode.NIGHT, False, timeout=5), switch.call_args_list)
        self.assertFalse(self.saved['red'])

    def test_a_wake_in_the_night_keeps_night_mode(self):
        self.saved.update(red=True)
        with mock.patch.object(night_mode, '_state', return_value='off'), \
                mock.patch.object(night_mode, '_switch') as switch, \
                mock.patch.object(night_mode, '_restore_pc', return_value='restored'), \
                mock.patch.object(night_mode, 'is_on', return_value=True):
            night_mode.after_wake(datetime.datetime(2026, 12, 4, 2, 0))
        switch.assert_not_called()


class NightModeOnSleepsThePC(unittest.TestCase):
    def setUp(self):
        night_mode._sleep_asked[0] = 0
        patch = mock.patch.object(night_mode, 'sleep_pc', return_value=[])
        self.sleep = patch.start()
        self.addCleanup(patch.stop)

    def look(self, last, now):
        with mock.patch.object(night_mode, 'is_on', return_value=now):
            return night_mode._watch(last)

    def test_switched_on_in_home_assistant_the_pc_sleeps(self):
        self.assertTrue(self.look(False, True))
        self.sleep.assert_called_once()

    def test_already_on_when_jarvis_starts_or_the_pc_wakes_it_stays_awake(self):
        self.assertTrue(self.look(None, True))
        self.assertTrue(self.look(True, True))
        self.sleep.assert_not_called()

    def test_ended_somewhere_else_the_projector_goes_back_to_the_pc(self):
        # Switched off on the phone, or by Home Assistant at 9:30 while the PC slept: nothing here ended it.
        held = {"night"}
        with mock.patch.object(night_mode, '_holds_projector', lambda: bool(held)),              mock.patch.object(night_mode, '_projector', side_effect=lambda night: held.clear() or "back") as back:
            self.assertTrue(self.look(True, True))         # still on: the night display stays
            back.assert_not_called()
            self.assertFalse(self.look(True, False))
            self.assertFalse(self.look(False, False))      # put back once, not at every look
        back.assert_called_once_with(False)

    def test_home_assistant_not_answering_is_not_a_switch(self):
        self.assertFalse(self.look(False, None))
        self.assertTrue(self.look(True, None))
        self.sleep.assert_not_called()

    def test_by_voice_it_sleeps_and_names_the_work_it_pauses(self):
        self.sleep.return_value = ['the Builder agent']
        with mock.patch.object(night_mode, '_switch'), mock.patch.object(night_mode, '_state', return_value='off'):
            result = night_mode.control('on')
        self.sleep.assert_called_once()
        self.assertIn('goes to sleep', result)
        self.assertIn('PAUSES work that is running now: the Builder agent', result)

    def test_off_never_sleeps_it(self):
        with mock.patch.object(night_mode, '_switch'), mock.patch.object(night_mode, '_read', return_value={}):
            night_mode.control('off')
        self.assertFalse(self.look(True, False))
        self.sleep.assert_not_called()


class OneSleepPerSwitch(unittest.TestCase):
    def test_asked_twice_it_sleeps_once(self):
        import tools
        night_mode._sleep_asked[0] = 0
        with mock.patch.object(night_mode.threading, 'Timer') as timer, \
                mock.patch.object(tools, 'running_work', return_value=[]):
            night_mode.sleep_pc()
            night_mode.sleep_pc()
        timer.assert_called_once()
        self.assertIs(timer.call_args[0][1], tools._suspend)
        night_mode._sleep_asked[0] = 0


class ScreenSyncStaysStoppedAllNight(unittest.TestCase):
    """2026-12-09: the strips keep WLED's red candle while night mode is on, so screen sync must stay stopped."""

    def setUp(self):
        MEMORY.clear()
        SYNC.update(running=True, did=[])

    def look(self, last, now):
        with mock.patch.object(night_mode, 'is_on', return_value=now), \
                mock.patch.object(night_mode, 'sleep_pc', side_effect=lambda: night_mode._sync_off()):
            return night_mode._watch(last)

    def test_stopped_as_it_goes_on_kept_stopped_and_back_when_it_ends(self):
        self.look(False, True)
        self.assertEqual(SYNC["did"], ["off"])
        SYNC["running"] = True                  # HyperHDR came back after a wake in the night
        self.look(True, True)
        self.assertEqual(SYNC["did"], ["off", "candle"])
        self.look(True, True)                   # nothing came back: nothing done
        self.assertEqual(SYNC["did"], ["off", "candle"])
        self.look(True, False)
        self.assertEqual(SYNC["did"], ["off", "candle", "on"])
        self.look(False, False)                 # once, not at every look
        self.assertEqual(SYNC["did"], ["off", "candle", "on"])

    def test_not_running_before_it_is_not_started_after(self):
        SYNC["running"] = False
        self.look(False, True)
        self.look(True, False)
        self.assertEqual(SYNC["did"], [])

    def test_a_wake_in_the_night_leaves_it_stopped_and_the_morning_brings_it_back(self):
        import pc_lights
        with mock.patch.object(pc_lights, '_rgb_on', return_value='rgb on'), \
                mock.patch.object(night_mode, '_state', return_value='off'), \
                mock.patch.object(night_mode, '_switch'), \
                mock.patch.object(night_mode, 'is_on', return_value=True):
            MEMORY.update(red=True)
            SYNC["running"] = False
            night_mode.after_wake(datetime.datetime(2026, 12, 4, 2, 0))
            self.assertEqual(SYNC["did"], [])
            MEMORY.update(red=True)
            night_mode.after_wake(datetime.datetime(2026, 12, 4, 5, 55))
        self.assertEqual(SYNC["did"], ["on"])


class HomeAssistantPlan(unittest.TestCase):
    def _plan(self):
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location('b', Path(__file__).resolve().parents[1] / 'scripts' / 'bedroom_night_mode.py')
        b = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(b)
        return b

    def test_the_strips_get_a_red_candle_at_5_percent_from_the_moment_it_goes_on(self):
        b = self._plan()
        branches = {str(c['conditions'][0]['id']): c['sequence'] for c in b.AUTOMATION['actions'][0]['choose']}
        for trigger in ('start', 'asleep'):
            lit = [a for a in branches[trigger] if a.get('action') == 'light.turn_on']
            self.assertTrue(lit, trigger)
            self.assertEqual(lit[0]['data'], {'rgb_color': [255, 0, 0], 'brightness_pct': 5, 'effect': 'Candle'})
            self.assertTrue(any(a.get('action') == 'select.select_option' and a['data'] == {'option': '0'}
                                for a in branches[trigger]))
        awake = [c for c in b.AUTOMATION['actions'][0]['choose'] if c['conditions'][0]['id'] == 'awake'][0]
        self.assertIn({'condition': 'state', 'entity_id': b.NIGHT, 'state': 'off'}, awake['conditions'])

    def test_presence_guard_added_once(self):
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location('b', Path(__file__).resolve().parents[1] / 'scripts' / 'bedroom_night_mode.py')
        b = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(b)
        config = {'description': 'x', 'actions': [{'choose': [
            {'conditions': [{'condition': 'trigger', 'id': 'arrive'}], 'sequence': []},
            {'conditions': [{'condition': 'trigger', 'id': 'empty'}], 'sequence': []}]}]}
        once = b.guard_presence(config)
        twice = b.guard_presence(once)
        self.assertEqual(twice['actions'][0]['choose'][0]['conditions'].count(b.GUARD), 1)
        self.assertNotIn(b.GUARD, twice['actions'][0]['choose'][1]['conditions'])


if __name__ == '__main__':
    unittest.main()
