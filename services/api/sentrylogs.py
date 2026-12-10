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


def envelope(dsn, event, attachment_name, data):
    """the envelope's bytes: its header, the event, the attachment"""
    ev = json.dumps(event, separators=(",", ":")).encode()
    head = json.dumps({"event_id": event["event_id"], "dsn": dsn,
                       "sent_at": event["timestamp"]}, separators=(",", ":")).encode()
    att = json.dumps({"type": "attachment", "length": len(data), "filename": attachment_name,
                      "content_type": "application/gzip", "attachment_type": "event.attachment"},
                     separators=(",", ":")).encode()
    return b"\n".join([head, json.dumps({"type": "event", "length": len(ev)}).encode(), ev, att, data]) + b"\n"


def make_event(tags, message, release=None):
    event_id = uuid.uuid4().hex
    code = event_id[:8].upper()
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    ev = {"event_id": event_id, "timestamp": now, "platform": "python", "level": "info",
          "logger": "teslalinux.logs", "message": {"formatted": "%s (%s)" % (message, code)},
          "tags": dict(tags, code=code), "environment": "device"}
    if release:
        ev["release"] = "teslalinux@" + release.lstrip("v")
    return ev, code


def send(dsn, path, tags, message="Logs sent from the car page", release=None, timeout=90, opener=None):
    """send the snapshot at path; the code the page shows. Raises SendError with words for the driver."""
    parsed = parse_dsn(dsn)
    if not parsed:
        raise SendError("Sending logs is not set up in this release.")
    key, url = parsed
    try:
        size = os.path.getsize(path)
        if size > MAX_BYTES:
            raise SendError("The logs are too large to send (%d MB)." % (size // (1024 * 1024)))
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise SendError("The saved logs could not be read: %s" % e.strerror) from e
    event, code = make_event({k: str(v)[:200] for k, v in tags.items() if v}, message, release)
    body = envelope(dsn, event, os.path.basename(path), data)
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
