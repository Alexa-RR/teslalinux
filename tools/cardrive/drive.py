"""cardrive: drives the app on the car display the way the car page does, from the machine that
runs it (the Pi, or the test VM): touches and keys over tacomp's sockets, what is on screen from
ATL's inspector and the car host, pictures from the display stream.

Connections are opened on first use and kept, so a step costs a round trip, not a handshake. Every
action can wait until the screen settles: the app's tree (and the car template) stopped changing.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import websockets

from screen import CarScreen, Screen

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, os.path.join(HERE, "..", "..", "services", "grok"), "/usr/local/lib/teslalinux/grok"):
    if os.path.isfile(os.path.join(p, "carlink.py")):
        sys.path.insert(1, p)
        break
import carlink  # noqa: E402  (grok's car host link: one reader thread, the host's state kept)

HOST = os.environ.get("CARDRIVE_HOST", "127.0.0.1")
PORTS = {"display": 9091, "touch": 9999, "keyboard": 9996, "carapp": 9995, "inspect": 9989}
KEYS = ("enter", "backspace", "tab", "escape")
SERVICE = "teslalinux-atl"


def _env_file(path):
    out = {}
    try:
        with open(path) as f:
            for line in f:
                m = re.match(r"\s*([A-Z_][A-Z0-9_]*)=(.*)", line)
                if m:
                    out[m.group(1)] = m.group(2).strip().strip('"')
    except OSError:
        pass
    return out


def inspect_port():
    v = os.environ.get("CARDRIVE_INSPECT_PORT") or _env_file("/etc/teslalinux/atl.env").get("ATL_INSPECT_PORT")
    try:
        return int(v) if v else PORTS["inspect"]
    except ValueError:
        return PORTS["inspect"]


class DriveError(Exception):
    """Told to the caller as it is."""


# ------------------------------------------------------------------ touch encoding (docs/UPSTREAM-NOTES.md)

def t_down(slot, x, y):
    return "s %d\nT %d\na 1\nX %d\nY %d\ne 0\nS 0\n" % (slot, slot + 7, x, y)


def t_move(slot, x, y):
    return "s %d\nX %d\nY %d\ne 0\nS 0\n" % (slot, x, y)


def t_up(slot):
    return "s %d\nT -1\na 0\ne 0\nS 0\n" % slot


class Inspector:
    """ATL's inspector: one JSON request per line, one answer per line."""

    def __init__(self, port):
        self.port = port
        self.r = self.w = None
        self.lock = asyncio.Lock()

    async def ask(self, req, timeout=6.0):
        async with self.lock:
            for attempt in (0, 1):
                try:
                    if self.w is None:
                        self.r, self.w = await asyncio.wait_for(
                            asyncio.open_connection(HOST, self.port, limit=64 << 20), 2.0)
                    self.w.write((json.dumps(req) + "\n").encode())
                    await self.w.drain()
                    line = await asyncio.wait_for(self.r.readline(), timeout)
                    if not line:
                        raise ConnectionError("closed")
                    return json.loads(line)
                except (OSError, ConnectionError, asyncio.TimeoutError, ValueError) as e:
                    self.close()
                    if attempt:
                        raise DriveError(
                            "ATL's inspector is not answering on %s:%d (%s). It runs when the app was started "
                            "with ATL_INSPECT_PORT set (/etc/teslalinux/atl.env) and has finished starting."
                            % (HOST, self.port, type(e).__name__ if not str(e) else e))

    def close(self):
        if self.w is not None:
            try:
                self.w.close()
            except Exception:
                pass
        self.r = self.w = None


class Driver:
    def __init__(self):
        self.inspector = Inspector(inspect_port())
        self.touch = None
        self.keyboard = None
        self.lock = asyncio.Lock()
        self.last = None          # the last Screen read (refs refer to it)
        self.last_car = None      # the last CarScreen read
        self._car = None

    async def close(self):
        self.inspector.close()
        for ws in (self.touch, self.keyboard):
            if ws is not None:
                try:
                    await ws.close()
                except Exception:
                    pass

    # -------------------------------------------------------------- reading the screen

    async def app_tree(self, all=False):
        t = await self.inspector.ask({"op": "tree", "all": True} if all else {"op": "tree"})
        if t.get("busy"):
            raise DriveError("the app's main thread is busy (did not answer in 4 s)")
        if "error" in t:
            raise DriveError("inspector: " + str(t["error"]))
        return t

    async def screen(self, all=False):
        """The app's windows (or None when the inspector is not there) and the car template."""
        app = err = None
        try:
            app = Screen(await self.app_tree(all))
            self.last = app
        except DriveError as e:
            err = str(e)
        car = await self.car_screen()
        return app, car, err

    async def render(self, all=False):
        app, car, err = await self.screen(all)
        parts = []
        if app is not None:
            parts.append(app.render(covered=all))
        else:
            parts.append("(app tree unavailable: %s)" % err)
        if car is not None and car.inner:
            parts.append(car.render())
        return "\n\n".join(parts)

    # -------------------------------------------------------------- the car host

    def _link(self):
        if self._car is None:
            self._car = carlink.link("%s:%d" % (HOST, PORTS["carapp"]))
        return self._car

    async def car_screen(self, wait=None):
        """The car app template now (None when the car host is not there, e.g. Phone interface).
        The link's first use waits for its connection and the state burst; later reads are instant."""
        first = self._car is None
        lk = self._link()
        if wait is None:
            wait = 1.5 if first else 0.0
        if wait:
            await asyncio.to_thread(lk.ready, wait)
        if not lk.connected:
            return None
        alert = None
        if lk.alerts:
            n, _, a = lk.alerts[-1]
            if a.get("id") not in lk.dismissed and time.time() - lk.alerts[-1][1] < 60:
                alert = a
        car = CarScreen(lk.template, [t for _, t in list(lk.toasts) if time.time() - _ < 10], alert)
        self.last_car = car
        return car

    async def car_act(self, msg):
        lk = self._link()
        if not await asyncio.to_thread(lk.ready, 3.0):
            raise DriveError(lk.error or "the car host is not reachable (Phone interface, or the app is starting)")
        try:
            lk.send(msg)
        except carlink.WazeError as e:
            raise DriveError(str(e))

    def car_seq(self):
        lk = self._car
        return (lk.gen, lk.seq) if lk is not None and lk.connected else None

    # -------------------------------------------------------------- input

    async def _ws(self, name):
        ws = getattr(self, name)
        if ws is not None and ws.state.name == "OPEN":
            return ws
        port = PORTS["touch" if name == "touch" else "keyboard"]
        try:
            ws = await asyncio.wait_for(websockets.connect("ws://%s:%d/" % (HOST, port), max_size=None), 3.0)
        except (OSError, asyncio.TimeoutError) as e:
            raise DriveError("tacomp's %s socket (%s:%d) is not reachable: %s" % (name, HOST, port, e))
        setattr(self, name, ws)
        return ws

    async def _send(self, name, text):
        for attempt in (0, 1):
            ws = await self._ws(name)
            try:
                await ws.send(text)
                return
            except websockets.ConnectionClosed:
                setattr(self, name, None)
                if attempt:
                    raise DriveError("tacomp closed the %s socket" % name)

    async def tap(self, x, y, long=False):
        await self._send("touch", t_down(3, x, y))
        await asyncio.sleep(0.7 if long else 0.06)
        await self._send("touch", t_up(3))

    async def swipe(self, x1, y1, x2, y2, ms=400):
        n = max(2, ms * 60 // 1000)
        await self._send("touch", t_down(3, x1, y1))
        for i in range(1, n + 1):
            await asyncio.sleep(ms / 1000 / n)
            await self._send("touch", t_move(3, x1 + (x2 - x1) * i // n, y1 + (y2 - y1) * i // n))
        await asyncio.sleep(0.05)
        await self._send("touch", t_up(3))

    async def pinch(self, cx, cy, d1, d2, ms=600):
        n = max(2, ms * 60 // 1000)
        await self._send("touch", t_down(2, cx - d1 // 2, cy))
        await asyncio.sleep(0.03)
        await self._send("touch", t_down(5, cx + d1 // 2, cy))
        for i in range(1, n + 1):
            await asyncio.sleep(ms / 1000 / n)
            d = d1 + (d2 - d1) * i // n
            await self._send("touch", t_move(2, cx - d // 2, cy) + t_move(5, cx + d // 2, cy))
        await asyncio.sleep(0.05)
        await self._send("touch", t_up(5))
        await asyncio.sleep(0.03)
        await self._send("touch", t_up(2))

    async def type_text(self, text):
        # tacomp commits one line per command: newlines become Enter presses
        for i, part in enumerate(text.split("\n")):
            if i:
                await self._send("keyboard", "k enter\n")
            if part:
                await self._send("keyboard", "t " + part + "\n")

    async def key(self, name):
        if name not in KEYS:
            raise DriveError("key must be one of " + ", ".join(KEYS))
        await self._send("keyboard", "k " + name + "\n")

    # -------------------------------------------------------------- waiting

    async def signature(self):
        try:
            s = Screen(await self.app_tree()).signature()
        except DriveError as e:
            s = ("busy",) if "busy" in str(e) else None
        return s, self.car_seq()

    async def settle(self, quiet=0.5, most=5.0):
        """Waits until neither the app's tree nor the car template changed for `quiet` seconds;
        how long it took, or None when it was still changing after `most` seconds."""
        t0 = time.monotonic()
        last, since = object(), t0
        while True:
            sig = await self.signature()
            now = time.monotonic()
            if sig != last:
                last, since = sig, now
            elif now - since >= quiet and sig[0] != ("busy",):
                return round(now - t0, 2)
            if now - t0 >= most:
                return None
            await asyncio.sleep(0.08)

    async def wait_for(self, text, timeout=10.0, gone=False):
        """Waits until text is on screen (app or car template), or gone from it; whether it happened."""
        end = time.monotonic() + timeout
        q = text.casefold()
        while True:
            app, car, _ = await self.screen()
            found = bool(app and app.find(text)) or bool(car and car.inner and any(
                q in l.casefold() for l in car.lines))
            if found != gone:
                return True
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(0.15)

    # -------------------------------------------------------------- targets

    async def resolve(self, target):
        """'X,Y', '#N' (a ref from the last screen read) or text: (x, y, what)."""
        t = target.strip()
        m = re.fullmatch(r"(\d+)\s*[, ]\s*(\d+)", t)
        if m:
            return int(m.group(1)), int(m.group(2)), "%s,%s" % m.groups()
        m = re.fullmatch(r"#(\d+)", t)
        if m:
            if self.last is None:
                await self.screen()
            e = self.last.by_ref(int(m.group(1))) if self.last else None
            if e is None:
                raise DriveError("no element %s in the last screen read; read the screen again" % t)
            x, y = self.last.tap_point(e)
            return x, y, "%s %s" % (t, describe(e))
        app, car, err = await self.screen()
        if app is None:
            raise DriveError("can't find %r: %s" % (t, err))
        hits = app.find(t)
        if not hits:
            near = [s for s in app.texts() if t.casefold()[:3] in s.casefold()][:8]
            raise DriveError("nothing on screen reads %r%s" % (t, (". Similar: " + ", ".join(map(repr, near))) if near else ""))
        e = hits[0]
        x, y = app.tap_point(e)
        more = "" if len(hits) == 1 else " (1 of %d matches; others: %s)" % (
            len(hits), ", ".join("#%d" % h.ref for h in hits[1:6]))
        return x, y, "#%d %s%s" % (e.ref, describe(e), more)

    def car_target(self, target):
        car = self.last_car
        t = target.strip()
        m = re.fullmatch(r"c(\d+)", t)
        if car is None:
            raise DriveError("no car template read yet")
        if m:
            e = car.by_ref(int(m.group(1)))
            if e is None:
                raise DriveError("no element %s in the last car template read; read it again" % t)
            return e
        hits = car.find(t)
        if not hits:
            raise DriveError("nothing in the car template reads %r" % t)
        return hits[0]

    # -------------------------------------------------------------- pictures

    async def frame(self, width=800, quality=4, timeout=4.0):
        """The display's current picture as JPEG bytes, scaled to `width` pixels (0: as it is).
        A new connection gets the current picture at once (an IDR for H.264), so nothing is kept
        between pictures and tacomp encodes nothing for us in between."""
        got, key = [], False
        try:
            async with websockets.connect("ws://%s:%d/" % (HOST, PORTS["display"]), max_size=None,
                                          open_timeout=3) as ws:
                end = time.monotonic() + timeout
                while True:
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    try:
                        m = await asyncio.wait_for(ws.recv(), left)
                    except asyncio.TimeoutError:
                        break
                    if not isinstance(m, bytes):
                        continue
                    if m[:2] == b"\xff\xd8" or _h264_idr(m):
                        if not key:
                            # the picture tacomp pushes on connect, then only what follows right
                            # away (a screen in the middle of an animation, a map that keeps drawing)
                            end = min(end, time.monotonic() + 0.25)
                        got, key = [m], True
                    elif key:
                        got.append(m)
        except (OSError, asyncio.TimeoutError, websockets.InvalidHandshake) as e:
            raise DriveError("the display stream (%s:%d) is not reachable: %s" % (HOST, PORTS["display"], e))
        if not got:
            raise DriveError("the display sent no picture in %g s" % timeout)
        jpeg = got[-1][:2] == b"\xff\xd8"
        if jpeg and not width:
            return got[-1]
        if not shutil.which("ffmpeg"):
            if jpeg:
                return got[-1]
            raise DriveError("ffmpeg is needed to decode the H.264 display stream")
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "in.jpg" if jpeg else "in.264")
            with open(src, "wb") as f:
                for m in ([got[-1]] if jpeg else got):
                    f.write(m)
            out = os.path.join(d, "out.jpg")
            vf = ["-vf", "scale=%d:-2" % width] if width else []
            cmd = ["ffmpeg", "-v", "error", "-y"] + ([] if jpeg else ["-f", "h264"]) + ["-i", src] + vf + \
                ["-q:v", str(quality), "-update", "1", out]
            p = await asyncio.create_subprocess_exec(*cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            _, err = await p.communicate()
            if p.returncode or not os.path.exists(out):
                raise DriveError("ffmpeg could not decode the picture: " + err.decode(errors="replace")[-300:])
            with open(out, "rb") as f:
                return f.read()

    # -------------------------------------------------------------- the app service

    async def logs(self, lines=80, grep=None, since=None):
        cmd = ["journalctl", "-u", SERVICE, "--no-pager", "-o", "short-monotonic", "-n", str(lines)]
        if since:
            cmd += ["--since", since]
        if grep:
            cmd += ["--grep", grep, "--case-sensitive=false"]
        p = await asyncio.create_subprocess_exec(*cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out, _ = await p.communicate()
        return out.decode(errors="replace")

    async def restart(self, wait=300.0):
        """Restarts the app service and waits until the app answers again: the inspector, or the
        car host's template in the Car interface."""
        p = await asyncio.create_subprocess_exec("sudo", "-n", "systemctl", "restart", SERVICE,
                                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out, _ = await p.communicate()
        if p.returncode:
            raise DriveError("restart failed: " + out.decode(errors="replace").strip())
        self.inspector.close()
        t0 = time.monotonic()
        await asyncio.sleep(3.0)
        while time.monotonic() - t0 < wait:
            try:
                t = await self.inspector.ask({"op": "tree"}, timeout=3.0)
                if t.get("windows"):
                    return round(time.monotonic() - t0, 1)
            except DriveError:
                pass
            lk = self._link()
            if lk.connected and lk.template is not None and lk.connected_at > t0:
                return round(time.monotonic() - t0, 1)
            await asyncio.sleep(2.0)
        return None

    def status(self):
        env = _env_file("/etc/teslalinux/interface.env")
        out = {"interface": env.get("TESLALINUX_APP_INTERFACE", "phone"), "host": HOST,
               "inspect_port": self.inspector.port}
        try:
            props = subprocess.run(["systemctl", "show", SERVICE, "-p", "ActiveState", "-p", "ActiveEnterTimestamp",
                                    "-p", "NRestarts"], capture_output=True, text=True, timeout=5).stdout
            out["service"] = dict(l.split("=", 1) for l in props.splitlines() if "=" in l)
        except (OSError, subprocess.SubprocessError):
            pass
        return out


def _h264_idr(d):
    """An Annex-B access unit holding an IDR slice (NAL type 5)."""
    i, n = 0, len(d)
    while True:
        i = d.find(b"\x00\x00\x01", i)
        if i < 0 or i + 3 >= n:
            return False
        if d[i + 3] & 0x1F == 5:
            return True
        i += 3


def describe(e):
    name = e.text or e.desc or e.hint or e.label or e.tag or e.id or ""
    return "%s%s" % (e.role or e.cls, " " + repr(name) if name else "")
