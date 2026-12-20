#!/usr/bin/env python3
"""teslalinux: install the MCP SDK's locked wheels into a directory the device's services import from.

  vendor.py DEST [--lock wheels.lock] [--cache DIR] [--no-compile]

DEST (build-dist.sh: $PREFIX/lib/python, which the dist installs as /opt/teslalinux/lib/python) is
emptied and refilled: every wheel in the lock is downloaded (or taken from --cache), checked against
its SHA-256 and unpacked the way an installer lays out purelib/platlib (no console scripts, no
headers). No pip, no compiler: the wheels are the aarch64 CPython 3.13 builds, so this runs on the
Debian build VM, in the release workflow's container, or on a Pi.

Then, when this Python is the lock's target version, the sources are byte-compiled with hash-based
.pyc files (unchecked-hash): the service users cannot write next to /opt files, so without them every
start would compile pydantic again, and hash-based .pyc keep the dist's runtime hash the same between
builds of the same lock (timestamp .pyc would not).

DEST/LOCK is a copy of the lock it was made from; services check nothing else.
"""
import argparse
import compileall
import py_compile
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))


def read_lock(path):
    rows = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            fn, sha, url = line.split()
            rows.append((fn, sha, url))
    return rows


def fetch(fn, sha, url, cache):
    p = os.path.join(cache, fn)
    if os.path.exists(p):
        with open(p, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() == sha:
                return p
    tmp = p + ".part"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as out:
                shutil.copyfileobj(r, out)
            break
        except OSError as e:
            if attempt == 2:
                raise SystemExit(f"vendor: download of {fn} failed: {e}")
    with open(tmp, "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    if got != sha:
        os.unlink(tmp)
        raise SystemExit(f"vendor: {fn}: sha256 {got}, the lock says {sha}")
    os.replace(tmp, p)
    return p


def unpack(whl, dest):
    """A wheel's root goes into dest as is; NAME.data/purelib and platlib too; other .data dirs
    (scripts, headers, data) are not needed by an importing service and are left out."""
    with zipfile.ZipFile(whl) as z:
        for info in z.infolist():
            name = info.filename
            if name.endswith("/"):
                continue
            parts = name.split("/")
            if parts[0].endswith(".data"):
                if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                    continue
                parts = parts[2:]
            if any(p in ("", "..") for p in parts) or name.startswith("/"):
                raise SystemExit(f"vendor: {os.path.basename(whl)}: unsafe path {name}")
            target = os.path.join(dest, *parts)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            mode = (info.external_attr >> 16) & 0o777
            os.chmod(target, 0o755 if mode & 0o111 else 0o644)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dest")
    ap.add_argument("--lock", default=os.path.join(HERE, "wheels.lock"))
    ap.add_argument("--cache", default=None, help="keep downloaded wheels here (default: a temporary directory)")
    ap.add_argument("--no-compile", action="store_true")
    a = ap.parse_args()
    rows = read_lock(a.lock)
    with open(a.lock) as f:
        header = f.readline()
    target = header.split("CPython ")[1].split()[0] if "CPython " in header else None
    cache_ctx = tempfile.TemporaryDirectory() if a.cache is None else None
    cache = a.cache or cache_ctx.name
    os.makedirs(cache, exist_ok=True)
    staging = a.dest.rstrip("/") + ".new"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    for fn, sha, url in rows:
        unpack(fetch(fn, sha, url, cache), staging)
    shutil.copyfile(a.lock, os.path.join(staging, "LOCK"))
    here = "%d.%d" % sys.version_info[:2]
    if not a.no_compile:
        if here == target:
            # ddir: the .pyc files name their sources where they will be (DEST, not the staging
            # directory), for tracebacks, and so the same DEST gives the same bytes every build
            ok = compileall.compile_dir(staging, quiet=1, workers=0, ddir=os.path.abspath(a.dest),
                                        invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
            if not ok:
                raise SystemExit("vendor: byte-compiling failed")
        else:
            print(f"vendor: Python {here} is not the lock's {target}: no .pyc files", file=sys.stderr)
    shutil.rmtree(a.dest, ignore_errors=True)
    os.replace(staging, a.dest)
    if cache_ctx is not None:
        cache_ctx.cleanup()
    print(f"vendor: {len(rows)} wheels -> {a.dest}")


if __name__ == "__main__":
    main()
