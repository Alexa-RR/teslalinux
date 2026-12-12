#!/usr/bin/env python3
"""services/audio/audio.py: the Pi speaker's card kept at full while it settles after appearing."""
import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
# the WebSocket server is not under test (the Pi has python3-websockets; a test machine may not)
try:
    import websockets  # noqa: F401
except ImportError:
    import types
    sys.modules["websockets"] = types.ModuleType("websockets")
import audio  # noqa: E402

JABRA = 48


NAME = "alsa_output.usb-0b0e_Jabra.analog-stereo"


def graph(card_volume, state="suspended"):
    g = audio.Graph()
    g.apply([{"id": JABRA, "type": "PipeWire:Interface:Node",
              "info": {"state": state, "props": {"node.name": NAME, "media.class": "Audio/Sink"},
                       "params": {"Props": [{"volume": 1.0, "channelVolumes": [card_volume, card_volume]}]}}}])
    return g


class CardVolume(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.tmp = tempfile.TemporaryDirectory()
        audio.LEVELS = os.path.join(self.tmp.name, "audio-speakers.json")

        async def run_quiet(*cmd):
            self.calls.append(cmd)
            return 0
        self._saved = audio.run_quiet
        audio.run_quiet = run_quiet
        self.sp = audio.Speaker()

    def tearDown(self):
        audio.run_quiet = self._saved
        self.tmp.cleanup()

    def apply(self, vol, now, state="suspended", sp=None):
        asyncio.run((sp or self.sp).apply_volume(graph(vol, state), 80, JABRA, now=now))
        return [c for c in self.calls if c[:3] == ("wpctl", "set-volume", str(JABRA))]

    def test_set_full_when_it_appears(self):
        self.assertEqual(self.apply(0.064, 100.0), [("wpctl", "set-volume", str(JABRA), "1.000")])

    def test_the_power_up_report_is_put_back_while_it_settles(self):
        self.apply(0.064, 100.0)
        self.apply(1.0, 102.0)                     # full: nothing to do
        self.assertEqual(len(self.apply(1.0, 103.0)), 1)
        self.assertEqual(len(self.apply(0.064, 105.0)), 2)   # the speaker reported its own level
        self.assertEqual(self.sp.full[JABRA], 100.0)         # the window counts from the first time

    def test_the_drivers_level_is_remembered_across_restarts(self):
        self.apply(0.064, 100.0)
        self.apply(1.0, 101.0)
        later = 100.0 + audio.CARD_SETTLE_S + 1
        self.assertEqual(len(self.apply(0.7, later)), 1)     # their buttons: left as it is ...
        self.assertEqual(audio.read_levels(), {NAME: 0.7})   # ... and remembered
        # the next start: the card appears at the speaker's default and gets the driver's level
        sp2 = audio.Speaker()
        calls = self.apply(0.5, 500.0, sp=sp2)
        self.assertEqual(calls[-1], ("wpctl", "set-volume", str(JABRA), "0.700"))

    def test_a_level_above_0_db_is_remembered_too(self):
        # the tester's case: full (0 dB) shows as half the Jabra's own scale; turned up with its
        # buttons, the level is above 1.0, and the next start brings it back instead of 0 dB
        self.apply(0.4, 100.0)
        self.apply(1.0, 101.0)
        self.apply(1.35, 100.0 + audio.CARD_SETTLE_S + 5, "running")   # its buttons, during a prompt
        self.assertEqual(audio.read_levels(), {NAME: 1.35})
        calls = self.apply(1.0, 900.0, sp=audio.Speaker())               # the next start
        self.assertEqual(calls[-1], ("wpctl", "set-volume", str(JABRA), "1.350"))

    def test_levels_file_survives_bad_content(self):
        with open(audio.LEVELS, "w") as f:
            f.write('{"a": 0.5, "b": "loud", "c": 9, "d": 0}')
        self.assertEqual(audio.read_levels(), {"a": 0.5})

    def test_node_volume(self):
        self.assertAlmostEqual(graph(0.25).node_volume(JABRA), 0.25)
        self.assertIsNone(audio.Graph().node_volume(JABRA))


if __name__ == "__main__":
    unittest.main()
