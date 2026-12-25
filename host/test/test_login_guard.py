#!/usr/bin/env python3
"""host/teslalinux-login-guard: the sign-in comes back after every way of losing it, and never after a
sign-out in the app.

  python3 host/test/test_login_guard.py
"""
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
loader = importlib.machinery.SourceFileLoader("loginguard", os.path.join(HERE, "..", "teslalinux-login-guard"))
lg = importlib.util.module_from_spec(importlib.util.spec_from_loader("loginguard", loader))
loader.exec_module(lg)
KEY = "AES\nc2VjcmV0LWtleS1vbmU=\nkeySize=256\n"


def prefs(keyset, entries):
    rows = [(k, keyset + str(i)) for i, k in enumerate(lg.KEYSETS)] + [("name-%d" % i, "value-%s" % v) for i, v in enumerate(entries)]
    return "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map>\n%s</map>\n" % "".join(
        '    <string name="%s">%s</string>\n' % r for r in rows)


class Guard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tl-login-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        lg.DATA = os.path.join(self.tmp, "waze")
        lg.KEEP = lg.DATA + "-login"
        lg.COPY, lg.LOG = os.path.join(lg.KEEP, "login.json"), os.path.join(lg.KEEP, "log.txt")
        lg.print = lambda *a, **k: None
        self.file, self.key = os.path.join(lg.DATA, lg.PREFS), os.path.join(lg.DATA, lg.KEY)
        os.makedirs(os.path.dirname(self.file))
        os.makedirs(os.path.dirname(self.key))
        self.put(self.key, KEY)

    def put(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def get(self, path):
        with open(path) as f:
            return f.read()

    def signed_in(self):
        self.put(self.file, prefs("A", "123"))
        lg.main(["start"])

    def test_every_loss_is_put_back(self):
        def gone():
            shutil.rmtree(lg.DATA)
        losses = {
            "the whole data directory": gone,
            "no file": lambda: os.unlink(self.file),
            "empty file": lambda: self.put(self.file, ""),
            "cut file": lambda: self.put(self.file, prefs("A", "123")[:200]),
            "zeros": lambda: self.put(self.file, "\0" * 900),
            "no key": lambda: os.unlink(self.key),
            "empty key": lambda: self.put(self.key, ""),
            "a new key": lambda: self.put(self.key, KEY.replace("c2Vj", "bmV3")),
            "the app started anew": lambda: self.put(self.file, prefs("B", "")),
            "anew with a new key": lambda: (self.put(self.file, prefs("B", "")), self.put(self.key, KEY.replace("c2Vj", "bmV3"))),
            "the entries are gone": lambda: self.put(self.file, prefs("A", "")),
            "an older, empty backup": lambda: self.put(self.file + ".bak", ""),
            "data from before the sign-in": lambda: (self.put(self.file, prefs("A", "")), self.put(self.file + ".bak", prefs("A", ""))),
        }
        for name, lose in losses.items():
            with self.subTest(name):
                os.makedirs(os.path.dirname(self.file), exist_ok=True)
                os.makedirs(os.path.dirname(self.key), exist_ok=True)
                self.put(self.key, KEY)
                self.signed_in()
                lose()
                lg.main(["start"])
                self.assertEqual(self.get(self.file), prefs("A", "123"))
                self.assertEqual(self.get(self.key), KEY)
                self.assertFalse(os.path.exists(self.file + ".bak"))
                self.assertIn("put back", self.get(lg.LOG).splitlines()[-1])

    def test_sign_out_in_the_app_stays(self):
        self.signed_in()
        self.put(self.file, prefs("A", ""))
        lg.main(["changed"])
        lg.main(["start"])
        self.assertEqual(self.get(self.file), prefs("A", ""))
        self.assertFalse(os.path.exists(lg.COPY))

    def test_new_sign_in_is_copied_at_once(self):
        self.put(self.file, prefs("A", ""))
        lg.main(["start"])
        self.assertFalse(os.path.exists(lg.COPY))
        self.put(self.file, prefs("A", "9"))
        lg.main(["changed"])
        self.put(self.file, "")
        lg.main(["start"])
        self.assertEqual(self.get(self.file), prefs("A", "9"))

    def test_another_account_replaces_the_copy(self):
        self.signed_in()
        self.put(self.file, prefs("A", "77"))
        lg.main(["changed"])
        self.put(self.file, prefs("C", "5"))
        lg.main(["changed"])
        os.unlink(self.file)
        lg.main(["start"])
        self.assertEqual(self.get(self.file), prefs("C", "5"))

    def test_a_loss_while_the_app_runs_keeps_the_copy(self):
        self.signed_in()
        self.put(self.file, prefs("B", ""))
        lg.main(["changed"])
        lg.main(["start"])
        self.assertEqual(self.get(self.file), prefs("A", "123"))

    def test_a_damaged_copy_changes_nothing(self):
        self.signed_in()
        self.put(lg.COPY, '{"prefs": ')
        os.unlink(self.file)
        lg.main(["start"])
        self.assertFalse(os.path.exists(self.file))
        self.signed_in()
        self.assertTrue(lg.kept())

    def test_the_copy_is_the_users_alone_and_the_log_has_no_secret(self):
        self.signed_in()
        self.assertEqual(os.stat(lg.COPY).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(lg.KEEP).st_mode & 0o777, 0o700)
        log = self.get(lg.LOG)
        self.assertNotIn("value-", log)
        self.assertNotIn("c2Vj", log)

    def test_first_start_without_any_data(self):
        shutil.rmtree(lg.DATA)
        lg.main(["start"])
        self.assertFalse(os.path.exists(lg.DATA))
        self.assertIn("not signed in", self.get(lg.LOG))


if __name__ == "__main__":
    unittest.main()
