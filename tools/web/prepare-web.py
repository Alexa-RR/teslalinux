#!/usr/bin/env python3
"""prepare-web.py: stamp static asset URLs with content hashes (?v=<sha256[:10]>) and precompress
compressible assets (.gz) for nginx gzip_static.

Idempotent: running twice on the same web tree produces identical files and preserves unversioned
filenames on disk so direct paths and host/local/check.py continue to work unchanged.

  python3 tools/web/prepare-web.py /path/to/web
"""
import gzip
import hashlib
import os
import posixpath
import re
import sys

ASSET_EXTS = {
    ".js", ".css", ".wasm", ".ttf", ".otf", ".woff2",
    ".png", ".jpg", ".jpeg", ".svg", ".ico", ".json",
}
COMPRESS_EXTS = {".js", ".css", ".wasm", ".ttf", ".otf", ".svg", ".json"}
MIN_COMPRESS_BYTES = 512

CSS_URL_RE = re.compile(r"""url\(\s*(["']?)([^)"']+)\1\s*\)""")
HTML_REF_RE = re.compile(r"""(\b(?:src|href)\s*=\s*)(["'])(\./[^"']+)\2""")


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:10]


def strip_v(url):
    base, sep, query = url.partition("?")
    if not sep:
        return base, ""
    parts = [p for p in query.split("&") if p and not p.startswith("v=")]
    return base, "&".join(parts)


def add_v(url, tag):
    base, rest = strip_v(url)
    return f"{base}?{rest}&v={tag}" if rest else f"{base}?v={tag}"


def resolve_local(web_root, cur_file, raw_url):
    base, _ = strip_v(raw_url)
    if not base or base.startswith(("http://", "https://", "data:", "//", "#")):
        return None
    if base.startswith("/"):
        rel = posixpath.normpath(base.lstrip("/"))
    else:
        cur_dir = os.path.relpath(os.path.dirname(cur_file), web_root).replace(os.sep, "/")
        cur_dir = "" if cur_dir == "." else cur_dir
        rel = posixpath.normpath(posixpath.join(cur_dir, base))
    if rel.startswith("../") or rel == "..":
        return None
    full = os.path.join(web_root, *rel.split("/"))
    if not os.path.isfile(full):
        return None
    if os.path.splitext(full)[1].lower() not in ASSET_EXTS:
        return None
    return full


def stamp_css(web_root, hashes):
    changed = 0
    for root, _dirs, files in os.walk(web_root):
        for name in sorted(files):
            if not name.endswith(".css"):
                continue
            path = os.path.join(root, name)
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()

            def repl(m):
                quote, raw = m.group(1), m.group(2)
                target = resolve_local(web_root, path, raw)
                if not target:
                    return m.group(0)
                tag = hashes.get(target) or file_hash(target)
                hashes[target] = tag
                return f"url({quote}{add_v(raw, tag)}{quote})"

            new_text = CSS_URL_RE.sub(repl, text)
            if new_text != text:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new_text)
                changed += 1
            hashes[path] = file_hash(path)
    return changed


def stamp_html(web_root, hashes):
    changed = 0
    for name in ("index.html", "phone.html"):
        path = os.path.join(web_root, name)
        if not os.path.isfile(path):
            continue
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()

        def repl(m):
            prefix, quote, raw = m.group(1), m.group(2), m.group(3)
            target = resolve_local(web_root, path, raw)
            if not target:
                return m.group(0)
            tag = hashes.get(target) or file_hash(target)
            hashes[target] = tag
            return f"{prefix}{quote}{add_v(raw, tag)}{quote}"

        new_text = HTML_REF_RE.sub(repl, text)
        if new_text != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_text)
            changed += 1
    return changed


def precompress(web_root):
    made = 0
    saved = 0
    for root, _dirs, files in os.walk(web_root):
        for name in sorted(files):
            if name.endswith(".gz"):
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext not in COMPRESS_EXTS:
                continue
            path = os.path.join(root, name)
            st = os.stat(path)
            gz = path + ".gz"
            if st.st_size < MIN_COMPRESS_BYTES:
                if os.path.exists(gz):
                    os.unlink(gz)
                continue
            with open(path, "rb") as f:
                raw = f.read()
            comp = gzip.compress(raw, compresslevel=9, mtime=0)
            if len(comp) + 64 < len(raw):
                with open(gz, "wb") as f:
                    f.write(comp)
                # match source mtime so nginx gzip_static Last-Modified stays consistent
                os.utime(gz, (st.st_atime, st.st_mtime))
                made += 1
                saved += len(raw) - len(comp)
            elif os.path.exists(gz):
                os.unlink(gz)
    return made, saved


def prepare(web_root):
    web_root = os.path.abspath(web_root)
    if not os.path.isdir(web_root):
        raise SystemExit(f"prepare-web: not a directory: {web_root}")
    hashes = {}
    css_n = stamp_css(web_root, hashes)
    html_n = stamp_html(web_root, hashes)
    gz_n, saved = precompress(web_root)
    return {"css_stamped": css_n, "html_stamped": html_n, "gz_files": gz_n, "bytes_saved": saved}


def main(argv):
    if len(argv) != 2:
        raise SystemExit("usage: prepare-web.py WEB_DIR")
    res = prepare(argv[1])
    print("prepare-web: stamped %d html + %d css, precompressed %d files (saved %d KB)"
          % (res["html_stamped"], res["css_stamped"], res["gz_files"], res["bytes_saved"] // 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
