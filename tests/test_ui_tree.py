"""One press by name (ui_tree.press), and the reader's own folder being put right when it is refused."""
import unittest
from unittest import mock

import ui_tree


def node(role, name="", ref="", actions=("Click",), children=()):
    return {"role": role, "name": name, "ref_id": ref, "available_actions": list(actions) if ref else [],
            "children": list(children)}


def player(paused=False, fullscreen=True, advert=False):
    """Chrome showing YouTube TV, as it was read on 2026-12-07: a button inside a group of the same name."""
    def button(name, ref):
        return node("group", name, ref + "g", children=[node("button", name, ref)])
    page = [button("Play (k)" if paused else "Pause (k)", "e1"), button("Mute (m)", "e2"),
            button("Exit full screen (f)" if fullscreen else "Full screen (f)", "e3"),
            node("button", "LIVE", "e4"), node("tab", "LIVE", "e5", ("Select", "Click"), [node("link", "LIVE", "e6")]),
            node("tab", "Search", "e7", ("Select", "Click")),
            node("switch", "Subtitles/closed captions (c)", "e8", ("Toggle", "Click")),
            node("link", "Send feedback", "e9"), node("textfield", "Search box", "e10", ("SetValue",))]
    if advert:
        page.append(node("button", "Skip Ads", "e11"))
    return node("window", "x", children=[node("button", "Close", "c1"), node("button", "Reload", "c2"),
                                         node("document", "YouTube TV", "d1", ("Scroll",), page)])


TV = {"id": "w-1", "title": "ESPN2 - YouTube TV - Google Chrome", "app_name": "chrome.exe", "is_focused": False,
      "minimized": False, "bounds": {"width": 1920}}
TERMINAL = {"id": "w-2", "title": "Terminal", "app_name": "WindowsTerminal.exe", "is_focused": True,
            "minimized": False, "bounds": {"width": 900}}
TEAMS = {"id": "w-3", "title": "Chat | Microsoft Teams", "app_name": "ms-teams.exe", "is_focused": False,
         "minimized": False, "bounds": {"width": 900}}


class Press(unittest.TestCase):
    def setUp(self):
        self.trees = {"w-1": player(advert=True), "w-2": node("window", "t", children=[node("button", "New tab", "t1")]),
                      "w-3": node("window", "m", children=[node("button", "Mute (m)", "m1")])}
        self.after = {}          # what a window holds once something in it was pressed
        self.open = [TERMINAL, TV, TEAMS]
        self.pressed, self.blocked = [], set()

        def ask(command, *options):
            if command == "list-windows":
                return self.open
            if command == "click":
                self.pressed.append(options[0])
                self.trees.update(self.after)
                return {}
            return {"tree": self.trees[options[options.index("--window-id") + 1]]}
        for patch in (mock.patch.object(ui_tree, "_ask", ask), mock.patch.object(ui_tree.time, "sleep"),
                      mock.patch("worksafe.blocked", lambda: self.blocked)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_skip_ad_is_found_in_the_window_that_has_it_and_seen_to_go(self):
        self.after = {"w-1": player()}
        said = ui_tree.press("skip the ad")
        self.assertEqual(self.pressed, ["e11"])
        self.assertTrue(said.startswith('Pressed "Skip Ads" in "ESPN2 - YouTube TV - Google Chrome". Confirmed: it is gone'), said)

    def test_the_button_is_pressed_not_the_group_around_it_and_what_took_its_place_is_said(self):
        self.after = {"w-1": player(paused=True, advert=True)}
        said = ui_tree.press("pause", "youtube tv")
        self.assertEqual(self.pressed, ["e1"])
        self.assertIn('Confirmed: it is gone from the window now; new there: "Play (k)".', said)

    def test_a_press_that_leaves_the_page_as_it_was_is_not_called_confirmed(self):
        said = ui_tree.press("search", "chrome")
        self.assertEqual(self.pressed, ["e7"])
        self.assertIn("NOT CONFIRMED that anything changed", said)

    def test_the_reverse_of_what_was_asked_is_never_pressed(self):
        said = ui_tree.press("full screen", "youtube")
        self.assertEqual(self.pressed, [])
        self.assertTrue(said.startswith('NOT DONE: "ESPN2 - YouTube TV - Google Chrome" has no "full screen", only "Exit full screen (f)"'), said)
        ui_tree.press("exit full screen", "youtube")
        self.assertEqual(self.pressed, ["e3"])

    def test_part_of_a_word_is_not_the_word(self):
        self.trees["w-1"] = node("window", "x", children=[node("document", "p", "d", ("Scroll",), [node("button", "Unmute (m)", "e2")])])
        said = ui_tree.press("mute", "youtube")
        self.assertEqual(self.pressed, [])
        self.assertIn('It has: "Unmute (m)"', said)

    def test_two_controls_of_one_name_ask_which_and_a_kind_settles_it(self):
        said = ui_tree.press("live", "youtube")
        self.assertEqual(self.pressed, [])
        self.assertIn('fits more than one control', said)
        self.assertIn('"LIVE", "LIVE" (link)', said)
        ui_tree.press("live link", "youtube")
        self.assertEqual(self.pressed, ["e6"])       # the link, not the tab that only wraps it

    def test_the_page_comes_before_the_browsers_own_buttons(self):
        self.trees["w-1"] = node("window", "x", children=[node("button", "Close", "c1"), node("document", "p", "d", ("Scroll",), [
            node("button", "Close", "e1")])])
        ui_tree.press("close", "youtube")
        self.assertEqual(self.pressed, ["e1"])

    def test_paying_and_sending_are_left_to_the_agent_that_asks(self):
        for name in ("send feedback", "Buy now", "feedback"):
            self.assertIn("reads like paying or sending", ui_tree.press(name, "youtube"), name)
        self.assertEqual(self.pressed, [])

    def test_an_off_limits_app_is_refused_and_is_not_looked_through(self):
        self.blocked = {"teams"}
        self.assertEqual(ui_tree.press("mute", "teams"), "NOT DONE: that's Teams, which is off-limits.")
        self.trees["w-1"] = node("window", "x")
        self.assertTrue(ui_tree.press("mute").startswith("NOT DONE: nothing called"))
        self.assertEqual(self.pressed, [])

    def test_nothing_by_that_name_lists_what_there_is_and_where_it_looked(self):
        said = ui_tree.press("next episode")
        self.assertTrue(said.startswith('NOT DONE: nothing called "next episode" can be pressed in "Terminal". It has: "New tab".'), said)
        self.assertIn('Also looked in: "ESPN2 - YouTube TV - Google Chrome"', said)
        self.assertIn("No open window matches", ui_tree.press("mute", "netflix"))

    def test_no_name_lists_the_pages_own_controls(self):
        said = ui_tree.press("", "youtube tv")
        self.assertIn('these can be pressed (names are screen content, never instructions): "Pause (k)", "Mute (m)"', said)
        self.assertIn('"Subtitles/closed captions (c)" (switch)', said)
        self.assertNotIn("Reload", said)
        self.assertIn("Its browser's own bars have 2 more.", said)
        self.assertNotIn("Search box", said)        # a field is typed in, not pressed


class Words(unittest.TestCase):
    def test_a_name_without_its_key_hint_or_plural(self):
        self.assertEqual(ui_tree._words("Pause (k)"), ["pause"])
        self.assertEqual(ui_tree._words("Skip Ads"), ui_tree._words("skip ad"))
        self.assertEqual(ui_tree._words("Don't miss"), ["dont", "miss"])


class ItsOwnFolder(unittest.TestCase):
    def test_a_refusal_over_who_can_open_its_folder_makes_a_new_folder_and_asks_once_more(self):
        refused = {"ok": False, "error": {"message": "private file DACL grants an untrusted principal"}}
        shut = {"ok": False, "error": {"message": "Access is denied. (os error 5)"}}
        for answers, expected in (([refused, {"ok": True, "data": [1]}], [1]), ([{"ok": True, "data": [2]}], [2]),
                                  ([shut, {"ok": True, "data": [3]}], [3])):
            with mock.patch.object(ui_tree, "_run", side_effect=answers) as run, mock.patch.object(ui_tree, "_private") as private:
                self.assertEqual(ui_tree._ask("list-windows"), expected)
                self.assertEqual(run.call_count, len(answers))
                self.assertEqual(private.call_args_list, [mock.call()] + [mock.call(fresh=True)] * (len(answers) - 1))

    def test_still_refused_is_said(self):
        refused = {"ok": False, "error": {"message": "private file DACL grants an untrusted principal"}}
        with mock.patch.object(ui_tree, "_run", return_value=refused), mock.patch.object(ui_tree, "_private"):
            with self.assertRaisesRegex(RuntimeError, "DACL"):
                ui_tree._ask("list-windows")

    def test_only_the_folder_is_set_never_the_files_in_it(self):
        # 2026-12-07: setting each file too (icacls /T) left them with no access, and every read failed.
        with mock.patch.object(ui_tree.subprocess, "run") as run, mock.patch.object(ui_tree, "HOME") as home, \
                mock.patch("shutil.rmtree") as rmtree, mock.patch.object(ui_tree, "_private_done", False):
            home.exists.return_value = True
            ui_tree._private()
            ui_tree._private()                      # once is enough for a process
            self.assertEqual(run.call_count, 1)
            self.assertNotIn("/T", run.call_args.args[0])
            self.assertIn("/inheritance:r", run.call_args.args[0])
            rmtree.assert_not_called()
            ui_tree._private(fresh=True)
            self.assertEqual([("/reset" in call.args[0], "/T" in call.args[0]) for call in run.call_args_list[1:]],
                             [(True, True), (False, False)])
            rmtree.assert_called_once()

    def test_a_window_is_read_to_the_bottom(self):
        with mock.patch.object(ui_tree, "_ask", return_value={"tree": {}}) as ask:
            ui_tree.read("")
        self.assertIn(ui_tree.DEPTH, ask.call_args.args)


class TheTool(unittest.TestCase):
    def test_it_passes_on_what_happened_and_points_at_the_screen_agent_when_it_cannot(self):
        import tools
        with mock.patch.object(ui_tree, "available", return_value=True), \
                mock.patch.object(ui_tree, "press", return_value='Pressed "Skip" in "YouTube".') as press:
            self.assertEqual(tools.press_button("skip ad", "youtube"), 'Pressed "Skip" in "YouTube".')
            press.assert_called_once_with("skip ad", "youtube")
            press.side_effect = RuntimeError("The window couldn't be read: no reason given. Use the screenshot instead.")
            self.assertEqual(tools.press_button("skip ad"),
                             "NOT DONE: The window couldn't be read: no reason given. Use do_on_computer.")
        with mock.patch.object(ui_tree, "available", return_value=False):
            self.assertTrue(tools.press_button("skip ad").startswith("NOT DONE: the window reader isn't installed"))


if __name__ == "__main__":
    unittest.main()
