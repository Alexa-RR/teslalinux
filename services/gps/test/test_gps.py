#!/usr/bin/env python3
"""services/gps/gps.py end to end: the bridge on free loopback ports, fixes from a test "browser" and
a test "car" (carsync's messages), and what the app's feed and the gates' feed each pass on.

  python3 services/gps/test/test_gps.py
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import unittest

import websockets

HERE = os.path.dirname(os.path.abspath(__file__))
GPS = os.path.join(HERE, "..", "gps.py")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def browser(lat):
    return json.dumps({"latitude": str(lat), "longitude": "35.0", "speed": "5", "bearing": "90",
                       "vertical_accuracy": "8", "timestamp": "1000"})


def car(lat, app=True):
    m = {"latitude": str(lat), "longitude": "35.0", "speed": "5", "bearing": "90", "vertical_accuracy": "null",
         "timestamp": "1000", "source": "car"}
    if not app:
        m["app"] = "false"
    return json.dumps(m)


class Feed:
    """A reader of one of the bridge's line feeds: the latitudes it got."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.sock.setblocking(False)
        self.buf = b""

    def lats(self):
        try:
            while True:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                self.buf += chunk
        except BlockingIOError:
            pass
        lines, _, self.buf = self.buf.rpartition(b"\n")
        self.sources = [x.split()[6] for x in lines.decode().splitlines() if len(x.split()) > 6]
        return [float(x.split()[0]) for x in lines.decode().splitlines() if x]

    def close(self):
        self.sock.close()


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.ws, self.app, self.gates = free_port(), free_port(), free_port()
        env = dict(os.environ, TESLALINUX_GPS_WS_PORT=str(self.ws), TESLALINUX_GPS_FEED_PORT=str(self.app),
                   TESLALINUX_GPS_GATES_PORT=str(self.gates))
        self.proc = subprocess.Popen([sys.executable, "-I", GPS], env=env)
        deadline = time.time() + 10
        while True:
            try:
                # the WebSocket is the last to listen
                socket.create_connection(("127.0.0.1", self.ws), timeout=1).close()
                break
            except OSError:
                if time.time() > deadline:
                    raise
                time.sleep(0.1)
        self.app_feed, self.gates_feed = Feed(self.app), Feed(self.gates)

    def tearDown(self):
        self.app_feed.close()
        self.gates_feed.close()
        self.proc.terminate()
        self.proc.wait(5)

    def send(self, *msgs, pause=0.05):
        async def go():
            async with websockets.connect("ws://127.0.0.1:%d/" % self.ws) as ws:
                for m in msgs:
                    if isinstance(m, (int, float)):
                        await asyncio.sleep(m)
                        continue
                    await ws.send(m)
                    await asyncio.sleep(pause)
        asyncio.run(go())
        time.sleep(0.2)

    def test_browser_only_goes_to_both(self):
        self.send(browser(31.1), browser(31.2))
        self.assertEqual(self.app_feed.lats(), [31.1, 31.2])
        self.assertEqual(self.gates_feed.lats(), [31.1, 31.2])

    def test_with_the_page_closed_the_gates_take_the_car_and_the_app_does_not(self):
        self.send(car(32.1, app=False), car(32.2, app=False))
        self.assertEqual(self.app_feed.lats(), [])
        self.assertEqual(self.gates_feed.lats(), [32.1, 32.2])

    def test_with_the_page_open_the_gates_keep_the_browser(self):
        # the app does not use the car's position: it keeps the browser's too
        self.send(browser(31.1), car(32.1, app=False), browser(31.2), car(32.2, app=False))
        self.assertEqual(self.gates_feed.lats(), [31.1, 31.2])
        self.assertEqual(self.app_feed.lats(), [31.1, 31.2])

    def test_the_app_using_the_car_keeps_the_gates_on_the_browser(self):
        self.send(browser(31.1), car(32.1), browser(31.2), car(32.2))
        self.assertEqual(self.app_feed.lats(), [31.1, 32.1, 32.2])
        self.assertEqual(self.gates_feed.lats(), [31.1, 31.2])

    def test_the_gates_go_back_to_the_car_after_the_page_closed(self):
        from importlib import util
        spec = util.spec_from_file_location("gps", GPS)
        gps = util.module_from_spec(spec)
        spec.loader.exec_module(gps)
        self.send(browser(31.1), car(32.1, app=False), gps.BROWSER_PRIORITY_S + 0.3, car(32.2, app=False))
        self.assertEqual(self.gates_feed.lats(), [31.1, 32.2])
        # the gates' lines name their source; the app's keep the six fields its reader takes
        self.assertEqual(self.gates_feed.sources, ["browser", "car"])

    def test_the_app_feed_keeps_six_fields(self):
        self.send(browser(31.1))
        self.app_feed.lats()
        self.assertEqual(self.app_feed.sources, [])


if __name__ == "__main__":
    unittest.main()
