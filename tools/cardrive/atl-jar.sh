#!/usr/bin/env bash
# teslalinux: build api-impl.jar from the ATL fork's sources on any machine with a JDK (javac + D8,
# the fork's meson rule: the source list of src/api-impl/meson.build, -source/-target 1.8 against
# ART's libcore class jars, D8 --min-api 24), and optionally put it on a device for a quick test of a
# Java-only ATL change without a dist build.
#
#   atl-jar.sh [--atl DIR] [--jars DIR] [--r8 JAR] [--out FILE] [--push SSH_HOST]
#     --atl DIR    the fork's checkout (default: $ATL_SRC, else ../android_translation_layer next to the repo)
#     --jars DIR   core-all_classes.jar, core-junit_classes.jar, junit-runner_classes.jar
#                  (default: out/atl-work-deb/atl-host/jars, which tools/atl-vm/hostbuild-setup.sh fills;
#                  on a device with the dist's build tree: /opt/teslalinux/lib/java)
#     --r8 JAR     D8 (default: r8.jar in --jars)
#     --out FILE   default out/atl-jar/api-impl.jar
#     --push HOST  copy it over the device's jar (keeping api-impl.jar.dist once), clear ART's cached
#                  copy of it and restart the app (systemctl restart teslalinux-atl)
# The device's runtime must be built from the same fork commit plus only Java changes: natives are
# not rebuilt here (a new Java native without its C side fails when called).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
ATL="${ATL_SRC:-$(cd "$REPO/.." && pwd)/android_translation_layer}"
JARS="$REPO/out/atl-work-deb/atl-host/jars"
R8="" OUT="$REPO/out/atl-jar/api-impl.jar" PUSH=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --atl) ATL=$2; shift ;;
    --jars) JARS=$2; shift ;;
    --r8) R8=$2; shift ;;
    --out) OUT=$2; shift ;;
    --push) PUSH=$2; shift ;;
    *) echo "atl-jar: unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
R8=${R8:-$JARS/r8.jar}
SRC="$ATL/src/api-impl"
[[ -f "$SRC/meson.build" ]] || { echo "atl-jar: no ATL checkout at $ATL" >&2; exit 1; }
for j in core-all_classes core-junit_classes junit-runner_classes; do
  [[ -f "$JARS/$j.jar" ]] || { echo "atl-jar: $JARS/$j.jar missing (tools/atl-vm/hostbuild-setup.sh jars)" >&2; exit 1; }
done
[[ -f "$R8" ]] || { echo "atl-jar: no D8 at $R8" >&2; exit 1; }
if ! javac -version >/dev/null 2>&1; then
  for d in "${JAVA_HOME:-}" /opt/homebrew/opt/openjdk@17 /usr/lib/jvm/default-java; do
    [[ -n "$d" && -x "$d/bin/javac" ]] && { export PATH="$d/bin:$PATH"; break; }
  done
fi
W="$(dirname "$OUT")/build"
rm -rf "$W"; mkdir -p "$W/classes" "$W/dex" "$W/headers"
# the srcs list of the meson file: every quoted .java path
python3 - "$SRC/meson.build" > "$W/sources.txt" <<'PY'
import re, sys
text = open(sys.argv[1]).read()
for path in re.findall(r"'([^']+\.java)'", text):
    print(path)
PY
(cd "$SRC" && javac -nowarn -bootclasspath "$JARS/core-all_classes.jar:$JARS/core-junit_classes.jar:$JARS/junit-runner_classes.jar" \
  -source 1.8 -target 1.8 -encoding UTF-8 -Xlint:-deprecation -Xlint:-options -parameters -h "$W/headers" \
  -d "$W/classes" @"$W/sources.txt" 2>&1 | grep -vE '^(Note:|warning: \[options\])' || true)
[[ -f "$W/classes/android/app/Activity.class" ]] || { echo "atl-jar: javac failed" >&2; exit 1; }
(cd "$W/classes" && jar cf "$W/hax.jar" .)
java -cp "$R8" com.android.tools.r8.D8 --min-api 24 --output "$W/dex" "$W/hax.jar"
rm -f "$OUT"
(cd "$W/dex" && jar cf "$OUT" classes*.dex)
echo "atl-jar: $OUT ($(wc -c < "$OUT" | tr -d ' ') bytes, from $(git -C "$ATL" rev-parse --short HEAD)$(git -C "$ATL" diff --quiet || echo '+changes'))"

if [[ -n "$PUSH" ]]; then
  scp -q "$OUT" "$PUSH:/tmp/api-impl.jar"
  ssh "$PUSH" 'set -e
    J=/opt/teslalinux/lib/java/dex/android_translation_layer/api-impl.jar
    [ -f "$J.dist" ] || sudo cp -p "$J" "$J.dist"
    sudo install -m 0644 /tmp/api-impl.jar "$J"
    sudo find /var/lib/tesla /home -path "*/.cache/art/*" -name "*api-impl*" -delete 2>/dev/null || true
    sudo systemctl restart teslalinux-atl
    echo "atl-jar: pushed; restore with: sudo cp -p $J.dist $J"'
fi
