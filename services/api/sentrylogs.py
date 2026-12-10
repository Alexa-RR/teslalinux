"""teslalinux: a saved log snapshot sent to the developer's Sentry project (the car page's Send logs).

One Sentry event (level info) with the snapshot (host/teslalinux-logs, tar.gz) as its attachment,
sent as one envelope to the project's envelope endpoint, with the standard library only. The event
is tagged with a short code (the first 8 characters of its id, upper case), which the page shows: the
tester tells the developer the code, who finds the event by it (Sentry: tag `code`, or the event id).

The DSN (https://PUBLIC_KEY@HOST/PROJECT_ID) comes from the dist's MANIFEST (`sentry_dsn=`, written
by the release workflow from its secret SENTRY_DSN) or TESLALINUX_SENTRY_DSN; without one there is
nothing to send to. A DSN only lets its holder send events to the project, not read them.
"""
import datetime
import json
import os
import re
import urllib.error
import urllib.request
import uuid

DSN_RE = re.compile(r"^https://([A-Za-z0-9]+)@([A-Za-z0-9.-]+)/([0-9]+)$")
MAX_BYTES = 20 * 1024 * 1024   # Sentry's limit for one attachment
CLIENT = "teslalinux-logs/1"


class SendError(Exception):
    pass


def parse_dsn(dsn):
    """(public key, the envelope URL), or None for anything but a plain https DSN"""
    m = DSN_RE.match((dsn or "").strip())
    if not m:
        return None
    key, host, project = m.groups()
    return key, "https://%s/api/%s/envelope/" % (host, project)


def dsn_from_manifest(text):
    for line in (text or "").splitlines():
        if line.startswith("sentry_dsn="):
            return line.split("=", 1)[1].strip()
    return ""


def envelope(dsn, event, attachment_name=None, data=None):
    """the envelope's bytes: its header, the event, the attachment (when there is one)"""
    ev = json.dumps(event, separators=(",", ":")).encode()
    head = json.dumps({"event_id": event["event_id"], "dsn": dsn,
                       "sent_at": event["timestamp"]}, separators=(",", ":")).encode()
    parts = [head, json.dumps({"type": "event", "length": len(ev)}).encode(), ev]
    if data is not None:
        parts += [json.dumps({"type": "attachment", "length": len(data), "filename": attachment_name,
                              "content_type": "application/gzip", "attachment_type": "event.attachment"},
                             separators=(",", ":")).encode(), data]
    return b"\n".join(parts) + b"\n"


def device_id(dt_serial="/proc/device-tree/serial-number", cpuinfo="/proc/cpuinfo"):
    """the device's Sentry user id: the last 8 characters of the Pi's serial number (upper case), so
    one device's events go together and Sentry counts the devices a problem hits; "" off a Pi"""
    serial = ""
    try:
        with open(dt_serial, "rb") as f:
            serial = f.read().decode("ascii", "replace").strip("\0 \n")
    except OSError:
        pass
    if not serial:
        try:
            with open(cpuinfo) as f:
                for line in f:
                    k, _, v = line.partition(":")
                    if k.strip() == "Serial":
                        serial = v.strip()
        except OSError:
            pass
    serial = re.sub(r"[^0-9A-Za-z]", "", serial).lstrip("0")
    return serial[-8:].upper()


def make_event(tags, message, release=None, level="info", logger="teslalinux.logs", fingerprint=None,
               extra=None, breadcrumbs=None, user_id=None):
    """the event and its code; fingerprint groups events into one Sentry issue (a list of strings),
    extra is shown under Additional Data, breadcrumbs ([{timestamp, message, category?, level?}])
    are the lines that led up to it"""
    event_id = uuid.uuid4().hex
    code = event_id[:8].upper()
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    ev = {"event_id": event_id, "timestamp": now, "platform": "python", "level": level,
          "logger": logger, "message": {"formatted": "%s (%s)" % (message, code)},
          "tags": dict({k: str(v)[:200] for k, v in tags.items() if v}, code=code), "environment": "device"}
    if release:
        ev["release"] = "teslalinux@" + release.lstrip("v")
    if fingerprint:
        ev["fingerprint"] = [str(x) for x in fingerprint]
    if extra:
        ev["extra"] = extra
    if breadcrumbs:
        ev["breadcrumbs"] = {"values": breadcrumbs[-100:]}
    uid = device_id() if user_id is None else user_id
    if uid:
        ev["user"] = {"id": uid}
        ev["tags"].setdefault("device_id", uid)
    return ev, code


def _read_attachment(path):
    try:
        size = os.path.getsize(path)
        if size > MAX_BYTES:
            raise SendError("The logs are too large to send (%d MB)." % (size // (1024 * 1024)))
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise SendError("The saved logs could not be read: %s" % e.strerror) from e


def send(dsn, path, tags, message="Logs sent from the car page", release=None, timeout=90, opener=None):
    """send the snapshot at path; the code the page shows. Raises SendError with words for the driver."""
    return send_event(dsn, message, tags, release=release, path=path, timeout=timeout, opener=opener)


def send_event(dsn, message, tags, release=None, level="info", logger="teslalinux.logs", fingerprint=None,
               extra=None, breadcrumbs=None, path=None, timeout=90, opener=None, user_id=None):
    """one event, with the snapshot at path attached when given; its code. Raises SendError.
    user_id: the device's id (default: device_id(), from the Pi's serial number)."""
    parsed = parse_dsn(dsn)
    if not parsed:
        raise SendError("Sending logs is not set up in this release.")
    key, url = parsed
    data = _read_attachment(path) if path else None
    event, code = make_event(tags, message, release, level, logger, fingerprint, extra, breadcrumbs, user_id)
    body = envelope(dsn, event, os.path.basename(path) if path else None, data)
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/x-sentry-envelope",
        "X-Sentry-Auth": "Sentry sentry_version=7, sentry_key=%s, sentry_client=%s" % (key, CLIENT),
        "User-Agent": CLIENT,
    })
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
            if r.status >= 300:
                raise SendError("Sentry answered %d." % r.status)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise SendError("Sentry takes no more logs right now (rate limit): try again later.") from e
        raise SendError("Sentry answered %d." % e.code) from e
    except (urllib.error.URLError, OSError) as e:
        raise SendError("No internet: the logs were not sent (%s)." % getattr(e, "reason", e)) from e
    return code
