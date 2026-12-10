#!/usr/bin/env python3
"""host/teslalinux-diag: its rules on journal entries like the device's, and its rate limits.

  python3 host/test/test_diag.py
"""
import importlib.machinery
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..")
os.environ["TESLALINUX_LIB"] = os.path.join(REPO, "services", "api")
loader = importlib.machinery.SourceFileLoader("diag", os.path.join(REPO, "host", "teslalinux-diag"))
spec = importlib.util.spec_from_loader("diag", loader)
diag = importlib.util.module_from_spec(spec)
loader.exec_module(diag)


def entry(msg, ident=None, unit=None, transport=None, prio="6"):
    e = {"MESSAGE": msg, "PRIORITY": prio, "__REALTIME_TIMESTAMP": "1796900000000000"}
    if ident:
        e["SYSLOG_IDENTIFIER"] = ident
    if unit:
        e["_SYSTEMD_UNIT"] = unit + ".service"
    if transport:
        e["_TRANSPORT"] = transport
    return e


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.w = diag.Watcher(now=self.clock)

    def feed(self, *entries):
        out = []
        for e in entries:
            out += self.w.feed(e)
        return out

    def test_a_failed_unit_and_waze(self):
        p = self.feed(entry("teslalinux-atl.service: Failed with result 'exit-code'.", ident="systemd"))
        self.assertEqual((p[0]["rule"], p[0]["title"], p[0]["fingerprint"]),
                         ("unit-failed", "Waze failed (exit-code)", ["unit-failed", "teslalinux-atl", "exit-code"]))
        p = self.feed(entry("tacomp.service: Main process exited, code=dumped, status=11/SEGV", ident="systemd"))
        self.assertEqual(p[0]["fingerprint"], ["unit-failed", "tacomp", "dumped 11/SEGV"])
        # a unit of another program, and a normal stop: nothing
        self.assertEqual(self.feed(entry("cups.service: Failed with result 'exit-code'.", ident="systemd"),
                                   entry("Stopped teslalinux-atl.service.", ident="systemd")), [])

    def test_waze_crash_lines_group_without_their_numbers(self):
        a = self.feed(entry("F/libc    (  868): Fatal signal 11 (SIGSEGV), code 1 in tid 981", unit="teslalinux-atl"))
        b = self.feed(entry("F/libc    (  912): Fatal signal 11 (SIGSEGV), code 1 in tid 1003", unit="teslalinux-atl"))
        self.assertEqual(a[0]["rule"], "app-crash")
        self.assertEqual(a[0]["fingerprint"], b[0]["fingerprint"])

    def test_a_python_traceback_is_one_problem(self):
        u = "teslalinux-gates"
        p = self.feed(entry("Traceback (most recent call last):", unit=u),
                      entry('  File "/usr/local/lib/teslalinux/gates.py", line 501, in on_fix', unit=u),
                      entry("    fix['lat']", unit=u),
                      entry("KeyError: 'lat'", unit=u))
        self.assertEqual(len(p), 1)
        self.assertEqual(p[0]["title"], "teslalinux-gates: KeyError: 'lat'")
        self.assertEqual(p[0]["fingerprint"][:3], ["traceback", u, "KeyError"])
        self.assertEqual(len(p[0]["lines"]), 4)

    def test_kernel_clock_gates_updates(self):
        p = self.feed(entry("hwmon hwmon1: Undervoltage detected!", transport="kernel"),
                      entry("nvme nvme0: I/O 12 QID 3 timeout, reset controller", transport="kernel"),
                      entry("Out of memory: Killed process 868 (android-transla) total-vm:3000000kB", transport="kernel"),
                      entry("teslalinux-clockguard: the clock moved +55017 s since the app started: restarting the app",
                            ident="teslalinux-clockguard"),
                      entry("auto-open gate 4G600002 output 1: 401", unit="teslalinux-gates"),
                      entry("open gate 4G600002 output 1: ok", unit="teslalinux-gates"),
                      entry("health check failed: rolling back to 20261130-24829da8", unit="teslalinux-release-update"))
        self.assertEqual([x["rule"] for x in p],
                         ["undervoltage", "storage", "oom", "clock-jump", "gate-failed", "update-failed"])
        self.assertEqual(p[2]["fingerprint"], ["oom", "android-transla"])

    def test_the_car_link_counts_failures_in_a_window(self):
        abort = entry("teslalinux-carkey: link searching: The car was not reached over Bluetooth: connecting to the car: le-connection-abort-by-local",
                      ident="teslalinux-carkey")
        self.assertEqual(self.feed(abort, abort, abort), [])
        self.clock.t += diag.CARLINK_WINDOW_S + 1  # the old ones fall out of the window
        self.assertEqual(self.feed(abort, abort, abort), [])
        p = self.feed(abort)
        self.assertEqual((len(p), p[0]["rule"]), (1, "carlink"))
        p = self.feed(entry("Wi-Fi wlan1 did not connect again: exit status 4", ident="teslalinux-carkey"))
        self.assertEqual(p[0]["fingerprint"], ["carlink", "wifi-not-back"])

    def test_breadcrumbs_are_the_lines_before(self):
        for i in range(150):
            self.feed(entry("line %d" % i, ident="x"))
        b = self.w.breadcrumbs()
        self.assertEqual((len(b), b[-1]["message"], b[0]["message"]), (100, "line 149", "line 50"))


class LimiterTest(unittest.TestCase):
    def test_same_kind_and_hourly_limits(self):
        c = Clock()
        lim = diag.Limiter(now=c)
        self.assertEqual(lim.allow(["a"]), 0)
        self.assertIsNone(lim.allow(["a"]))
        self.assertIsNone(lim.allow(["a"]))
        c.t += diag.SAME_EVERY_S + 1
        self.assertEqual(lim.allow(["a"]), 2)  # the two repeats in between
        for i in range(diag.MAX_PER_HOUR - 2):
            self.assertEqual(lim.allow(["k%d" % i]), 0)
        self.assertIsNone(lim.allow(["one more"]))
        c.t += 3601
        self.assertEqual(lim.allow(["one more"]), 1)


class ReporterTest(unittest.TestCase):
    def test_an_error_carries_a_snapshot_and_a_warning_does_not(self):
        sent = []

        def fake_send(dsn, message, tags, **kw):
            sent.append((message, tags, kw))
            return "ABCD1234"
        c = Clock()
        r = diag.Reporter(send=fake_send, now=c)
        snaps = []
        r.snapshot = lambda title: snaps.append(title) or "/tmp/x.tar.gz"
        w = diag.Watcher(now=c)
        p = w.feed(entry("teslalinux-atl.service: Failed with result 'signal'.", ident="systemd"))[0]
        self.assertEqual(r.report(p, w.breadcrumbs()), "ABCD1234")
        msg, tags, kw = sent[0]
        self.assertEqual((msg, tags["rule"], kw["level"], kw["path"]), ("Waze failed (signal)", "unit-failed", "error", "/tmp/x.tar.gz"))
        self.assertEqual(kw["fingerprint"][0], "teslalinux")
        p = w.feed(entry("auto-open gate G output 1: 502", unit="teslalinux-gates"))[0]
        r.report(p, [])
        self.assertIsNone(sent[1][2]["path"])
        self.assertEqual(len(snaps), 1)


if __name__ == "__main__":
    unittest.main()
