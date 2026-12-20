#!/usr/bin/env python3
"""teslalinux: resolve requirements.in into wheels.lock, the exact wheel files vendor.py installs.

  lock.py [--python 3.13] [--out wheels.lock]

The target is the device's Python: Raspberry Pi OS / Debian trixie arm64, CPython 3.13, glibc. pip
resolves for that platform from any machine (--platform/--python-version, binary wheels only), so
the lock can be made on a laptop. Every wheel is recorded with its PyPI URL and SHA-256; vendor.py
refuses a file whose hash differs.

Left out (EXCLUDE): packages Debian already ships in the runtime package list
(tools/pios/install.sh RUNTIME_PKGS), which the vendored packages then import from the system:
python3-cryptography (with its cffi and pycparser) is 15 MB of the 45 MB.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORMS = ("manylinux_2_39_aarch64", "manylinux_2_28_aarch64", "manylinux_2_17_aarch64", "manylinux2014_aarch64")
EXCLUDE = {"cryptography", "cffi", "pycparser"}


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def pypi_url(name, version, filename):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as r:
        meta = json.load(r)
    for f in meta["urls"]:
        if f["filename"] == filename:
            return f["url"], f["digests"]["sha256"]
    raise SystemExit(f"lock: {filename} is not among PyPI's files for {name} {version}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default="3.13")
    ap.add_argument("--out", default=os.path.join(HERE, "wheels.lock"))
    a = ap.parse_args()
    pyver = a.python.replace(".", "")
    with tempfile.TemporaryDirectory() as d:
        cmd = [sys.executable, "-m", "pip", "download", "-q", "--dest", d, "--only-binary=:all:",
               "--python-version", a.python, "--implementation", "cp", "--abi", f"cp{pyver}"]
        for p in PLATFORMS:
            cmd += ["--platform", p]
        cmd += ["-r", os.path.join(HERE, "requirements.in")]
        subprocess.run(cmd, check=True)
        rows = []
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".whl"):
                raise SystemExit(f"lock: {fn} is not a wheel")
            name, version = fn.split("-")[:2]
            if norm(name) in EXCLUDE:
                continue
            with open(os.path.join(d, fn), "rb") as f:
                sha = hashlib.sha256(f.read()).hexdigest()
            url, pypi_sha = pypi_url(name, version, fn)
            if sha != pypi_sha:
                raise SystemExit(f"lock: {fn}: downloaded sha256 {sha} differs from PyPI's {pypi_sha}")
            rows.append(f"{fn} {sha} {url}")
    with open(a.out, "w") as f:
        f.write(f"# teslalinux: the MCP SDK's wheels for CPython {a.python} on Linux aarch64 (glibc), made by lock.py\n")
        f.write("# from requirements.in; not vendored, from Debian: " + " ".join(sorted(EXCLUDE)) + "\n")
        f.write("# FILENAME SHA256 URL\n")
        for r in rows:
            f.write(r + "\n")
    print(f"lock: {len(rows)} wheels -> {a.out}")


if __name__ == "__main__":
    main()
