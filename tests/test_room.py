"""Who has the projector when more than one feature wants it (room.py)."""
import unittest
from unittest import mock

import room


class Pretend:
    """A projector that remembers what it was told to show."""
    name = "The projector"
    usual = "pc"

    def __init__(self):
        self.on, self.shows, self.display, self.takes, self.puts = True, "pc", True, True, []

    def look(self):
        if not self.on:
            return None
        return "dark" if self.shows == "dark" else "lit"

    def put(self, want):
        self.puts.append(want)
        if not self.takes:
            return "", ""
        if want == "night display" and not self.display:
            self.shows = "dark"
            return "dark", "the night display NOT confirmed on the projector"
        self.shows = want
        return want, ""


class Holds(unittest.TestCase):
    def setUp(self):
        self.saved = {}
        self.device = Pretend()
        for owner, name, value in ((room, "_read", lambda: {k: dict(v) for k, v in self.saved.items()}),
                                   (room, "_write", lambda data: (self.saved.clear(), self.saved.update(data))),
                                   (room, "DEVICES", {"projector": self.device})):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_taken_and_given_back(self):
        self.assertTrue(room.free("projector"))
        got = room.claim("projector", "night", "night display")
        self.assertEqual((got.got, self.device.shows), ("night display", "night display"))
        self.assertTrue(room.holds("projector", "night"))
        self.assertFalse(room.free("projector"))
        self.assertEqual(room.release("projector", "night").got, "pc")
        self.assertEqual(self.device.shows, "pc")
        self.assertTrue(room.free("projector"))
        self.assertEqual(self.saved, {})

    def test_the_empty_room_outranks_night_mode(self):
        self.assertTrue(room.claim("projector", "empty", "dark"))
        refused = room.claim("projector", "night", "night display")
        self.assertFalse(refused)
        self.assertFalse(refused.tried)
        self.assertEqual(refused.why, "the room is empty")
        self.assertEqual(self.device.shows, "dark")
        self.assertFalse(room.holds("projector", "night"))       # refused: nothing to put back in the morning

    def test_let_go_by_the_one_on_top_the_next_holder_gets_it(self):
        room.claim("projector", "night", "night display")
        self.assertTrue(room.claim("projector", "empty", "dark"))
        self.assertEqual(self.device.shows, "dark")
        back = room.release("projector", "empty")
        self.assertEqual((back.got, back.why), ("night display", "night mode is on"))
        self.assertEqual(self.device.shows, "night display")
        self.assertTrue(room.holds("projector", "night"))

    def test_let_go_by_the_one_underneath_nothing_changes_for_the_one_on_top(self):
        room.claim("projector", "night", "night display")
        room.claim("projector", "empty", "dark")
        self.assertEqual(room.release("projector", "night").got, "dark")
        self.assertEqual(self.device.shows, "dark")
        self.assertEqual(room.release("projector", "empty").got, "pc")

    def test_one_switched_off_by_hand_is_left_alone(self):
        self.device.shows = "dark"
        refused = room.claim("projector", "night", "night display")
        self.assertFalse(refused)
        self.assertEqual(refused.why, "it was already switched off")
        self.assertEqual(self.device.puts, [])
        self.assertEqual(self.saved, {})

    def test_one_that_does_not_answer_is_not_taken(self):
        self.device.on = False
        self.assertFalse(room.claim("projector", "empty", "dark"))
        self.assertEqual((self.device.puts, self.saved), ([], {}))
        self.assertFalse(room.release("projector", "empty"))
        self.assertEqual(self.device.puts, [])

    def test_one_that_does_not_take_the_change_is_not_held(self):
        self.device.takes = False
        refused = room.claim("projector", "empty", "dark")
        self.assertFalse(refused)
        self.assertTrue(refused.tried)
        self.assertEqual(self.saved, {})

    def test_the_night_display_failing_it_goes_dark_and_that_is_what_is_held(self):
        self.device.display = False
        got = room.claim("projector", "night", "night display")
        self.assertEqual((got.got, got.why), ("dark", "the night display NOT confirmed on the projector"))
        self.assertEqual(self.saved["projector"]["night"]["got"], "dark")
        self.assertEqual(room.release("projector", "night").got, "pc")

    def test_a_dark_hold_ends_when_someone_lights_it(self):
        room.claim("projector", "empty", "dark")
        self.device.shows = "pc"                                # "projector on", its remote, a film, the alarm
        self.assertTrue(room.free("projector"))
        self.assertFalse(room.holds("projector", "empty"))
        self.assertTrue(room.claim("projector", "night", "night display"))

    def test_while_it_does_not_answer_a_hold_still_counts(self):
        room.claim("projector", "empty", "dark")
        self.device.on = False
        self.assertFalse(room.free("projector"))
        self.assertTrue(room.holds("projector", "empty"))

    def test_letting_go_again_after_it_did_not_answer_puts_it_back(self):
        room.claim("projector", "empty", "dark")
        self.device.on = False
        self.assertFalse(room.release("projector", "empty"))    # off the Wi-Fi for a minute after the PC woke
        self.device.on = True
        self.assertEqual(room.release("projector", "empty").got, "pc")
        self.assertEqual(self.device.shows, "pc")

    def test_only_those_in_the_order_can_hold_it(self):
        with self.assertRaises(ValueError):
            room.claim("projector", "karaoke", "dark")

    def test_it_says_who_has_it_and_why(self):
        self.assertIn("nobody's right now", room.describe("projector"))
        room.claim("projector", "night", "night display")
        room.claim("projector", "empty", "dark")
        said = room.describe("projector")
        self.assertIn("held on \"dark\"", said)
        self.assertIn("because the room is empty", said)
        self.assertIn("Behind that, night mode is on", said)


class NightWorkMode(Holds):
    """Night work mode wants the projector dark and the PC left awake (night_work.py)."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(room, "DEVICES", {"projector": self.device, "pc": room.PC()})
        patch.start()
        self.addCleanup(patch.stop)

    def test_night_mode_asked_for_later_takes_the_projector_over(self):
        self.assertTrue(room.claim("projector", "work", "dark"))
        got = room.claim("projector", "night", "night display")
        self.assertEqual((got.got, self.device.shows), ("night display", "night display"))
        self.assertEqual(room.release("projector", "work").why, "night mode is on")
        self.assertEqual(self.device.shows, "night display")

    def test_while_night_mode_has_it_night_work_is_refused(self):
        room.claim("projector", "night", "night display")
        refused = room.claim("projector", "work", "dark")
        self.assertEqual((bool(refused), refused.why), (False, "night mode is on"))
        self.assertEqual(self.device.shows, "night display")

    def test_the_pc_is_held_awake_until_let_go(self):
        self.assertEqual(room.holders("pc"), [])
        self.assertTrue(room.free("pc"))
        self.assertEqual(room.claim("pc", "work", "awake").got, "awake")
        self.assertEqual(room.holders("pc"), ["night work mode is on"])
        self.assertFalse(room.free("pc"))
        self.assertIn("because night work mode is on", room.describe("pc"))
        room.release("pc", "work")
        self.assertEqual(room.holders("pc"), [])
        self.assertEqual(self.saved, {})


class TheRealProjector(unittest.TestCase):
    """room.Projector against a stand-in for projector.py."""

    def setUp(self):
        import projector
        self.on, self.lit, self.shows, self.display = True, True, "pc", True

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
            self.lit, self.shows = True, "pc"
            return True
        for name, value in (("answers", lambda tries=2, timeout=1.0: self.on),
                            ("status", lambda: {"on": True, "picture": self.lit}),
                            ("picture", picture), ("night", night), ("show_pc", show_pc)):
            patch = mock.patch.object(projector, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.device = room.Projector()

    def test_what_it_is_doing(self):
        self.assertEqual(self.device.look(), "lit")
        self.lit = False
        self.assertEqual(self.device.look(), "dark")
        self.on = False
        self.assertIsNone(self.device.look())

    def test_each_thing_it_can_show(self):
        self.assertEqual(self.device.put("night display"), ("night display", ""))
        self.assertEqual(self.device.put("dark"), ("dark", ""))
        self.assertFalse(self.lit)
        self.assertEqual(self.device.put("pc"), ("pc", ""))
        self.assertTrue(self.lit)

    def test_dark_when_the_night_display_cannot_be_put_up(self):
        for self.display in (False, None):                      # not confirmed in front; could not be sent at all
            self.lit = True
            got, wrong = self.device.put("night display")
            self.assertEqual(got, "dark")
            self.assertFalse(self.lit)
            self.assertIn("night display", wrong)


if __name__ == "__main__":
    unittest.main()
