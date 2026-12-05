import tempfile
import unittest
from pathlib import Path
from unittest import mock

import projector
import wall

AWAKE = "  mWakefulness=Awake"
PC = "  mCurrentFocus=Window{c486763 u0 com.mediatek.wwtv.tvcenter/com.mediatek.wwtv.tvcenter.nav.TurnkeyUiMainActivity}"
HOME = "  mCurrentFocus=Window{adf5122 u0 com.android.tv.settings/com.android.tv.settings.MainSettings}"
VOLUME = "[v] will control stream=3 (STREAM_MUSIC)\n[v] volume is 6 in range [0..15]"
APP = "  mCurrentFocus=Window{1f2e3d4 u0 jarvis.projector/jarvis.projector.Show}"


class Reached(unittest.TestCase):
    """The projector here is a stand-in: `self.up` is whether it answers, `self.sent` what it was told."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.up, self.sent, self.focus, self.level, self.picture, self.light = True, [], PC, 6, "1", "1"
        self.installed, self.takes_apps, self.pushed = 0, True, {}

        def shell(*commands, timeout=8):
            if not self.up:
                raise projector.Unreachable("The projector doesn't answer.")
            self.sent.extend(commands)
            projector._answered()
            said = []
            for command in commands:
                if "am start" in command:
                    self.focus = APP if projector.APP in command else PC
                if command.startswith("pm install") and self.takes_apps:
                    self.installed = projector.APP_VERSION
                if "--set" in command:
                    self.level = int(command.rsplit(" ", 1)[1])
                if command.startswith("settings put global power_picture_off"):
                    self.picture = command[-1]
                if command.startswith("echo ") and command.endswith(projector.LIGHT):
                    self.light = command[5]
                said.append(AWAKE if "mWakefulness" in command else self.focus if "mCurrentFocus" in command
                            else VOLUME.replace("is 6", f"is {self.level}") if "volume" in command
                            else "  mStayOn=true" if "mStayOn" in command
                            else self.picture if command == "settings get global power_picture_off"
                            else self.light if command == "cat " + projector.LIGHT
                            else f"    versionCode={self.installed} minSdk=24" if "versionCode" in command and self.installed
                            else ("Success" if self.takes_apps else "Failure [INSTALL_FAILED]") if command.startswith("pm install")
                            else "")
            return said
        for name, value in (("SEEN", Path(folder.name) / "seen.json"), ("_shell", shell),
                            ("_push", lambda files, timeout=30: self.pushed.update(files)),
                            ("answers", lambda tries=2, timeout=1.0: self.up and (projector._answered() or True))):
            patch = mock.patch.object(projector, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        projector._seen[0] = 0.0


class OnOrOff(Reached):
    def test_one_that_never_answered_is_not_called_off(self):
        self.up = False
        self.assertFalse(projector.off())

    def test_silence_after_it_has_answered_means_off(self):
        self.assertFalse(projector.off())
        self.up = False
        self.assertFalse(projector.off(grace=30))      # a moment of bad Wi-Fi is forgiven
        projector._seen[0] -= 31
        self.assertTrue(projector.off(grace=30))

    def test_a_restarted_jarvis_still_knows_the_door_worked(self):
        projector.answers()
        self.up, projector._seen[0] = False, 0.0
        self.assertTrue(projector.known())
        self.assertTrue(projector.off(grace=30))

    def test_an_old_answer_is_not_trusted_for_ever(self):
        projector.answers()
        self.assertFalse(projector.known(now=projector._seen[0] + projector.TRUST + 1))

    def test_in_standby_windows_still_has_it_but_it_is_not_lit(self):
        with mock.patch.object(wall, "projector_on", lambda screens=None: True):
            self.assertTrue(wall.projector_lit())
            self.up, projector._seen[0] = False, 0.0
            self.assertFalse(wall.projector_lit())
        with mock.patch.object(wall, "projector_on", lambda screens=None: False):
            self.up = True
            self.assertFalse(wall.projector_lit())


class WhatItShows(Reached):
    def test_status_reads_its_state_its_picture_and_its_volume(self):
        self.assertEqual(projector.status(), {"on": True, "state": "awake", "app": "com.mediatek.wwtv.tvcenter",
                                               "pc": True, "picture": True, "volume": 40})
        self.up = False
        self.assertEqual(projector.status(), {"on": False})

    def test_already_on_the_pc_nothing_is_sent(self):
        self.assertTrue(projector.show_pc())
        self.assertFalse([c for c in self.sent if "am start" in c])

    def test_off_its_home_screen_to_the_pc(self):
        self.focus = HOME
        self.assertTrue(projector.show_pc(sleep=lambda s: None))
        self.assertTrue([c for c in self.sent if "am start" in c and "HDMIInputService%2FHW5" in c])

    def test_what_is_put_on_the_wall_brings_the_projector_to_the_pc(self):
        self.focus = HOME
        with mock.patch.object(wall, "projector_on", lambda screens=None: True), mock.patch.object(projector.time, "sleep", lambda s: None):
            self.assertEqual(wall._on_the_projector(), "")
            self.assertEqual(self.focus, PC)
            self.up = False
            self.assertIn("NOT CONFIRMED", wall._on_the_projector())

    def test_a_projector_never_reached_adds_nothing_to_the_wall(self):
        self.up = False
        with mock.patch.object(wall, "projector_on", lambda screens=None: True):
            self.assertEqual(wall._on_the_projector(), "")


class DarkAndLit(Reached):
    def test_off_is_its_picture_and_on_brings_it_back(self):
        self.assertIn("Confirmed: the projector's picture and light are off", projector.control("off"))
        self.assertEqual((self.picture, self.light), ("0", "0"))
        self.assertIn("light off: dark", projector.control("status"))
        self.assertEqual(projector.control("on"), "Confirmed: the projector's picture is on.")
        self.assertEqual((self.picture, self.light), ("1", "1"))
        self.assertFalse([c for c in self.sent if "KEYCODE_SLEEP" in c])

    def test_putting_something_on_the_wall_lights_a_dark_projector(self):
        self.picture = self.light = "0"
        self.assertTrue(projector.show_pc())
        self.assertEqual((self.picture, self.light), ("1", "1"))

    def test_a_black_picture_with_the_laser_lit_does_not_count_as_off(self):
        self.picture = "0"
        self.assertFalse(projector.status()["picture"])      # dark to look at...
        projector.control("off")
        self.assertEqual(self.light, "0")                    # ...and off puts the light out as well

    def test_on_cannot_undo_standby(self):
        projector.answers()
        self.up = False
        self.assertIn("only its remote", projector.control("on"))


class ItsOwnApp(Reached):
    """Jarvis's app on the projector, and the night display in it."""

    def setUp(self):
        super().setUp()
        import night_dash
        patch = mock.patch.object(night_dash, "note", lambda now=None: {"own": True, "place": None, "wake": {}})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_night_display_is_copied_over_and_started(self):
        self.focus = HOME
        self.assertTrue(projector.night(sleep=lambda s: None))
        self.assertEqual(self.installed, projector.APP_VERSION)        # a projector without the app gets it first
        for name in projector.NIGHT:
            self.assertEqual(self.pushed[f"{projector.PAGES}/{name}"], projector.HUD / name)
        self.assertIn(b'"own": true', self.pushed[f"{projector.PAGES}/night-data.json"])   # the page fetches for itself
        self.assertTrue(any(f"am start -n {projector.APP}/.Show --es page night" in sent for sent in self.sent))
        self.assertIn("the night display", projector.describe())

    def test_an_app_already_there_is_not_installed_again(self):
        self.installed = projector.APP_VERSION
        projector.night(sleep=lambda s: None)
        self.assertFalse(any("pm install" in sent for sent in self.sent))
        self.assertNotIn("/data/local/tmp/jarvis-projector.apk", self.pushed)

    def test_a_dark_projector_is_lit_for_it(self):
        self.picture = self.light = "0"
        self.assertIn("Confirmed", projector.control("night"))
        self.assertEqual((self.picture, self.light), ("1", "1"))

    def test_a_projector_that_refuses_the_app_is_said_so(self):
        self.takes_apps = False
        self.assertTrue(projector.control("night display").startswith("NOT DONE"))

    def test_in_standby_it_is_not_tried(self):
        self.up = False
        self.assertTrue(projector.control("night").startswith("NOT DONE"))
        self.assertEqual(self.pushed, {})

    def test_every_file_the_page_loads_is_copied(self):
        page = (projector.HUD / "night.html").read_text(encoding="utf-8")
        import re
        for name in re.findall(r'(?:src|href)="/([\w.-]+)"', page):
            self.assertIn(name, projector.NIGHT)

    def test_its_pages_stay_readable_by_its_old_browser(self):
        # The projector's web view is Chrome 66: ?? and ?. are syntax errors there and stop the whole file.
        import re
        for name in projector.NIGHT:
            if name.endswith(".js"):
                code = re.sub(r"/\*.*?\*/|//[^\n]*", "", (projector.HUD / name).read_text(encoding="utf-8"), flags=re.S)
                for newer in ("??", "?.", ".matchAll(", ".replaceAll(", ".flat(", ".flatMap(", "Object.fromEntries("):
                    found = [m.start() for m in re.finditer(re.escape(newer), code)
                             if not (newer == "?." and code[m.end():m.end() + 1].isdigit())]     # a ? b : .5
                    self.assertEqual(found, [], f"{name} uses {newer}")

    def test_the_app_is_the_version_this_code_installs(self):
        manifest = (projector.HUD.parent / "projector_app" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn(f'package="{projector.APP}"', manifest)
        self.assertIn(f'android:versionCode="{projector.APP_VERSION}"', manifest)


class TheRemote(Reached):
    def test_volume_is_a_percentage_of_its_own_scale(self):
        self.assertEqual(projector.volume(), 40)
        self.assertEqual(projector.volume(100), 100)
        self.assertEqual(self.level, 15)

    def test_a_floor_raises_it_and_never_lowers_it(self):
        self.assertEqual(projector.volume(at_least=40), 40)
        self.assertFalse([c for c in self.sent if "--set" in c])
        self.level = 1
        self.assertEqual(projector.volume(at_least=40), 40)
        self.assertEqual(self.level, 6)

    def test_buttons_go_in_order_and_an_unknown_one_is_refused(self):
        self.assertEqual(projector.press("down, down ok"), ["down", "down", "ok"])
        self.assertEqual(self.sent[-1], "input keyevent KEYCODE_DPAD_DOWN KEYCODE_DPAD_DOWN KEYCODE_DPAD_CENTER")
        with self.assertRaises(ValueError):
            projector.press("eject")

    def test_standby_is_confirmed_by_its_silence(self):
        naps = []

        def nap(seconds):
            naps.append(seconds)
            self.up = False
        self.assertTrue(projector.standby(sleep=nap))
        self.assertIn("input keyevent KEYCODE_SLEEP", self.sent)
        self.assertTrue(projector.off(grace=30))       # known off at once, not after the grace


class WhatJarvisSays(Reached):
    def test_the_words_say_what_was_confirmed(self):
        self.assertEqual(projector.control("status"), "The projector is on, showing the PC's picture. Its volume is 40%.")
        self.assertEqual(projector.control("volume", "up"), "Confirmed: the projector's volume is 53%.")
        self.assertIn("Confirmed", projector.control("pc"))
        self.assertIn("Confirmed", projector.control("screensaver", "off"))
        self.assertIn("NOT DONE", projector.control("volume", "loud"))
        self.assertIn("NOT DONE", projector.control("key", "eject"))
        self.assertIn("NOT DONE", projector.control("dance"))

    def test_in_standby_it_says_so_and_that_only_the_remote_wakes_it(self):
        projector.answers()
        self.up = False
        self.assertIn("Only its remote", projector.control("status"))
        self.assertIn("NOT DONE", projector.control("pc"))
        self.assertIn("NOT DONE", projector.control("volume", "40"))


if __name__ == "__main__":
    unittest.main()
