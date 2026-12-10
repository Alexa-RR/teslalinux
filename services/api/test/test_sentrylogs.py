#!/usr/bin/env python3
"""services/api/sentrylogs.py: the DSN, the envelope Sentry reads, the code, and the errors in words.

  python3 services/api/test/test_sentrylogs.py
"""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import sentrylogs  # noqa: E402

DSN = "https://abc123@o1.ingest.sentry.io/42"


def parse_envelope(body):
    """(header, [(item header, payload)]) as Sentry reads an envelope with explicit lengths"""
    head, _, rest = body.partition(b"\n")
    items = []
    while rest:
        ih, _, rest = rest.partition(b"\n")
        h = json.loads(ih)
        payload, rest = rest[:h["length"]], rest[h["length"]:]
        assert rest[:1] == b"\n", "an item ends with a newline"
        rest = rest[1:]
        items.append((h, payload))
    return json.loads(head), items


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class SentryLogsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "teslalinux-logs-20261210-120000.tar.gz")
        with open(self.path, "wb") as f:
            f.write(b"\x1f\x8b" + bytes(range(256)) * 4 + b"\n\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_dsn(self):
        self.assertEqual(sentrylogs.parse_dsn(DSN), ("abc123", "https://o1.ingest.sentry.io/api/42/envelope/"))
        for bad in ("", None, "http://abc@h/1", "https://h/1", "https://a@h/x", DSN + "\nX: y"):
            self.assertIsNone(sentrylogs.parse_dsn(bad), bad)
        self.assertEqual(sentrylogs.dsn_from_manifest("format=1\nsentry_dsn=%s\narch=arm64\n" % DSN), DSN)
        self.assertEqual(sentrylogs.dsn_from_manifest("format=1\n"), "")

    def test_the_envelope_and_the_code(self):
        sent = {}

        def opener(req, timeout):
            sent.update(url=req.full_url, headers=dict(req.header_items()), body=req.data)
            return FakeResponse(b"{}")
        code = sentrylogs.send(DSN, self.path, {"release_tag": "v0.9.3", "note": "", "model": "CM4"},
                               release="v0.9.3", opener=opener)
        self.assertRegex(code, r"^[0-9A-F]{8}$")
        self.assertEqual(sent["url"], "https://o1.ingest.sentry.io/api/42/envelope/")
        self.assertIn("sentry_key=abc123", sent["headers"]["X-sentry-auth"])
        head, items = parse_envelope(sent["body"])
        self.assertEqual(head["dsn"], DSN)
        (eh, ev), (ah, data) = items
        ev = json.loads(ev)
        self.assertEqual((eh["type"], ev["event_id"], head["event_id"]), ("event", ev["event_id"], ev["event_id"]))
        self.assertEqual(ev["event_id"][:8].upper(), code)
        self.assertEqual((ev["tags"]["code"], ev["release"], ev["level"]), (code, "teslalinux@0.9.3", "info"))
        self.assertNotIn("note", ev["tags"])  # empty tags left out
        self.assertEqual((ah["type"], ah["filename"]), ("attachment", os.path.basename(self.path)))
        with open(self.path, "rb") as f:
            self.assertEqual(data, f.read())

    def test_the_device_id_is_the_serial_numbers_end(self):
        d = self.tmp.name
        dt, ci = os.path.join(d, "serial-number"), os.path.join(d, "cpuinfo")
        with open(dt, "wb") as f:
            f.write(b"10000000a1b2c3d4\0")
        self.assertEqual(sentrylogs.device_id(dt, ci), "A1B2C3D4")
        os.remove(dt)
        with open(ci, "w") as f:
            f.write("processor\t: 0\nHardware\t: BCM2835\nSerial\t\t: 00000000e5f6a7b8\nModel\t: Raspberry Pi\n")
        self.assertEqual(sentrylogs.device_id(dt, ci), "E5F6A7B8")
        self.assertEqual(sentrylogs.device_id(dt + "x", ci + "x"), "")
        ev, _ = sentrylogs.make_event({}, "m", user_id="A1B2C3D4")
        self.assertEqual((ev["user"], ev["tags"]["device_id"]), ({"id": "A1B2C3D4"}, "A1B2C3D4"))
        ev, _ = sentrylogs.make_event({}, "m", user_id="")
        self.assertNotIn("user", ev)

    def test_errors_in_words(self):
        def fail(code):
            def opener(req, timeout):
                raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
            return opener

        def offline(req, timeout):
            raise urllib.error.URLError("Temporary failure in name resolution")
        with self.assertRaisesRegex(sentrylogs.SendError, "rate limit"):
            sentrylogs.send(DSN, self.path, {}, opener=fail(429))
        with self.assertRaisesRegex(sentrylogs.SendError, "answered 403"):
            sentrylogs.send(DSN, self.path, {}, opener=fail(403))
        with self.assertRaisesRegex(sentrylogs.SendError, "No internet"):
            sentrylogs.send(DSN, self.path, {}, opener=offline)
        with self.assertRaisesRegex(sentrylogs.SendError, "not set up"):
            sentrylogs.send("", self.path, {})
        with self.assertRaisesRegex(sentrylogs.SendError, "could not be read"):
            sentrylogs.send(DSN, self.path + ".missing", {}, opener=offline)


if __name__ == "__main__":
    unittest.main()
