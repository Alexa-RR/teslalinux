#!/usr/bin/env python3
"""teslalinux-appupdate without a network, a Google account or a VM.

    python3 tools/appupdate/test/test_appupdate.py        (needs out/apps/com.waze/: the installed Waze set)

* verification against the real Waze 5.25 set: accepted when it is newer; refused for an equal or lower
  versionCode, a different signer (a copy re-signed here with a throwaway RSA key: a valid APK, just not
  Google's), a modified byte, a missing split, the wrong ABI, a minSdk above ATL's SDK level
* the metered/unmetered download decision, backoff, the daily-check rule, the car-connected parser
* the state machine end to end with a fake tlplay and fake systemctl: dispenser down -> backoff and
  "unavailable since"; a bad versionCode is skipped; metered uplink waits; download -> verify -> pending;
  car connected -> waits; idle -> install-app.sh (real) -> health ok; a failed health check -> rollback to
  <pkg>.old with the data snapshot, the version marked bad; a staged update installs at boot
"""
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import random
import re
import shutil
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
WAZE = os.path.join(REPO, "out", "apps", "com.waze")
TOOLS = os.path.join(REPO, "tools", "apps")
sys.path.insert(0, TOOLS)
import apk_verify  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("appupdate", os.path.join(REPO, "tools", "appupdate", "teslalinux-appupdate"))
_spec = importlib.util.spec_from_loader("appupdate", _loader)
au = importlib.util.module_from_spec(_spec)
_loader.exec_module(au)
au.APPS_TOOLS = TOOLS
au.log = lambda msg: None

WAZE_SET = ["base.apk", "split_config.arm64_v8a.apk", "split_config.en.apk", "split_config.xhdpi.apk"]
SIGNER = "03637f6c5d8f604e6fdb79a6ffbfa578de4e318f8da22fc6106665247f8807d7"
VC = 1030736


# ------------------------------------------------------------------ a throwaway v2 signer (tests only)

def _is_probable_prime(n, rnd):
    if n < 4:
        return n in (2, 3)
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(24):
        x = pow(rnd.randrange(2, n - 1), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def rsa_key(bits=1024, seed=1):
    rnd = random.Random(seed)
    e = 65537
    while True:
        ps = []
        while len(ps) < 2:
            c = rnd.getrandbits(bits // 2) | (1 << (bits // 2 - 1)) | 1
            if _is_probable_prime(c, rnd) and (c - 1) % e:
                ps.append(c)
        n = ps[0] * ps[1]
        if n.bit_length() == bits:
            return n, e, pow(e, -1, (ps[0] - 1) * (ps[1] - 1))


def _der(tag, content):
    n = len(content)
    if n < 128:
        ln = bytes([n])
    else:
        b = n.to_bytes((n.bit_length() + 7) // 8, "big")
        ln = bytes([0x80 | len(b)]) + b
    return bytes([tag]) + ln + content


def _der_int(v):
    b = v.to_bytes(v.bit_length() // 8 + 1, "big")
    return _der(0x02, b)


def test_certificate(n, e):
    seq = lambda *xs: _der(0x30, b"".join(xs))
    null = b"\x05\x00"
    rsa_oid = _der(0x06, bytes.fromhex("2a864886f70d010101"))
    sha256rsa = seq(_der(0x06, bytes.fromhex("2a864886f70d01010b")), null)
    spki = seq(seq(rsa_oid, null), _der(0x03, b"\x00" + seq(_der_int(n), _der_int(e))))
    name = seq(_der(0x31, seq(_der(0x06, bytes.fromhex("550403")), _der(0x0C, b"teslalinux test key"))))
    validity = seq(_der(0x17, b"260101000000Z"), _der(0x17, b"360101000000Z"))
    tbs = seq(_der(0xA0, _der_int(2)), _der_int(1), sha256rsa, name, validity, name, spki)
    return seq(tbs, sha256rsa, _der(0x03, b"\x00" + b"\x01" * 16)), spki


def resign(src, dst, key):
    """Replace src's APK Signing Block with a v2-only one signed by key (RSASSA-PKCS1-v1_5, SHA-256)."""
    n, e, d = key
    lp = lambda b: struct.pack("<I", len(b)) + b
    with open(src, "rb") as f:
        lay = apk_verify.read_layout(f)
        f.seek(0)
        entries = f.read(lay["block_off"])
        f.seek(lay["cd_off"])
        cd = f.read(lay["cd_size"])
        digest = apk_verify.content_digest(f, lay, "sha256")
    cert, spki = test_certificate(n, e)
    signed = lp(lp(struct.pack("<I", 0x0103) + lp(digest))) + lp(lp(cert)) + lp(b"")
    k = (n.bit_length() + 7) // 8
    t = apk_verify.DIGEST_INFO["sha256"] + hashlib.sha256(signed).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    sig = pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")
    signer = lp(signed) + lp(lp(struct.pack("<I", 0x0103) + lp(sig))) + lp(spki)
    value = lp(lp(signer))
    pair = struct.pack("<QI", len(value) + 4, apk_verify.V2_ID) + value
    size = len(pair) + 8 + 16
    block = struct.pack("<Q", size) + pair + struct.pack("<Q", size) + b"APK Sig Block 42"
    eocd = bytearray(lay["eocd"])
    struct.pack_into("<I", eocd, 16, len(entries) + len(block))
    with open(dst, "wb") as f:
        f.write(entries + block + cd + bytes(eocd))


KEY = rsa_key()


def rd(path):
    with open(path) as f:
        return f.read()


def make_set(dst, link=WAZE_SET, drop=(), extra=None):
    os.makedirs(dst)
    for f in link:
        if f not in drop:
            os.symlink(os.path.join(WAZE, f), os.path.join(dst, f))
    for name, maker in (extra or {}).items():
        maker(os.path.join(dst, name))
    return dst


@unittest.skipUnless(os.path.isfile(os.path.join(WAZE, "base.apk")), "needs out/apps/com.waze")
class Verification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="tl-au-verify-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def d(self, name):
        return os.path.join(self.tmp, name)

    def installed(self, vc):
        return {"package": "com.waze", "versionCode": vc, "versionName": "x", "signer": SIGNER}

    def test_newer_set_accepted(self):
        ok, facts = au.verify_candidate(WAZE, self.installed(VC - 1))
        self.assertTrue(ok, facts)
        self.assertEqual(facts["versionCode"], VC)
        self.assertEqual(facts["files"], sorted(WAZE_SET))

    def test_equal_or_lower_refused(self):
        for vc in (VC, VC + 1):
            ok, why = au.verify_candidate(WAZE, self.installed(vc))
            self.assertFalse(ok)
            self.assertIn("not higher", why)

    def test_different_signer_refused(self):
        cand = make_set(self.d("resigned"), drop=("base.apk",), extra={"base.apk": lambda p: resign(os.path.join(WAZE, "base.apk"), p, KEY)})
        # the re-signed base is a valid APK (our verifier accepts it) ...
        scheme, signer = apk_verify.verify(os.path.join(cand, "base.apk"), 32)
        self.assertEqual(scheme, "v2")
        self.assertNotEqual(signer, SIGNER)
        # ... and is refused because its certificate is not the installed app's
        ok, why = au.verify_candidate(cand, self.installed(VC - 1))
        self.assertFalse(ok)
        self.assertIn("signing certificate", why)

    def test_first_install_needs_the_pinned_signer(self):
        # nothing installed: Waze's known signer is the reference
        self.assertEqual(au.FIRST_SIGNER, SIGNER)
        ok, facts = au.verify_candidate(WAZE, None)
        self.assertTrue(ok, facts)
        cand = make_set(self.d("resigned-first"), drop=("base.apk",), extra={"base.apk": lambda p: resign(os.path.join(WAZE, "base.apk"), p, KEY)})
        ok, why = au.verify_candidate(cand, None)
        self.assertFalse(ok)
        self.assertIn("pinned", why)
        saved = au.FIRST_SIGNER
        try:
            au.FIRST_SIGNER = ""
            ok, why = au.verify_candidate(WAZE, None)
            self.assertFalse(ok)
            self.assertIn("no pinned signer", why)
        finally:
            au.FIRST_SIGNER = saved

    def test_one_foreign_split_refused(self):
        cand = make_set(self.d("resigned-split"), drop=("split_config.en.apk",),
                        extra={"split_config.en.apk": lambda p: resign(os.path.join(WAZE, "split_config.en.apk"), p, KEY)})
        ok, why = au.verify_candidate(cand, self.installed(VC - 1))
        self.assertFalse(ok)
        self.assertIn("split_config.en.apk is not com.waze signed by", why)

    def test_modified_byte_refused(self):
        def flip(p):
            shutil.copy(os.path.join(WAZE, "split_config.xhdpi.apk"), p)
            with open(p, "r+b") as f:
                f.seek(4096)
                b = f.read(1)
                f.seek(4096)
                f.write(bytes([b[0] ^ 0x40]))
        cand = make_set(self.d("tampered"), drop=("split_config.xhdpi.apk",), extra={"split_config.xhdpi.apk": flip})
        ok, why = au.verify_candidate(cand, self.installed(VC - 1))
        self.assertFalse(ok)
        self.assertIn("content digest mismatch", why)

    def test_truncated_refused(self):
        def cut(p):
            with open(os.path.join(WAZE, "split_config.en.apk"), "rb") as s, open(p, "wb") as f:
                f.write(s.read(60000))
        cand = make_set(self.d("truncated"), drop=("split_config.en.apk",), extra={"split_config.en.apk": cut})
        ok, why = au.verify_candidate(cand, self.installed(VC - 1))
        self.assertFalse(ok)
        self.assertIn("split_config.en.apk", why)

    def test_missing_split_refused(self):
        for drop, expect in (("split_config.xhdpi.apk", "split_config.xhdpi.apk missing"),
                             ("split_config.en.apk", "split_config.en.apk missing"),
                             ("split_config.arm64_v8a.apk", "no native code for arm64_v8a")):
            cand = make_set(self.d("missing-" + drop), drop=(drop,))
            ok, why = au.verify_candidate(cand, self.installed(VC - 1))
            self.assertFalse(ok, drop)
            self.assertIn(expect, why)

    def test_wrong_abi_refused(self):
        ok, why = au.verify_candidate(WAZE, self.installed(VC - 1), abi="x86_64")
        self.assertFalse(ok)
        self.assertIn("no native code for x86_64", why)

    def test_split_named_wrongly_refused(self):
        cand = make_set(self.d("misnamed"), drop=("split_config.arm64_v8a.apk",),
                        extra={"split_config.arm64_v8a.apk": lambda p: os.symlink(os.path.join(WAZE, "split_config.en.apk"), p)})
        ok, why = au.verify_candidate(cand, self.installed(VC - 1))
        self.assertFalse(ok)
        self.assertIn("manifest says split 'config.en'", why)

    def test_min_sdk_above_atl_refused(self):
        ok, why = au.verify_candidate(WAZE, self.installed(VC - 1), sdk=31)
        self.assertFalse(ok)
        self.assertIn("minSdk 32", why)

    def test_no_density_split_refused(self):
        # no density split at all is refused; a nearer one than ours is taken (density_order), as with
        # APKPure's xxhdpi-only Waze 5.26 (the live test in docs/APP-UPDATES.md)
        cand = make_set(self.d("nodensity"), drop=("split_config.xhdpi.apk",))
        ok, facts = au.verify_candidate(cand, self.installed(VC - 1))
        self.assertFalse(ok)
        self.assertIn("no other density split", facts)
        ok, facts = au.verify_candidate(WAZE, self.installed(VC - 1), density="xxhdpi")
        self.assertTrue(ok, facts)  # xxhdpi wanted, only xhdpi there: the nearest lower one is taken
        self.assertEqual(facts["density"], "xhdpi")

    def test_language_split_rules(self):
        cand = make_set(self.d("no-lang"), drop=("split_config.en.apk",))
        # Play offered no split for the language: base.apk's strings are used, the set is fine
        ok, why = au.verify_candidate(cand, self.installed(VC - 1), lang_required=False)
        self.assertTrue(ok, why)
        # a language Play does offer must be there
        ok, why = au.verify_candidate(WAZE, self.installed(VC - 1), lang="he")
        self.assertFalse(ok)
        self.assertIn("split_config.he.apk missing", why)
        self.assertEqual(au.lang_splits("he"), ["he", "iw"])

    def test_other_package_refused(self):
        inst = self.installed(VC - 1)
        inst["package"] = "com.example"
        ok, why = au.verify_candidate(WAZE, inst)
        self.assertFalse(ok)
        self.assertIn("not the installed com.example", why)


class Decisions(unittest.TestCase):
    def test_metered(self):
        # NMMetered: 0 unknown, 1 yes, 2 no, 3 guess-yes (LTE modem), 4 guess-no (Wi-Fi, Ethernet)
        self.assertEqual([au.download_allowed(m, False)[0] for m in (0, 1, 2, 3, 4, None)], [False, False, True, False, True, False])
        self.assertTrue(all(au.download_allowed(m, True)[0] for m in (0, 1, 2, 3, 4, None)))
        self.assertIn("waiting for Wi-Fi", au.download_allowed(3, False)[1])
        # a cellular uplink (an LTE stick NetworkManager sees as Ethernet: guess-no) is metered unless "no" is set
        self.assertEqual([au.download_allowed(m, False, True)[0] for m in (0, 1, 2, 3, 4, None)], [False, False, True, False, False, False])
        self.assertIn("cellular", au.download_allowed(4, False, True)[1])
        self.assertTrue(au.download_allowed(4, True, True)[0])

    def test_default_route_iface(self):
        hdr = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
        row = lambda i, dest, gw, flags, metric, mask: "%s\t%s\t%s\t%s\t0\t0\t%d\t%s\t0\t0\t0\n" % (i, dest, gw, flags, metric, mask)
        text = hdr + row("eth1", "00000000", "0108A8C0", "0003", 100, "00000000") \
            + row("wlan1", "00000000", "0101A8C0", "0003", 600, "00000000") \
            + row("eth1", "0008A8C0", "00000000", "0001", 100, "00FFFFFF") \
            + row("usb0", "00000000", "0101A8C0", "0003", 5, "00000000")
        self.assertEqual(au.default_route_iface(text), "usb0")  # teslalinux-uplink's metric-5 route wins
        self.assertEqual(au.default_route_iface(hdr + row("eth1", "00000000", "01", "0002", 1, "00000000")), None)  # not RTF_UP
        self.assertEqual(au.default_route_iface(hdr), None)

    def test_busctl_value(self):
        self.assertEqual(au.busctl_value("u 4\n"), 4)
        self.assertEqual(au.busctl_value('s "cdc_ether"\n'), "cdc_ether")
        self.assertEqual(au.busctl_value('o "/org/freedesktop/NetworkManager/Devices/3"\n'), "/org/freedesktop/NetworkManager/Devices/3")
        self.assertEqual(au.busctl_value(None), None)
        self.assertEqual(au.busctl_value(""), None)

    def test_cellular(self):
        self.assertTrue(au.is_cellular("eth1", 1, "cdc_ether"))      # HiLink stick: NetworkManager's Ethernet device
        self.assertTrue(au.is_cellular("usb0", None, "rndis_host"))
        self.assertTrue(au.is_cellular("eth2", 1, "huawei_cdc_ncm"))
        self.assertTrue(au.is_cellular("wwan0", 8, "qmi_wwan"))      # ModemManager modem
        self.assertTrue(au.is_cellular("cdc-wdm0", 8, None))
        self.assertTrue(au.is_cellular("ppp0", None, None))
        self.assertFalse(au.is_cellular("eth0", 1, "bcmgenet"))      # the Pi's own Ethernet
        self.assertFalse(au.is_cellular("wlan1", 2, "brcmfmac"))
        self.assertFalse(au.is_cellular(None, None, None))

    def test_uplink_metered(self):
        saved = {k: getattr(au, k) for k in ("default_route_iface", "nm_device", "nm_metered", "sysfs_driver")}
        try:
            au.nm_metered = lambda: 1
            au.default_route_iface = lambda: "eth1"
            au.nm_device = lambda iface: {"type": 1, "metered": 4, "driver": "cdc_ether"}
            au.sysfs_driver = lambda iface: "bcmgenet"
            self.assertEqual(au.uplink_metered(), (4, True, "eth1"))    # the route's device, NetworkManager's driver
            au.nm_device = lambda iface: None                           # no NetworkManager device: global state, sysfs driver
            au.sysfs_driver = lambda iface: "cdc_ncm"
            self.assertEqual(au.uplink_metered(), (1, True, "eth1"))
            au.sysfs_driver = lambda iface: "bcmgenet"
            au.nm_device = lambda iface: {"type": 1, "metered": None, "driver": None}
            self.assertEqual(au.uplink_metered(), (1, False, "eth1"))
            au.default_route_iface = lambda: None
            self.assertEqual(au.uplink_metered(), (1, False, None))
        finally:
            for k, v in saved.items():
                setattr(au, k, v)

    def test_sysfs_driver(self):
        d = tempfile.mkdtemp()
        saved = au.SYSFS_NET
        try:
            os.makedirs(os.path.join(d, "drivers", "cdc_ether"))
            os.makedirs(os.path.join(d, "net", "eth1", "device"))
            os.symlink(os.path.join(d, "drivers", "cdc_ether"), os.path.join(d, "net", "eth1", "device", "driver"))
            os.makedirs(os.path.join(d, "net", "lo"))
            au.SYSFS_NET = os.path.join(d, "net")
            self.assertEqual(au.sysfs_driver("eth1"), "cdc_ether")
            self.assertEqual(au.sysfs_driver("lo"), None)
        finally:
            au.SYSFS_NET = saved
            shutil.rmtree(d)

    def test_backoff(self):
        mid = lambda: 0.5
        self.assertEqual(au.backoff_delay(0, mid), 0)
        self.assertEqual(au.backoff_delay(1, mid), au.BACKOFF_BASE)
        self.assertEqual(au.backoff_delay(2, mid), 2 * au.BACKOFF_BASE)
        self.assertEqual(au.backoff_delay(30, mid), au.BACKOFF_MAX)
        lo, hi = au.backoff_delay(3, lambda: 0.0), au.backoff_delay(3, lambda: 0.999)
        self.assertTrue(0.79 * 4 * au.BACKOFF_BASE <= lo < hi <= 1.2 * 4 * au.BACKOFF_BASE)

    def test_check_due(self):
        st, now = au.new_state(), 10 ** 9
        self.assertTrue(au.check_due(st, now, False))  # never checked
        st["lastCheckOk"] = now - 3600
        self.assertFalse(au.check_due(st, now, False))
        self.assertTrue(au.check_due(st, now, True))
        st["lastCheckOk"] = now - 2 * 86400
        self.assertTrue(au.check_due(st, now, False))
        st.update(failures=2, nextTryAt=now + 60, lastCheckOk=now - 3600)
        self.assertFalse(au.check_due(st, now, False))  # backing off
        self.assertTrue(au.check_due(st, now + 61, False))  # retry due

    def test_established_ports(self):
        tcp = ("  sl  local_address rem_address   st tx_queue rx_queue\n"
               "   0: 0100007F:2383 0100007F:D2F0 01 00000000:00000000\n"  # 127.0.0.1:9091 ESTABLISHED
               "   1: 00000000:270F 00000000:0000 0A 00000000:00000000\n")  # :9999 LISTEN
        tcp6 = ("  sl  local_address rem_address st\n"
                "   0: 00000000000000000000000001000000:01BB 0000000000000000FFFF00000A0A0A02:C350 01 0\n")
        self.assertEqual(au.established_local_ports([tcp, tcp6]), {9091, 443})

    def test_dispenser_url_rule(self):
        for u in ("", "https://auroraoss.com/api/auth", "https://my.dispenser.example:8443/v1/auth"):
            self.assertTrue(au.valid_dispenser_url(u), u)
        for u in ("http://auroraoss.com/api/auth", "https://a b/", "https://user:pw@x.org/", "file:///etc/passwd", "https://x/\"y"):
            self.assertFalse(au.valid_dispenser_url(u), u)

    def test_device_locale(self):
        saved = au.LOCALE_ENV
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as f:
                f.write("# x\nTESLALINUX_LOCALE=he_IL\nTESLALINUX_TIMEZONE=Asia/Jerusalem\n")
            au.LOCALE_ENV = f.name
            self.assertEqual(au.device_locale(), "he_IL")
            au.LOCALE_ENV = f.name + ".missing"
            self.assertEqual(au.device_locale(), "en_US")
        finally:
            au.LOCALE_ENV = saved
            os.unlink(f.name)

    def test_density_order(self):
        self.assertEqual(au.density_order("xhdpi"), ["xhdpi", "xxhdpi", "xxxhdpi", "hdpi", "mdpi", "ldpi"])
        self.assertEqual(au.density_order("hdpi")[:3], ["hdpi", "xhdpi", "xxhdpi"])

    def test_health_verdict(self):
        self.assertEqual(au.health_verdict(True, 5, 0, 900, 3), "ok")
        self.assertEqual(au.health_verdict(False, 5, 0, 900, 3), "wait")
        self.assertTrue(au.health_verdict(False, 901, 0, 900, 3).startswith("fail: no MainScreenVisible"))
        self.assertTrue(au.health_verdict(False, 30, 3, 900, 3).startswith("fail: the app crashed 3 times"))
        # waiting for the driver the marker does not come: running for a while without a crash is enough
        self.assertEqual(au.health_verdict(False, 60, 0, 900, 3, waiting=True), "wait")
        self.assertEqual(au.health_verdict(False, 130, 0, 900, 3, waiting=True), "ok")
        self.assertEqual(au.health_verdict(False, 130, 1, 900, 3, waiting=True), "wait")
        self.assertTrue(au.health_verdict(False, 130, 3, 900, 3, waiting=True).startswith("fail"))

    def test_marker_is_dated_by_the_time_since_boot(self):
        # the journal's wall clock times are off by hours on a board without a battery clock
        line = '{"__REALTIME_TIMESTAMP":"1","__MONOTONIC_TIMESTAMP":"41000000","MESSAGE":[72,0]}'
        self.assertTrue(au.logged_after(line, 40))
        self.assertFalse(au.logged_after(line, 42))
        self.assertFalse(au.logged_after("", 0))
        self.assertFalse(au.logged_after("-- No entries --\n[]", 0))

    def test_health_marker_follows_the_interface(self):
        # Car mode runs the app headless: no MainScreenVisible, its map screen reaching ATL's car host
        env = tempfile.NamedTemporaryFile("w", suffix=".env", delete=False)
        self.addCleanup(os.unlink, env.name)
        orig = au.INTERFACE_ENV
        au.INTERFACE_ENV = env.name
        self.addCleanup(setattr, au, "INTERFACE_ENV", orig)
        env.write("# teslalinux app interface\nTESLALINUX_APP_INTERFACE=car\nTESLALINUX_MAP_COLOURS=graphite\n")
        env.close()
        pattern, name = au.health_marker()
        self.assertEqual(name, "its car map screen")
        line = ('I/ATLCarHost( 9794): [1/2] template: TemplateWrapper{currentTaskStep=0, id="4b53", '
                'template=MapWithContentTemplate{actionStrip=ActionStrip{actions=[')
        self.assertIsNotNone(re.search(pattern, line))
        self.assertIsNone(re.search(pattern, 'I/ATLCarHost( 9794): template: TemplateWrapper{template=MessageTemplate{'))
        self.assertTrue(au.health_verdict(False, 901, 0, 900, 3, marker_name=name).startswith("fail: no its car map"))
        with open(env.name, "w") as f:
            f.write("TESLALINUX_APP_INTERFACE=phone\n")
        self.assertEqual(au.health_marker(), ("MainScreenVisible", "MainScreenVisible"))
        os.unlink(env.name)
        open(env.name, "w").close()
        self.assertEqual(au.health_marker()[1], "MainScreenVisible")


FAKE_TLPLAY = r'''#!/usr/bin/env python3
import json, os, shutil, sys
mode = json.load(open(os.environ["FAKE_TLPLAY_MODE"]))
args = sys.argv[1:]
with open(os.environ["FAKE_TLPLAY_LOG"], "a") as f:
    f.write(" ".join(args) + "\n")
def out(o, code=0):
    print(json.dumps(o)); sys.exit(code)
if mode.get("dispenserDown"):
    out({"ok": False, "error": "dispenser", "message": "https://auroraoss.com/api/auth answered HTTP 503", "exitCode": 10}, 10)
cmd = [a for a in args if not a.startswith("--")]
if "details" in args:
    out({"ok": True, "package": "com.waze", "versionCode": mode["latest"], "versionName": "v%d" % mode["latest"]})
if "download" in args:
    dst = args[args.index("--out") + 1]
    for f in os.listdir(mode["source"]):
        if f.endswith(".apk"):
            shutil.copy(os.path.join(mode["source"], f), os.path.join(dst, f))
    out({"ok": True, "totalBytes": 190000000, "files": []})
out({"ok": False, "error": "usage", "message": "?"}, 2)
'''


@unittest.skipUnless(os.path.isfile(os.path.join(WAZE, "base.apk")), "needs out/apps/com.waze")
class StateMachine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tl-au-sm-")
        t = lambda *p: os.path.join(self.tmp, *p)
        self.t = t
        os.makedirs(t("apps"))
        os.makedirs(t("data"))
        with open(t("tlplay"), "w") as f:
            f.write(FAKE_TLPLAY)
        os.chmod(t("tlplay"), 0o755)
        with open(t("appctl"), "w") as f:
            f.write('#!/bin/sh\necho "$1" >> "%s"\n' % t("appctl.log"))
        os.chmod(t("appctl"), 0o755)
        au.LANG = "en"
        os.environ.update(FAKE_TLPLAY_MODE=t("mode.json"), FAKE_TLPLAY_LOG=t("tlplay.log"), APPUPDATE_FAKE_APPCTL=t("appctl"),
                          APPUPDATE_IDLE_RECHECK="0")
        self.saved = {k: getattr(au, k) for k in ("APPS_DIR", "STATE_DIR", "SETTINGS_FILE", "AUTH_FILE", "TLPLAY", "APP_DATA_DIR",
                                                   "ART_CACHE", "HEALTH_ENV", "APP_USER", "uplink_metered", "car_state", "marker_logged",
                                                   "unit_restarts", "boot_id", "uptime", "HEALTH_TIMEOUT", "swap_dirs")}
        au.APPS_DIR, au.STATE_DIR, au.SETTINGS_FILE = t("apps"), t("state"), t("settings.json")
        au.AUTH_FILE, au.TLPLAY, au.APP_DATA_DIR = t("play", "auth.json"), t("tlplay"), t("data", "waze")
        au.ART_CACHE, au.HEALTH_ENV, au.APP_USER = t("art"), t("run", "health.env"), ""
        self.metered = 4
        self.cellular = False
        self.connected = False
        self.marker = True
        au.uplink_metered = lambda: (self.metered, self.cellular, "test0")
        au.car_state = lambda: (self.connected, "test")
        au.marker_logged = lambda since, pattern=None: self.question if pattern else self.marker
        self.question = False
        au.unit_restarts = lambda: 0
        au.boot_id = lambda: self.boot
        self.boot = "boot-1"
        self.mode(latest=VC)
        # "installed": the real set (symlinks; install-app.sh parses it) labelled as an older versionCode
        # in installed.json, which is what the updater reads
        self.fake_install(t("apps", "com.waze"), VC - 100, "5.24")
        os.makedirs(t("art", "arm64"))
        open(t("art", "arm64", "apps@com.waze@base.apk@classes.dex"), "w").close()
        os.makedirs(au.APP_DATA_DIR)
        with open(os.path.join(au.APP_DATA_DIR, "db"), "w") as f:
            f.write("old-data")

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(au, k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def mode(self, **kw):
        m = {"latest": VC, "source": WAZE}
        m.update(kw)
        with open(self.t("mode.json"), "w") as f:
            json.dump(m, f)

    def fake_install(self, d, vc, vn):
        make_set(d)
        with open(os.path.join(d, "installed.json"), "w") as f:
            json.dump({"package": "com.waze", "versionCode": vc, "versionName": vn, "signer": SIGNER}, f)

    def state(self):
        return au.load_state()

    def calls(self, name):
        try:
            with open(self.t(name)) as f:
                return f.read().split("\n")[:-1]
        except OSError:
            return []

    def test_dispenser_down_backs_off_and_reports(self):
        self.mode(dispenserDown=True)
        au.cmd_run(False)
        st = self.state()
        self.assertEqual(st["lastResult"], "dispenser-unavailable")
        self.assertIsNotNone(st["serverUnavailableSince"])
        self.assertEqual(st["failures"], 1)
        self.assertGreater(st["nextTryAt"], st["lastCheck"])
        since = st["serverUnavailableSince"]
        au.cmd_run(False)  # inside the backoff: Play is not asked again
        self.assertEqual(len(self.calls("tlplay.log")), 1)
        au.cmd_run(True)  # "Check now" ignores the backoff; "unavailable since" keeps its first time
        st = self.state()
        self.assertEqual((st["failures"], st["serverUnavailableSince"]), (2, since))
        self.mode(latest=VC - 100)
        au.cmd_run(True)
        st = self.state()
        self.assertEqual((st["lastResult"], st["failures"], st["serverUnavailableSince"]), ("up-to-date", 0, None))
        self.assertEqual(self.calls("appctl.log"), [])  # the app was never touched

    def test_metered_waits_then_downloads_verifies_and_waits_for_idle(self):
        self.metered = 3  # LTE: guess-yes
        self.connected = True
        au.cmd_run(False)
        st = self.state()
        self.assertEqual(st["lastResult"], "waiting-unmetered")
        self.assertEqual(st["wanted"]["versionCode"], VC)
        self.assertFalse(any("download" in c for c in self.calls("tlplay.log")))
        self.metered = 4  # Wi-Fi came up (the NM hook kicks a run)
        au.cmd_run(False)
        st = self.state()
        self.assertEqual(st["pending"]["versionCode"], VC, st["lastMessage"])
        self.assertEqual(st["lastResult"], "waiting-idle")
        self.assertTrue(os.path.isfile(self.t("state", "pending", "base.apk")))
        self.assertEqual(len([c for c in self.calls("tlplay.log") if c.startswith("--source apkpure") and "details" in c]), 1)
        dl = [c for c in self.calls("tlplay.log") if "download" in c][0]
        for s in ("config.arm64_v8a", "config.xhdpi", "config.en"):
            self.assertIn("--split " + s, dl)
        self.assertEqual(self.calls("appctl.log"), [])  # car connected: nothing installed

    def test_lte_stick_guessed_unmetered_waits(self):
        self.metered, self.cellular = 4, True  # a HiLink stick: NetworkManager's Ethernet device, guess-no
        self.connected = True
        au.cmd_run(False)
        st = self.state()
        self.assertEqual(st["lastResult"], "waiting-unmetered")
        self.assertIn("cellular", st["lastMessage"])
        self.assertFalse(any("download" in c for c in self.calls("tlplay.log")))
        self.metered = 2  # the connection set unmetered explicitly (nmcli connection modify ... connection.metered no)
        au.cmd_run(False)
        self.assertEqual(self.state()["pending"]["versionCode"], VC, self.state()["lastMessage"])

    def test_downloads_through_the_wifi_beside_lte(self):
        # the car's traffic stays on LTE (teslalinux-uplink prefers it); the backup Wi-Fi card joined a network
        self.metered, self.cellular = 3, True
        self.connected = True
        real = au.side_uplink
        au.side_uplink = lambda exclude=None: "wlan1"
        try:
            au.cmd_run(False)
        finally:
            au.side_uplink = real
        self.assertEqual(self.state()["pending"]["versionCode"], VC, self.state()["lastMessage"])
        dl = [c for c in self.calls("tlplay.log") if "download" in c][0]
        self.assertIn("--interface wlan1", dl)

    def test_side_uplink(self):
        saved = {k: getattr(au, k) for k in ("UPLINK_STATE", "nm_device", "sysfs_driver")}
        try:
            au.UPLINK_STATE = self.t("uplink.json")
            self.assertIsNone(au.side_uplink("eth1"))  # no teslalinux-uplink state
            cands = [{"iface": "eth1", "kind": "ethernet", "ok": True},    # the route itself (an LTE stick)
                     {"iface": "wlan2", "kind": "wifi", "ok": False},      # joined, no internet
                     {"iface": "usb0", "kind": "phone", "ok": True},       # tethering is mobile data
                     {"iface": "wlan1", "kind": "wifi", "ok": True}]
            with open(au.UPLINK_STATE, "w") as f:
                json.dump({"candidates": cands}, f)
            au.sysfs_driver = lambda iface: "brcmfmac"
            au.nm_device = lambda iface: {"type": 2, "metered": 4, "driver": "brcmfmac"}
            self.assertEqual(au.side_uplink("eth1"), "wlan1")
            au.nm_device = lambda iface: {"type": 2, "metered": 3, "driver": "brcmfmac"}  # a hotspot NetworkManager calls metered
            self.assertIsNone(au.side_uplink("eth1"))
        finally:
            for k, v in saved.items():
                setattr(au, k, v)

    def test_allow_over_lte_setting(self):
        self.metered = 3
        self.connected = True
        with open(au.SETTINGS_FILE, "w") as f:
            json.dump({"allowMetered": True}, f)
        au.cmd_run(False)
        self.assertEqual(self.state()["pending"]["versionCode"], VC)

    def test_auto_update_off(self):
        with open(au.SETTINGS_FILE, "w") as f:
            json.dump({"autoUpdate": False}, f)
        au.cmd_run(False)
        self.assertEqual(self.state()["lastResult"], "disabled")
        self.assertEqual(self.calls("tlplay.log"), [])

    def test_verify_failure_marks_bad_and_never_downloads_again(self):
        bad = os.path.join(self.tmp, "badset")
        make_set(bad, drop=("split_config.xhdpi.apk",))
        self.mode(source=bad)
        au.cmd_run(False)
        st = self.state()
        self.assertEqual(st["lastResult"], "verify-failed")
        self.assertIn(str(VC), st["bad"])
        self.assertIn("split_config.xhdpi.apk missing", st["bad"][str(VC)]["reason"])
        self.assertFalse(os.path.exists(self.t("state", "staging", str(VC))))
        au.cmd_run(True)
        self.assertEqual(self.state()["lastResult"], "skipping-bad")
        self.assertEqual(len([c for c in self.calls("tlplay.log") if "download" in c]), 1)

    def test_idle_install_health_ok(self):
        au.cmd_run(False)
        st = self.state()
        self.assertEqual(st["lastResult"], "updated", st["lastMessage"])
        self.assertEqual(st["installed"]["versionCode"], VC)
        self.assertIsNone(st["health"])
        self.assertIsNone(st["pending"])
        self.assertEqual(self.calls("appctl.log"), ["stop", "start"])
        inst = os.path.join(au.APPS_DIR, "com.waze")
        self.assertEqual(sorted(f for f in os.listdir(inst) if f.endswith(".apk")), sorted(WAZE_SET))
        self.assertEqual(json.loads(rd(os.path.join(inst + ".old", "installed.json")))["versionCode"], VC - 100)
        self.assertEqual(os.listdir(self.t("art", "arm64")), [])  # stale AOT code removed
        self.assertFalse(os.path.exists(au.HEALTH_ENV))
        self.assertFalse(os.path.exists(self.t("state", "data-before")))
        self.assertIn("Waze 5.25.0.1 is running", st["notices"][-1]["text"])

    def test_health_failure_rolls_back_with_data(self):
        self.marker = False
        au.HEALTH_TIMEOUT, saved_timeout = 0, au.HEALTH_TIMEOUT
        try:
            # the new version would have migrated the data: the snapshot must bring the old one back
            orig_install = au.install_pending

            def install_and_migrate(st, now):
                orig_install(st, now)
                with open(os.path.join(au.APP_DATA_DIR, "db"), "w") as f:
                    f.write("migrated-by-new-version")
            au.install_pending = install_and_migrate
            au.cmd_run(False)
        finally:
            au.HEALTH_TIMEOUT = saved_timeout
            au.install_pending = orig_install
        st = self.state()
        self.assertEqual(st["lastResult"], "rolled-back", st["lastMessage"])
        self.assertEqual(st["installed"]["versionCode"], VC - 100)
        self.assertIn(str(VC), st["bad"])
        self.assertIn("no MainScreenVisible", st["bad"][str(VC)]["reason"])
        self.assertEqual(rd(os.path.join(au.APP_DATA_DIR, "db")), "old-data")
        self.assertFalse(os.path.exists(os.path.join(au.APPS_DIR, "com.waze.old")))
        self.assertEqual(self.calls("appctl.log"), ["stop", "start", "stop", "start"])
        self.assertIn("failed its health check", st["notices"][-1]["text"])
        # the same version is never tried again; a newer one is
        au.cmd_run(True)
        self.assertEqual(self.state()["lastResult"], "skipping-bad")

    def test_boot_install_then_health_service(self):
        self.connected = True
        au.cmd_run(False)
        self.assertEqual(self.state()["lastResult"], "waiting-idle")
        au.cmd_boot()  # before teslalinux-atl.service
        st = self.state()
        self.assertEqual(st["lastResult"], "installed")
        self.assertEqual(st["health"]["versionCode"], VC)
        self.assertTrue(os.path.isfile(self.t("state", "health.json")))  # the health unit's condition
        with open(au.HEALTH_ENV) as f:
            self.assertIn("ANDROID_LOG_TAGS=*:d", f.read())
        self.assertEqual(self.calls("appctl.log"), [])  # at boot the app is not running yet
        au.cmd_health()  # after teslalinux-atl.service
        st = self.state()
        self.assertEqual(st["lastResult"], "updated")
        self.assertFalse(os.path.exists(self.t("state", "health.json")))

    def boot_installed(self):
        """a staged update installed at a start, its health check still to come"""
        self.connected = True
        au.cmd_run(False)
        au.cmd_boot()
        self.assertEqual(self.state()["health"]["versionCode"], VC)

    def login(self, entries=1, data=None):
        prefs = os.path.join(data or au.APP_DATA_DIR, au.LOGIN_PREFS)
        os.makedirs(os.path.dirname(prefs), exist_ok=True)
        with open(prefs, "w") as f:
            f.write("<map>\n" + "".join('    <string name="%s">x</string>\n' % n for n in
                    ["__androidx_security_crypto_encrypted_prefs_key_keyset__",
                     "__androidx_security_crypto_encrypted_prefs_value_keyset__"] + ["e%d" % i for i in range(entries)]) + "</map>\n")

    def test_clock_jump_during_the_check_is_no_failure(self):
        # the network time moves the clock 9 hours ahead 12 s into the check, before the map is up
        self.boot_installed()
        up, wall, polls = [30.0], [1000.0], []
        au.uptime = lambda: up[0]
        real_time = au.time

        class Clock:
            def __getattr__(self, n):
                return getattr(real_time, n)

            def time(self):
                return wall[0]

            def sleep(self, s):
                up[0] += s
                wall[0] += s + (9 * 3600 if len(polls) == 2 else 0)
        au.time = Clock()
        self.addCleanup(setattr, au, "time", real_time)

        def marker(since, pattern=None):
            polls.append(since)
            return len(polls) > 6
        au.marker_logged = marker
        au.cmd_health()
        st = self.state()
        self.assertEqual(st["lastResult"], "updated", st["lastMessage"])
        self.assertEqual(st["installed"]["versionCode"], VC)
        self.assertEqual(st["bad"], {})

    def test_signed_out_app_is_no_failure(self):
        self.login(entries=0)
        self.marker = False
        self.boot_installed()
        self.assertFalse(self.state()["health"]["signedIn"])
        up = [10.0]
        au.uptime = lambda: up.__setitem__(0, up[0] + 65) or up[0]
        saved, au.time.sleep = au.time.sleep, lambda s: None
        self.addCleanup(setattr, au.time, "sleep", saved)
        au.cmd_health()
        self.assertEqual(self.state()["lastResult"], "updated", self.state()["lastMessage"])
        self.assertIn("waiting for the driver", self.state()["lastMessage"])

    def test_versions_refused_by_the_old_check_get_another_chance(self):
        os.makedirs(self.t("state"), exist_ok=True)
        with open(self.t("state", "state.json"), "w") as f:
            json.dump({"bad": {"1": {"at": 1, "reason": "no its car map screen within 900 s"},
                               "2": {"at": 1, "reason": "no MainScreenVisible within 900 s", "uptime": True},
                               "3": {"at": 1, "reason": "the app crashed 3 times without reaching MainScreenVisible"},
                               "4": {"at": 1, "reason": "verification: signer"}}}, f)
        self.assertEqual(sorted(self.state()["bad"]), ["2", "3", "4"])

    def test_a_question_on_the_car_screen_is_no_failure(self):
        # "Start a new drive?" with nobody in the car to answer it
        self.login()
        self.marker, self.question = False, True
        self.assertIsNotNone(re.search(au.CAR_ANY_TEMPLATE, "I/ATLCarHost( 9794): [1/2] template: TemplateWrapper{template=MessageTemplate{title=Start"))
        for interface, result in (("phone", "rolled-back"), ("car", "updated")):
            with self.subTest(interface):
                self.tearDown()
                self.setUp()
                self.login()
                self.marker, self.question = False, True
                saved_i, au.app_interface = au.app_interface, lambda: interface
                self.addCleanup(setattr, au, "app_interface", saved_i)
                self.boot_installed()
                up = [10.0]
                au.uptime = lambda: up.__setitem__(0, up[0] + 65) or up[0]
                saved, au.time.sleep = au.time.sleep, lambda s: None
                try:
                    au.cmd_health()
                finally:
                    au.time.sleep = saved
                self.assertEqual(self.state()["lastResult"], result, self.state()["lastMessage"])

    def test_signed_in_reads_the_backup_first(self):
        self.login(entries=2)
        self.assertTrue(au.signed_in())
        os.rename(os.path.join(au.APP_DATA_DIR, au.LOGIN_PREFS), os.path.join(au.APP_DATA_DIR, au.LOGIN_PREFS + ".bak"))
        self.assertTrue(au.signed_in())
        self.login(entries=0)
        self.assertTrue(au.signed_in())
        os.unlink(os.path.join(au.APP_DATA_DIR, au.LOGIN_PREFS + ".bak"))
        self.assertFalse(au.signed_in())

    def test_unfinished_snapshot_never_replaces_the_data(self):
        self.boot_installed()
        self.assertTrue(au.snapshot_info(self.t("state", "data-before")))
        os.unlink(self.t("state", "data-before", au.SNAPSHOT_MARK))  # the power went while it was copied
        with open(os.path.join(au.APP_DATA_DIR, "db"), "w") as f:
            f.write("current")
        self.marker, au.HEALTH_TIMEOUT = False, 0
        au.cmd_health()
        self.assertEqual(self.state()["lastResult"], "rolled-back")
        self.assertEqual(rd(os.path.join(au.APP_DATA_DIR, "db")), "current")

    def test_rollback_cut_short_anywhere_is_finished(self):
        # the power goes at every step in turn: the next start's health unit finishes the rollback
        class Cut(BaseException):
            pass
        steps = ("rename", "unlink", "sync")
        for n in range(1, 40):
            with self.subTest(step=n):
                self.tearDown()
                self.setUp()
                self.login()
                self.boot_installed()
                with open(os.path.join(au.APP_DATA_DIR, "db"), "w") as f:
                    f.write("migrated")
                self.marker, au.HEALTH_TIMEOUT = False, 0
                count, inside = [0], [False]
                saved = [(os, k, getattr(os, k)) for k in steps] + [(shutil, "rmtree", shutil.rmtree), (au, "swap_dirs", au.swap_dirs)]

                def one_step(real, counts=lambda *a: True):
                    # what a step does inside is the step's (swap_dirs is one call on the device, renameat2)
                    def f(*a, **kw):
                        if inside[0] or not counts(*a):
                            return real(*a, **kw)
                        count[0] += 1
                        if count[0] == n:
                            raise Cut()
                        inside[0] = True
                        try:
                            return real(*a, **kw)
                        finally:
                            inside[0] = False
                    return f
                for mod, k, real in saved:
                    setattr(mod, k, one_step(real, os.path.isdir if k == "rmtree" else lambda *a: True))
                cut = False
                try:
                    au.cmd_health()
                except Cut:
                    cut = True
                finally:
                    for mod, k, real in saved:
                        setattr(mod, k, real)
                self.assertTrue(au.installed_info(), "an app is installed at every moment")
                self.assertTrue(os.path.isfile(os.path.join(au.APP_DATA_DIR, "db")), "the data are there at every moment")
                self.assertTrue(au.signed_in())
                self.boot = "boot-2"
                au.cmd_health()
                st = self.state()
                self.assertEqual(st["installed"]["versionCode"], VC - 100)
                self.assertEqual(rd(os.path.join(au.APP_DATA_DIR, "db")), "old-data")
                self.assertIn(str(VC), st["bad"])
                self.assertIsNone(st["health"])
                self.assertEqual(os.listdir(os.path.dirname(au.APP_DATA_DIR)), ["waze"])
                self.assertFalse(os.path.exists(os.path.join(au.APP_DATA_DIR, au.SNAPSHOT_MARK)))
            if not cut:
                self.assertGreater(n, 8)
                return
        self.fail("the rollback never ran to its end")

    def test_install_cut_short_keeps_the_previous_version(self):
        # the power goes while the new version is compiled, after it took the old one's place
        self.connected = True
        au.cmd_run(False)

        class Cut(BaseException):
            pass

        def compile_app():
            raise Cut()
        saved, au.compile_app = au.compile_app, compile_app
        self.addCleanup(setattr, au, "compile_app", saved)
        with self.assertRaises(Cut):
            au.cmd_boot()
        self.assertEqual(self.state()["installing"]["previous"]["versionCode"], VC - 100)
        au.compile_app = lambda: False
        au.cmd_boot()
        st = self.state()
        self.assertEqual(st["health"]["previousVersionCode"], VC - 100)
        self.assertIsNone(st["installing"])
        self.assertEqual(au.installed_info(os.path.join(au.APPS_DIR, "com.waze.old"))["versionCode"], VC - 100)
        self.assertEqual(rd(self.t("state", "data-before", "db")), "old-data")

    def test_manual_rollback(self):
        au.cmd_run(False)
        self.assertEqual(au.cmd_rollback(), 0)
        st = self.state()
        self.assertEqual(st["installed"]["versionCode"], VC - 100)
        self.assertIn(str(VC), st["bad"])
        self.assertEqual(au.cmd_rollback(), 1)  # no .old left: refused, said so
        self.assertEqual(self.state()["lastResult"], "rollback-impossible")

    def test_play_source_needs_the_advanced_switch(self):
        with open(au.SETTINGS_FILE, "w") as f:
            json.dump({"source": "play"}, f)
        au.cmd_run(True)
        self.assertEqual(self.state()["lastResult"], "manual-only")
        self.assertEqual(self.calls("tlplay.log"), [])  # Play is never contacted while it is off
        with open(au.SETTINGS_FILE, "w") as f:
            json.dump({"source": "play", "playEnabled": True, "dispenserUrl": "https://d.example/auth"}, f)
        au.cmd_run(True)
        c = self.calls("tlplay.log")[0]
        self.assertTrue(c.startswith("--source play --auth-file"), c)
        self.assertIn("--dispenser https://d.example/auth", c)

    def relabel(self, vc, vn):
        """the installed set as another versionCode (installed.json is what the updater reads)"""
        with open(self.t("apps", "com.waze", "installed.json"), "w") as f:
            json.dump({"package": "com.waze", "versionCode": vc, "versionName": vn, "signer": SIGNER}, f)

    def pin(self, *args):
        import io
        import contextlib
        with contextlib.redirect_stdout(io.StringIO()):
            return au.cmd_pin(list(args))

    def test_pin_downloads_the_pinned_version_not_the_latest(self):
        self.mode(latest=VC + 50)  # the source's latest is newer than the pin
        self.assertEqual(self.pin(str(VC), "5.25.0.1"), 0)
        s = au.load_settings()
        self.assertEqual((s["pinVersionCode"], s["pinVersionName"]), (VC, "5.25.0.1"))
        self.connected = True
        au.cmd_run(False)
        st = self.state()
        self.assertEqual(st["pending"]["versionCode"], VC, st["lastMessage"])
        self.assertEqual(st["latest"]["versionCode"], VC + 50)
        dl = [c for c in self.calls("tlplay.log") if "download" in c]
        self.assertEqual(len(dl), 1)
        self.assertIn("--version-code %d " % VC, dl[0])

    def test_pin_reached_stops_further_updates(self):
        self.relabel(VC, "5.25.0.1")
        self.mode(latest=VC + 50)
        self.pin(str(VC), "5.25.0.1")
        au.cmd_run(True)
        st = self.state()
        self.assertEqual(st["lastResult"], "up-to-date", st["lastMessage"])
        self.assertIn("as pinned (the latest is v%d)" % (VC + 50), st["lastMessage"])
        self.assertFalse(any("download" in c for c in self.calls("tlplay.log")))
        self.pin("latest")  # unpinned: the latest is wanted again
        self.assertEqual(au.load_settings()["pinVersionCode"], 0)
        self.connected = True
        au.cmd_run(True)
        self.assertEqual(self.state()["wanted"], None)
        self.assertTrue(any("--version-code %d " % (VC + 50) in c for c in self.calls("tlplay.log")))

    def test_pin_older_than_installed_never_downgrades(self):
        self.relabel(VC + 10, "5.26")
        self.mode(latest=VC + 50)
        self.pin(str(VC))
        au.cmd_run(True)
        st = self.state()
        self.assertEqual(st["lastResult"], "pinned-older", st["lastMessage"])
        self.assertIsNone(st["wanted"])
        self.assertFalse(any("download" in c for c in self.calls("tlplay.log")))

    def test_pin_drops_a_newer_download_but_not_an_upload(self):
        self.connected = True
        au.cmd_run(False)  # VC downloaded and waiting for the car to leave
        self.assertEqual(self.state()["pending"]["versionCode"], VC)
        self.pin(str(VC - 50))
        au.cmd_run(True)
        st = self.state()
        self.assertTrue(any(h["result"] == "pin-dropped" for h in st["history"]))
        # the newer download is gone; the pinned version (older, still above the installed one) took its place
        self.assertEqual(st["pending"]["versionCode"], VC - 50)
        self.assertTrue(any("--version-code %d " % (VC - 50) in c for c in self.calls("tlplay.log")))
        st["pending"] = {"versionCode": VC, "versionName": "5.25.0.1", "source": "upload"}
        au.save_state(st)
        au.cmd_run(True)
        self.assertEqual(self.state()["pending"]["versionCode"], VC)  # the user's own upload stays

    def test_pin_command_validates(self):
        self.assertEqual(self.pin("abc"), 2)
        self.assertEqual(self.pin(str(VC), "bad name;"), 2)
        self.assertEqual(self.pin(), 2)
        with open(au.SETTINGS_FILE, "w") as f:
            json.dump({"pinVersionCode": True, "pinVersionName": "x y"}, f)
        self.assertEqual(au.load_settings()["pinVersionCode"], 0)  # a bool is not a versionCode

    def test_manual_source_never_checks(self):
        with open(au.SETTINGS_FILE, "w") as f:
            json.dump({"source": "manual"}, f)
        au.cmd_run(True)
        self.assertEqual(self.state()["lastResult"], "manual-only")
        self.assertEqual(self.calls("tlplay.log"), [])

    def upload(self, path, name):
        """receive-upload with the file on stdin, as api.py runs it; returns its JSON line."""
        import io
        import contextlib
        saved_stdin = sys.stdin
        with open(path, "rb") as f:
            data = f.read()
        sys.stdin = io.TextIOWrapper(io.BytesIO(data))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                au.cmd_receive_upload(len(data), name)
        finally:
            sys.stdin = saved_stdin
        return json.loads(out.getvalue().strip().splitlines()[-1])

    def bundle(self, name, members):
        import zipfile
        p = self.t(name)
        with zipfile.ZipFile(p, "w", zipfile.ZIP_STORED) as z:
            for arc, src in members:
                if src is None:
                    z.writestr(arc, "{}")
                else:
                    z.write(src, arc)
        return p

    def test_upload_same_version_nothing_to_do(self):
        # out/apps/com.waze as an APKMirror-style .apkm (base.apk + split_config.*.apk + info.json)
        os.unlink(os.path.join(au.APPS_DIR, "com.waze", "installed.json"))  # installed = the real 5.25.0.1
        b = self.bundle("waze.apkm", [(f, os.path.join(WAZE, f)) for f in WAZE_SET] + [("info.json", None)])
        res = self.upload(b, "Waze 5.25.0.1.apkm")
        self.assertEqual(res["state"], "nothing-to-do", res)
        self.assertIn("same version, nothing to do", res["message"])
        self.assertIsNone(self.state()["pending"])
        self.assertEqual(au.upload_status()["state"], "nothing-to-do")
        self.assertFalse(os.path.exists(self.t("state", "upload", "bundle")))  # never kept

    def test_upload_resigned_rejected(self):
        resigned = self.t("resigned-base.apk")
        resign(os.path.join(WAZE, "base.apk"), resigned, KEY)
        b = self.bundle("evil.apkm", [("base.apk", resigned)] + [(f, os.path.join(WAZE, f)) for f in WAZE_SET[1:]])
        res = self.upload(b, "evil.apkm")
        self.assertEqual(res["state"], "rejected", res)
        self.assertIn("signing certificate", res["message"])
        st = self.state()
        self.assertIsNone(st["pending"])
        self.assertEqual(st["bad"], {})  # a refused upload marks no version bad
        self.assertEqual(self.calls("appctl.log"), [])

    def test_upload_newer_xapk_staged_and_installed_when_idle(self):
        # installed.json says 5.24 (VC-100): the real set is "newer"; XAPK naming (<pkg>.apk, config.X.apk)
        members = [("com.waze.apk", os.path.join(WAZE, "base.apk")), ("manifest.json", None), ("icon.png", None)]
        members += [(f[len("split_"):], os.path.join(WAZE, f)) for f in WAZE_SET[1:]]
        res = self.upload(self.bundle("waze.xapk", members), "waze.xapk")
        self.assertEqual(res["state"], "staged", res)
        st = self.state()
        self.assertEqual(st["pending"]["versionCode"], VC)
        self.assertEqual(sorted(os.listdir(self.t("state", "pending"))), sorted(WAZE_SET))
        self.assertEqual(self.calls("appctl.log"), ["kick"])  # the service is started to install when idle
        au.cmd_run(False)  # what the kicked service does: car not connected -> install + health
        self.assertEqual(self.state()["installed"]["versionCode"], VC)
        self.assertEqual(self.state()["lastResult"], "updated")

    def test_upload_bundletool_apks_and_plain_zip(self):
        names = {"base.apk": "splits/base-master.apk", "split_config.arm64_v8a.apk": "splits/base-arm64_v8a.apk",
                 "split_config.xhdpi.apk": "splits/base-xhdpi.apk", "split_config.en.apk": "splits/base-en.apk"}
        members = [(names[f], os.path.join(WAZE, f)) for f in WAZE_SET] + [("toc.pb", None)]
        res = self.upload(self.bundle("waze.apks", members), "waze.apks")
        self.assertEqual(res["state"], "staged", res)
        os.unlink(self.t("state", "upload.json"))
        res = self.upload(self.bundle("junk.zip", [("readme.txt", None)]), "junk.zip")
        self.assertEqual((res["state"], "holds no APK" in res["message"]), ("rejected", True), res)
        res = self.upload(os.path.join(REPO, "tools", "appupdate", "Cargo.toml"), "x.apkm")
        self.assertEqual((res["state"], "not a ZIP" in res["message"]), ("rejected", True), res)

    def test_upload_missing_abi_rejected(self):
        res = self.upload(self.bundle("noabi.apkm", [(f, os.path.join(WAZE, f)) for f in WAZE_SET if "arm64" not in f]), "noabi.apkm")
        self.assertEqual(res["state"], "rejected", res)
        self.assertIn("no native code for arm64_v8a", res["message"])

    def test_upload_size_limit(self):
        import io
        import contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(au.cmd_receive_upload(au.MAX_UPLOAD + 1, "big.apkm"), 1)
        self.assertIn("not within", out.getvalue())

    def test_status_has_no_secrets(self):
        os.makedirs(os.path.dirname(au.AUTH_FILE))
        with open(au.AUTH_FILE, "w") as f:
            json.dump({"email": "x@y", "authToken": "SECRET-TOKEN"}, f)
        au.cmd_run(False)
        s = json.dumps(au.status())
        self.assertNotIn("SECRET-TOKEN", s)
        self.assertTrue(au.status()["authCached"])

    def test_snapshot_data_excludes_disposable_caches(self):
        os.makedirs(au.STATE_DIR, exist_ok=True)
        for rel, body in (("user.db", b"keep"), ("cache/tiles.bin", b"drop" * 100),
                          ("code_cache/jit.bin", b"drop"), ("app_webview/Cache/c", b"drop")):
            p = os.path.join(au.APP_DATA_DIR, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(body)
        snap = au.snapshot_data(VC)
        self.assertIsNotNone(snap)
        self.assertTrue(os.path.isfile(os.path.join(snap, "user.db")))
        self.assertFalse(os.path.exists(os.path.join(snap, "cache")))
        self.assertFalse(os.path.exists(os.path.join(snap, "code_cache")))
        self.assertFalse(os.path.exists(os.path.join(snap, "app_webview", "Cache")))

    def test_snapshot_data_keeps_no_backup_and_works_without_rsync(self):
        os.makedirs(au.STATE_DIR, exist_ok=True)
        for rel, body in (("user.db", b"keep"), ("no_backup/androidx.work.workdb", b"keep"),
                          ("cache/tiles.bin", b"drop"), ("app_webview/Cache/c", b"drop"),
                          ("app_webview/Local Storage/x", b"keep")):
            p = os.path.join(au.APP_DATA_DIR, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(body)
        os.symlink("user.db", os.path.join(au.APP_DATA_DIR, "link"))
        os.chmod(os.path.join(au.APP_DATA_DIR, "user.db"), 0o600)
        orig_which = au.shutil.which
        au.shutil.which = lambda name, *a, **k: None if name == "rsync" else orig_which(name, *a, **k)
        try:
            snap = au.snapshot_data(VC)
        finally:
            au.shutil.which = orig_which
        self.assertTrue(os.path.isfile(os.path.join(snap, "no_backup", "androidx.work.workdb")))
        self.assertTrue(os.path.isfile(os.path.join(snap, "app_webview", "Local Storage", "x")))
        self.assertFalse(os.path.exists(os.path.join(snap, "cache")))
        self.assertFalse(os.path.exists(os.path.join(snap, "app_webview", "Cache")))
        self.assertEqual(os.readlink(os.path.join(snap, "link")), "user.db")
        self.assertEqual(os.stat(os.path.join(snap, "user.db")).st_mode & 0o777, 0o600)

    def _fake_precompiler(self, body):
        fake_pre = self.t("fake-precompile.sh")
        with open(fake_pre, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(fake_pre, 0o755)
        return fake_pre

    def _with_env(self, **env):
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)

        def restore():
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(restore)

    def test_background_precompile_not_adopted_after_runtime_change(self):
        # compiled against one boot image; the runtime update swaps ART's cache before the install:
        # the precompiled code is not used, the install compiles instead
        os.makedirs(os.path.join(au.ART_CACHE, "arm64"), exist_ok=True)
        # the boot image under the name ART gives it in its cache
        name = "opt@teslalinux@lib@art@..@java@dex@art@oat@boot.art"
        boot = os.path.join(au.ART_CACHE, "arm64", name)
        with open(boot, "wb") as f:
            f.write(b"boot-image-A")
        # the "compiled code" names the boot image it was made against
        fake_pre = self._fake_precompiler('cat "$PRECOMPILE_ART_DIR/arm64/%s" > "$PRECOMPILE_ART_DIR/arm64/base.odex"\n' % name)
        self._with_env(APPUPDATE_PRECOMPILE_CMD=fake_pre, APPUPDATE_OVERRIDE_DIR=self.t("overrides"))
        sync_called = []
        orig_compile = au.compile_app
        au.compile_app = lambda: sync_called.append(True) or True
        self.addCleanup(setattr, au, "compile_app", orig_compile)
        self.connected = True
        au.cmd_run(True)
        self.assertTrue(au.precompiled_ready(VC))
        with open(boot, "wb") as f:
            f.write(b"boot-image-B, another dist")
        self.assertFalse(au.precompiled_ready(VC))
        # at idle it is compiled again for the boot image now in place, never adopted from A
        self.connected = False
        au.cmd_run(False)
        self.assertEqual(self.state()["installed"]["versionCode"], VC)
        self.assertEqual(sync_called, [])
        with open(os.path.join(au.ART_CACHE, "arm64", "base.odex"), "rb") as f:
            self.assertEqual(f.read(), b"boot-image-B, another dist")

    def test_background_precompile_missing_file_not_ready(self):
        os.makedirs(os.path.join(au.ART_CACHE, "arm64"), exist_ok=True)
        fake_pre = self._fake_precompiler('mkdir -p "$PRECOMPILE_ART_DIR/arm64"\n'
                                          'printf "oat" > "$PRECOMPILE_ART_DIR/arm64/base.odex"\n'
                                          'printf "vdex" > "$PRECOMPILE_ART_DIR/arm64/base.vdex"\n')
        self._with_env(APPUPDATE_PRECOMPILE_CMD=fake_pre, APPUPDATE_OVERRIDE_DIR=self.t("overrides"))
        self.connected = True
        au.cmd_run(True)
        self.assertTrue(au.precompiled_ready(VC))
        # a power cut while adopting moved one file out already
        os.unlink(os.path.join(au.STATE_DIR, "pending-precompile", "art", "arm64", "base.odex"))
        self.assertFalse(au.precompiled_ready(VC))

    def test_failed_background_precompile_not_retried(self):
        os.makedirs(os.path.join(au.ART_CACHE, "arm64"), exist_ok=True)
        runs = self.t("precompile-runs")
        fake_pre = self._fake_precompiler('echo run >> "%s"\nexit 3\n' % runs)
        self._with_env(APPUPDATE_PRECOMPILE_CMD=fake_pre, APPUPDATE_OVERRIDE_DIR=self.t("overrides"))
        self.connected = True
        au.cmd_run(True)
        au.cmd_run(True)
        with open(runs) as f:
            self.assertEqual(f.read().split(), ["run"])
        self.assertFalse(au.precompiled_ready(VC))

    def test_background_precompile_adopted_skips_sync_compile(self):
        # Stage a newer version, precompile it while Waze stays running, then verify install_pending
        # adopts the precompiled ART + override files without running compile_app().
        ov_dir = self.t("overrides")
        os.makedirs(ov_dir, exist_ok=True)
        os.makedirs(os.path.join(au.ART_CACHE, "arm64"), exist_ok=True)
        with open(os.path.join(au.ART_CACHE, "arm64", "boot.art"), "wb") as f:
            f.write(b"boot-image")
        with open(os.path.join(au.ART_CACHE, "arm64", "base.odex"), "wb") as f:
            f.write(b"old-oat")
        fake_pre = self.t("fake-precompile.sh")
        with open(fake_pre, "w") as f:
            f.write('#!/bin/sh\nset -e\n'
                    'test -f "$PRECOMPILE_APP_DIR/base.apk"\n'
                    'test -f "$PRECOMPILE_APP_DIR/installed.json"\n'
                    'test -f "$PRECOMPILE_ART_DIR/arm64/boot.art"\n'
                    'printf "new-oat" > "$PRECOMPILE_ART_DIR/arm64/base.odex"\n'
                    'printf "new-vdex" > "$PRECOMPILE_ART_DIR/arm64/base.vdex"\n'
                    'printf "speedo" > "$PRECOMPILE_OVERRIDES_DIR/com.waze-${PRECOMPILE_VERSION_CODE}-speedometer.jar"\n')
        os.chmod(fake_pre, 0o755)
        sync_called = []
        orig_compile = au.compile_app
        au.compile_app = lambda: sync_called.append(True) or True
        old_env = {k: os.environ.get(k) for k in ("APPUPDATE_PRECOMPILE_CMD", "APPUPDATE_OVERRIDE_DIR")}
        os.environ["APPUPDATE_PRECOMPILE_CMD"] = fake_pre
        os.environ["APPUPDATE_OVERRIDE_DIR"] = ov_dir
        try:
            self.connected = True  # car connected: download + precompile in background, do not stop app yet
            au.cmd_run(True)
            self.assertEqual(self.calls("appctl.log"), [])
            self.assertTrue(au.precompiled_ready(VC))
            with open(os.path.join(au.ART_CACHE, "arm64", "base.odex"), "rb") as f:
                self.assertEqual(f.read(), b"old-oat")
            # Now car disconnects: swap adopts precompiled ART files and skips synchronous compile_app()
            self.connected = False
            au.cmd_run(False)
            self.assertEqual(sync_called, [])
            self.assertEqual(self.state()["installed"]["versionCode"], VC)
            with open(os.path.join(au.ART_CACHE, "arm64", "base.odex"), "rb") as f:
                self.assertEqual(f.read(), b"new-oat")
            with open(os.path.join(au.ART_CACHE, "arm64", "base.vdex"), "rb") as f:
                self.assertEqual(f.read(), b"new-vdex")
            self.assertTrue(os.path.isfile(os.path.join(ov_dir, "com.waze-%d-speedometer.jar" % VC)))
            self.assertFalse(os.path.exists(os.path.join(au.STATE_DIR, "pending-precompile")))
        finally:
            au.compile_app = orig_compile
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main(verbosity=1)
