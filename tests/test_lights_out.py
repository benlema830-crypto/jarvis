"""Lights out (2026-12-01): asleep in bed late at night with the lights on, seen twice by the room camera, and the
lights go off. Awake, at the PC, away or already dark: nothing happens."""
import datetime
import unittest

import lights_out
import presence_greeting

MIDNIGHT = datetime.datetime(2026, 12, 2, 0, 30).timestamp()


class Room:
    def __init__(self, at=MIDNIGHT, bed="asleep", lamp="on", phone="home", idle=3600.0, talked_ago=3600.0):
        self.now, self.bed, self.phone, self.idle, self.talked_ago, self.on = at, bed, phone, idle, talked_ago, True
        self.lights = {light: "off" for light in lights_out.GLOW}
        self.lights["light.bedroom_lamp"] = lamp
        self.looks, self.notes = 0, []
        self.watch = lights_out.Watch(self.read, self.look, self.off, lambda: self.idle,
                                      lambda: self.now - self.talked_ago, enabled=lambda: self.on,
                                      clock=lambda: self.now, note=lambda result, now: self.notes.append(result))

    def read(self, entity):
        return {"state": self.phone if entity == presence_greeting.PERSON else self.lights[entity]}

    def look(self):
        self.looks += 1
        return self.bed

    def off(self):
        self.lights = dict.fromkeys(self.lights, "off")
        return "room lights off"

    def later(self, minutes):
        self.now += minutes * 60
        return self.watch.poll()


class LightsOutTest(unittest.TestCase):
    def test_asleep_on_two_looks_five_minutes_apart_turns_the_lights_off(self):
        room = Room()
        self.assertEqual(room.watch.poll(), "asleep, to be confirmed")
        self.assertIsNone(room.later(2))                    # not yet time for the second look
        self.assertEqual(room.later(3), "lights out")
        self.assertEqual((room.lights["light.bedroom_lamp"], room.notes), ("off", ["room lights off"]))
        self.assertIsNone(room.later(30))                   # dark now: no more looks
        self.assertEqual(room.looks, 2)

    def test_reading_in_bed_or_an_empty_bed_leaves_the_lights_alone(self):
        for bed in ("awake", "empty", None):
            room = Room(bed=bed)
            self.assertEqual(room.watch.poll(), bed or "the camera could not say")
            self.assertIsNone(room.later(5))                # backs off for a quarter of an hour
            room.bed = "asleep"
            self.assertEqual(room.later(10), "asleep, to be confirmed")
            room.bed = "awake"                              # stirred: the count starts again
            self.assertEqual(room.later(5), "awake")
            self.assertEqual(room.lights["light.bedroom_lamp"], "on")

    def test_no_look_at_all_when_there_is_no_reason_to(self):
        for why, room in (("daytime", Room(at=datetime.datetime(2026, 12, 2, 15, 0).timestamp())),
                          ("just used the PC", Room(idle=60.0)),
                          ("just talked to Jarvis", Room(talked_ago=300.0)),
                          ("away from home", Room(phone="not_home")),
                          ("already dark", Room(lamp="off"))):
            with self.subTest(why):
                self.assertIsNone(room.watch.poll())
                self.assertEqual(room.looks, 0)
        switched_off = Room()
        switched_off.on = False
        self.assertIsNone(switched_off.watch.poll())
        self.assertEqual(switched_off.looks, 0)

    def test_at_most_twice_a_night_and_a_new_night_starts_again(self):
        room = Room(at=datetime.datetime(2026, 12, 1, 22, 30).timestamp())
        for _ in range(lights_out.MAX_A_NIGHT):
            room.lights["light.bedroom_lamp"] = "on"        # something turned it back on
            self.assertEqual(room.later(20), "asleep, to be confirmed")
            self.assertEqual(room.later(5), "lights out")
        room.lights["light.bedroom_lamp"] = "on"
        self.assertIsNone(room.later(60))                   # 1:20 AM, the same night: enough
        room.lights["light.bedroom_lamp"] = "on"
        self.assertEqual(room.later(22 * 60), "asleep, to be confirmed")   # the next night

    def test_the_night_runs_from_ten_to_five(self):
        at = lambda hour, minute=0: datetime.datetime(2026, 12, 1, hour, minute)
        self.assertEqual([lights_out.night(at(21, 59)), lights_out.night(at(22)), lights_out.night(at(4, 59)),
                          lights_out.night(at(5))], [False, True, True, False])


if __name__ == "__main__":
    unittest.main()
