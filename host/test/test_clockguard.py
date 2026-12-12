#!/usr/bin/env python3
"""host/teslalinux-clockguard: what it restarts when the clock moved under the sound path or the app.

  python3 host/test/test_clockguard.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
loader = importlib.machinery.SourceFileLoader("clockguard", os.path.join(HERE, "..", "teslalinux-clockguard"))
spec = importlib.util.spec_from_loader("clockguard", loader)
cg = importlib.util.module_from_spec(spec)
loader.exec_module(cg)


class Run:
    def __init__(self, returncode=0):
        self.returncode, self.stdout, self.stderr = returncode, "", ""


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cg.APP_CLOCK = os.path.join(self.tmp.name, "app-clock")
        cg.AUDIO_CLOCK = os.path.join(self.tmp.name, "audio-clock")
        self.now = 1000.0   # the wall clock minus the time since boot, now
        cg.offset_now = lambda: self.now
        cg.app_state = lambda: self.state
        self.state = "active"
        self.ran = []
        cg.subprocess.run = lambda cmd, **kw: self.ran.append(cmd) or Run()

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, path, offset):
        with open(path, "w") as f:
            f.write("%f %f\n" % (offset + 5.0, 5.0))  # wall - uptime = offset

    def test_no_jump_restarts_nothing(self):
        self.record(cg.AUDIO_CLOCK, 1000.0)
        self.record(cg.APP_CLOCK, 1000.5)
        cg.check()
        self.assertEqual(self.ran, [])

    def test_the_sound_path_built_before_a_jump_is_restarted_then_the_app(self):
        # this morning's boot: PipeWire on the stale clock, the app after the jump
        self.record(cg.AUDIO_CLOCK, 1000.0 - 72000)
        self.record(cg.APP_CLOCK, 1000.0)
        cg.check()
        self.assertEqual(self.ran[0], [cg.SYSTEMCTL, "restart"] + cg.AUDIO_UNITS)
        self.assertEqual(self.ran[1], [cg.RESTART])
        self.assertFalse(os.path.exists(cg.AUDIO_CLOCK))  # PipeWire records its new start
        self.assertFalse(os.path.exists(cg.APP_CLOCK))

    def test_the_sound_path_alone_when_the_app_has_not_started(self):
        self.record(cg.AUDIO_CLOCK, 1000.0 - 72000)
        cg.check()
        self.assertEqual(self.ran, [[cg.SYSTEMCTL, "restart"] + cg.AUDIO_UNITS])

    def test_the_app_alone_when_only_it_started_before(self):
        self.record(cg.AUDIO_CLOCK, 1000.0)
        self.record(cg.APP_CLOCK, 1000.0 - 55000)
        cg.check()
        self.assertEqual(self.ran, [[cg.RESTART]])

    def test_check_only_looks(self):
        self.record(cg.AUDIO_CLOCK, 1000.0 - 72000)
        self.record(cg.APP_CLOCK, 1000.0 - 72000)
        self.assertAlmostEqual(cg.check(act=False), 72000.0)
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main()
