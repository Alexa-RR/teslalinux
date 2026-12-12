#!/bin/sh
# Install or update an Android app for the ATL runtime from a split-APK bundle (.apkm / .xapk / .apks,
# all plain zips of APKs) or from a directory of APKs.
#
#   install-app.sh <bundle-or-dir> [--apps DIR] [--abi arm64_v8a] [--density xhdpi] [--lang en]
#                  [--allow-downgrade] [--no-restart]
#
# Layout: $APPS/<package>/ holds base.apk plus the split_config.*.apk files this device needs
# (ATL is started with all of them, base first). Keeping the original signed APKs instead of a
# merged, re-signed one preserves the APK Signing Block that Google APIs fingerprint.
#
# Like the Android package manager, an update is only accepted when it is the same package, signed
# with the same certificate (signer SHA-256) and not a lower versionCode. The previous set is kept
# as <package>.old for rollback (`mv`), the switch itself is a rename, so a crash or power loss in
# the middle leaves either the old or the new set complete.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
INFO="$HERE/apk-info.py"
APPS=${APPS_DIR:-/var/lib/teslalinux/apps}
ABI=""; DENSITY=${APP_DENSITY:-xhdpi}; LANG_SPLIT=${APP_LANG:-en}; ALLOW_DOWNGRADE=0; RESTART=1
SRC=""
while [ $# -gt 0 ]; do
  case "$1" in
    --apps) APPS=$2; shift ;;
    --abi) ABI=$2; shift ;;
    --density) DENSITY=$2; shift ;;
    --lang) LANG_SPLIT=$2; shift ;;
    --allow-downgrade) ALLOW_DOWNGRADE=1 ;;
    --no-restart) RESTART=0 ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) SRC=$1 ;;
  esac
  shift
done
[ -n "$SRC" ] || { sed -n 2,16p "$0"; exit 2; }
if [ -z "$ABI" ]; then
  case "$(uname -m)" in aarch64|arm64) ABI=arm64_v8a ;; armv7l|armv8l) ABI=armeabi_v7a ;; x86_64) ABI=x86_64 ;; *) ABI=$(uname -m) ;; esac
fi

log() { printf '[install-app] %s\n' "$*"; }
die() { printf '[install-app] error: %s\n' "$*" >&2; exit 1; }

STAGE=$(mktemp -d "${TMPDIR:-/tmp}/install-app.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT

# 1-4. Inspect splits, native ABIs, package identity, signer, and installed version in one python3
# pass, avoiding double-copying ~190+ MB of APKs or extracting unused splits from bundles.
mkdir -p "$APPS"
NEXT="$APPS/.install-tmp.$$"
rm -rf "$NEXT"; mkdir -p "$NEXT"
trap 'rm -rf "$STAGE" "$NEXT"' EXIT

eval "$(python3 - "$INFO" "$SRC" "$ABI" "$DENSITY" "$LANG_SPLIT" "$APPS" "$NEXT" "$ALLOW_DOWNGRADE" <<'PY'
import importlib.util, os, shlex, shutil, sys, zipfile

info_path, src, abi, density, lang_split, apps_dir, next_dir, allow_downgrade = sys.argv[1:]
allow_downgrade = allow_downgrade == "1"

spec = importlib.util.spec_from_file_location("apk_info", info_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

def density_dpi(q):
    return {"ldpi": 120, "mdpi": 160, "tvdpi": 213, "hdpi": 240, "xhdpi": 320, "xxhdpi": 480, "xxxhdpi": 640}.get(q)

def density_order(want):
    order = [want]
    mine = density_dpi(want)
    if not mine:
        return order
    for q in ("ldpi", "mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"):
        if density_dpi(q) > mine:
            order.append(q)
    for q in ("xxxhdpi", "xxhdpi", "xhdpi", "hdpi", "mdpi", "ldpi"):
        if density_dpi(q) < mine:
            order.append(q)
    return order

def fail(msg):
    print(f"ERR={shlex.quote(msg)}")
    sys.exit(0)

is_dir = os.path.isdir(src)
logs = []
if is_dir:
    avail = {f for f in os.listdir(src) if f.endswith(".apk") and os.path.isfile(os.path.join(src, f))}
    if "base.apk" not in avail:
        fail("bundle has no base.apk")
else:
    try:
        zf = zipfile.ZipFile(src)
    except Exception:
        fail(f"could not unpack {src}")
    names = {os.path.basename(n): n for n in zf.namelist() if n.endswith(".apk") and "/" not in n.strip("/")}
    # Fallback for nested paths in zip if any
    if "base.apk" not in names:
        for n in zf.namelist():
            if n.endswith(".apk"):
                names.setdefault(os.path.basename(n), n)
    avail = set(names.keys())
    if "base.apk" not in avail:
        fail("bundle has no base.apk")

chosen = ["base.apk"]
for q in (abi, lang_split):
    fn = f"split_config.{q}.apk"
    if fn in avail:
        chosen.append(fn)
    else:
        logs.append(f"no split for '{q}' in bundle (fine if base.apk carries it)")

got_density = next((q for q in density_order(density) if f"split_config.{q}.apk" in avail), None)
if got_density:
    chosen.append(f"split_config.{got_density}.apk")
    if got_density != density:
        logs.append(f"no split for '{density}' in bundle: using the nearest one, '{got_density}'")
else:
    dpi_splits = [f for f in avail if f.startswith("split_config.") and f.endswith("dpi.apk")]
    if dpi_splits:
        tried = " ".join(density_order(density))
        fail(f"bundle has density splits but none of {tried} ({dpi_splits[0]})")
    logs.append("no density splits in bundle (base.apk carries the drawables)")

# Stage ONLY the chosen APKs into NEXT: hardlink when on same filesystem, else copy/extract directly.
staged = []
if is_dir:
    for fn in chosen:
        sp = os.path.join(src, fn)
        dp = os.path.join(next_dir, fn)
        try:
            os.link(sp, dp)
        except OSError:
            shutil.copy2(sp, dp)
        staged.append(dp)
else:
    with zf:
        for fn in chosen:
            dp = os.path.join(next_dir, fn)
            with zf.open(names[fn]) as inp, open(dp, "wb") as out:
                shutil.copyfileobj(inp, out, 1 << 20)
            staged.append(dp)

base = mod.apk_info(staged[0])
abis = base.get("abis") or []
if f"split_config.{abi}.apk" not in avail and abi.replace("_", "-") not in abis:
    fail(f"no native code for {abi}: neither split_config.{abi}.apk nor lib/ in base.apk")

s = lambda v: "" if v is None else str(v)
pkg = s(base.get("package"))
sig = s(base.get("signer"))
new_vc = s(base.get("versionCode"))
new_vn = s(base.get("versionName"))
if not pkg or pkg == "None":
    fail("base.apk has no package name")
if not sig or sig == "None":
    fail("base.apk has no APK Signing Block (v2/v3 signature)")

for p in staged[1:]:
    info = mod.apk_info(p)
    sp, ss = s(info.get("package")), s(info.get("signer"))
    if (sp, ss) != (pkg, sig):
        fail(f"{os.path.basename(p)} is not part of {pkg} signed by {sig} ({sp} {ss})")

cur_vc = cur_sig = old_vc = ""
cur_base = os.path.join(apps_dir, pkg, "base.apk")
if os.path.isfile(cur_base):
    cur = mod.apk_info(cur_base)
    cur_vc, cur_sig = s(cur.get("versionCode")), s(cur.get("signer"))
    if cur_sig != sig:
        fail(f"signing certificate differs from the installed {pkg} (installed {cur_sig}, new {sig}); refusing, as Android would")
    if int(new_vc) < int(cur_vc) and not allow_downgrade:
        fail(f"versionCode {new_vc} is lower than the installed {cur_vc} (use --allow-downgrade)")
    old_base = os.path.join(apps_dir, f"{pkg}.old", "base.apk")
    if os.path.isfile(old_base):
        old_vc = s(mod.apk_info(old_base).get("versionCode"))

for k, v in (
    ("ERR", ""),
    ("PY_LOGS", "\n".join(logs)),
    ("PKG", pkg),
    ("NEW_VC", new_vc),
    ("NEW_VN", new_vn),
    ("NEW_SIG", sig),
    ("CUR_VC", cur_vc),
    ("OLD_VC", old_vc),
    ("CHOSEN_APKS", " ".join(chosen)),
):
    print(f"{k}={shlex.quote(v)}")
PY
)"
[ -z "${ERR:-}" ] || die "$ERR"
if [ -n "${PY_LOGS:-}" ]; then
  printf '%s\n' "$PY_LOGS" | while IFS= read -r l; do [ -n "$l" ] && log "$l"; done
fi
log "$PKG versionCode=$NEW_VC ($NEW_VN) signer=$NEW_SIG abi=$ABI"
if [ -n "$CUR_VC" ]; then
  log "updating from versionCode $CUR_VC"
else
  log "fresh install"
fi

# 5. finalize NEXT and switch by rename
CUR="$APPS/$PKG"
PKG_NEXT="$APPS/$PKG.new"
rm -rf "$PKG_NEXT"
mv "$NEXT" "$PKG_NEXT"
printf '{"package":"%s","versionCode":%s,"versionName":"%s","signer":"%s","abi":"%s","apks":"%s"}\n' \
  "$PKG" "$NEW_VC" "$NEW_VN" "$NEW_SIG" "$ABI" "$CHOSEN_APKS" > "$PKG_NEXT/installed.json"
sync
if [ -d "$CUR" ] && [ "${CUR_VC:-}" = "$NEW_VC" ] && [ -d "$CUR.old" ]; then
  # the same version again (a repaired split set): the rollback target stays the previous version
  log "same versionCode as installed: keeping $PKG.old (versionCode ${OLD_VC:-?}) for rollback"
  rm -rf "$CUR.replaced"; mv "$CUR" "$CUR.replaced"
else
  rm -rf "$CUR.old"
  [ -d "$CUR" ] && mv "$CUR" "$CUR.old"
fi
mv "$PKG_NEXT" "$CUR"
rm -rf "$CUR.replaced"
sync
log "installed into $CUR: $(ls "$CUR" | tr '\n' ' ')"

# 6. restart the running instance so it picks up the new code (the supervisor/runner restarts it)
if [ "$RESTART" = 1 ] && pgrep -f "android-translation-layer $CUR/base.apk" >/dev/null 2>&1; then
  log "restarting the running app"
  pkill -f "android-translation-layer $CUR/base.apk" || true
fi
