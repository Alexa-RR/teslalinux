#!/usr/bin/env python3
"""teslalinux GPS bridge.

Browser --wss /sockets/gps (JSON, upstream format)--> this --TCP line feed--> the app's LocationManager

Upstream contract (docs/UPSTREAM-NOTES.md, web/js/gps/gps-controller.js): one JSON text message per
second, every value a string: {"latitude","longitude","speed","bearing","vertical_accuracy","timestamp"}.
The browser's coords.speed and coords.heading are null when the car stands still or the fix has no
course, and the frontend sends String(null), i.e. "null"; "vertical_accuracy" carries coords.accuracy.
One more sender, ours: services/carsync/carsync.py sends the car's own GPS (read over Bluetooth) in
the same format with "source": "car", whenever the car is linked; "app": "false" when the app does
not use the car's position (Settings > Tesla > Use the car's GPS off). Those the app uses win over
the browser's: while they come, the browser's fixes are dropped from the app's feed.

Gates feed (TESLALINUX_GPS_GATES_PORT, 9992; services/gates auto-opens with it): the same lines with
a seventh field, the fix's source ("browser" or "car"): the browser's fixes while the car page sends
them, the car's (every one, whatever the app uses) while it has sent none for BROWSER_PRIORITY_S, so
the gates open from the car's own position when the car page is closed (the gates' own setting
decides whether they take the car's).

Feed (TESLALINUX_GPS_FEED_PORT, 9997): one line per fix,
  lat lon speed_mps bearing_deg accuracy_m timestamp_ms\n
with unknown values written as "NaN". That spelling matters: the reader is Java
(tools/atl-vm/patches/atl-waze/android/location/LocationManager.java, Double.parseDouble), which
accepts "NaN" but throws on Python's default "nan" and would drop the connection on every fix.
The feed binds to loopback by default, because the app (ATL) runs on the same host;
TESLALINUX_GPS_FEED_BIND overrides the address.
"""
import asyncio
import json
import math
import os
import time

import websockets

WS_PORT = int(os.environ.get("TESLALINUX_GPS_WS_PORT", "9998"))
WS_BIND = os.environ.get("TESLALINUX_GPS_WS_BIND", "127.0.0.1")
FEED_PORT = int(os.environ.get("TESLALINUX_GPS_FEED_PORT", "9997"))
FEED_BIND = os.environ.get("TESLALINUX_GPS_FEED_BIND", "127.0.0.1")
GATES_PORT = int(os.environ.get("TESLALINUX_GPS_GATES_PORT", "9992") or 0)  # 0 = no gates feed
STALE_S = 10.0
CAR_PRIORITY_S = 3.0
BROWSER_PRIORITY_S = 3.0

latest = {"line": None, "at": 0.0, "carAt": -1e9}
gates_latest = {"line": None, "at": 0.0, "browserAt": -1e9}
feed_clients: set = set()
gates_clients: set = set()


def num(v):
    """A finite float from a frontend string ("12.3", "null", "NaN", missing) or None."""
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def fmt(x, digits):
    return "NaN" if x is None else "%.*f" % (digits, x)


def to_line(msg: dict):
    lat, lon = num(msg.get("latitude")), num(msg.get("longitude"))
    if lat is None or lon is None or not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return None
    speed = num(msg.get("speed"))
    if speed is not None and speed < 0:
        speed = None
    bearing = num(msg.get("bearing"))
    if bearing is not None:
        bearing %= 360.0
    acc = num(msg.get("vertical_accuracy"))
    if acc is not None and acc < 0:
        acc = None
    ts = num(msg.get("timestamp"))
    ts_ms = int(ts) if ts is not None and ts > 0 else int(time.time() * 1000)
    return "%s %s %s %s %s %d\n" % (fmt(lat, 7), fmt(lon, 7), fmt(speed, 2), fmt(bearing, 1), fmt(acc, 1), ts_ms)


def broadcast(line: str, clients=None):
    clients = feed_clients if clients is None else clients
    data = line.encode()
    for w in list(clients):
        if w.is_closing():
            clients.discard(w)
            continue
        # a reader that stops reading must not stall the browser socket: drop it past 64 KiB queued
        if w.transport.get_write_buffer_size() > 65536:
            w.close()
            clients.discard(w)
            continue
        w.write(data)


def route(msg: dict, now: float):
    """Which feeds a fix goes to: (the app's, the gates'). Updates the sources' last times."""
    if msg.get("source") == "car":
        for_app = str(msg.get("app", "true")).lower() != "false"
        # the car's own GPS the app uses (services/carsync, Settings > Tesla) wins over the
        # browser's while it comes: the browser's fixes are dropped until the car's stop for
        # CAR_PRIORITY_S
        if for_app:
            latest["carAt"] = now
        # the gates: the car's only while the car page sends none
        return for_app, now - gates_latest["browserAt"] >= BROWSER_PRIORITY_S
    gates_latest["browserAt"] = now
    return now - latest["carAt"] >= CAR_PRIORITY_S, True


async def ws_handler(ws, *_):
    try:
        async for raw in ws:
            if isinstance(raw, bytes):
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            line = to_line(msg)
            if line is None:
                continue
            now = time.monotonic()
            to_app, to_gates = route(msg, now)
            if to_app:
                latest["line"], latest["at"] = line, now
                broadcast(line)
            if to_gates:
                tagged = line[:-1] + (" car\n" if msg.get("source") == "car" else " browser\n")
                gates_latest["line"], gates_latest["at"] = tagged, now
                broadcast(tagged, gates_clients)
    except websockets.ConnectionClosed:
        pass  # the car left the Wi-Fi without a close frame: normal, not an error


def feed_server(clients: set, last: dict):
    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        clients.add(writer)
        try:
            # the last fix right away so the reader has a position before the next tick
            if last["line"] and time.monotonic() - last["at"] < STALE_S:
                writer.write(last["line"].encode())
            while await reader.read(256):
                pass
        except (ConnectionError, OSError):
            pass
        finally:
            clients.discard(writer)
            writer.close()
    return handler


feed_handler = feed_server(feed_clients, latest)


async def main():
    # (start_server serves at once; the references keep the servers alive)
    servers = [await asyncio.start_server(feed_handler, FEED_BIND, FEED_PORT)]
    if GATES_PORT:
        servers.append(await asyncio.start_server(feed_server(gates_clients, gates_latest), FEED_BIND, GATES_PORT))
    async with websockets.serve(ws_handler, WS_BIND, WS_PORT, ping_interval=5, max_size=4096):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
