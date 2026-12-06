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
        self.bright, self.disabled, self.refuses, self.gone = "200", set(), set(), set()
        self.home, self.keeps_home = projector.OWN_HOME, False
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
                if command.startswith("echo ") and command.endswith(projector.BRIGHT):
                    self.bright = command.split()[1]
                if command.startswith("pm disable-user") and command.split()[-1] not in self.refuses | self.gone:
                    self.disabled.add(command.split()[-1])
                if command.startswith("pm enable"):
                    self.disabled.discard(command.split()[-1])
                if command.startswith("cmd package set-home-activity") and not self.keeps_home:
                    self.home = command.split()[-1]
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
                            else self.bright if command == "cat " + projector.BRIGHT
                            else "\n".join(f"package:{name}" for name in sorted(self.disabled)) if command == "pm list packages -d"
                            else "\n".join(f"package:{name}" for name in sorted(set(projector.EXTRAS) - self.gone)) if command == "pm list packages"
                            else f"priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\n{self.home}" if "resolve-activity" in command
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
                                               "pc": True, "picture": True, "home": False, "brightness": 100,
                                               "volume": 40})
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


JARVIS_HOME = "  mCurrentFocus=Window{9a8b7c6 u0 jarvis.projector/jarvis.projector.Home}"


class ItsLaser(Reached):
    """How bright it is: the node its own menu writes, 100 to 200."""

    def test_a_percentage_is_written_the_way_its_own_menu_writes_it(self):
        self.assertEqual(projector.brightness(40), 40)
        self.assertIn(f"echo 140 > {projector.BRIGHT}", self.sent)
        self.assertIn("settings put global projector_brightness_value 4", self.sent)
        self.assertEqual(projector.brightness(), 40)
        self.assertEqual(projector.brightness(250), 100)
        self.assertEqual(projector.brightness(-5), 0)

    def test_one_of_its_own_presets_counts_as_full(self):
        self.bright = "0"
        self.assertEqual(projector.status()["brightness"], 100)
        self.bright = ""
        self.assertIsNone(projector.brightness())

    def dimmer(self, hour=14):
        self.hour, self.film = hour, False
        return projector.Dimmer(projector.status, lambda: self.film, lambda: self.hour, projector.brightness)

    def test_it_follows_what_the_projector_shows(self):
        dimmer = self.dimmer(hour=14)
        self.bright = "150"
        self.assertEqual(dimmer.poll(), 100)                 # by day: full
        self.assertIsNone(dimmer.poll())                     # already there: nothing sent
        self.hour = 23
        self.assertEqual(dimmer.poll(), projector.LEVELS["late"])
        self.film = True
        self.assertEqual(dimmer.poll(), 100)                 # a film late at night is still a film
        self.film = False
        self.focus = APP
        self.assertEqual(dimmer.poll(), 0)                   # the night display: its lowest
        self.assertEqual(self.bright, "100")

    def test_jarvis_s_home_screen_is_not_the_night_display(self):
        dimmer = self.dimmer(hour=14)
        self.focus = JARVIS_HOME
        dimmer.poll()
        self.assertEqual(dimmer.context, "day")
        self.assertTrue(projector.status()["home"])

    def test_a_power_asked_for_holds_until_what_it_shows_changes(self):
        dimmer = self.dimmer(hour=14)
        dimmer.poll()
        self.assertEqual(dimmer.ask(35), 35)
        self.assertIsNone(dimmer.poll())
        self.assertEqual(self.bright, "135")
        self.hour = 23
        self.assertEqual(dimmer.poll(), projector.LEVELS["late"])
        self.assertEqual(dimmer.ask(None), projector.LEVELS["late"])

    def test_a_power_asked_for_before_the_first_look_is_kept(self):
        dimmer = self.dimmer(hour=14)
        dimmer.ask(35)
        self.assertIsNone(dimmer.poll())
        self.assertEqual(self.bright, "135")

    def test_something_else_changing_it_is_put_right(self):
        dimmer = self.dimmer(hour=23)
        dimmer.poll()
        self.bright = "200"                                  # its own menu, or a restart of the projector
        self.assertEqual(dimmer.poll(), projector.LEVELS["late"])

    def test_a_dark_projector_and_one_in_standby_are_left_alone(self):
        dimmer = self.dimmer(hour=23)
        self.light = "0"
        self.assertIsNone(dimmer.poll())
        self.up = False
        self.assertIsNone(dimmer.poll())
        self.assertFalse(any(projector.BRIGHT in line and line.startswith("echo") for line in self.sent))
        with self.assertRaises(projector.Unreachable):
            dimmer.ask(50)

    def test_by_voice(self):
        self.assertEqual(projector.control("brightness", "40"), "Confirmed: the projector's laser is at 40% power.")
        self.assertEqual(projector.control("brightness"), "The projector's laser is at 40% power.")
        self.assertIn("60%", projector.control("brightness", "up"))
        self.assertIn("0%", projector.control("brightness", "low"))
        self.assertIn("NOT DONE", projector.control("brightness", "purple"))
        self.assertIn("NOT DONE", projector.control("brightness", "auto"))      # no Dimmer runs in a test
        self.assertIn("Its laser is at 0% power.", projector.control("status"))
        with mock.patch.object(projector, "_dimmer", [self.dimmer(hour=23)]):
            self.assertIn("It stays there until", projector.control("brightness", "80"))
            self.assertIn(f"usual {projector.LEVELS['late']}% for late", projector.control("brightness", "auto"))


class MadeItsOwn(Reached):
    """Dangbei's extras off, and Jarvis's home screen."""

    def test_the_extras_are_switched_off_not_removed(self):
        self.assertEqual(projector.extras(), [])
        self.assertEqual(self.disabled, set(projector.EXTRAS))
        self.assertFalse(any("uninstall" in line for line in self.sent))
        self.assertEqual(projector.extras(show=True), [])
        self.assertEqual(self.disabled, set())

    def test_one_that_refuses_is_named_and_one_that_is_gone_is_not(self):
        self.refuses, self.gone = {"com.emotn.browser"}, {"com.dangbei.dbmusic.dbos.tab"}
        self.assertEqual(projector.extras(), ["com.emotn.browser"])
        self.assertIn("com.emotn.browser", projector.control("extras", "off"))
        self.refuses = set()
        self.assertIn("Confirmed", projector.control("extras", "off"))
        self.assertIn("back on", projector.control("extras", "on"))

    def test_nothing_the_projector_needs_is_among_them(self):
        needed = ("launcher", "settings", "keyboard", "tvinput", "tvcenter", "server", "service", "controller")
        for name in projector.EXTRAS:
            self.assertFalse(any(word in name for word in needed), name)
        self.assertNotIn(projector.APP, projector.EXTRAS)

    def test_the_home_screen_is_jarvis_s_and_can_be_given_back(self):
        self.assertTrue(projector.home_screen())
        self.assertEqual(self.installed, projector.APP_VERSION)       # the app first: a home screen that isn't there is no home screen
        self.assertEqual(self.home, projector.HOME)
        self.assertIn("Jarvis's", projector.control("home screen", "jarvis"))
        self.assertIn("Dangbei's own", projector.control("home screen", "dangbei"))
        self.assertEqual(self.home, projector.OWN_HOME)

    def test_a_projector_that_keeps_its_own_is_said_so(self):
        self.keeps_home = True
        self.assertIn("NOT CONFIRMED", projector.control("home screen", "jarvis"))

    def test_the_home_screen_is_in_the_app_and_readable_by_its_old_browser(self):
        import re
        app = projector.HUD.parent / "projector_app"
        manifest = (app / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:name=".Home"', manifest)
        self.assertIn("android.intent.category.HOME", manifest)
        page = (app / "assets" / "home.html").read_text(encoding="utf-8")
        self.assertNotRegex(page, r'(?:src|href)="')                   # one file: nothing to fetch with the PC off
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", page[page.index("<script>"):], flags=re.S)
        for newer in ("??", "?.", ".matchAll(", ".replaceAll(", ".flat(", ".flatMap(", "Object.fromEntries("):
            found = [m.start() for m in re.finditer(re.escape(newer), code)
                     if not (newer == "?." and code[m.end():m.end() + 1].isdigit())]
            self.assertEqual(found, [], f"home.html uses {newer}")
        home = (app / "src" / "jarvis" / "projector" / "Home.java").read_text(encoding="utf-8")
        for asked in re.findall(r"bridge\.(\w+)\(", page):             # everything the page asks for, the app has
            self.assertRegex(home, rf"@JavascriptInterface public \w+ {asked}\(")
        self.assertIn(f'PC_INPUT = "{projector.PC_INPUT}"', home)
        self.assertIn(f'LIGHT = "{projector.LIGHT}"', home)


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
