#!/usr/bin/env python3
"""teslalinux-release-update without a network, GitHub, root or a Pi.

    python3 host/test/test_release_update.py

A local HTTP server stands in for GitHub (the releases API and the release downloads, with Range
requests); each release is a small fake dist (tar.xz with a MANIFEST and the fake installer
host/test/fake-install.sh as its install.sh) with a real SHA256SUMS. systemctl is a script that
records its calls and answers is-active from a file. Covered: newer / older / equal releases, the
semver order and what is not offered, a checksum mismatch, the metered refusal and the explicit
mobile-data download, a resumed download, the car-connected and navigating waits, the install,
the health check passing, failing (rollback with the backup set, and without one), a failed
install, going back by hand, the boot install, Alpine and a non-release build, the API's view.
"""
import hashlib
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
FAKE_INSTALL = os.path.join(HERE, "fake-install.sh")
with open(FAKE_INSTALL, "rb") as _f:
    FAKE_INSTALL_BYTES = _f.read()
ROOT = tempfile.mkdtemp(prefix="tl-relupd-")
SRV_FILES = {}       # url path -> bytes
SRV_LOG = []         # (path, Range header)
SRV_STATE = {"releases": [], "fail": None}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        SRV_LOG.append((self.path, self.headers.get("Range")))
        if SRV_STATE["fail"]:
            self.send_response(SRV_STATE["fail"])
            self.end_headers()
            return
        if self.path.startswith("/repos/owner/tl/releases"):
            body = json.dumps(SRV_STATE["releases"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        data = SRV_FILES.get(self.path)
        if data is None:
            self.send_response(404)
            self.end_headers()
            return
        rng = self.headers.get("Range")
        start = int(rng.split("=")[1].split("-")[0]) if rng else 0
        self.send_response(206 if rng else 200)
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        self.wfile.write(data[start:])


SRV = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % SRV.server_address[1]

P = lambda *x: os.path.join(ROOT, *x)  # noqa: E731
ENV = {
    "RELEASE_UPDATE_API": BASE, "RELEASE_UPDATE_DOWNLOAD_BASE": BASE, "RELEASE_UPDATE_REPO": "owner/tl",
    "RELEASE_UPDATE_STATE_DIR": P("state"), "RELEASE_UPDATE_PREFIX": P("opt", "teslalinux"),
    "RELEASE_UPDATE_DISTS": P("opt", "teslalinux.d"), "RELEASE_UPDATE_BACKUP_ROOT": P("backup"),
    "RELEASE_UPDATE_INSTALL_STATE": P("install.state"), "RELEASE_UPDATE_INSTALLER": FAKE_INSTALL,
    "RELEASE_UPDATE_ART_CACHE": P("art"), "RELEASE_UPDATE_APPUPDATE": P("none"),
    "RELEASE_UPDATE_APP_STATE": P("app-state.json"), "RELEASE_UPDATE_APP_APK": P("base.apk"),
    "RELEASE_UPDATE_FAKE_SYSTEMCTL": P("systemctl"), "RELEASE_UPDATE_HEALTH_POLL": "0.05",
    "RELEASE_UPDATE_HEALTH_TIMEOUT": "1", "RELEASE_UPDATE_APPUPDATE_LOCK": P("none"),
    "RELEASE_UPDATE_SYSUPDATE_LOCK": P("none"), "RELEASE_UPDATE_INTERFACE_ENV": P("none"),
    "FAKE_INSTALL_LOG": P("install.log"), "RELEASE_UPDATE_HEALTH_UNITS": "nginx.service tacomp.service",
    "RELEASE_UPDATE_REBOOT_NEEDED": P("reboot-needed"), "RELEASE_UPDATE_PROC": P("proc"),
    "RELEASE_UPDATE_HOTSWITCH_UNITS": "tacomp.service teslalinux-api.service teslalinux-atl.service",
}
os.environ.update(ENV)

# systemctl: every call into a log; is-active from units.down (one unit per line: not active)
os.makedirs(ROOT, exist_ok=True)
with open(P("systemctl"), "w") as f:
    f.write('#!/bin/sh\necho "$*" >> "%s"\ncase "$1" in\n'
            '  is-active) if grep -qx "$2" "%s" 2>/dev/null; then echo failed; else echo active; fi ;;\n'
            '  show) echo 0 ;;\nesac\nexit 0\n' % (P("systemctl.log"), P("units.down")))
os.chmod(P("systemctl"), 0o755)

_loader = importlib.machinery.SourceFileLoader("relupd", os.path.join(REPO, "host", "teslalinux-release-update"))
ru = importlib.util.module_from_spec(importlib.util.spec_from_loader("relupd", _loader))
_loader.exec_module(ru)
ru.log = lambda m: None
gh, sysm = ru.gh, ru.sysm
# the unmetered/car rules come from the app updater; here they are switches
NET = {"unmetered": True, "idle": True, "why": "test"}
REAL_DOWNLOAD_ALLOWED, REAL_METERED_ALLOWED = sysm.download_allowed, sysm.metered_allowed
sysm.download_allowed = lambda allow: ((True, "unmetered (test)", False, NET.get("via")) if NET["unmetered"]
                                       else (bool(allow), "uplink is metered (test)", True, None))
sysm.metered_allowed = lambda: bool(NET.get("meteredSetting"))
sysm.car_idle = lambda: (NET["idle"], NET["why"])
sysm.unavailable_reason_orig = sysm.unavailable_reason
sysm.unavailable_reason = lambda: None if not NET.get("unavailable") else NET["unavailable"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def make_dist_dir(version, release, runtime_sha=None):
    """An installed dist directory (what the installer unpacks): MANIFEST and its own installer copy."""
    d = P("opt", "teslalinux.d", version)
    os.makedirs(os.path.join(d, "share/teslalinux/tools/pios"), exist_ok=True)
    with open(os.path.join(d, "MANIFEST"), "w") as f:
        f.write("format=1\nversion=%s\nrelease=%s\narch=arm64\n" % (version, release)
                + ("runtime_sha256=%s\n" % runtime_sha if runtime_sha else ""))
    shutil.copy(FAKE_INSTALL, os.path.join(d, "share/teslalinux/tools/pios/install.sh"))
    return d


def make_release(tag, version, published="2026-12-01T10:00:00Z", corrupt=None, draft=False, prerelease=False, notes=None,
                 features=None, runtime_sha=None, with_payload=False):
    """A release on the fake GitHub: its API entry and its files (features: its installer's
    installer_features=, e.g. "prepare,payload,hotswitch")."""
    top = "teslalinux-dist-%s" % version
    tarball = top + "-arm64.tar.xz"
    payload_tarball = "teslalinux-payload-%s-arm64.tar.xz" % version
    manifest = ("format=1\nversion=%s\nrelease=%s\narch=arm64\ntarball=%s\n" % (version, tag, tarball)
                + ("payload_tarball=%s\n" % payload_tarball if with_payload else "")
                + ("runtime_sha256=%s\n" % runtime_sha if runtime_sha else "")
                + ("installer_features=%s\n" % features if features else "")).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as t:
        for name, data, mode in ((top + "/MANIFEST", manifest, 0o644),
                                 (top + "/share/teslalinux/tools/pios/install.sh", FAKE_INSTALL_BYTES, 0o755),
                                 (top + "/bin/payload", os.urandom(40000), 0o755)):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), mode
            t.addfile(ti, io.BytesIO(data))
    files = {tarball: buf.getvalue(), "MANIFEST": manifest, "install.sh": FAKE_INSTALL_BYTES}
    sum_order = [tarball]
    if with_payload:
        pbuf = io.BytesIO()
        with tarfile.open(fileobj=pbuf, mode="w:xz") as t:
            for name, data, mode in ((top + "/MANIFEST", manifest, 0o644),
                                     (top + "/share/teslalinux/tools/pios/install.sh", FAKE_INSTALL_BYTES, 0o755)):
                ti = tarfile.TarInfo(name)
                ti.size, ti.mode = len(data), mode
                t.addfile(ti, io.BytesIO(data))
        files[payload_tarball] = pbuf.getvalue()
        sum_order.append(payload_tarball)
    sum_order.extend(["MANIFEST", "install.sh"])
    sums = "".join("%s  %s\n" % (sha(files[n]), n) for n in sum_order).encode()
    files["SHA256SUMS"] = sums
    if corrupt:
        files[corrupt] = files[corrupt][:-10] + b"0123456789"
    for n, data in files.items():
        SRV_FILES["/owner/tl/releases/download/%s/%s" % (tag, n)] = data
    rel = {"tag_name": tag, "draft": draft, "prerelease": prerelease, "published_at": published,
           "body": notes if notes is not None else "Short notes.\n\n### A topic\n\n*Its summary.*\n\n- one\n\n## Install\n\ncurl ...",
           "assets": [{"name": n, "size": len(d)} for n, d in files.items()]}
    return rel


def calls_text(path):
    with open(path) as f:
        return f.read()


def calls(name):
    try:
        with open(P(name)) as f:
            return f.read().splitlines()
    except OSError:
        return []


OLD = ("v0.5.0", "20261124-ef02f5ad")
NEW = ("v0.6.0", "20261201-aaaa1111")


class Base(unittest.TestCase):
    def setUp(self):
        for d in ("state", "opt", "backup", "art", "proc"):
            shutil.rmtree(P(d), ignore_errors=True)
        self.boot("boot-1")
        for f in ("install.log", "systemctl.log", "units.down", "app-state.json", "base.apk", "install.state", "reboot-needed"):
            if os.path.exists(P(f)):
                os.unlink(P(f))
        os.makedirs(P("opt"))
        os.makedirs(P("backup"))
        self.old_dist = make_dist_dir(*reversed(OLD))
        os.symlink(self.old_dist, P("opt", "teslalinux"))
        SRV_FILES.clear()
        del SRV_LOG[:]
        SRV_STATE["fail"] = None
        SRV_STATE["releases"] = [make_release(*NEW)]
        NET.update(unmetered=True, idle=True, why="test", unavailable=None, via=None, meteredSetting=False)
        for k in ("FAKE_INSTALL_FAIL", "FAKE_INSTALL_NO_SET", "FAKE_PREPARE_FAIL", "FAKE_REBOOT_NEEDED"):
            os.environ.pop(k, None)
        ru.CHECK_INTERVAL = 86400

    def run_cycle(self, flags=None, auto=True, booting=False):
        os.makedirs(P("state"), exist_ok=True)
        ru.write_json(ru._p("settings.json"), {"autoUpdate": auto})
        st = ru.load_state()
        ru.cycle(st, flags or {}, ru.load_settings(), int(time.time()), booting=booting)
        ru.save_state(st)
        return st

    def prefix_release(self):
        return (sysm.installed() or {}).get("release")

    def app_drew(self, up=None, wall=None):
        """The app started (up seconds after the device; the wall clock said wall) and drew a picture."""
        with open(P("base.apk"), "w") as f:
            f.write("apk")
        with open(P("app-state.json"), "w") as f:
            json.dump({"pid": 4242, "started": wall or time.time(), "firstFrame": (wall or time.time()) + 1}, f)
        os.makedirs(P("proc", "4242"), exist_ok=True)
        ticks = int((sysm.uptime() + 5 if up is None else up) * os.sysconf("SC_CLK_TCK"))
        with open(P("proc", "4242", "stat"), "w") as f:
            f.write("4242 (Thread) (x) S " + "0 " * 18 + "%d 0 0\n" % ticks)

    def boot(self, name):
        """The next start of the device."""
        os.makedirs(P("proc", "sys/kernel/random"), exist_ok=True)
        with open(P("proc", "sys/kernel/random/boot_id"), "w") as f:
            f.write(name + "\n")


class Releases(unittest.TestCase):
    def test_semver_and_choice(self):
        self.assertEqual(gh.semver("v0.10.2"), (0, 10, 2))
        self.assertIsNone(gh.semver("v0.6.0-rc1"))
        self.assertTrue(gh.newer("v0.10.0", "v0.9.9"))
        self.assertFalse(gh.newer("v0.5.0", "v0.5.0"))
        self.assertFalse(gh.newer("v0.4.0", "v0.5.0"))
        rels = [make_release("v0.9.0", "a"), make_release("v0.10.0", "b"), make_release("v0.11.0", "c", draft=True),
                make_release("v0.12.0", "d", prerelease=True), make_release("v1.0.0-rc1", "e")]
        incomplete = make_release("v0.13.0", "f")
        incomplete["assets"] = [a for a in incomplete["assets"] if a["name"] != "SHA256SUMS"]
        self.assertEqual(gh.latest_stable(rels + [incomplete])["tag"], "v0.10.0")

    def test_notes_cut_at_install(self):
        self.assertEqual(gh.release_notes("A\n\n## Install\n\ncurl x"), "A")

    def test_asset_names_checked(self):
        with self.assertRaises(gh.ReleaseError):
            gh.asset_url("owner/tl", "v0.6.0", "../../etc/passwd")
        with self.assertRaises(gh.ReleaseError):
            gh.asset_url("owner/tl", "latest", "MANIFEST")


class Cycle(Base):
    def test_newer_downloads_installs_and_passes_health(self):
        self.app_drew()
        st = self.run_cycle()
        self.assertEqual(self.prefix_release(), "v0.6.0")
        self.assertEqual(st["lastResult"], "restarting")
        self.assertTrue(os.path.exists(ru._p("health.json")))
        self.assertIn("reboot", calls("systemctl.log"))
        self.assertIn("stop teslalinux-atl.service", calls("systemctl.log"))
        inst = [c for c in calls("install.log") if c.startswith("fake-install install")]
        self.assertEqual(len(inst), 1)
        self.assertIn(ru._p("pending", "v0.6.0"), inst[0])  # the downloaded files, nothing fetched again
        self.assertIn("--yes --no-reboot", inst[0])
        self.assertFalse(os.path.exists(ru._p("pending", "v0.6.0")))
        self.assertTrue(os.path.isdir(self.old_dist))  # the previous dist stays
        # the next start: the health check passes
        self.app_drew()
        ru.cmd_health()
        st = ru.load_state()
        self.assertEqual(st["lastResult"], "installed")
        self.assertIsNone(st["health"])
        self.assertFalse(os.path.exists(ru._p("health.json")))
        self.assertEqual(ru.previous_of(st)["release"], "v0.5.0")

    def test_equal_and_older_are_up_to_date(self):
        for rel in (OLD, ("v0.4.0", "20261120-0")):
            SRV_STATE["releases"] = [make_release(*rel)]
            shutil.rmtree(P("state"), ignore_errors=True)
            st = self.run_cycle()
            self.assertEqual(st["lastResult"], "up-to-date", rel)
            self.assertIsNone(st["available"])
            self.assertEqual(self.prefix_release(), "v0.5.0")
        self.assertFalse(calls("install.log"))

    def test_checksum_mismatch_refused(self):
        SRV_STATE["releases"] = [make_release(*NEW, corrupt="teslalinux-dist-%s-arm64.tar.xz" % NEW[1])]
        st = self.run_cycle()
        self.assertEqual(st["lastResult"], "verify-failed")
        self.assertIn("SHA256SUMS", st["lastMessage"])
        self.assertEqual(st["bad"]["v0.6.0"]["kind"], "verify")
        self.assertIsNone(st["pending"])
        self.assertFalse(os.path.exists(ru._p("staging", "v0.6.0")))
        self.assertFalse(calls("install.log"))
        self.assertEqual(self.prefix_release(), "v0.5.0")
        # not downloaded again by the daily cycle; Check now tries again
        n = len(SRV_LOG)
        st = self.run_cycle()
        self.assertEqual(st["lastResult"], "skipped")
        self.assertEqual(len([p for p, _r in SRV_LOG[n:] if "/download/" in p]), 0)
        SRV_STATE["releases"] = [make_release(*NEW)]
        st = self.run_cycle({"check": "1"})
        self.assertEqual(self.prefix_release(), "v0.6.0")

    def test_manifest_of_another_release_refused(self):
        rel = make_release(*NEW)
        # a tarball and MANIFEST of v0.6.0 published under v0.7.0: the sums match, the MANIFEST does not
        for n in ("SHA256SUMS", "MANIFEST", "install.sh", "teslalinux-dist-%s-arm64.tar.xz" % NEW[1]):
            SRV_FILES["/owner/tl/releases/download/v0.7.0/" + n] = SRV_FILES["/owner/tl/releases/download/v0.6.0/" + n]
        rel["tag_name"] = "v0.7.0"
        SRV_STATE["releases"] = [rel]
        st = self.run_cycle()
        self.assertEqual(st["lastResult"], "verify-failed")
        self.assertIn("MANIFEST", st["lastMessage"])

    def test_metered_waits_then_mobile_data_by_hand(self):
        NET["unmetered"] = False
        st = self.run_cycle()
        self.assertEqual(st["lastResult"], "waiting-unmetered")
        self.assertEqual(st["available"]["tag"], "v0.6.0")
        self.assertFalse([p for p, _r in SRV_LOG if "/download/" in p])
        NET["idle"] = False  # the driver taps "Download over mobile data" from the car
        st = self.run_cycle({"metered": "1"})
        self.assertEqual(st["pending"]["tag"], "v0.6.0")
        self.assertEqual(st["lastResult"], "waiting-idle")
        self.assertEqual(self.prefix_release(), "v0.5.0")

    def test_update_over_mobile_data_setting(self):
        NET.update(unmetered=False, meteredSetting=True)
        NET["idle"] = False
        st = self.run_cycle()
        self.assertEqual(st["pending"]["tag"], "v0.6.0", st["lastMessage"])

    def test_download_through_the_uplink_beside_the_route(self):
        seen = []
        real = gh.download_file
        gh.download_file = lambda *a, **kw: (seen.append(kw.get("iface")), real(*a, **dict(kw, iface=None)))[1]
        try:
            NET.update(via="wlan1", idle=False)
            st = self.run_cycle()
        finally:
            gh.download_file = real
        self.assertEqual(st["pending"]["tag"], "v0.6.0", st["lastMessage"])
        self.assertEqual(set(seen), {"wlan1"})

    def test_resumed_download(self):
        rel = SRV_STATE["releases"][0]
        name = rel["assets"][0]["name"]
        os.makedirs(ru._p("staging", "v0.6.0"))
        data = SRV_FILES["/owner/tl/releases/download/v0.6.0/" + name]
        with open(ru._p("staging", "v0.6.0", name + ".part"), "wb") as f:
            f.write(data[:5000])
        NET["idle"] = False
        st = self.run_cycle()
        self.assertEqual(st["pending"]["tag"], "v0.6.0")
        self.assertIn(("/owner/tl/releases/download/v0.6.0/" + name, "bytes=5000-"), SRV_LOG)

    def test_car_connected_or_navigating_waits(self):
        NET.update(idle=False, why="1 station(s) on the hotspot wlan0")
        st = self.run_cycle()
        self.assertEqual(st["lastResult"], "waiting-idle")
        self.assertIn("station", st["lastMessage"])
        self.assertFalse(calls("install.log"))
        # Install now from the car page: installs while connected
        st = self.run_cycle({"install-now": "1"})
        self.assertEqual(self.prefix_release(), "v0.6.0")

    def prepare_calls(self):
        return [c for c in calls("install.log") if c.startswith("fake-install prepare")]

    def test_prepared_while_the_app_runs_then_switched(self):
        SRV_STATE["releases"] = [make_release(*NEW, features="prepare")]
        NET.update(idle=False, why="1 station(s) on the hotspot wlan0")
        st = self.run_cycle()
        # made ready with the app running: no stop, no install, the release waits for the car
        self.assertEqual(len(self.prepare_calls()), 1)
        self.assertIn(ru._p("pending", "v0.6.0"), self.prepare_calls()[0])
        self.assertNotIn("stop teslalinux-atl.service", calls("systemctl.log"))
        self.assertFalse([c for c in calls("install.log") if c.startswith("fake-install install")])
        self.assertTrue(st["pending"]["prepared"])
        self.assertEqual(st["lastResult"], "waiting-idle")
        self.assertIn("prepared", [h["result"] for h in st["history"]])
        # the next run with the car gone: the switch, not prepared again
        NET.update(idle=True, why="test")
        self.run_cycle()
        self.assertEqual(self.prefix_release(), "v0.6.0")
        self.assertEqual(len(self.prepare_calls()), 1)

    def test_a_release_without_prepare_installs_as_before(self):
        NET.update(idle=False, why="busy")
        st = self.run_cycle()
        self.assertFalse(self.prepare_calls())
        self.assertNotIn("prepared", st["pending"])

    def test_a_failed_prepare_falls_back_to_the_full_install(self):
        SRV_STATE["releases"] = [make_release(*NEW, features="prepare")]
        os.environ["FAKE_PREPARE_FAIL"] = "1"
        NET.update(idle=False, why="busy")
        st = self.run_cycle()
        self.assertTrue(st["pending"]["prepareFailed"])
        self.assertEqual(st["lastResult"], "waiting-idle")
        NET.update(idle=True, why="test")
        self.run_cycle()
        self.assertEqual(len(self.prepare_calls()), 1)      # not tried again
        self.assertEqual(self.prefix_release(), "v0.6.0")   # installed the full way

    def test_install_now_prepares_first_and_boot_does_not(self):
        SRV_STATE["releases"] = [make_release(*NEW, features="prepare")]
        self.run_cycle({"download": "1"}, auto=False)
        self.assertFalse(self.prepare_calls())               # automatic updates off: nothing in the background
        self.run_cycle({"install-now": "1"}, auto=False)
        log = [c.split()[1] for c in calls("install.log")]
        self.assertEqual(log, ["prepare", "install"])
        # a release still unprepared at a start is installed there as before
        self.setUp()
        SRV_STATE["releases"] = [make_release(*NEW, features="prepare")]
        self.run_cycle({"download": "1"}, auto=False)
        self.run_cycle(booting=True)
        self.assertFalse(self.prepare_calls())
        self.assertEqual(self.prefix_release(), "v0.6.0")

    def test_art_cache_follows_a_switch(self):
        cache, prep = P("art"), P("prepared")
        old, new = os.path.realpath(self.old_dist), P("opt", "teslalinux.d", NEW[1])
        sysm.PREPARED = prep
        try:
            os.makedirs(os.path.join(cache, "arm64"))
            with open(os.path.join(cache, ".teslalinux"), "w") as f:
                f.write("dist=%s\napp=x\ncompiled=1\n" % old)
            pc = os.path.join(prep, os.path.basename(new), "home", ".cache", "art")
            os.makedirs(os.path.join(pc, "arm64"))
            with open(os.path.join(pc, ".teslalinux"), "w") as f:
                f.write("dist=%s\napp=x\ncompiled=1\n" % new)
            sysm.art_switch(old, new, lambda m: None)
            self.assertIn("dist=" + new, calls_text(os.path.join(cache, ".teslalinux")))
            kept = os.path.join(prep, os.path.basename(old), "home", ".cache", "art", ".teslalinux")
            self.assertIn("dist=" + old, calls_text(kept))
            self.assertFalse(os.path.exists(os.path.join(prep, os.path.basename(new))))
            # and back: the kept one returns
            sysm.art_switch(new, old, lambda m: None)
            self.assertIn("dist=" + old, calls_text(os.path.join(cache, ".teslalinux")))
            # no switch (a rollback of files only): the cache stays
            sysm.art_switch(old, old, lambda m: None)
            self.assertIn("dist=" + old, calls_text(os.path.join(cache, ".teslalinux")))
            # a cache of another dist is not taken for a dist it does not name
            sysm.art_switch(old, P("elsewhere"), lambda m: None)
            self.assertFalse(os.path.exists(cache))
        finally:
            sysm.PREPARED = os.environ.get("RELEASE_UPDATE_PREPARED", "/var/lib/teslalinux/prepared")
            shutil.rmtree(prep, ignore_errors=True)

    def test_payload_only_update_skips_full_tarball(self):
        rt_sha = "a" * 64
        with open(os.path.join(self.old_dist, "MANIFEST"), "a") as f:
            f.write("runtime_sha256=%s\n" % rt_sha)
        SRV_STATE["releases"] = [make_release(*NEW, features="prepare,payload,hotswitch", runtime_sha=rt_sha, with_payload=True)]
        st = self.run_cycle()
        self.assertEqual(self.prefix_release(), "v0.6.0")
        downloaded = [p for p, _r in SRV_LOG if "/download/" in p]
        self.assertTrue(any("teslalinux-payload-" in p for p in downloaded), downloaded)
        self.assertFalse(any("teslalinux-dist-" in p for p in downloaded), downloaded)
        self.assertIn("reboot", calls("systemctl.log"))  # FAKE_REBOOT_NEEDED unset -> safe reboot fallback

    def test_payload_fallback_when_runtime_differs(self):
        with open(os.path.join(self.old_dist, "MANIFEST"), "a") as f:
            f.write("runtime_sha256=%s\n" % ("a" * 64))
        SRV_STATE["releases"] = [make_release(*NEW, features="prepare,payload,hotswitch", runtime_sha="b" * 64, with_payload=True)]
        self.run_cycle()
        self.assertEqual(self.prefix_release(), "v0.6.0")
        downloaded = [p for p, _r in SRV_LOG if "/download/" in p]
        self.assertTrue(any("teslalinux-dist-" in p for p in downloaded), downloaded)
        self.assertFalse(any("teslalinux-payload-" in p for p in downloaded), downloaded)

    def test_hotswitch_skips_reboot_and_restarts_services(self):
        os.environ["FAKE_REBOOT_NEEDED"] = "0"
        SRV_STATE["releases"] = [make_release(*NEW, features="prepare,payload,hotswitch", runtime_sha="a" * 64, with_payload=True)]
        st = self.run_cycle()
        self.assertEqual(self.prefix_release(), "v0.6.0")
        self.assertEqual(st["phase"], "health")
        self.assertEqual(st["lastResult"], "switching")
        sc = calls("systemctl.log")
        self.assertNotIn("reboot", sc)
        self.assertTrue(any(c.startswith("restart tacomp.service teslalinux-api.service teslalinux-atl.service") for c in sc), sc)
        self.assertIn("start --no-block teslalinux-release-update-health.service", sc)
        self.app_drew()
        ru.cmd_health()
        self.assertEqual(ru.load_state()["lastResult"], "installed")

    def test_hotswitch_during_boot_uses_no_block_without_atl(self):
        os.environ["FAKE_REBOOT_NEEDED"] = "0"
        NET["idle"] = False
        SRV_STATE["releases"] = [make_release(*NEW, features="prepare,payload,hotswitch", runtime_sha="a" * 64, with_payload=True)]
        self.run_cycle()  # downloads and waits because car is connected
        self.assertEqual(self.prefix_release(), "v0.5.0")
        # at next boot: installs and hot-switches without a second reboot or deadlocking teslalinux-atl
        self.run_cycle(booting=True)
        self.assertEqual(self.prefix_release(), "v0.6.0")
        sc = calls("systemctl.log")
        self.assertNotIn("reboot", sc)
        restarts = [c for c in sc if c.startswith("restart --no-block ")]
        self.assertEqual(len(restarts), 1, sc)
        self.assertNotIn("teslalinux-atl.service", restarts[0])

    def test_auto_off(self):
        st = self.run_cycle(auto=False)
        self.assertEqual(st["lastResult"], "available")
        self.assertIsNone(st["pending"])
        st = self.run_cycle({"download": "1"}, auto=False)
        self.assertEqual(st["lastResult"], "ready")
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.run_cycle(booting=True, auto=False)  # no install at the start with automatic updates off
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.run_cycle({"install-now": "1"}, auto=False)
        self.assertEqual(self.prefix_release(), "v0.6.0")

    def test_boot_install(self):
        NET["idle"] = False
        self.run_cycle()
        n = len(SRV_LOG)
        st = self.run_cycle(booting=True)
        self.assertEqual(self.prefix_release(), "v0.6.0")
        self.assertEqual(len(SRV_LOG), n)  # no check, no download at the start
        self.assertIn("at the start", st["lastInstall"]["how"])

    def test_github_down_backs_off(self):
        SRV_STATE["fail"] = 503
        st = self.run_cycle()
        self.assertEqual(st["lastResult"], "check-failed")
        self.assertGreater(st["nextTryAt"], time.time())
        n = len(SRV_LOG)
        self.run_cycle()
        self.assertEqual(len(SRV_LOG), n)  # within the backoff: not asked again


class Rollback(Base):
    def test_health_failure_rolls_back_with_the_backup_set(self):
        self.run_cycle()
        self.assertEqual(self.prefix_release(), "v0.6.0")
        with open(P("units.down"), "w") as f:
            f.write("tacomp.service\n")
        ru.cmd_health()
        st = ru.load_state()
        self.assertEqual(st["lastResult"], "rolled-back")
        self.assertIn("tacomp", st["lastMessage"])
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.assertEqual(st["bad"]["v0.6.0"]["kind"], "health")
        self.assertIsNone(st["health"])
        self.assertTrue([c for c in calls("install.log") if c.startswith("fake-install rollback --yes")])
        self.assertTrue([n for n in os.listdir(P("backup")) if n.startswith("rolled-back-")])
        self.assertEqual(calls("systemctl.log").count("reboot"), 2)
        # not installed again automatically, Check now included; "Install anyway" does
        os.unlink(P("units.down"))
        st = self.run_cycle({"check": "1"})
        self.assertEqual(st["lastResult"], "skipped")
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.run_cycle({"download": "1"})
        self.assertEqual(self.prefix_release(), "v0.6.0")

    def test_app_never_draws(self):
        with open(P("base.apk"), "w") as f:
            f.write("apk")
        self.run_cycle()
        ru.cmd_health()
        st = ru.load_state()
        self.assertEqual(st["lastResult"], "rolled-back")
        self.assertIn("picture", st["lastMessage"])
        self.assertEqual(self.prefix_release(), "v0.5.0")

    def test_clock_jump_during_the_check_is_no_failure(self):
        # the network time moves the clock 9 hours ahead between the app's start and its first picture
        self.run_cycle()
        self.boot("boot-2")
        with open(P("base.apk"), "w") as f:
            f.write("apk")
        wall, polls, real = [time.time() - 9 * 3600], [], ru.time

        class Clock:
            def __getattr__(self, n):
                return getattr(real, n)

            def time(self):
                return wall[0]

            def sleep(_self, s):
                polls.append(s)
                if len(polls) == 1:
                    wall[0] += 9 * 3600
                if len(polls) == 3:
                    self.app_drew(up=real.clock_gettime(real.CLOCK_MONOTONIC) - 1, wall=real.time() - 9 * 3600)
                real.sleep(0.01)
        ru.time = Clock()
        self.addCleanup(setattr, ru, "time", real)
        ru.cmd_health()
        st = ru.load_state()
        self.assertEqual(st["lastResult"], "installed", st["lastMessage"])
        self.assertEqual(self.prefix_release(), "v0.6.0")
        self.assertEqual(st["bad"], {})

    def test_the_old_release_drawing_does_not_pass_a_hot_switch(self):
        self.run_cycle()
        with open(P("base.apk"), "w") as f:
            f.write("apk")
        st = ru.load_state()
        st["health"]["windowUp"] = 500
        ru.save_state(st)
        self.app_drew(up=100)
        self.assertFalse(sysm.app_first_frame(500))
        self.app_drew(up=501)
        self.assertTrue(sysm.app_first_frame(500))
        shutil.rmtree(P("proc", "4242"))  # it stopped since
        self.assertFalse(sysm.app_first_frame(500))

    def test_short_starts_are_no_failure(self):
        # the car cuts the power again and again before the first picture
        self.run_cycle()
        with open(P("base.apk"), "w") as f:
            f.write("apk")

        class Cut(BaseException):
            pass
        real = ru.time

        class Clock:
            def __getattr__(self, n):
                return getattr(real, n)

            def sleep(self, s):
                raise Cut()
        for n in range(8):
            self.boot("boot-%d" % (n + 2))
            ru.time = Clock()
            try:
                with self.assertRaises(Cut):
                    ru.cmd_health()
            finally:
                ru.time = real
        self.assertEqual(ru.load_state()["health"]["shortBoots"], 8)
        self.boot("boot-20")
        self.app_drew()
        ru.cmd_health()
        self.assertEqual(ru.load_state()["lastResult"], "installed")
        self.assertEqual(self.prefix_release(), "v0.6.0")

    def test_too_many_starts_are_a_failure(self):
        self.assertEqual(ru.health_verdict([], False, 0, 0, 2, 3), "wait")
        self.assertTrue(ru.health_verdict([], False, 0, 0, 3, 0).startswith("fail"))
        self.assertTrue(ru.health_verdict([], False, 0, 0, 0, 12).startswith("fail"))
        self.assertEqual(ru.health_verdict([], True, 5, 0, 3, 12), "ok")

    class Cut(BaseException):
        pass

    def cut_install(self, after_switch=True):
        """An install the power cut ended, after (or before) the new release's link was in place."""
        real = sysm.run

        def run(cmd, log, **kw):
            if "install" in cmd and after_switch:
                real(cmd, log, **kw)
            if "install" in cmd:
                raise self.Cut()
            return real(cmd, log, **kw)
        sysm.run = run
        try:
            with self.assertRaises(self.Cut):
                self.run_cycle(booting="pending" in (ru.load_state() or {}) and bool(ru.load_state()["pending"]))
        finally:
            sysm.run = real

    def test_install_cut_short_is_finished_at_the_next_start(self):
        for after_switch in (True, False):
            with self.subTest(after_switch=after_switch):
                self.setUp()
                self.cut_install(after_switch)
                self.assertEqual(self.prefix_release(), "v0.6.0" if after_switch else "v0.5.0")
                st = self.run_cycle()  # a run under the app: waits
                self.assertEqual(st["lastResult"], "install-cut-short")
                self.assertTrue(st["pending"])
                self.boot("boot-2")
                st = self.run_cycle(auto=False, booting=True)  # whatever the settings say
                self.assertEqual(self.prefix_release(), "v0.6.0")
                self.assertEqual(st["health"]["from"], "v0.5.0")
                self.assertFalse(st["health"]["hotswitch"])
                self.assertIsNone(st["pending"])
                # the release before it is still the one to go back to
                with open(P("units.down"), "w") as f:
                    f.write("tacomp.service\n")
                ru.cmd_health()
                self.assertEqual(self.prefix_release(), "v0.5.0")

    def test_install_cut_short_again_and_again_goes_back(self):
        self.cut_install()
        for _ in range(3):
            self.cut_install()
        st = self.run_cycle(booting=True)
        self.assertEqual(st["lastResult"], "install-failed", st["lastMessage"])
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.assertIn("v0.6.0", st["bad"])
        self.assertIsNone(st["pending"])

    def test_going_back_cut_short_is_finished(self):
        self.run_cycle()
        with open(P("units.down"), "w") as f:
            f.write("tacomp.service\n")
        real = sysm.roll_back_to
        for after in (False, True):
            def roll_back_to(*a):
                if after:
                    real(*a)
                raise self.Cut()
            sysm.roll_back_to = roll_back_to
            try:
                with self.assertRaises(self.Cut):
                    ru.cmd_health()
            finally:
                sysm.roll_back_to = real
        self.assertTrue(os.path.exists(ru._p("health.json")))
        ru.cmd_health()
        st = ru.load_state()
        self.assertEqual(st["lastResult"], "rolled-back")
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.assertIn("v0.6.0", st["bad"])
        self.assertIsNone(st["health"])

    def test_rollback_without_a_backup_set(self):
        # an installer run that changed nothing but the link leaves no set: the link alone goes back,
        # and an older set is not rolled back by mistake
        os.makedirs(P("backup", "20261101-000000"))
        with open(P("backup", "20261101-000000", "dist.before"), "w") as f:
            f.write(P("opt", "teslalinux.d", "older") + "\n")
        os.environ["FAKE_INSTALL_NO_SET"] = "1"
        self.run_cycle()
        self.assertEqual(self.prefix_release(), "v0.6.0")
        with open(P("units.down"), "w") as f:
            f.write("nginx.service\n")
        ru.cmd_health()
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.assertTrue(os.path.isdir(P("backup", "20261101-000000")))
        self.assertFalse([c for c in calls("install.log") if c.startswith("fake-install rollback")])

    def test_failed_install_goes_back(self):
        os.environ["FAKE_INSTALL_FAIL"] = "after-switch"
        st = self.run_cycle()
        self.assertEqual(st["lastResult"], "install-failed")
        self.assertIn("exited 1", st["lastMessage"])
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.assertIsNone(st["health"])
        self.assertEqual(st["bad"]["v0.6.0"]["kind"], "install")

    def test_go_back_by_hand(self):
        self.app_drew()
        self.run_cycle()
        self.app_drew()
        ru.cmd_health()
        self.assertEqual(ru.load_state()["lastResult"], "installed")
        st = self.run_cycle({"go-back": "1"})
        self.assertEqual(st["lastResult"], "went-back")
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.assertEqual(st["bad"]["v0.6.0"]["kind"], "went-back")
        st = self.run_cycle({"check": "1"})
        self.assertEqual(self.prefix_release(), "v0.5.0")
        self.assertIsNone(ru.previous_of(st))  # nothing older to go back to now

    def test_go_back_without_previous(self):
        st = self.run_cycle({"go-back": "1"})
        self.assertEqual(st["lastResult"], "rollback-impossible")
        self.assertEqual(self.prefix_release(), "v0.5.0")


class Unavailable(Base):
    def test_reasons(self):
        real = sysm.unavailable_reason_orig
        self.assertIsNone(real())  # a release install (systemd stands in through the fake systemctl)
        os.unlink(P("opt", "teslalinux"))
        os.symlink(make_dist_dir("20261124-local", ""), P("opt", "teslalinux"))
        self.assertIn("built from the source", real())
        os.unlink(P("opt", "teslalinux"))
        self.assertIn("Not installed from a release", real())
        NET["unavailable"] = "the Alpine image"
        st = self.run_cycle()
        self.assertEqual(st["lastResult"], "unavailable")
        self.assertFalse(SRV_LOG)

    def test_repo_from_manifest_or_installer(self):
        os.environ.pop("RELEASE_UPDATE_REPO")
        try:
            self.assertEqual(sysm.release_repo(), "Alexa-RR/teslalinux")
            with open(os.path.join(self.old_dist, "MANIFEST"), "a") as f:
                f.write("release_repo=fork/teslalinux\n")
            self.assertEqual(sysm.release_repo(), "fork/teslalinux")
        finally:
            os.environ["RELEASE_UPDATE_REPO"] = "owner/tl"


class UplinkRule(unittest.TestCase):
    def test_the_app_updaters_rule(self):
        sysm.APPUPDATE = os.path.join(REPO, "tools", "appupdate", "teslalinux-appupdate")
        sysm._appupdate = None
        au = sysm.appupdate()
        try:
            # an LTE stick NetworkManager guesses unmetered (guess-no) is still metered
            au.uplink_metered = lambda: (4, True, "eth1")
            self.assertEqual(REAL_DOWNLOAD_ALLOWED(False)[0], False)
            self.assertEqual(REAL_DOWNLOAD_ALLOWED(True)[0], True)  # "Download over mobile data"
            au.uplink_metered = lambda: (4, False, "wlan1")
            self.assertEqual(REAL_DOWNLOAD_ALLOWED(False)[:1], (True,))
            au.uplink_metered = lambda: (0, False, None)
            self.assertFalse(REAL_DOWNLOAD_ALLOWED(False)[0])  # unknown counts as metered
            # the car's traffic on LTE, the backup Wi-Fi card joined and working beside it: through the card
            au.uplink_metered = lambda: (4, True, "eth1")
            au.side_uplink = lambda exclude=None: "wlan1"
            self.assertEqual(REAL_DOWNLOAD_ALLOWED(False)[0::3], (True, "wlan1"))
            self.assertEqual(REAL_DOWNLOAD_ALLOWED(True)[0::3], (True, "wlan1"))  # unmetered first, also with the setting
            # the setting: the app updater's allowMetered
            with open(P("au-settings.json"), "w") as f:
                json.dump({"allowMetered": True}, f)
            au.SETTINGS_FILE = P("au-settings.json")
            self.assertTrue(REAL_METERED_ALLOWED())
            au.SETTINGS_FILE = P("none.json")
            self.assertFalse(REAL_METERED_ALLOWED())
        finally:
            sysm.APPUPDATE, sysm._appupdate = P("none"), None


class Api(Base):
    def test_state_and_actions(self):
        sys.path.insert(0, os.path.join(REPO, "services", "api"))
        os.environ.update({"TESLALINUX_RELEASE_UPDATE": os.path.join(REPO, "host", "teslalinux-release-update"),
                           "TESLALINUX_RELEASE_UPDATE_DIR": P("state"), "TESLALINUX_APPLY_SUDO": "0",
                           "TESLALINUX_DIST_MANIFEST": P("opt", "teslalinux", "MANIFEST"),
                           "TESLALINUX_BACKUP_ROOT": P("backup")})
        import api
        api.DIST_MANIFEST = P("opt", "teslalinux", "MANIFEST")
        api.RELEASE_UPDATE_DIR = P("state")
        NET["unmetered"] = False
        self.run_cycle()
        s = api.release_update_state()
        self.assertTrue(s["supported"] or "Alpine" in (s["unsupportedReason"] or ""))
        self.assertEqual(s["installed"]["release"], "v0.5.0")
        self.assertEqual(s["available"]["tag"], "v0.6.0")
        self.assertIn("A topic", s["available"]["notes"])
        self.assertNotIn("curl", s["available"]["notes"])
        self.assertEqual(s["lastResult"], "waiting-unmetered")
        self.assertTrue(s["settings"]["autoUpdate"])
        for bad in (None, [], {}, {"action": "rm -rf"}, {"autoUpdate": "yes"}, {"action": "check", "x": 1}):
            self.assertEqual(api.release_update_action(bad)[0], 400, bad)
        self.assertEqual(api.RELEASE_ACTIONS["downloadMetered"], ["download", "--metered"])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(ROOT, ignore_errors=True)
