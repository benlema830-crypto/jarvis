"""Checks for the traffic rule: which boxes are in the car's way and what they call for. No detector, no game.

    gamepilot\\.venv\\Scripts\\python.exe -m unittest gamepilot.test_traffic
"""
from __future__ import annotations

import unittest

from .traffic import EASE, HOLD, OWN, STOP, WATCH, Steady, Thing, Traffic, how_near, judge, own_car


def mine() -> Thing:
    return Thing("car", 0.9, *OWN)


def car(middle: float, bottom: float, wide: float, kind: str = "car") -> Thing:
    """A vehicle seen from behind: `middle` across the picture, standing at `bottom`, `wide` across."""
    tall = wide * 0.75 * 350 / 204
    return Thing(kind, 0.8, middle - wide / 2, bottom - tall, middle + wide / 2, bottom)


class WhatIsMine(unittest.TestCase):
    def test_the_players_car_is_never_traffic(self):
        seen = judge([mine()])
        self.assertEqual((seen.brake, seen.gas, seen.near), (0.0, 1.0, 99.0))

    def test_nor_is_a_second_box_on_it(self):
        # the detector often boxes the player's car twice: once whole, once as a "motorcycle", or a part of it
        twice = [mine(), Thing("motorcycle", 0.5, OWN[0] + 0.01, OWN[1] + 0.01, OWN[2] - 0.02, OWN[3] + 0.02),
                 Thing("car", 0.4, 0.50, 0.56, 0.60, 0.80)]
        self.assertEqual(len(own_car(twice)), 3)
        self.assertEqual(judge(twice).brake, 0.0)

    def test_a_car_right_in_front_is_not_taken_for_the_players(self):
        ahead = car(0.5, 0.56, 0.2)                    # mostly above the player's car, wheels hidden behind it
        self.assertNotIn(ahead, own_car([mine(), ahead]))
        self.assertEqual(judge([mine(), ahead]).brake, 1.0)


class HowNear(unittest.TestCase):
    def test_further_up_the_road_is_further_away(self):
        self.assertLess(how_near(car(0.5, 0.60, 0.11)), how_near(car(0.5, 0.50, 0.045)))
        self.assertGreater(how_near(car(0.5, 0.44, 0.02)), WATCH)

    def test_a_vehicle_half_hidden_behind_the_players_car_is_judged_by_its_width(self):
        self.assertLess(how_near(car(0.5, 0.54, 0.20)), STOP)       # as wide as the player's car: right in front
        self.assertGreater(how_near(car(0.5, 0.53, 0.05)), EASE)    # a small one in the same place is well ahead

    def test_a_person_is_judged_by_height_and_feet(self):
        close = Thing("person", 0.8, 0.48, 0.30, 0.53, 0.66)
        far = Thing("person", 0.8, 0.49, 0.40, 0.505, 0.455)
        self.assertLess(how_near(close), STOP)
        self.assertGreater(how_near(far), WATCH)


class WhatItCallsFor(unittest.TestCase):
    def test_a_clear_road(self):
        seen = judge([mine(), car(0.5, 0.44, 0.02)])
        self.assertEqual((seen.brake, seen.gas), (0.0, 1.0))

    def test_closing_on_a_car_ahead_first_less_gas_then_no_gas_then_the_brake(self):
        # the last one is so close that its wheels are hidden behind the player's car: its box ends at that car's roof
        watch, ease, stop = (judge([mine(), car(0.5, b, w)]) for b, w in ((0.515, 0.055), (0.56, 0.08), (0.54, 0.14)))
        self.assertTrue(0.3 < watch.gas < 1.0 and watch.brake == 0.0)
        self.assertTrue(ease.gas == 0.0 and 0.0 < ease.brake < 1.0)
        self.assertEqual((stop.gas, stop.brake, stop.what), (0.0, 1.0, "car"))

    def test_a_person_in_the_road_stops_it(self):
        seen = judge([mine(), Thing("person", 0.7, 0.47, 0.33, 0.52, 0.64)])
        self.assertEqual((seen.brake, seen.what), (1.0, "person"))

    def test_oncoming_and_parked_cars_beside_the_road_are_left_alone(self):
        seen = judge([mine(), car(0.25, 0.62, 0.14), car(0.80, 0.60, 0.13), car(0.36, 0.50, 0.04)])
        self.assertEqual((seen.brake, seen.gas, seen.near), (0.0, 1.0, 99.0))
        self.assertFalse(any(t.in_way for t in seen.things))

    def test_a_lorry_crossing_in_front_counts_although_most_of_it_is_to_one_side(self):
        lorry = Thing("truck", 0.8, 0.10, 0.36, 0.52, 0.60)
        seen = judge([mine(), lorry])
        self.assertTrue(lorry.in_way)
        self.assertGreater(seen.brake, 0.0)

    def test_the_strip_bends_with_the_steering(self):
        right_ahead = car(0.60, 0.50, 0.045)           # up the road and off to the right
        self.assertFalse(judge([mine(), right_ahead], steer=0.0).things[1].in_way)
        self.assertTrue(judge([mine(), right_ahead], steer=1.0).things[1].in_way)
        self.assertFalse(judge([mine(), right_ahead], steer=-1.0).things[1].in_way)

    def test_something_already_beside_or_behind_the_car_is_not_ahead(self):
        beside = Thing("car", 0.8, 0.05, 0.62, 0.36, 0.99)
        self.assertEqual(judge([mine(), beside]).brake, 0.0)

    def test_the_nearest_thing_in_the_way_decides(self):
        seen = judge([mine(), car(0.5, 0.50, 0.045), car(0.5, 0.55, 0.15, "bus")])
        self.assertEqual(seen.what, "bus")
        self.assertLess(seen.near, STOP)


class NoFlicker(unittest.TestCase):
    def test_a_brake_call_starts_at_once_and_outlasts_a_missed_frame(self):
        steady = Steady()
        self.assertEqual(steady.take(Traffic(), 0.0).brake, 0.0)
        self.assertEqual(steady.take(Traffic(brake=1.0, gas=0.0), 0.1).brake, 1.0)
        missed = steady.take(Traffic(), 0.17)            # the detector lost it for one look
        self.assertEqual((missed.brake, missed.gas), (1.0, 0.0))
        gone = steady.take(Traffic(), 0.1 + HOLD + 0.05)
        self.assertEqual((gone.brake, gone.gas), (0.0, 1.0))
        self.assertEqual(gone.at, 0.1 + HOLD + 0.05)


if __name__ == "__main__":
    unittest.main()
