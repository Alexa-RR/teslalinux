#!/usr/bin/env python3
"""Tests for tools/web/prepare-web.py: cache-busting ?v=<hash> and .gz precompression."""
import gzip
import importlib.util
import os
import re
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
WEB_SRC = os.path.join(REPO, "web")

spec = importlib.util.spec_from_file_location("prepare_web", os.path.join(HERE, "prepare-web.py"))
pw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pw)


class PrepareWebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.web = os.path.join(self.tmp.name, "web")
        shutil.copytree(WEB_SRC, self.web)

    def tearDown(self):
        self.tmp.cleanup()

    def test_stamps_html_css_and_precompresses_idempotently(self):
        res1 = pw.prepare(self.web)
        self.assertGreaterEqual(res1["html_stamped"], 2)
        self.assertGreaterEqual(res1["css_stamped"], 3)
        self.assertGreater(res1["gz_files"], 20)
        self.assertGreater(res1["bytes_saved"], 500_000)

        with open(os.path.join(self.web, "index.html"), encoding="utf-8") as f:
            idx = f.read()
        self.assertRegex(idx, r'\./js/core/app\.js\?v=[0-9a-f]{10}')
        self.assertRegex(idx, r'\./css/app\.css\?v=[0-9a-f]{10}')
        self.assertIn("cert-warning.js", idx)

        with open(os.path.join(self.web, "phone.html"), encoding="utf-8") as f:
            phone = f.read()
        self.assertRegex(phone, r'\./js/phone/phone-app\.js\?v=[0-9a-f]{10}')

        with open(os.path.join(self.web, "css", "app.css"), encoding="utf-8") as f:
            app_css = f.read()
        self.assertRegex(app_css, r'Roboto-Regular\.ttf\?v=[0-9a-f]{10}')
        self.assertRegex(app_css, r'MaterialIcons-Regular\.otf\?v=[0-9a-f]{10}')

        # .gz matches original bytes exactly
        with open(os.path.join(self.web, "js", "core", "app.js"), "rb") as f:
            raw_js = f.read()
        with open(os.path.join(self.web, "js", "core", "app.js.gz"), "rb") as f:
            gz_js = f.read()
        self.assertEqual(gzip.decompress(gz_js), raw_js)
        self.assertLess(len(gz_js), len(raw_js))

        # Running a second time is completely idempotent (no duplicate ?v=...&v=...)
        res2 = pw.prepare(self.web)
        self.assertEqual(res2["html_stamped"], 0)
        self.assertEqual(res2["css_stamped"], 0)
        with open(os.path.join(self.web, "index.html"), encoding="utf-8") as f:
            idx2 = f.read()
        self.assertEqual(idx, idx2)
        self.assertNotRegex(idx2, r'\?v=[0-9a-f]+.*v=')

        # Modifying a JS file updates only its hash
        with open(os.path.join(self.web, "js", "core", "app.js"), "a", encoding="utf-8") as f:
            f.write("\n// changed\n")
        res3 = pw.prepare(self.web)
        self.assertEqual(res3["html_stamped"], 1)
        with open(os.path.join(self.web, "index.html"), encoding="utf-8") as f:
            idx3 = f.read()
        m1 = re.search(r'\./js/core/app\.js\?v=([0-9a-f]{10})', idx)
        m3 = re.search(r'\./js/core/app\.js\?v=([0-9a-f]{10})', idx3)
        self.assertNotEqual(m1.group(1), m3.group(1))


if __name__ == "__main__":
    unittest.main(verbosity=1)
