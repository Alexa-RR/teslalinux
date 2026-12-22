#!/bin/bash
# teslalinux: builds the Waze settings adapter (org.teslalinux.waze.WazeSettings, an ATL
# ATLAppSettingsProvider) into a dex jar that ATL loads in a class loader under Waze's
# (ATL_APP_SETTINGS_PATH) and serves on the car app channel (ATL_APP_SETTINGS_PROVIDER).
#
#   build.sh --atl-classes JAR --core JAR --r8 JAR --out OUT.jar
#
#   --atl-classes  ATL's api-impl as class files (its meson build's src/api-impl/hax.jar)
#   --core         ART's libcore class jar (art-standalone's lib/java/core-all_classes.jar)
#   --r8           the pinned R8 jar (D8), as for ATL's own Java code
#
# javac -source/-target 8 and D8 --min-api 24, as ATL's Java code is built. The class uses only
# Java reflection, Android's and ATL's APIs: none of Waze's code is compiled in.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ATL_CLASSES= CORE= R8= OUT=
while (( $# )); do
  case "$1" in
    --atl-classes) ATL_CLASSES=$2; shift 2 ;;
    --core) CORE=$2; shift 2 ;;
    --r8) R8=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    *) echo "build.sh: unknown argument $1" >&2; exit 2 ;;
  esac
done
[[ -f "$ATL_CLASSES" && -f "$CORE" && -f "$R8" && -n "$OUT" ]] || { sed -n '5,10p' "$0" >&2; exit 2; }
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/classes" "$WORK/dex"
find "$HERE/src" -name '*.java' > "$WORK/sources"
set +e
javac -nowarn -source 8 -target 8 -encoding UTF-8 -bootclasspath "$CORE" -cp "$ATL_CLASSES" \
  -d "$WORK/classes" @"$WORK/sources" > "$WORK/javac.log" 2>&1
JAVAC=$?
set -e
grep -a -v -e 'bootstrap classpath' -e '^1 warning$' -e 'options' "$WORK/javac.log" >&2 || true
# javac writes the classes it could compile even when another source fails: its status decides
(( JAVAC == 0 )) && [[ -f "$WORK/classes/org/teslalinux/waze/WazeSettings.class" ]] || { echo "build.sh: javac failed" >&2; exit 1; }
( cd "$WORK/classes" && find . -name '*.class' > "$WORK/classlist" )
java -cp "$R8" com.android.tools.r8.D8 --release --min-api 24 --lib "$CORE" --classpath "$ATL_CLASSES" \
  --output "$WORK/dex" $(sed "s|^\./|$WORK/classes/|" "$WORK/classlist")
mkdir -p "$(dirname "$OUT")"
( cd "$WORK/dex" && rm -f "$OUT.tmp" && zip -q -X "$OUT.tmp" classes*.dex )
mv "$OUT.tmp" "$OUT"
echo "build.sh: $OUT"
