import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("misses", Path(__file__).resolve().parent.parent / "scripts" / "misses.py")
misses = importlib.util.module_from_spec(spec)
spec.loader.exec_module(misses)


def you(t, text):
    return {"type": "you", "t": t, "text": text}


def tool(t, name, given=None):
    return {"type": "tool", "t": t, "name": name, "input": given or {}}


def jarvis(t, text):
    return {"type": "jarvis", "t": t, "text": text}


class Misses(unittest.TestCase):
    def reasons(self, events):
        return [(request["you"], reasons) for request, reasons in misses.misses(events)]

    def test_a_request_that_went_through_is_not_listed(self):
        self.assertEqual(self.reasons([you(0, "Sleep computer"), tool(1, "sleep_computer"),
                                       jarvis(2, "The PC goes to sleep in ten seconds.")]), [])

    def test_the_volume_request_of_2026_12_07(self):
        events = [you(0, "(Phone) Turn the computer volume up (speaker)"), tool(1, "media_control"),
                  tool(2, "search_text", {"folder": "C:\\Users\\Lemab\\Jarvis\\bluetooth_audio.py"}),
                  tool(3, "run_command", {"command": "python -c ..."}),
                  jarvis(21, "The Bose is up from 8% to 28%. I also pushed your headset to 100% by mistake."),
                  you(45, "(Phone) Turn the speaker to 70%"), tool(46, "set_volume"), jarvis(47, "Bose is at 70%.")]
        self.assertEqual(self.reasons(events), [("(Phone) Turn the computer volume up (speaker)",
                                                 ["improvised (run_command, his own source)", "admitted", "asked again"])])

    def test_writing_again_soon_is_not_by_itself_a_miss(self):
        self.assertEqual(self.reasons([you(0, "what's the weather"), jarvis(2, "Forty and cloudy."),
                                       you(30, "and tomorrow?"), jarvis(32, "Colder.")]), [])

    def test_a_coding_job_may_run_commands(self):
        self.assertEqual(self.reasons([you(0, "build night mode"), tool(1, "terminal_task"), tool(2, "terminal Bash"),
                                       tool(3, "run_command"), jarvis(9, "It's built.")]), [])

    def test_a_greeting_between_two_requests_is_not_part_of_the_answer(self):
        events = [you(0, "pull up my Gmail"), tool(1, "open_website"), jarvis(2, "Gmail's open."),
                  {"type": "event", "t": 500, "text": "Welcome back"}, jarvis(501, "I couldn't reach the weather feed."),
                  you(5000, "[PRESENCE GREETING] The owner just walked in."), jarvis(5001, "It failed.")]
        self.assertEqual(self.reasons(events), [])

    def test_the_screen_agent_for_a_button_counts_as_improvised(self):
        events = [you(0, "Skip ad"), tool(1, "do_on_computer"), tool(2, "agent screenshot"), jarvis(8, "I skipped the ad.")]
        self.assertEqual(self.reasons(events), [("Skip ad", ["improvised (do_on_computer)"])])


if __name__ == "__main__":
    unittest.main()
