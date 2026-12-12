#!/usr/bin/env python3
"""Check an ATL file overlay manifest (host/appstyle/waze-map-graphite.json) against an installed app.

ATL applies the manifest's overlays only for the (versionCode, sha256 of the original) pairs listed
under each entry's "verified" (ATL: src/api-impl-jni/file_overlays.c). This tool shows what ATL will
do with the app as installed, previews the transformed files, adds a checked version to the list, and
writes the manifest the launcher hands ATL, which also covers versions nobody checked.

  mapskin.py check    [--manifest M] [--data-dir D] [--version-code N]
        each overlay: the file's sha256, whether that pair is verified, whether every replacement
        occurs exactly once; exit 0 when all of them would apply
  mapskin.py preview  --out DIR [...]      the transformed files, as ATL would serve them (for diff)
  mapskin.py add      --version-name X [...]   add (versionCode, sha256) of every file whose
        replacements all apply to its entry's "verified" list (after checking the map: docs/MAP-COLOURS.md)
  mapskin.py effective --out FILE [...]    the manifest for this start (the launcher's): the verified
        list, and for the installed versionCode also every original verified for another version (a
        new Waze often keeps its palette files byte for byte) and the file now on disk when every
        replacement occurs in it exactly once. Such a pair is marked "unverified": the colours may
        not be right. An entry whose replacements do not all occur gets nothing: Waze's own colours.

Defaults: the installed manifest (/usr/local/lib/teslalinux/appstyle/) or the repo's, the app's data
folder /var/lib/tesla/android/waze/base.apk_, and the versionCode from the app's installed.json
(tools/apps/install-app.sh). Run it as root or as the app's user (the data folder is theirs).
"""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFESTS = ("/usr/local/lib/teslalinux/appstyle/waze-map-graphite.json",
             os.path.join(HERE, "..", "..", "host", "appstyle", "waze-map-graphite.json"))
DATA_DIR = "/var/lib/tesla/android/waze/base.apk_"
APPS_DIR = "/var/lib/teslalinux/apps"


def load_manifest(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def replacements(manifest, entry):
    """the entry's [FROM, TO] pairs: "replace" names a list of "replacements", or is a list of such
    names (their lists one after the other: a version's palette as an older one's plus what that
    version added; this tool writes it out as one list for ATL, which reads a name or the pairs
    themselves), or is the pairs themselves. None when a name is not there."""
    r = entry.get("replace")
    named = manifest.get("replacements", {})
    if isinstance(r, str):
        return named.get(r)
    if isinstance(r, list) and r and all(isinstance(x, str) for x in r):
        lists = [named.get(x) for x in r]
        return None if any(not isinstance(x, list) for x in lists) else [p for x in lists for p in x]
    return r


def transform(orig, pairs):
    """ATL's rule: every FROM exactly once in the original, all replaced at once, no overlaps.
    Returns (bytes or None, list of problems)."""
    problems, spans = [], []
    for k, (src, dst) in enumerate(pairs):
        s = src.encode()
        count, at, i = 0, -1, orig.find(s)
        while i >= 0:
            count += 1
            at = at if at >= 0 else i
            i = orig.find(s, i + 1)
        if count != 1:
            problems.append("replacement %d %r occurs %d times, not once" % (k + 1, src, count))
        else:
            spans.append((at, at + len(s), dst.encode()))
    if problems:
        return None, problems
    spans.sort()
    out, pos = [], 0
    for a, b, dst in spans:
        if a < pos:
            return None, ["two replacements overlap at byte %d" % a]
        out += [orig[pos:a], dst]
        pos = b
    out.append(orig[pos:])
    return b"".join(out), []


def dumps(v, level=0):
    """JSON as the manifest is written by hand: two-space indent, a list or object of scalars on one
    line when it fits (the replacement pairs, the verified items)"""
    pad, inner = "  " * level, "  " * (level + 1)
    flat = json.dumps(v, ensure_ascii=False)
    scalars = isinstance(v, (list, dict)) and all(not isinstance(x, (list, dict)) for x in (v.values() if isinstance(v, dict) else v))
    if not isinstance(v, (list, dict)) or (scalars and len(flat) + len(inner) <= 140):
        return flat if not isinstance(v, dict) else json.dumps(v, ensure_ascii=False, separators=(", ", ": "))
    if isinstance(v, list):
        return "[]" if not v else "[\n" + ",\n".join(inner + dumps(x, level + 1) for x in v) + "\n" + pad + "]"
    return "{}" if not v else "{\n" + ",\n".join(inner + json.dumps(k) + ": " + dumps(x, level + 1) for k, x in v.items()) + "\n" + pad + "}"


def installed_version(package):
    try:
        with open(os.path.join(APPS_DIR, package, "installed.json")) as f:
            v = json.load(f)
        return int(v["versionCode"]), v.get("versionName")
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def file_path(data_dir, entry):
    p = entry["path"]
    return p if p.startswith("/") else os.path.join(data_dir, p)


def inspect(manifest, data_dir, version_code):
    """one row per overlay: name, path, sha256 (None: missing), verified, problems, transformed bytes"""
    rows = []
    for e in manifest.get("overlays", []):
        path = file_path(data_dir, e)
        try:
            with open(path, "rb") as f:
                orig = f.read()
        except OSError:
            rows.append((e, path, None, False, ["the file is not there (the app unpacks it at its first start)"], None))
            continue
        sha = hashlib.sha256(orig).hexdigest()
        verified = any(v.get("versionCode") == version_code and v.get("sha256", "").lower() == sha for v in e.get("verified", []))
        pairs = replacements(manifest, e)
        if "contents" in e:
            out, problems = e["contents"].encode(), []
        elif not pairs:
            out, problems = None, ["no replacement list"]
        else:
            out, problems = transform(orig, pairs)
        rows.append((e, path, sha, verified, problems, out))
    return rows


def _chosen(manifest, entries, data_dir, version_code):
    """Of ENTRIES (one file's overlays, several when a version changed the file: each with its own
    replacements and verified originals), the one this start uses. ATL takes the first overlay of a
    file that lists the running versionCode and serves the app its own file when that one's sha256
    does not match, so at most one may list it. The first that verifies this version; else the first
    that lists the file on disk as verified for another version; else, of those whose replacements all
    occur once in it, the one with the most (a newer version's list holds the older one's); else, the
    file not unpacked yet, the first."""
    def listed(e, sha=None, same=True):
        return any(isinstance(v, dict) and (v.get("versionCode") == version_code) == same
                   and (sha is None or str(v.get("sha256", "")).lower() == sha) for v in e.get("verified", []))
    for e in entries:
        if listed(e):
            return e
    try:
        with open(file_path(data_dir, entries[0]), "rb") as f:
            orig = f.read()
    except OSError:
        return entries[0]
    sha = hashlib.sha256(orig).hexdigest()
    for e in entries:
        if listed(e, sha, same=False):
            return e
    fits = [e for e in entries if "contents" in e or (replacements(manifest, e) and transform(orig, replacements(manifest, e))[0] is not None)]
    if fits:
        return max(fits, key=lambda e: len(replacements(manifest, e) or ()))
    return entries[0]


def effective(manifest, data_dir, package, version_code, version_name=None):
    """MANIFEST with pairs added for VERSION_CODE (see `effective` above), and every "replace" written
    as ATL reads it; returns (the new manifest, one (entry name, what was added) per file of PACKAGE)"""
    out = json.loads(json.dumps(manifest))
    report = []
    files = {}
    for e in out.get("overlays", []):
        if e.get("package") == package:
            files.setdefault(e["path"], []).append(e)
    chosen = set(id(_chosen(manifest, entries, data_dir, version_code)) for entries in files.values())
    for e in out.get("overlays", []):
        if isinstance(e.get("replace"), list) and e["replace"] and all(isinstance(x, str) for x in e["replace"]):
            r = replacements(manifest, e)
            if r is not None:
                e["replace"] = r
        if e.get("package") != package or id(e) not in chosen:
            continue
        pairs = [v for v in e.get("verified", []) if isinstance(v, dict)]
        have = set(str(v.get("sha256", "")).lower() for v in pairs if v.get("versionCode") == version_code)
        known = []
        for v in pairs:
            sha = str(v.get("sha256", "")).lower()
            if v.get("versionCode") != version_code and sha not in have and sha not in known:
                known.append(sha)
        added = list(known)
        try:
            with open(file_path(data_dir, e), "rb") as f:
                orig = f.read()
        except OSError:
            orig = None
        if orig is not None:
            sha = hashlib.sha256(orig).hexdigest()
            r = replacements(manifest, e)
            if sha not in have and sha not in added and ("contents" in e or (r and transform(orig, r)[0] is not None)):
                added.append(sha)
        for sha in added:
            item = {"versionCode": version_code}
            if version_name:
                item["versionName"] = version_name
            item.update({"sha256": sha, "unverified": True})
            e.setdefault("verified", []).append(item)
        sha = hashlib.sha256(orig).hexdigest() if orig is not None else None
        report.append((e.get("name", e["path"]),
                       "not unpacked yet" if sha is None else "verified" if sha in have else
                       "applied, may not work" if sha in added else
                       "Waze's own colours (the replacements do not all occur once)"))
    return out, report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("check", "preview", "add", "effective"))
    ap.add_argument("--manifest", default=next((m for m in MANIFESTS if os.path.exists(m)), MANIFESTS[-1]))
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--package", default="com.waze")
    ap.add_argument("--version-code", type=int)
    ap.add_argument("--version-name")
    ap.add_argument("--out", help="preview: where to write the transformed files; effective: the manifest to write")
    a = ap.parse_args()

    manifest = load_manifest(a.manifest)
    vc, vn = (a.version_code, a.version_name) if a.version_code else installed_version(a.package)
    vn = a.version_name or vn
    if vc is None:
        sys.exit("mapskin: no versionCode (no %s/%s/installed.json); pass --version-code" % (APPS_DIR, a.package))
    if a.command == "effective":
        if not a.out:
            sys.exit("mapskin: effective needs --out FILE")
        out, report = effective(manifest, a.data_dir, a.package, vc, vn)
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out + ".tmp", "w", encoding="utf-8") as f:
            f.write(dumps(out) + "\n")
        os.replace(a.out + ".tmp", a.out)
        for name, state in report:
            print("mapskin: %s: %s" % (name, state), file=sys.stderr)
        return 0
    manifest["overlays"] = [e for e in manifest.get("overlays", []) if e.get("package") == a.package]
    # a file with several entries (a version that changed it has its own): the one this start uses
    files = {}
    for e in manifest["overlays"]:
        files.setdefault(e["path"], []).append(e)
    used = set(id(_chosen(manifest, entries, a.data_dir, vc)) for entries in files.values())
    rows = [r for r in inspect(manifest, a.data_dir, vc) if id(r[0]) in used]
    print("%s versionCode %d%s, manifest %s" % (a.package, vc, " (%s)" % vn if vn else "", a.manifest))
    ok = True
    for e, path, sha, verified, problems, out in rows:
        state = "VERIFIED" if verified and not problems else ("applies, not verified" if sha and not problems else "does not apply")
        ok = ok and verified and not problems
        print("\n%s\n  %s\n  sha256 %s\n  %s" % (e.get("name", e["path"]), path, sha or "-", state))
        for p in problems:
            print("  - " + p)
        if out is not None and sha:
            print("  %d bytes -> %d bytes" % (len(open(path, "rb").read()), len(out)))

    if a.command == "preview":
        if not a.out:
            sys.exit("mapskin: preview needs --out DIR")
        for e, path, sha, verified, problems, out in rows:
            if out is not None:
                dst = os.path.join(a.out, e["path"].lstrip("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(out)
                print("wrote " + dst)
    elif a.command == "add":
        if not vn:
            sys.exit("mapskin: add needs --version-name (e.g. 5.25.0.1)")
        full = load_manifest(a.manifest)
        # the same entries, in the same order, as manifest["overlays"]
        same = dict(zip((id(e) for e in manifest["overlays"]),
                        [fe for fe in full["overlays"] if fe.get("package") == a.package]))
        added = 0
        for e, path, sha, verified, problems, out in rows:
            if sha is None or problems or verified:
                continue
            same[id(e)].setdefault("verified", []).append({"versionCode": vc, "versionName": vn, "sha256": sha})
            added += 1
        with open(a.manifest + ".tmp", "w", encoding="utf-8") as f:
            f.write(dumps(full) + "\n")
        os.replace(a.manifest + ".tmp", a.manifest)
        print("\nadded %d (versionCode, sha256) pair(s) to %s" % (added, a.manifest))
        return 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
