#!/bin/bash
# prefs/run.sh [ATL_BUILDDIR]: SharedPreferences and the AndroidKeyStore across a power cut
# (PrefsTest.java), on dalvikvm with the installed ATL. The app's data directory is on an ext4 image
# of its own. A few seconds after the app saved its sign-in (ext4 has committed the renames and
# deletes by then, but writes back file contents only after about 30 s) the image is copied: the
# copy is what the disk holds when the power is cut at that moment. It is mounted (the journal is
# replayed) and the app reads its sign-in from it.
# Prints PASS/FAIL per check, then "TOTAL passed/total"; exits non-zero on a failure. Needs sudo.
#
#   ATL_BUILDDIR  the meson build directory whose src/api-impl/hax.jar the test compiles against
#                 (default ~/atl-src/builddir)
#   HAX_JAR       that hax.jar itself, instead
#   ATL_PREFIX    the installed ATL (default /opt/teslalinux)
#   API_IMPL_JAR  the api-impl.jar to run (default the installed one)
#   R8_JAR        D8 for dexing (default ~/build/r8-9.5.29.jar)
#   CUT_AFTER     seconds between the save and the power cut (default "0 8")
#   PHASES        "api cut" (default) or one of them
set -uo pipefail
export PATH="$PATH:/usr/sbin:/sbin"   # mkfs.ext4
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HAX="${HAX_JAR:-${1:-${ATL_BUILDDIR:-$HOME/atl-src/builddir}}/src/api-impl/hax.jar}"
PREFIX="${ATL_PREFIX:-/opt/teslalinux}"
R8="${R8_JAR:-$HOME/build/r8-9.5.29.jar}"
DEX="$PREFIX/lib/java/dex/android_translation_layer"
API_IMPL="${API_IMPL_JAR:-$DEX/api-impl.jar}"
CORE="$PREFIX/lib/java/core-all_classes.jar"

work="$(mktemp -d /var/tmp/prefs-tests.XXXXXX)"
pid=""
cleanup() {
	[[ -n "$pid" ]] && kill -9 "$pid" 2>/dev/null
	wait 2>/dev/null
	mountpoint -q "$work/mnt" && sudo umount "$work/mnt"
	rm -rf "$work"
}
trap cleanup EXIT
mkdir -p "$work/classes" "$work/lib" "$work/mnt" "$work/api"

javac -nowarn -source 8 -target 8 -bootclasspath "$CORE" -cp "$HAX" -d "$work/classes" "$HERE/PrefsTest.java" 2>&1 | grep -v '^warning: \[options\]\|^1 warning'
[[ -f "$work/classes/org/teslalinux/platformtest/PrefsTest.class" ]] || { echo "compile failed" >&2; exit 1; }
(cd "$work/classes" && jar cf "$work/test.jar" .)
java -cp "$R8" com.android.tools.r8.D8 --min-api 24 --lib "$CORE" --classpath "$HAX" --output "$work" "$work/test.jar" || exit 1
mv "$work/classes.dex" "$work/test.dex"
python3 "$HERE/../platform/mkapk.py" "$work/test.apk" "$work/test.dex" || exit 1
gcc -shared -fPIC -o "$work/host-symbols.so" "$HERE/../host-symbols.c" || exit 1

vm() { # DATA_DIR PHASE: becomes dalvikvm
	exec env LD_PRELOAD="$work/host-symbols.so $PREFIX/lib/libdl_bio.so.0" \
		LD_LIBRARY_PATH="$PREFIX/lib:$PREFIX/lib/art" PATH="$PREFIX/bin:/usr/bin:/bin" HOME="$work" \
		ANDROID_APP_DATA_DIR="$1" ANDROID_LOG_TAGS='*:w' ATL_TEST_APK_PATH="$work/test.apk" \
		"$PREFIX/bin/dalvikvm" -Djava.library.path="$DEX/natives" -DBuild.VERSION.SDK_INT=32 \
		-Datl.app.class.path="$work/test.apk" -Datl.app.library.path="$work/lib" \
		-cp "$API_IMPL:$DEX/framework-res.apk:$work/test.dex" org.teslalinux.platformtest.PrefsTest "$2"
}

passed=0 total=0
result() { # NAME LOG
	grep -aE '^(PASS|FAIL)|Unexpected end|Cannot read|ignoring unreadable' "$2"
	local r; r="$(grep -a '^RESULT' "$2" | awk '{print $2}')"
	if [[ -n "$r" ]]; then
		passed=$((passed + ${r%/*})); total=$((total + ${r#*/}))
	else
		total=$((total + 1)); echo "FAIL $1 did not finish"; tail -20 "$2"
	fi
}

if [[ " ${PHASES:-api cut} " == *" api "* ]]; then
	echo "== api"
	(vm "$work/api" api) > "$work/log" 2>&1
	result api "$work/log"
fi

if [[ " ${PHASES:-api cut} " == *" cut "* ]]; then
	for wait_s in ${CUT_AFTER:-0 8}; do
		echo "== power cut $wait_s s after the save"
		rm -f "$work/disk.img" "$work/cut.img"
		truncate -s 64M "$work/disk.img"
		mkfs.ext4 -q "$work/disk.img" || exit 1
		sudo mount -o loop "$work/disk.img" "$work/mnt" || exit 1
		sudo install -d -o "$(id -u)" -g "$(id -g)" "$work/mnt/data"
		(vm "$work/mnt/data" save) > "$work/log" 2>&1 &
		pid=$!
		for _ in $(seq 600); do grep -aq '^SAVED\|^FAIL' "$work/log" && break; kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
		grep -aq '^SAVED' "$work/log" || { total=$((total + 1)); echo "FAIL save"; tail -20 "$work/log"; }
		# apply() may take QueuedWork's 100 ms (AOSP) before it writes
		sleep "$((wait_s)).5"
		cp --sparse=always "$work/disk.img" "$work/cut.img"
		kill -9 "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; pid=""
		sudo umount "$work/mnt"
		sudo mount -o loop "$work/cut.img" "$work/mnt" || exit 1
		(vm "$work/mnt/data" after) > "$work/log" 2>&1
		result after "$work/log"
		sudo umount "$work/mnt"
	done
fi
echo "TOTAL $passed/$total"
[[ $total -gt 0 && $passed -eq $total ]]
