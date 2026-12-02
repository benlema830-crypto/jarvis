"""Room sense (2026-12-01): the camera vouches for someone both presence sensors have lost, and the bedroom
automations follow one combined answer instead of one sensor."""
import datetime
import json
import unittest

import presence_greeting
import room_sense
from scripts import bedroom_room_sense as plan

EVENING = datetime.datetime(2026, 12, 1, 20, 58).timestamp()


class Room:
    def __init__(self, at=EVENING, seen=True, lamp="on", fan="off", phone="home"):
        self.now, self.seen, self.looks, self.vouched = at, seen, 0, []
        self.states = {room_sense.FIRST: "off", room_sense.SECOND: "off", room_sense.CAMERA: "off",
                       "light.ceiling_light": "off", "light.bedroom_lamp": lamp, room_sense.FAN: fan,
                       presence_greeting.PERSON: phone}
        self.watcher = room_sense.Watcher(lambda entity: {"state": self.states[entity]}, self.look,
                                          self.vouched.append, clock=lambda: self.now, note=lambda *a: None)

    def look(self):
        self.looks += 1
        return self.seen

    def later(self, seconds):
        self.now += seconds
        return self.watcher.poll()


class WatcherTest(unittest.TestCase):
    def test_lying_still_with_the_lights_on_is_seen_and_vouched_for(self):
        room = Room()
        self.assertIsNone(room.watcher.poll())               # only just lost: could be a flicker
        self.assertEqual(room.later(30), "person")
        self.assertEqual(room.vouched, [room.now + room_sense.VOUCH_SECONDS])
        self.assertIsNone(room.later(300))                   # vouched: no need to look again yet
        self.assertEqual(room.later(250), "person")          # just before it runs out
        self.assertEqual(room.looks, 2)

    def test_an_empty_room_gets_one_look_and_no_vouch(self):
        room = Room(seen=False)
        room.watcher.poll()
        self.assertEqual(room.later(30), "nobody")
        self.assertIsNone(room.later(120))
        self.assertEqual((room.looks, room.vouched), (1, []))
        room.states[room_sense.SECOND] = "on"                # back in the room
        room.later(60)
        room.states[room_sense.SECOND] = "off"               # and lost again: a new quiet spell, a new look
        room.later(5)
        self.assertEqual(room.later(30), "nobody")

    def test_no_look_while_a_sensor_has_him_or_nothing_is_at_stake(self):
        for why, room in (("the second sensor sees him", Room()), ("the camera sees him", Room()),
                          ("away from home", Room(phone="not_home")), ("everything is off", Room(lamp="off")),
                          ("only the fan, at night", Room(at=datetime.datetime(2026, 12, 2, 1, 0).timestamp(),
                                                         lamp="off", fan="on")),
                          ("no sensor can be read", Room())):
            with self.subTest(why):
                if "second" in why:
                    room.states[room_sense.SECOND] = "on"
                if "camera sees" in why:
                    room.states[room_sense.CAMERA] = "on"
                if "no sensor" in why:
                    room.states.update({room_sense.FIRST: "unavailable", room_sense.SECOND: "unavailable"})
                room.watcher.poll()
                self.assertIsNone(room.later(60))
                self.assertEqual(room.looks, 0)
        fan_by_day = Room(lamp="off", fan="on")
        fan_by_day.watcher.poll()
        self.assertEqual(fan_by_day.later(30), "person")     # the fan would be switched off on him

    def test_a_camera_that_cant_say_is_asked_again_sooner(self):
        room = Room(seen=None)
        room.watcher.poll()
        self.assertEqual(room.later(30), "could not say")
        self.assertIsNone(room.later(60))
        self.assertEqual(room.later(room_sense.RETRY_SECONDS), "could not say")
        self.assertEqual(room.vouched, [])


LIGHTS = {"id": plan.LIGHTS_ID, "description": "Five continuous minutes clear turns both off at any hour.",
          "triggers": [{"trigger": "state", "entity_id": plan.OLD, "from": "off", "to": "on", "id": "arrive"},
                       {"trigger": "state", "entity_id": plan.OLD, "to": "off", "for": {"minutes": 5}, "id": "empty"}],
          "actions": [{"choose": [{"conditions": [{"condition": "state", "entity_id": plan.OLD, "state": "off",
                                                   "for": {"minutes": 5}}], "sequence": []}]}]}
HOLD = {"id": plan.HOLD_ID, "description": "Any clear state releases it; no light commands.",
        "triggers": [{"trigger": "state", "entity_id": ["light.ceiling_light"], "from": "on", "to": "off", "id": "manual_off"},
                     {"trigger": "state", "entity_id": plan.OLD, "to": "off", "id": "clear"}],
        "actions": [{"choose": [{"conditions": [{"condition": "state", "entity_id": plan.OLD, "state": "on"}],
                                 "sequence": []}]}]}


class PlanTest(unittest.TestCase):
    def test_the_lights_follow_the_room_and_wait_three_minutes(self):
        after = plan.lights_config(LIGHTS)
        text = json.dumps(after)
        self.assertNotIn(plan.OLD, text)
        self.assertEqual(text.count(plan.ROOM), 4)           # three in the rules, one in the note
        self.assertEqual(after["triggers"][1]["for"], {"minutes": 3})
        self.assertEqual(after["actions"][0]["choose"][0]["conditions"][0]["for"], {"minutes": 3})
        self.assertIn("Three continuous minutes clear", after["description"])
        self.assertEqual(plan.lights_config(after), after)   # applying it twice changes nothing
        self.assertEqual(LIGHTS["triggers"][1]["for"], {"minutes": 5})   # the original is left alone
        with self.assertRaises(ValueError):
            plan.fan_config(LIGHTS)

    def test_a_light_switched_off_by_hand_survives_a_flicker(self):
        after = plan.hold_config(HOLD)
        clear = [t for t in after["triggers"] if t["id"] == "clear"][0]
        self.assertEqual((clear["entity_id"], clear["for"]), (plan.ROOM, {"minutes": 3}))
        self.assertNotIn("for", after["triggers"][0])        # switching it off still counts at once
        self.assertEqual(plan.hold_config(after), after)

    def test_the_room_is_any_sensor_or_the_vouch_and_unavailable_without_a_presence_sensor(self):
        for entity in (plan.OLD, plan.SECOND, plan.CAMERA, plan.VOUCH):
            self.assertIn(entity, plan.STATE)
        self.assertNotIn(plan.CAMERA, plan.AVAILABLE)        # the camera alone can't say the room is empty
        self.assertEqual(plan.HELPER["additional_options"]["delay_off"]["minutes"], 1)
        self.assertEqual((room_sense.ROOM, room_sense.VOUCH), (plan.ROOM, plan.VOUCH))


if __name__ == "__main__":
    unittest.main()
