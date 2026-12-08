"""The PC's own lights when one OpenRGB device has stopped answering (scripts/rgb_flow.py, pc_lights._rgb_off).

Seen 2026-12-07: the board's headers never answered, and on one shared connection that froze the colour flow and
"lights off" for the keyboard and the graphics card too. The service here is a stand-in."""
import socket
import struct
import unittest
from unittest import mock

import pc_lights


def controller(colours):
    """A minimal OpenRGB protocol-0 controller description holding these LED colours."""
    def text(value):
        raw = value.encode() + b"\x00"
        return struct.pack("<H", len(raw)) + raw
    body = struct.pack("<i", 0) + b"".join(text(t) for t in ("name", "desc", "ver", "serial", "loc"))
    body += struct.pack("<H", 1) + struct.pack("<i", 0)
    body += text("Direct") + b"\x00" * 36 + struct.pack("<H", 1) + b"\x00" * 4
    body += struct.pack("<H", 1) + text("zone") + b"\x00" * 16 + struct.pack("<H", 0)
    body += struct.pack("<H", len(colours)) + b"".join(text(f"led{i}") + b"\x00" * 4 for i in range(len(colours)))
    body += struct.pack("<H", len(colours)) + b"".join(bytes((r, g, b, 0)) for r, g, b in colours)
    return struct.pack("<I", len(body) + 4) + body


class Service:
    """OpenRGB with a graphics card, a keyboard and the board's headers, some of which may never answer."""

    def __init__(self):
        self.colours = {0: [(255, 0, 0)], 1: [(255, 0, 0)] * 4, 2: [(255, 0, 0)] * 2}
        self.silent, self.stuck, self.up = set(), set(), True
        self.asked = []
        service = self

        class Connection:
            def __init__(self):
                if not service.up:
                    raise OSError("refused")
                self.sock, self.device = self, None

            def settimeout(self, seconds):
                pass

            def sendall(self, data):
                _magic, self.device, self.kind, _size = struct.unpack("<4sIII", data[:16])

            def _reply(self, kind):
                if kind == 0:
                    return struct.pack("<I", len(service.colours))
                service.asked.append(self.device)
                if self.device in service.silent:
                    raise socket.timeout("timed out")
                return controller(service.colours[self.device])

            def direct(self, index):
                pass

            def paint(self, index, leds, rgb):
                if index not in service.stuck:
                    service.colours[index] = [tuple(rgb)] * leds

            def close(self):
                pass
        self.Connection = Connection


class OneDeviceSilent(unittest.TestCase):
    def setUp(self):
        self.flow = pc_lights._flow_module()
        self.service = Service()
        self.flow.OpenRGB = self.service.Connection
        for owner, name, value in ((pc_lights, "_flow_module", lambda: self.flow), (pc_lights, "flow_processes", lambda: []),
                                   (pc_lights.time, "sleep", lambda seconds: None)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_every_device_answering_all_are_counted(self):
        self.assertEqual(self.flow.answering_counts(), [1, 4, 2])

    def test_a_silent_device_is_left_out_and_the_rest_still_count(self):
        self.service.silent = {2}
        self.assertEqual(self.flow.answering_counts(), [1, 4, 0])

    def test_a_device_known_to_be_silent_is_not_asked_again_until_its_turn(self):
        self.service.silent = {2}
        self.assertEqual(self.flow.answering_counts(skip=[2]), [1, 4, 0])
        self.assertNotIn(2, self.service.asked)

    def test_openrgb_itself_not_answering_is_an_error(self):
        self.service.up = False
        with self.assertRaises(OSError):
            self.flow.answering_counts()

    def test_lights_off_is_confirmed_when_every_device_reads_dark(self):
        said = pc_lights._rgb_off()
        self.assertIn("Confirmed off on all 3 devices", said)
        self.assertEqual(self.service.colours, {0: [(0, 0, 0)], 1: [(0, 0, 0)] * 4, 2: [(0, 0, 0)] * 2})

    def test_with_one_silent_the_others_still_go_off_and_it_is_said(self):
        self.service.silent = {2}
        said = pc_lights._rgb_off()
        self.assertEqual((self.service.colours[0], self.service.colours[1]), ([(0, 0, 0)], [(0, 0, 0)] * 4))
        self.assertIn("Confirmed off on 2 of 3 devices", said)
        self.assertIn("NOT DONE on 1, which doesn't answer OpenRGB", said)

    def test_a_device_that_keeps_its_colour_is_not_confirmed(self):
        self.service.stuck = {1}
        said = pc_lights._rgb_off()
        self.assertIn("Confirmed off on 2 of 3 devices", said)
        self.assertIn("NOT CONFIRMED on 1, which still reports a colour", said)

    def test_the_service_down_nothing_is_claimed(self):
        self.service.up = False
        self.assertEqual(pc_lights._rgb_off(), "Keyboard and PC lights: NOT DONE, the OpenRGB service isn't answering.")


if __name__ == "__main__":
    unittest.main()
