#!/usr/bin/env bash
# teslalinux: install the car stack on a Raspberry Pi 4 (4 B, 400, CM4) running Raspberry Pi OS Lite
# 64-bit (Debian 13 trixie). One command, as root, on the Pi:
#
#   curl -fsSL https://github.com/OWNER/REPO/releases/latest/download/install.sh | sudo bash -s -- [OPTIONS]
#   sudo ./install.sh [install] [OPTIONS]
#
#   --dist latest|vX.Y.Z|URL|FILE  the runtime built by the release workflow (tools/debvm/build-dist.sh +
#                        pack-dist.sh): the latest release (default), a release tag, a URL or a local
#                        teslalinux-dist-*.tar.zst
#   --sha256 HEX         the tarball's expected sha256 (default: the release's SHA256SUMS; a URL needs
#                        one or a SHA256SUMS next to it)
#   --config FILE        settings as KEY=VALUE lines: the keys of /etc/teslalinux/env (AP_SSID, AP_PSK,
#                        AP_COUNTRY, DEVICE_HOST, LTE_RECOVERY, ...) plus LTE_APN, LTE_USER, LTE_PASSWORD,
#                        LTE_ROAMING (those four go to /etc/teslalinux/lte.env)
#   --set KEY=VALUE      one setting (repeatable; wins over --config)
#   --apk PATH           install Waze from this split-APK bundle (.apkm/.xapk/.apks/zip) or directory
#   --waze apkpure|none  apkpure: download Waze now (verified against Waze's signing certificate; it
#                        installs at the reboot); none: leave it to the car page's upload screen
#   --waze-version VERSIONCODE|latest
#                        pin Waze to that version (1030750 = 5.27.5, the one the car page's Map frame
#                        rate "Full" is verified for): the download and the updater fetch exactly it and
#                        nothing newer (Settings > App updates > Waze version changes it later);
#                        latest: no pin (the default)
#   --payload DIR        take configs and scripts from this repo checkout instead of the dist's copy
#   --no-trim            leave the boot-time trimming out
#   --no-prewarm         do not build ART's boot image now (the first app start does it)
#   --force              redo every step, changed or not
#   --yes                no questions (needed when this SSH session runs over the hotspot's Wi-Fi)
#   --reboot | --no-reboot   what to do at the end (default: ask)
#
#   ./install.sh prepare [--dist ...] [--sha256 HEX]
#                        get that release ready while the app keeps running: its dist unpacked next
#                        to the running one, the Debian packages it adds downloaded, ART's boot image
#                        and the app's code compiled for it (at idle priority, in a private mount
#                        namespace in which /opt/teslalinux is the new dist); the install that follows
#                        only switches (docs/SYSTEM-UPDATES.md)
#   teslalinux doctor [--static]   health check (this script, installed as /usr/local/sbin/teslalinux)
#   teslalinux status              installed dist, previous dist, steps, backups
#   teslalinux rollback [--yes]    the previous dist and the system files as they were before the
#                                  last install run that changed them
#   teslalinux uninstall [--keep-data] [--yes]
#                                  every file and unit setting back to before the first install;
#                                  --keep-data keeps the app, its data, settings and certificates
#
# Idempotent: every step records a hash of its inputs (and of its own code) in
# /var/lib/teslalinux/install.state and is skipped while they are unchanged. Every system file it
# replaces is copied first to /var/lib/teslalinux/backup/<time>/ (MANIFEST lists replaced and created
# files and the previous state of every unit it enables, disables or masks). Log:
# /var/log/teslalinux/install-<time>.log.
set -euo pipefail

# The GitHub repository whose releases carry the dist and this script (the one place it is named)
TL_RELEASE_REPO="${TL_RELEASE_REPO:-Alexa-RR/teslalinux}"
# Waze's signing certificate (SHA-256), the reference for a first install from a download or a file
WAZE_SIGNER=03637f6c5d8f604e6fdb79a6ffbfa578de4e318f8da22fc6106665247f8807d7

PREFIX=/opt/teslalinux
DISTS=/opt/teslalinux.d
STATE_DIR=/var/lib/teslalinux
STATE="$STATE_DIR/install.state"
BACKUP_ROOT="$STATE_DIR/backup"
CACHE=/var/cache/teslalinux
LOG_DIR=/var/log/teslalinux
ENVF=/etc/teslalinux/env
LIB=/usr/local/lib/teslalinux
APPS=/var/lib/teslalinux/apps
TESLA_HOME=/var/lib/tesla
# ART's cache and the app's override jars for a dist that is not the running one: made by `prepare`
# for the next one, kept for the previous one (a rollback takes them back); <dist name>/home/.cache
PREPARED="$STATE_DIR/prepared"
SELF=/usr/local/sbin/teslalinux
REBOOT_FLAG=/run/teslalinux/reboot-required
REBOOT_NEEDED_FILE="${TESLALINUX_REBOOT_NEEDED:-/run/teslalinux/reboot-needed}"
REBOOT_REQUIRED=0
# directories that belong to teslalinux as a whole (not tracked file by file)
OWNED_DIRS=(/usr/share/teslalinux /usr/local/lib/teslalinux /usr/local/share/teslalinux /usr/local/share/doc/teslalinux
  /var/www/teslalinux /var/www/teslalinux-redirect /var/cache/teslalinux)
# the car stack's units (host/phase1-pios/etc/systemd)
UNITS=(teslalinux-netconfig.service teslalinux-dbus.service teslalinux-uplink.service tacomp.service
  teslalinux-api.service teslalinux-gps.service teslalinux-audio.service teslalinux-pipewire.service
  teslalinux-wireplumber.service teslalinux-pipewire-pulse.service teslalinux-atl.service teslalinux-boottime.service
  teslalinux-gates.service teslalinux-grok.service teslalinux-carkey.service teslalinux-carsync.service
  teslalinux-clockguard.service teslalinux-login-guard.path)
# installed, never enabled here: teslalinux-set-grok enables it while Grok remote control is on
# teslalinux-diag: teslalinux-set-diagnostics enables it while Share diagnostics is on
# teslalinux-login-guard.service: started by its path unit
OPTIONAL_UNITS=(teslalinux-cloudflared.service teslalinux-diag.service teslalinux-login-guard.service)
APP_UNITS=(teslalinux-atl.service teslalinux-audio.service teslalinux-gps.service teslalinux-api.service
  teslalinux-pipewire-pulse.service teslalinux-wireplumber.service teslalinux-pipewire.service tacomp.service teslalinux-dbus.service)
# runtime packages next to the dist's MANIFEST list (tools/debian/carstack.sh, host/phase1-pios/provision.sh)
# (bind9-dnsutils: delv/dig, teslalinux-tls reads the certificate's DNS version pointer with them;
# uhubctl: teslalinux-uplink's last LTE stick recovery step, a USB power cycle;
# bluez: bluetoothd, the apps' Bluetooth LE scanning for Waze's tunnel beacons;
# python3-cryptography: AES for PalGate's request tokens, services/gates/palgate.py)
RUNTIME_PKGS=(nginx python3 python3-websockets python3-cryptography openssl curl ca-certificates bind9-dnsutils rsync ffmpeg dbus
  pipewire pipewire-pulse pipewire-alsa wireplumber libasound2-plugins seatd
  hostapd dnsmasq nftables network-manager modemmanager usb-modeswitch usb-modeswitch-data uhubctl iw rfkill iproute2 bluez
  libgl1-mesa-dri libegl-mesa0 libgbm1 libgles2 v4l-utils webp-pixbuf-loader
  fonts-roboto fonts-noto-core i2c-tools util-linux-extra unzip sudo zstd xz-utils)

# ---------------------------------------------------------------- output
TTY_OK=0
{ : < /dev/tty; } 2>/dev/null && TTY_OK=1
log() { printf '\033[1;36m[teslalinux]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[teslalinux] WARNING:\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[teslalinux] ERROR:\033[0m %s\n' "$*"; exit 1; }
# The installer's hello, on a terminal only (the updater's log gets none): a little car with a bow
banner() {
  [[ -t 1 ]] || return 0
  local p=$'\033[38;5;211m' h=$'\033[38;5;205m' l=$'\033[1;38;5;225m' r=$'\033[0m'
  printf '%s\n' \
    "" \
    "${l}      ✧ ˚ ${h}♡${l} ˚ ✧         ${h}>(♡)<${l}         ✧ ˚ ${h}♡${l} ˚ ✧${r}" \
    "${p}                    _____/^\\_____${r}" \
    "${p}               _.--'   .-----.   '--._${r}" \
    "${p}              /  ___  ( ${h}♡   ♡${p} )  ___  \\${r}" \
    "${p}             |__/   \\__'-----'__/   \\__|${r}" \
    "${p}                \\___/           \\___/${r}" \
    "${l}       ♡ ₊˚ teslalinux · waze in your car ˚₊ ♡${r}" \
    ""
}

# A step that would print nothing for minutes: runs "$@" with its output in $PROGRESS_OUT (NUL bytes
# removed afterwards: ART's output can hold them) and shows the time so far, every second on a
# terminal and every 30 s otherwise (the updater's log). Returns the command's status; the caller
# removes $PROGRESS_OUT.
PROGRESS_OUT=
run_progress() {
  local label=$1 pid t0=$SECONDS rc=0 shown=0 e
  shift
  PROGRESS_OUT=$(mktemp)
  "$@" >"$PROGRESS_OUT" 2>&1 &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    e=$((SECONDS - t0))
    if [[ -t 1 ]]; then
      printf '\r  %s ... %d:%02d ' "$label" $((e / 60)) $((e % 60))
    elif (( e >= (shown + 1) * 30 )); then
      shown=$((e / 30))
      printf '  %s ... %d s\n' "$label" "$e"
    fi
    sleep 1
  done
  wait "$pid" || rc=$?
  if [[ -t 1 ]]; then printf '\r\033[K'; fi
  tr -d '\0' <"$PROGRESS_OUT" >"$PROGRESS_OUT.t" && mv "$PROGRESS_OUT.t" "$PROGRESS_OUT"
  return "$rc"
}
ask() { # QUESTION: true on yes; --yes answers yes, no terminal answers no
  [[ ${YES:-0} == 1 ]] && return 0
  [[ $TTY_OK == 1 ]] || return 1
  local a; printf '%s [y/N] ' "$1" > /dev/tty; read -r a < /dev/tty || return 1
  [[ "$a" == y || "$a" == Y || "$a" == yes ]]
}
sha256() { sha256sum "$1" | cut -d' ' -f1; }
# hash of the contents of every file under the given paths (missing ones count as absent)
hash_paths() {
  local p
  for p in "$@"; do
    if [[ -d "$p" ]]; then find "$p" -type f -print0 | sort -z | xargs -0 -r sha256sum
    elif [[ -f "$p" ]]; then sha256sum "$p"
    else echo "absent $p"; fi
  done | sha256sum | cut -c1-32
}
sh_quote() { local s=$1 q="'"; s=${s//$q/$q\\$q$q}; printf "'%s'" "$s"; }

# ---------------------------------------------------------------- backups (track before changing)
RUN_TS=$(date +%Y%m%d-%H%M%S)
BK="$BACKUP_ROOT/$RUN_TS"
declare -A TRACKED=() UNIT_TRACKED=()
ensure_bk() {
  [[ -d "$BK" ]] && return 0
  mkdir -p "$BK/files"
  printf '%s\n' "${RUN_DIST_BEFORE:-}" > "$BK/dist.before"
  printf '# teslalinux install %s: replaced|created PATH, unit NAME PREVIOUS-STATE\n' "$RUN_TS" > "$BK/MANIFEST"
}
track() { # PATH...: keep what is there before this run changes it (once per path and run)
  local p
  for p in "$@"; do
    [[ -n "${TRACKED[$p]:-}" ]] && continue
    TRACKED[$p]=1
    ensure_bk
    # the set on disk is the truth (a subshell's track leaves no trace in TRACKED)
    if [[ -e "$BK/files$p" || -L "$BK/files$p" ]] || grep -qxF "$(printf 'created\t%s' "$p")" "$BK/MANIFEST"; then continue; fi
    if [[ -e "$p" || -L "$p" ]]; then
      mkdir -p "$BK/files$(dirname "$p")"
      cp -a "$p" "$BK/files$p"
      printf 'replaced\t%s\n' "$p" >> "$BK/MANIFEST"
    else
      printf 'created\t%s\n' "$p" >> "$BK/MANIFEST"
    fi
  done
}
PUT_CHANGED=0
UNIT_CHANGED=0
# units whose file or drop-in this run rewrote: unit_set redoes enable for them although they are
# enabled already (a changed [Install] section moves their links)
declare -A CHANGED_UNITS=()
put_file() { # SRC DEST MODE [OWNER:GROUP]: install unless DEST already is exactly that
  local src=$1 dst=$2 mode=$3 own=${4:-root:root}
  PUT_CHANGED=0
  if [[ -f "$dst" && ! -L "$dst" ]] && cmp -s "$src" "$dst" \
     && [[ "$(stat -c '%a %U:%G' "$dst")" == "$(printf '%o' "$((8#$mode))") $own" ]]; then
    return 0
  fi
  local existed=0
  [[ -e "$dst" ]] && existed=1
  track "$dst"
  install -D -m "$mode" -o "${own%%:*}" -g "${own##*:}" "$src" "$dst"
  PUT_CHANGED=1
  if [[ "$dst" == /etc/systemd/system/* ]]; then
    UNIT_CHANGED=1
    local un=${dst#/etc/systemd/system/}; un=${un%%/*}; CHANGED_UNITS[${un%.d}]=1
    case "$dst" in
      /etc/systemd/system/teslalinux-pipewire*|/etc/systemd/system/teslalinux-wireplumber*|/etc/systemd/system/teslalinux-dbus.service|/etc/systemd/system/teslalinux-ap-addr.service|/etc/systemd/system/hostapd*|/etc/systemd/system/dnsmasq*)
        REBOOT_REQUIRED=1 ;;
    esac
    [[ $existed == 0 ]] && REBOOT_REQUIRED=1
  fi
  return 0
}
reload_units_if_changed() {
  if [[ $UNIT_CHANGED == 1 ]]; then
    systemctl daemon-reload
    UNIT_CHANGED=0
  fi
}
put_text() { # DEST MODE [OWNER:GROUP] < content (a here-document: never at the end of a pipe)
  local t; t=$(mktemp)
  cat > "$t"
  put_file "$t" "$1" "$2" "${3:-root:root}"
  rm -f "$t"
}
put_str() { # DEST MODE CONTENT [OWNER:GROUP]: CONTENT as printf %b reads it (\n for newlines)
  local t; t=$(mktemp)
  printf '%b' "$3" > "$t"
  put_file "$t" "$1" "$2" "${4:-root:root}"
  rm -f "$t"
}
unit_state() { systemctl is-enabled "$1" 2>/dev/null || true; }
unit_set() { # enable|disable|mask|unmask|reenable UNIT...: records each unit's previous state once per run
  local action=$1 u st; shift
  [[ $# -gt 0 ]] || return 0
  local target_state=""
  case "$action" in
    enable) target_state=enabled ;;
    disable) target_state=disabled ;;
    mask) target_state=masked ;;
  esac
  if [[ -n "$target_state" ]]; then
    local -a units=("$@") states=() todo=()
    local i
    mapfile -t states < <(systemctl is-enabled "${units[@]}" 2>/dev/null || true)
    if [[ ${#states[@]} -eq ${#units[@]} ]]; then
      for i in "${!units[@]}"; do
        u="${units[$i]}"
        st="${states[$i]}"
        [[ "$st" == "$target_state" && -z "${CHANGED_UNITS[$u]:-}" ]] && continue
        if [[ -z "${UNIT_TRACKED[$u]:-}" ]]; then
          UNIT_TRACKED[$u]=1
          ensure_bk
          printf 'unit\t%s\t%s\n' "$u" "${st:-not-found}" >> "$BK/MANIFEST"
        fi
        todo+=("$u")
      done
      [[ ${#todo[@]} -eq 0 ]] && return 0
      if systemctl "$action" "${todo[@]}" >/dev/null 2>&1; then
        return 0
      fi
      for u in "${todo[@]}"; do
        systemctl "$action" "$u" >/dev/null 2>&1 || warn "systemctl $action $u failed"
      done
      return 0
    fi
  fi
  for u in "$@"; do
    st=$(unit_state "$u"); st=${st%%$'\n'*}
    [[ -n "$target_state" && "$st" == "$target_state" && -z "${CHANGED_UNITS[$u]:-}" ]] && continue
    if [[ -z "${UNIT_TRACKED[$u]:-}" ]]; then
      UNIT_TRACKED[$u]=1
      ensure_bk
      printf 'unit\t%s\t%s\n' "$u" "${st:-not-found}" >> "$BK/MANIFEST"
    fi
    systemctl "$action" "$u" >/dev/null 2>&1 || warn "systemctl $action $u failed"
  done
}

# ---------------------------------------------------------------- step state
state_get() { [[ -f "$STATE" ]] && awk -v k="$1" '$1 == k { print $2 }' "$STATE" || true; }
state_set() {
  mkdir -p "$STATE_DIR"
  { [[ -f "$STATE" ]] && awk -v k="$1" '$1 != k' "$STATE"; printf '%s %s\n' "$1" "$2"; } > "$STATE.tmp"
  mv "$STATE.tmp" "$STATE"
}
step_hash() { printf '%s\n%s\n' "$(declare -f "step_$1")" "$(inputs "$1")" | sha256sum | cut -c1-32; }
STEP_N=0
run_step() { # NAME: skipped while its code and inputs are unchanged
  local name=$1
  STEP_N=$((STEP_N + 1))
  if [[ $FORCE == 0 && -n "$(state_get "$name")" && "$(state_get "$name")" == "$(step_hash "$name")" ]]; then
    log "[$STEP_N] $name: unchanged, skipped"; return 0
  fi
  log "[$STEP_N] $name"
  "step_$name"
  # recomputed afterwards: a step may change what its inputs look at (config writes the env file)
  state_set "$name" "$(step_hash "$name")"
}
# what each step depends on besides its own code
inputs() {
  case "$1" in
    dist) echo "$DIST_SHA $DIST_DIR" ;;
    packages) echo "$(manifest_get packages) ${RUNTIME_PKGS[*]}" ;;
    user) echo "-" ;;
    files) hash_paths "$PAYLOAD/host" "$PAYLOAD/services" "$PAYLOAD/tools" ;;
    config) echo "$(hash_paths "$PAYLOAD/host/phase1-pios/env" "$ENVF" "${CONFIG:-/nonexistent}") ${SETS[*]:-}" ;;
    # only the templates it renders (teslalinux-render --only net): a change to the web or unit files
    # beside them does not make an update rewrite the network and wait for a reboot
    network) hash_paths "$ENVF" "$PAYLOAD"/host/phase1-pios/etc/{hostapd,dnsmasq,nftables}.conf "$PAYLOAD/host/teslalinux-render" /usr/lib/systemd/system/{hostapd,dnsmasq,nginx}.service ;;
    tls) hash_paths "$ENVF" "$PAYLOAD/tls" /usr/local/bin/teslalinux-tls ;;
    web) hash_paths "$ENVF" "$PAYLOAD/web" "$PAYLOAD/host/phase1-pios/etc" /etc/teslalinux/tls ;;
    audio) echo "-" ;;
    display) model ;;
    appupdate) echo "$(hash_paths "$PAYLOAD/tools/appupdate" "$PAYLOAD/tools/apps" "$PREFIX/bin/tlplay") $WAZE_MODE $WAZE_PIN" ;;
    waze) echo "$WAZE_MODE ${APK:+$(hash_paths "$APK")} $(hash_paths "$APPS/com.waze/installed.json")" ;;
    prewarm) echo "$PREWARM $(readlink -f "$PREFIX") $(ls "$TESLA_HOME"/.cache/art/*/*boot*.art 2>/dev/null | head -1)" ;;
    trim) echo "-" ;;
    boot) echo "$(model) $(rtc_detect) $(hash_paths "$PAYLOAD/host/rpi4" /usr/local/bin/teslalinux-usb-quirks /usr/share/usb_modeswitch /etc/usb_modeswitch.d)" ;;
    enable) echo "$(hash_paths /etc/systemd/system) $(tls_base_url) $TRIM" ;;
  esac
}

# ---------------------------------------------------------------- facts
model() { tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo unknown; }
env_get() { # FILE KEY: the value with shell semantics (the env file is a sourced sh file)
  [[ -r "$1" ]] || return 0
  env -i sh -c 'set -a; . "$1" >/dev/null 2>&1; eval "printf %s \"\${$2-}\""' sh "$1" "$2"
}
env_has() { [[ -r "$1" ]] && env -i sh -c 'set -a; . "$1" >/dev/null 2>&1; eval "[ -n \"\${$2+x}\" ]"' sh "$1" "$2"; }
env_keys() { [[ -r "$1" ]] && sed -n 's/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}\([A-Z_][A-Z0-9_]*\)=.*/\2/p' "$1" | awk '!seen[$0]++' || true; }
cfg() { env_get "$ENVF" "$1"; }
# where the shared car certificate is fetched from (empty: fetching is off)
tls_base_url() { cfg TLS_BASE_URL; }
manifest_get() { [[ -f "$PREFIX/MANIFEST" ]] && sed -n "s/^$1=//p" "$PREFIX/MANIFEST" | head -1 || true; }
boot_dir() { if [[ -f /boot/firmware/config.txt ]]; then echo /boot/firmware; else echo /boot; fi; }
rtc_detect() { # yes | no | unknown (i2c not enabled yet: known after the reboot)
  [[ -e /dev/i2c-1 ]] || { echo unknown; return 0; }
  command -v i2cdetect >/dev/null || { echo unknown; return 0; }
  local row; row=$(i2cdetect -y 1 2>/dev/null | awk '$1 == "60:" { print $10 }')
  case "$row" in 68|UU) echo yes ;; *) echo no ;; esac
}
ssh_over_iface() { # IFACE: true when an SSH connection to this machine arrives over IFACE
  local addrs l ip
  addrs=" $(ip -o addr show dev "$1" 2>/dev/null | awk '{ sub(/\/.*/, "", $4); printf "%s ", $4 }')"
  [[ "$addrs" == " " ]] && return 1
  if [[ -n "${SSH_CONNECTION:-}" ]]; then
    ip=$(awk '{ print $3 }' <<<"$SSH_CONNECTION")
    [[ "$addrs" == *" $ip "* ]] && return 0
  fi
  while read -r l; do
    ip=${l%:*}; ip=${ip#[}; ip=${ip%]}; ip=${ip#::ffff:}
    [[ "$addrs" == *" $ip "* ]] && return 0
  done < <(ss -Htn state established '( sport = :22 )' 2>/dev/null | awk '{ print $3 }')
  return 1
}

# ================================================================ install
usage() {
  local src="${BASH_SOURCE[0]:-}"
  [[ -f "$src" ]] || src=$SELF
  awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$src" 2>/dev/null || echo "see tools/pios/install.sh"
}

parse_install_args() {
  DIST=latest DIST_SHA_WANT="" CONFIG="" APK="" WAZE_MODE="" WAZE_PIN="" PAYLOAD_OVERRIDE=""
  TRIM=1 PREWARM=1 FORCE=0 YES=0 REBOOT=ask
  SETS=()
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --dist) DIST=${2:?--dist needs a value}; shift ;;
      --sha256) DIST_SHA_WANT=${2:?}; shift ;;
      --config) CONFIG=${2:?}; shift ;;
      --set) [[ "${2:-}" =~ ^[A-Z_][A-Z0-9_]*= ]] || die "--set KEY=VALUE"; SETS+=("$2"); shift ;;
      --apk) APK=${2:?}; WAZE_MODE=apk; shift ;;
      --waze) WAZE_MODE=${2:?}; shift; [[ $WAZE_MODE == apkpure || $WAZE_MODE == none ]] || die "--waze apkpure|none" ;;
      --waze-version) WAZE_PIN=${2:?}; shift; [[ $WAZE_PIN == latest || $WAZE_PIN =~ ^[1-9][0-9]{0,9}$ ]] || die "--waze-version VERSIONCODE|latest" ;;
      --payload) PAYLOAD_OVERRIDE=${2:?}; shift ;;
      --no-trim) TRIM=0 ;;
      --no-prewarm) PREWARM=0 ;;
      --force) FORCE=1 ;;
      --yes|-y) YES=1 ;;
      --reboot) REBOOT=yes ;;
      --no-reboot) REBOOT=no ;;
      -h|--help) usage; exit 0 ;;
      *) die "unknown option $1 (--help)" ;;
    esac
    shift
  done
  [[ -z "$APK" || -e "$APK" ]] || die "--apk: no such file or directory: $APK"
  [[ -z "$CONFIG" || -r "$CONFIG" ]] || die "--config: cannot read $CONFIG"
  [[ -z "$DIST_SHA_WANT" || "$DIST_SHA_WANT" =~ ^[0-9a-fA-F]{64}$ ]] || die "--sha256 needs 64 hex digits"
  DIST_SHA_WANT=${DIST_SHA_WANT,,}
  [[ -n "$APK" ]] && APK=$(readlink -f "$APK")
  [[ -n "$CONFIG" ]] && CONFIG=$(readlink -f "$CONFIG")
  return 0
}

# the value a setting will have: --set, then --config, then the installed env (from settings)
setting() {
  local k=$1 s
  for s in "${SETS[@]}"; do [[ "${s%%=*}" == "$k" ]] && { printf '%s' "${s#*=}"; return 0; }; done
  if [[ -n "$CONFIG" ]] && env_has "$CONFIG" "$k"; then env_get "$CONFIG" "$k"; return 0; fi
  env_get "$ENVF" "$k"
}

preflight() {
  log "preflight"
  [[ $EUID -eq 0 ]] || die "run as root (sudo)"
  [[ -d /run/systemd/system ]] || die "needs systemd as init"
  if systemd-detect-virt -q --container 2>/dev/null; then die "this is a container; the installer needs the Pi itself"; fi
  [[ "$(uname -m)" == aarch64 ]] || die "needs a 64-bit kernel (uname -m: $(uname -m)); install Raspberry Pi OS Lite (64-bit)"
  [[ "$(dpkg --print-architecture)" == arm64 ]] || die "needs a 64-bit (arm64) userland, this is $(dpkg --print-architecture); install Raspberry Pi OS Lite (64-bit)"
  local id codename
  id=$(. /etc/os-release && echo "${ID:-}"); codename=$(. /etc/os-release && echo "${VERSION_CODENAME:-}")
  [[ "$id" == debian || "$id" == raspbian ]] && [[ "$codename" == trixie ]] || die "needs Raspberry Pi OS / Debian 13 trixie (found $id $codename)"
  [[ -f /etc/rpi-issue ]] || warn "no /etc/rpi-issue: not Raspberry Pi OS (plain Debian on the Pi works if its kernel has the Pi's V3D and codec drivers)"
  local m; m=$(model)
  case "$m" in
    "Raspberry Pi 4"*|"Raspberry Pi 400"*|"Raspberry Pi Compute Module 4"*) ;;
    "Raspberry Pi 5"*|"Raspberry Pi Compute Module 5"*|"Raspberry Pi 500"*)
      die "$m is not supported yet: the Pi 5 has no hardware video encoder (tacomp's M2M path), a different GPU (V3D 7) and Pi OS runs it with 16K pages, which this ART build is not made for. Use a Pi 4 for now." ;;
    *) die "unsupported board '$m' (needs a Raspberry Pi 4 / 400 / CM4)" ;;
  esac
  local mem; mem=$(awk '/^MemTotal:/ { print int($2 / 1024) }' /proc/meminfo)
  # a 2 GB board reports about 1.8 GiB (firmware and CMA take the rest)
  (( mem >= 1700 )) || die "needs a board with at least 2 GB of RAM (MemTotal ${mem} MiB)"
  local free; free=$(df -Pk / | awk 'NR == 2 { print int($4 / 1024) }')
  (( free >= 4096 )) || die "needs at least 4 GiB free on / (${free} MiB free)"
  [[ "$(getconf PAGESIZE)" == 4096 ]] || die "needs a 4K-page kernel (PAGESIZE $(getconf PAGESIZE)); kernel8.img is the Pi 4's"
  if [[ -e "$PREFIX" && ! -L "$PREFIX" ]]; then
    die "$PREFIX is a directory, not the installer's symlink (a build tree?): move it away (mv $PREFIX $PREFIX.local) and run again"
  fi
  local ap sub; ap=$(setting AP_IFACE); ap=${ap:-wlan0}; sub=$(setting AP_SUBNET); sub=${sub:-172.16.0}
  [[ -d "/sys/class/net/$ap/wireless" || -d "/sys/class/net/$ap/phy80211" ]] || warn "$ap is not a Wi-Fi interface here; the hotspot needs one (AP_IFACE)"
  if ssh_over_iface "$ap"; then
    warn "this SSH session runs over $ap. After the reboot $ap becomes the car hotspot and this connection is gone; join the hotspot and ssh to $sub.1, or use Ethernet."
    ask "Continue?" || die "stopped (--yes to go ahead)"
  elif [[ "$(nmcli -t -f DEVICE,STATE device 2>/dev/null | sed -n "s/^$ap://p")" == connected ]]; then
    warn "$ap is connected to a Wi-Fi network now; after the reboot it is the car hotspot and the Pi uses LTE, Ethernet or a second Wi-Fi card for internet"
  fi
  if [[ "$WAZE_MODE" == apk ]]; then
    [[ -e "$APK" ]] || die "--apk $APK does not exist"
  fi
}

# ---------------------------------------------------------------- dist: where it comes from
download() { # URL OUT
  curl -fL --retry 5 --retry-delay 3 --connect-timeout 20 -o "$2.part" "$1" && mv "$2.part" "$2"
}
resolve_dist() {
  mkdir -p "$CACHE/dist"
  local base="" sums name
  case "$DIST" in
    latest) base="https://github.com/$TL_RELEASE_REPO/releases/latest/download" ;;
    v[0-9]*) base="https://github.com/$TL_RELEASE_REPO/releases/download/$DIST" ;;
  esac
  if [[ -n "$base" ]]; then
    sums="$CACHE/dist/SHA256SUMS.$DIST"
    if ! download "$base/SHA256SUMS" "$sums"; then
      if [[ -L "$PREFIX" && -f "$PREFIX/MANIFEST" && -z "$DIST_SHA_WANT" ]]; then
        warn "cannot reach $base (offline?): keeping the installed dist $(manifest_get version)"
        DIST_FILE="" DIST_SHA=$(cat "$PREFIX/.dist-sha256" 2>/dev/null || echo installed) DIST_DIR=$(readlink -f "$PREFIX")
        return 0
      fi
      die "cannot download $base/SHA256SUMS (no release '$DIST' in $TL_RELEASE_REPO, or no network)"
    fi
    name=$(awk '$2 ~ /^teslalinux-dist-.*-arm64\.tar\.(zst|xz)$/ { print $2; exit }' "$sums")
    [[ -n "$name" ]] || die "the release's SHA256SUMS lists no teslalinux-dist tarball"
    DIST_SHA=$(awk -v n="$name" '$2 == n { print $1 }' "$sums")
    [[ -z "$DIST_SHA_WANT" || "$DIST_SHA_WANT" == "$DIST_SHA" ]] || die "--sha256 $DIST_SHA_WANT does not match the release's $DIST_SHA"
    DIST_FILE="$CACHE/dist/$name"
    if [[ ! -f "$DIST_FILE" || "$(sha256 "$DIST_FILE")" != "$DIST_SHA" ]]; then
      log "downloading $name"
      download "$base/$name" "$DIST_FILE" || die "download of $base/$name failed"
    fi
  elif [[ "$DIST" =~ ^https?:// ]]; then
    name=$(basename "${DIST%%\?*}")
    DIST_FILE="$CACHE/dist/$name"
    DIST_SHA=$DIST_SHA_WANT
    if [[ -z "$DIST_SHA" ]]; then
      sums="$CACHE/dist/SHA256SUMS.url"
      download "${DIST%/*}/SHA256SUMS" "$sums" 2>/dev/null && DIST_SHA=$(awk -v n="$name" '$2 == n { print $1 }' "$sums")
      [[ -n "$DIST_SHA" ]] || die "no checksum for $DIST: pass --sha256 HEX (or publish a SHA256SUMS next to it)"
    fi
    if [[ ! -f "$DIST_FILE" || "$(sha256 "$DIST_FILE")" != "$DIST_SHA" ]]; then
      log "downloading $DIST"
      download "$DIST" "$DIST_FILE" || die "download of $DIST failed"
    fi
  else
    [[ -f "$DIST" ]] || die "--dist: no such file: $DIST"
    DIST_FILE=$(readlink -f "$DIST")
    DIST_SHA=$DIST_SHA_WANT
    if [[ -z "$DIST_SHA" && -f "$(dirname "$DIST_FILE")/SHA256SUMS" ]]; then
      DIST_SHA=$(awk -v n="$(basename "$DIST_FILE")" '$2 == n { print $1 }' "$(dirname "$DIST_FILE")/SHA256SUMS")
    fi
    [[ -n "$DIST_SHA" ]] || { DIST_SHA=$(sha256 "$DIST_FILE"); warn "no checksum given for $DIST_FILE (a local file is trusted): sha256 $DIST_SHA"; }
  fi
  local got; got=$(sha256 "$DIST_FILE")
  [[ "$got" == "$DIST_SHA" ]] || die "$DIST_FILE: sha256 $got, expected $DIST_SHA"
  log "dist $(basename "$DIST_FILE") sha256 ok"
  # the version from the MANIFEST inside, and where it goes
  case "$DIST_FILE" in
    *.zst) command -v zstd >/dev/null || { apt-get install -y -q zstd >/dev/null || die "zstd is needed to unpack $DIST_FILE"; }; TAR_Z=--zstd ;;
    *.xz) TAR_Z=--xz ;;
    *) die "unknown dist format: $DIST_FILE" ;;
  esac
  local man; man=$(tar $TAR_Z -xOf "$DIST_FILE" --occurrence=1 --wildcards '*/MANIFEST' 2>/dev/null) || die "$DIST_FILE holds no MANIFEST"
  DIST_VERSION=$(sed -n 's/^version=//p' <<<"$man" | head -1)
  [[ "$DIST_VERSION" =~ ^[A-Za-z0-9._+-]+$ ]] || die "bad dist version '$DIST_VERSION'"
  [[ "$(sed -n 's/^arch=//p' <<<"$man" | head -1)" == arm64 ]] || die "the dist is not for arm64"
  DIST_RUNTIME_SHA=$(sed -n 's/^runtime_sha256=//p' <<<"$man" | head -1)
  DIST_IS_PAYLOAD=0
  case "$(basename "$DIST_FILE")" in
    teslalinux-payload-*.tar.*) DIST_IS_PAYLOAD=1 ;;
  esac
  DIST_DIR="$DISTS/$DIST_VERSION"
  if [[ -d "$DIST_DIR" && "$(cat "$DIST_DIR/.dist-sha256" 2>/dev/null)" != "$DIST_SHA" ]]; then
    DIST_DIR="$DISTS/$DIST_VERSION-${DIST_SHA:0:8}"
  fi
}

# ================================================================ ART's cache per dist
# ART's cache ($TESLA_HOME/.cache/art: the boot image and the app's compiled code) and the app's
# override jars belong to one dist (its jars, its tools). A stamp in the cache names it:
#   dist=<the dist's real path>  app=<app_key when the app was compiled>  compiled=1|0
art_stamp() { sed -n "s/^$2=//p" "$1/.teslalinux" 2>/dev/null | head -1; }
app_key() { hash_paths "$APPS/com.waze/installed.json"; }
prep_dir() { printf '%s/%s' "$PREPARED" "$(basename "$1")"; }

# art_switch FROM TO: /opt/teslalinux moved from dist FROM to dist TO; the cache follows. FROM's is
# kept beside its prepared set (going back takes it again, with no compiling); TO's, when `prepare`
# made it while the app ran, comes in; else there is none (step prewarm builds it).
# (ART's boot image and compiled code name the dist's own path, /opt/teslalinux.d/VERSION/...: a
# cache is never reused for another dist, even one whose files are the same.)
art_switch() {
  local from=$1 to=$2 c="$TESLA_HOME/.cache/art" o="$TESLA_HOME/.cache/teslalinux/app-overrides" pf pt d
  # the same dist (a rollback of an install run that changed files only): its cache stays as it is
  [[ "$from" == "$to" ]] && return 0
  pt=$(prep_dir "$to")
  if [[ -n "$from" && "$from" != "$to" && -d "$c" ]]; then
    pf=$(prep_dir "$from")
    rm -rf "$pf"; mkdir -p "$pf/home/.cache/teslalinux"
    # a cache from before the stamps belongs to the running dist as well (every switch emptied it)
    [[ -f "$c/.teslalinux" ]] || printf 'dist=%s\napp=%s\ncompiled=1\n' "$from" "$(app_key)" > "$c/.teslalinux"
    if [[ "$(art_stamp "$c" dist)" == "$from" ]]; then
      mv "$c" "$pf/home/.cache/art"
      [[ -d "$o" ]] && mv "$o" "$pf/home/.cache/teslalinux/app-overrides"
      log "  ART's cache for $from kept for going back"
    fi
  fi
  rm -rf "$c"
  if [[ -d "$pt/home/.cache/art" && "$(art_stamp "$pt/home/.cache/art" dist)" == "$to" ]]; then
    install -d -o tesla -g tesla "$TESLA_HOME/.cache" "$TESLA_HOME/.cache/teslalinux"
    rm -rf "$o"
    mv "$pt/home/.cache/art" "$c"
    [[ -d "$pt/home/.cache/teslalinux/app-overrides" ]] && mv "$pt/home/.cache/teslalinux/app-overrides" "$o"
    log "  ART's cache for $to: the one made for it (prepared while the app ran, or kept from before)"
  fi
  rm -rf "$pt"
  # only the sets of the dists still around
  for d in "$PREPARED"/*; do
    [[ -d "$d" ]] || continue
    [[ -d "$DISTS/$(basename "$d")" ]] || rm -rf "$d"
  done
}

# __art-build HOME DIST PAYLOAD: run by `prepare` in a private mount namespace (unshare): there
# /opt/teslalinux is DIST (a tmpfs over /opt with the dists bound back and the link made anew, so
# ART records DIST's real paths as it will at DIST's own starts), and ART's boot image, then the
# app's code (the launcher's --compile, with DIST's launcher and override tools) go to HOME/.cache as
# the app's user, at idle priority. Exit 0: both, 2: the boot image only, 1: nothing.
cmd_art_build() {
  local home=$1 dist=$2 p=$3 bind="/run/teslalinux-prepare.$$"
  [[ -d "$dist/bin" && -f "$p/host/phase1-pios/teslalinux-atl" ]] || die "no dist in $dist"
  mkdir -p "$bind"
  mount --bind "$DISTS" "$bind" && mount -t tmpfs -o mode=0755 tmpfs /opt && mkdir -p "$DISTS" \
    && mount --bind "$bind" "$DISTS" && ln -s "$dist" "$PREFIX" || die "the mount namespace for $dist failed"
  [[ "$(readlink -f "$PREFIX")" == "$dist" ]] || die "$PREFIX is not $dist in the namespace"
  install -d -o tesla -g tesla "$home" "$home/.cache" "$home/android-data"
  # the launcher and its override tools copied where the app's user reads them (a --payload may be a
  # checkout in another user's home); all of tools/apps: the tools run their siblings (apk-info.py),
  # and a tool that fails leaves no jar, so Waze compiled without the jars its real start makes would
  # be compiled again at that start
  local t="$home/.prepare-tools"
  install -d -o tesla -g tesla "$t"
  install -m 0644 -o tesla -g tesla "$p/host/phase1-pios/teslalinux-atl" "$p"/tools/apps/*.py "$t/"
  # HOME in here is the app user's own home path, with HOME's content: ART records the paths of the
  # class path's jars (the override jars live in HOME/.cache) in the app's compiled code and in its
  # cache's file names, so the code compiled here is valid where art_switch moves it
  mount --bind "$home" "$TESLA_HOME" || die "the app user's home for $dist failed"
  t="$TESLA_HOME/.prepare-tools"
  # the image location as ATL's runtime names it (step prewarm explains -Ximage)
  runuser -u tesla -- env -i HOME="$TESLA_HOME" PATH="$PREFIX/bin:/usr/bin:/bin" LD_LIBRARY_PATH="$PREFIX/lib" \
    ANDROID_DATA="$TESLA_HOME/android-data" nice -n 19 ionice -c 3 timeout 1800 "$PREFIX/bin/dalvikvm" \
    "-Ximage:$PREFIX/lib/art/../java/dex/art/oat/boot.art" || true
  ls "$TESLA_HOME"/.cache/art/*/*boot*.art >/dev/null 2>&1 || return 1
  [[ -f "$APPS/com.waze/base.apk" ]] || return 2
  runuser -u tesla -- env -i HOME="$TESLA_HOME" PATH=/usr/bin:/bin ATL_PREFIX="$PREFIX" \
    TESLALINUX_SPEEDOMETER_TOOL="$t/waze-speedometer.py" TESLALINUX_MAP_PACING_TOOL="$t/waze-map-pacing.py" \
    nice -n 19 ionice -c 3 timeout 1800 bash "$t/teslalinux-atl" --compile || return 2
  return 0
}

# the packages DIST's MANIFEST and this installer want that are not installed: downloaded now, so the
# install's packages step needs no download
prepare_packages() {
  local want=() avail_want=() avail=() p
  read -r -a want <<<"$(sed -n 's/^packages=//p' "$DIST_DIR/MANIFEST" 2>/dev/null | head -1) ${RUNTIME_PKGS[*]}"
  for p in "${want[@]}"; do
    case "$p" in *-dev|gcc|gcc-*|g++|g++-*|cpp|openjdk-*|default-jdk*|cage|weston) continue ;; esac
    avail_want+=("$p")
  done
  if [[ ${#avail_want[@]} -gt 0 ]]; then
    declare -A INSTALLED_PKGS=()
    local pkg st
    while IFS=$'\t' read -r pkg st; do
      [[ "$st" == ii* ]] && INSTALLED_PKGS["$pkg"]=1   # db:Status-Abbrev is "ii " (three columns)
    done < <(dpkg-query -W -f='${Package}\t${db:Status-Abbrev}\n' "${avail_want[@]}" 2>/dev/null || true)
    for p in "${avail_want[@]}"; do
      [[ -n "${INSTALLED_PKGS[$p]:-}" ]] || avail+=("$p")
    done
  fi
  if [[ ${#avail[@]} -eq 0 ]]; then log "  no packages to add"; return 0; fi
  log "  downloading ${#avail[@]} packages: ${avail[*]}"
  export DEBIAN_FRONTEND=noninteractive
  if ! { apt-get update -q >/dev/null && apt-get install --download-only -y -q --no-install-recommends "${avail[@]}" >/dev/null; }; then
    warn "  the packages were not downloaded now; the install downloads them"
  fi
}

cmd_prepare() {
  parse_install_args "$@"
  [[ $EUID -eq 0 ]] || die "run as root (sudo)"
  local script; script=$(readlink -f "${BASH_SOURCE[0]:-}" 2>/dev/null || true)
  [[ -f "$script" ]] || die "prepare runs from a file (sudo bash install.sh prepare ...)"
  mkdir -p "$LOG_DIR"
  LOG="$LOG_DIR/prepare-$RUN_TS.log"
  install -m 0600 /dev/null "$LOG"
  exec > >(tee -a "$LOG") 2>&1
  log "teslalinux prepare $RUN_TS: a release made ready while the app keeps running"
  # a background job: the app, the display stream and the car link keep the CPU and the disk
  renice -n 19 -p $$ >/dev/null 2>&1 || true
  ionice -c 3 -p $$ >/dev/null 2>&1 || true
  local t0=$SECONDS cur pd rc
  resolve_dist
  cur=$(readlink -f "$PREFIX" 2>/dev/null || true)
  if [[ "$DIST_DIR" == "$cur" ]]; then log "$DIST_DIR is the running release: nothing to prepare"; return 0; fi
  # the dist (~150 MB; a payload-only one hard-links the runtime), ART's cache (~400 MB), the kept previous one
  local free_kb need_kb=1500000
  [[ "${DIST_IS_PAYLOAD:-0}" == 1 ]] && need_kb=600000
  free_kb=$(df --output=avail -k "$STATE_DIR" | tail -1)
  (( free_kb > need_kb )) || die "less than $((need_kb / 1000)) MB free on $STATE_DIR: not prepared"
  unpack_dist
  prepare_packages
  pd=$(prep_dir "$DIST_DIR")
  rm -rf "$pd"
  # the launcher and override tools the install will put in place: the dist's payload, or --payload's
  local payload="$DIST_DIR/share/teslalinux"
  [[ -n "$PAYLOAD_OVERRIDE" ]] && payload=$(readlink -f "$PAYLOAD_OVERRIDE")
  if [[ $PREWARM == 1 ]]; then
    log "  ART's boot image and the app's code for $DIST_DIR (minutes on a Pi 4; the app keeps running)"
    rc=0
    unshare --mount --propagation private bash "$script" __art-build "$pd/home" "$DIST_DIR" "$payload" || rc=$?
    rmdir /run/teslalinux-prepare.* 2>/dev/null || true
    case "$rc" in
      0) printf 'dist=%s\napp=%s\ncompiled=1\n' "$DIST_DIR" "$(app_key)" > "$pd/home/.cache/art/.teslalinux" ;;
      2) printf 'dist=%s\napp=\ncompiled=0\n' "$DIST_DIR" > "$pd/home/.cache/art/.teslalinux"
         warn "  the app's code was not compiled now (no app, or it failed); the install compiles it" ;;
      *) rm -rf "$pd"; warn "  ART's boot image was not built now; the install builds it" ;;
    esac
  fi
  log "prepared $DIST_DIR in $((SECONDS - t0)) s: installing it now only switches"
}

# ================================================================ steps
unpack_dist() {
  [[ -n "${DIST_FILE:-}" && ! -d "$DIST_DIR" ]] || return 0
  local tmp="$DIST_DIR.tmp-$$"
  rm -rf "$tmp"; mkdir -p "$tmp"
  if [[ "${DIST_IS_PAYLOAD:-0}" == 1 ]]; then
    local cur cur_rt
    cur=$(readlink -f "$PREFIX" 2>/dev/null || true)
    [[ -n "$cur" && -f "$cur/MANIFEST" ]] || die "payload tarball requires an installed dist at $PREFIX"
    cur_rt=$(sed -n 's/^runtime_sha256=//p' "$cur/MANIFEST" 2>/dev/null | head -1)
    [[ -n "${DIST_RUNTIME_SHA:-}" && "$cur_rt" == "$DIST_RUNTIME_SHA" ]] \
      || die "payload tarball runtime ($DIST_RUNTIME_SHA) does not match installed dist (${cur_rt:-none})"
    log "  unpacking payload into $DIST_DIR (hard-linking unchanged runtime from $cur)"
    cp -al "$cur/." "$tmp/"
    rm -rf "$tmp/MANIFEST" "$tmp/.dist-sha256" "$tmp/share/teslalinux"
    tar $TAR_Z -xf "$DIST_FILE" -C "$tmp" --strip-components=1 --no-same-owner
  else
    log "  unpacking into $DIST_DIR"
    tar $TAR_Z -xf "$DIST_FILE" -C "$tmp" --strip-components=1 --no-same-owner
  fi
  printf '%s\n' "$DIST_SHA" > "$tmp/.dist-sha256"
  mv "$tmp" "$DIST_DIR"
}

step_dist() {
  if [[ -z "${DIST_FILE:-}" ]]; then log "  keeping $DIST_DIR"; return 0; fi
  unpack_dist
  local cur; cur=$(readlink -f "$PREFIX" 2>/dev/null || true)
  if [[ "$cur" != "$DIST_DIR" ]]; then
    log "  $PREFIX -> $DIST_DIR (was ${cur:-none})"
    # this run's backup set records the dist it replaces even when no other file changes, so
    # `teslalinux rollback` (and the release updater, docs/SYSTEM-UPDATES.md) returns to it
    ensure_bk
    ln -sfn "$DIST_DIR" "$PREFIX.new"
    mv -T "$PREFIX.new" "$PREFIX"
    # ART's cached boot image and app code belong to the old jars: kept for going back, and the new
    # dist's taken in when `prepare` made it
    art_switch "$cur" "$DIST_DIR"
  fi
  # the ATL stack's libraries (lib, lib/art) for the loader and dex2oat; tacomp uses its RUNPATH
  put_str /etc/ld.so.conf.d/teslalinux.conf 0644 "$PREFIX/lib\n$PREFIX/lib/art\n"
  ldconfig
  # keep the current dist and the one the latest backup set returns to; drop older ones
  local keep_prev="" d
  keep_prev=$(cat "$(ls -1d "$BACKUP_ROOT"/2* 2>/dev/null | tail -1)/dist.before" 2>/dev/null || true)
  for d in "$DISTS"/*; do
    [[ -d "$d" ]] || continue
    case "$d" in "$DIST_DIR"|"$keep_prev"|"${RUN_DIST_BEFORE:-/none}") continue ;; esac
    log "  removing the old dist $d"; rm -rf "$d"
  done
}

step_packages() {
  export DEBIAN_FRONTEND=noninteractive
  local want=() avail_want=() need=() avail=() missing=() p
  read -r -a want <<<"$(manifest_get packages) ${RUNTIME_PKGS[*]}"
  for p in "${want[@]}"; do
    # never build tools or desktop compositors on the car
    case "$p" in *-dev|gcc|gcc-*|g++|g++-*|cpp|openjdk-*|default-jdk*|cage|weston) warn "  not installing build/desktop package $p"; continue ;; esac
    avail_want+=("$p")
  done
  # Fast path (release updates): check dpkg status in one call; if every runtime package is already
  # installed, skip apt-get update, apt-cache show loops, and apt-get install completely.
  if [[ ${#avail_want[@]} -gt 0 ]]; then
    declare -A INSTALLED_PKGS=()
    local pkg st
    while IFS=$'\t' read -r pkg st; do
      [[ "$st" == ii* ]] && INSTALLED_PKGS["$pkg"]=1   # db:Status-Abbrev is "ii " (three columns)
    done < <(dpkg-query -W -f='${Package}\t${db:Status-Abbrev}\n' "${avail_want[@]}" 2>/dev/null || true)
    for p in "${avail_want[@]}"; do
      [[ -n "${INSTALLED_PKGS[$p]:-}" ]] || need+=("$p")
    done
  fi
  if [[ ${#need[@]} -gt 0 ]]; then
    REBOOT_REQUIRED=1
    # If `prepare` already cached the .debs in /var/cache/apt/archives, install offline without apt-get update.
    log "  installing ${#need[@]} missing package(s): ${need[*]}"
    if ! apt-get install -y -q --no-install-recommends --no-download "${need[@]}" >/dev/null 2>&1; then
      log "  apt-get update"
      if ! run_progress "updating the package lists" apt-get update -q; then
        tail -5 "$PROGRESS_OUT" | sed 's/^/  /'
        rm -f "$PROGRESS_OUT"
        die "apt-get update failed"
      fi
      rm -f "$PROGRESS_OUT"
      if ! apt-get install -y -q --no-install-recommends "${need[@]}"; then
        for p in "${need[@]}"; do
          if apt-cache show "$p" >/dev/null 2>&1; then avail+=("$p"); else missing+=("$p"); fi
        done
        if [[ ${#missing[@]} -gt 0 ]]; then
          die "packages not available from this system's apt sources: ${missing[*]} (Raspberry Pi OS trixie arm64 has them; check /etc/apt/sources.list.d)"
        fi
        apt-get install -y -q --no-install-recommends "${avail[@]}"
      fi
    fi
  else
    log "  all ${#avail_want[@]} runtime packages already installed"
  fi
  # Debian starts these with their default configs at install; ours are written below and they
  # start at the next boot (the hotspot takes the Wi-Fi interface only then); with nothing installed
  # now (an update) the running ones are ours and keep serving the car page
  if [[ ${#need[@]} -gt 0 ]]; then
    systemctl stop dnsmasq 2>/dev/null || true
    systemctl stop nginx 2>/dev/null || true
  fi
}

step_user() {
  REBOOT_REQUIRED=1
  id tesla >/dev/null 2>&1 || useradd -r -m -d "$TESLA_HOME" -s /usr/sbin/nologin tesla
  usermod -aG video,render,input,audio tesla
  put_str /etc/tmpfiles.d/tesla.conf 0644 'd /run/tesla 0700 tesla tesla -\n'
  systemd-tmpfiles --create /etc/tmpfiles.d/tesla.conf
  # Android apps open fonts by their Android path (uninstall removes /system/fonts)
  install -d /system/fonts
  local f
  for f in /usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/*.ttf /usr/share/fonts/truetype/noto/*.ttf; do
    [[ -f "$f" ]] && ln -sf "$f" /system/fonts/
  done
  return 0
}

step_files() {
  local P=$PAYLOAD f
  install -d -m 0755 /etc/teslalinux "$LIB" "$LIB/apps" "$LIB/check" /usr/share/teslalinux "$STATE_DIR" "$LOG_DIR"
  install -d -m 0750 -o tesla -g tesla "$STATE_DIR/state"
  install -d -m 0755 -o tesla -g tesla "$APPS"
  # the templates teslalinux-render reads (at boot too, teslalinux-netconfig.service)
  rm -rf /usr/share/teslalinux/templates; install -d /usr/share/teslalinux/templates
  cp -r "$P/host/phase1-pios/etc/." /usr/share/teslalinux/templates/
  install -m 0644 "$P/host/phase1-pios/env" /usr/share/teslalinux/env.template
  for f in teslalinux-render teslalinux-restart-app teslalinux-set-locale teslalinux-set-keyboard teslalinux-set-app-interface teslalinux-network \
           teslalinux-system-update teslalinux-uplink teslalinux-usb-quirks teslalinux-dexopt teslalinux-set-gpu-speed teslalinux-boottime teslalinux-logs teslalinux-clockguard teslalinux-clock-wait teslalinux-login-guard teslalinux-set-diagnostics teslalinux-diag; do
    put_file "$P/host/$f" "/usr/local/bin/$f" 0755
  done
  put_file "$P/host/phase1-pios/teslalinux-apply-display" /usr/local/bin/teslalinux-apply-display 0755
  put_file "$P/host/phase1-pios/teslalinux-atl" /usr/local/bin/teslalinux-atl 0755
  put_file "$P/host/tls/teslalinux-tls" /usr/local/bin/teslalinux-tls 0755
  # the system CAs in Android's layout, where the apps' TLS provider (Conscrypt) reads them
  # (host/teslalinux-android-cacerts), kept current after every update-ca-certificates
  put_file "$P/host/teslalinux-android-cacerts" /usr/local/bin/teslalinux-android-cacerts 0755
  put_str /etc/ca-certificates/update.d/teslalinux-android-cacerts 0755 '#!/bin/sh\n# teslalinux: the system CAs as /etc/ssl/certs/android for the apps (teslalinux-android-cacerts)\nexec /usr/local/bin/teslalinux-android-cacerts >/dev/null\n'
  if ! /usr/local/bin/teslalinux-android-cacerts --check >/dev/null 2>&1; then
    /usr/local/bin/teslalinux-android-cacerts || warn "the apps' CA store was not written (teslalinux-android-cacerts)"
  fi
  install -m 0644 "$P/services/gps/gps.py" "$P/services/audio/audio.py" "$P/services/api/api.py" "$P/services/api/tlprops.py" "$P/services/api/sentrylogs.py" "$LIB/"
  # PalGate gates (docs/GATES.md); the linked account lives in $STATE_DIR/gates, the service user's alone
  install -m 0644 "$P/services/gates/gates.py" "$P/services/gates/palgate.py" "$P/services/gates/tlqr.py" "$LIB/"
  install -d -m 0700 -o tesla -g tesla "$STATE_DIR/gates"
  # the car's own link (docs/TESLA-LINK.md): teslalinux-carkey ($PREFIX/bin, root) keeps the car's VIN
  # and the read-only key root-only; the follow service drives Waze with Grok's code ($LIB/grok)
  install -d -m 0700 "$STATE_DIR/carkey"
  # saved log snapshots (host/teslalinux-logs, Settings > Device > Logs): root writes, the API reads
  install -d -m 0750 -o root -g tesla "$STATE_DIR/logs"
  install -m 0644 "$P/services/carsync/carsync.py" "$LIB/"
  [[ -x "$PREFIX/bin/teslalinux-carkey" ]] || warn "teslalinux-carkey is not in this dist: Settings > Tesla stays unavailable"
  # Grok remote control (docs/GROK.md): the MCP service, its action log (the service user's alone),
  # and the root helper that stores its settings and the tunnel token (root-only)
  install -d -m 0755 "$LIB/grok"
  install -m 0644 "$P/services/grok/grok.py" "$P/services/grok/mcpserver.py" "$P/services/grok/accessjwt.py" \
    "$P/services/grok/waze.py" "$P/services/grok/cfsetup.py" "$P/services/grok/cfoauth.py" \
    "$P/services/grok/carlink.py" "$P/services/grok/flows.py" "$P/services/grok/stops.py" "$P/services/grok/routes.py" \
    "$P/services/grok/controls.py" "$P/services/grok/info.py" "$P/services/grok/places.py" "$P/services/grok/locate.py" \
    "$P/services/grok/maplinks.py" "$P/services/grok/gatectl.py" "$LIB/grok/"
  # the hand-written MCP layer before the MCP SDK: it would shadow the SDK's mcp package
  rm -f "$LIB/grok/mcp.py"
  install -d -m 0700 -o tesla -g tesla "$STATE_DIR/grok"
  put_file "$P/host/teslalinux-set-grok" /usr/local/bin/teslalinux-set-grok 0755
  install -m 0644 "$P/tools/atl-vm/mk-android-tzdata.py" "$LIB/mk-android-tzdata.py"
  # the app's log on its way to the journal, and its start for the car page (GET /api/appState)
  install -m 0644 "$P/host/teslalinux-app-log-watch.py" "$LIB/app-log-watch.py"
  # the car map's Graphite colours: ATL's file overlay manifest with its verified app versions, and
  # the tool that checks a new version (docs/MAP-COLOURS.md)
  install -d -m 0755 "$LIB/appstyle"
  install -m 0644 "$P/host/appstyle/waze-map-graphite.json" "$LIB/appstyle/"
  install -m 0755 "$P/tools/appstyle/mapskin.py" "$LIB/appstyle/"
  install -m 0755 "$P/tools/apps/install-app.sh" "$P/tools/apps/apk-info.py" "$P/tools/apps/waze-map-pacing.py" "$P/tools/apps/waze-speedometer.py" "$LIB/apps/"
  install -m 0644 "$P/tools/apps/apk_verify.py" "$LIB/apps/"
  # the Waze settings adapter's name maps, one per checked app version (its jar is in the dist)
  rm -rf "$LIB/apps/waze-settings"
  install -d -m 0755 "$LIB/apps/waze-settings/maps"
  install -m 0644 "$P"/tools/apps/waze-settings/maps/*.json "$LIB/apps/waze-settings/maps/"
  install -m 0644 "$P/host/local/check.py" "$P/services/display/test/ws-client.py" "$LIB/check/"
  put_str /etc/sudoers.d/teslalinux 0440 'tesla ALL=(root) NOPASSWD: /usr/local/bin/teslalinux-apply-display, /usr/local/bin/teslalinux-restart-app, /usr/local/bin/teslalinux-set-locale, /usr/local/bin/teslalinux-set-keyboard, /usr/local/bin/teslalinux-set-app-interface, /usr/local/bin/teslalinux-network, /usr/local/bin/teslalinux-system-update, /usr/local/bin/teslalinux-set-gpu-speed, /usr/local/bin/teslalinux-set-grok, /usr/local/bin/teslalinux-logs, /usr/local/bin/teslalinux-set-diagnostics\n'
  if [[ $PUT_CHANGED == 1 ]]; then visudo -cq -f /etc/sudoers.d/teslalinux || die "sudoers check failed for /etc/sudoers.d/teslalinux"; fi
  for f in "${UNITS[@]}" "${OPTIONAL_UNITS[@]}" teslalinux-tls-fetch.service teslalinux-tls-fetch.timer; do
    put_file "$P/host/phase1-pios/etc/systemd/$f" "/etc/systemd/system/$f" 0644
  done
  put_file "$P/host/phase1-pios/etc/NetworkManager/90-teslalinux-tls" /etc/NetworkManager/dispatcher.d/90-teslalinux-tls 0755
  # the network time as soon as an uplink is up (the app waits for it: host/phase1-pios/teslalinux-atl);
  # retry NTP every 2 s instead of systemd-timesyncd's 30 s default if DNS/routing settles right after link-up
  put_file "$P/host/phase1-pios/etc/NetworkManager/93-teslalinux-clock" /etc/NetworkManager/dispatcher.d/93-teslalinux-clock 0755
  put_str /etc/systemd/timesyncd.conf.d/teslalinux.conf 0644 '# teslalinux: retry NTP quickly when an uplink comes up before DNS settles\n[Time]\nConnectionRetrySec=2\n'
  # the release updater (docs/SYSTEM-UPDATES.md): the device updates itself to a new release from
  # Settings > Updates; root's state and settings, the API may only ask it to act (sudoers below)
  install -d -m 0755 "$LIB/releaseupdate" /usr/local/share/doc/teslalinux "$STATE_DIR/release-update"
  install -m 0644 "$P/host/releaseupdate/relgithub.py" "$P/host/releaseupdate/relsystem.py" "$LIB/releaseupdate/"
  install -m 0644 "$P/docs/SYSTEM-UPDATES.md" /usr/local/share/doc/teslalinux/SYSTEM-UPDATES.md
  put_file "$P/host/teslalinux-release-update" /usr/local/bin/teslalinux-release-update 0755
  for f in teslalinux-release-update.service teslalinux-release-update.timer teslalinux-release-update-boot.service \
           teslalinux-release-update-health.service; do
    put_file "$P/host/phase1-pios/etc/systemd/$f" "/etc/systemd/system/$f" 0644
  done
  put_file "$P/host/phase1-pios/etc/NetworkManager/92-teslalinux-release-update" /etc/NetworkManager/dispatcher.d/92-teslalinux-release-update 0755
  local ru=/usr/local/bin/teslalinux-release-update
  put_str /etc/sudoers.d/teslalinux-release-update 0440 "tesla ALL=(root) NOPASSWD: $ru check, $ru download, $ru download --metered, $ru install-now, $ru go-back, $ru auto on, $ru auto off\n"
  if [[ $PUT_CHANGED == 1 ]]; then visudo -cq -f /etc/sudoers.d/teslalinux-release-update || die "sudoers check failed for /etc/sudoers.d/teslalinux-release-update"; fi
  # the apps may scan for Bluetooth LE advertisements through bluetoothd, nothing else (the file says why)
  put_file "$P/host/phase1-pios/etc/dbus-1/teslalinux-bluetooth.conf" /etc/dbus-1/system.d/teslalinux-bluetooth.conf 0644
  if [[ $PUT_CHANGED == 1 ]]; then systemctl reload dbus.service >/dev/null 2>&1 || true; fi
  for f in "$P"/host/phase1-pios/etc/usb_modeswitch.d/*; do
    put_file "$f" "/etc/usb_modeswitch.d/$(basename "$f")" 0644
  done
  # this script, for doctor / status / rollback / uninstall
  put_file "$P/tools/pios/install.sh" "$SELF" 0755
  [[ -f /etc/teslalinux/build-time ]] || date +%s > /etc/teslalinux/build-time
  reload_units_if_changed
}

step_config() {
  local tpl="$PAYLOAD/host/phase1-pios/env" k v line out tv
  declare -A val=()
  local keys=() extra=()
  mapfile -t keys < <(env_keys "$tpl")
  # every key: --set > --config > the installed env > the template
  local all=(); mapfile -t all < <({ env_keys "$tpl"; env_keys "$ENVF"; [[ -n "$CONFIG" ]] && env_keys "$CONFIG"; for v in "${SETS[@]}"; do echo "${v%%=*}"; done; } | awk 'NF && !seen[$0]++')
  for k in "${all[@]}"; do
    case "$k" in LTE_APN|LTE_USER|LTE_PASSWORD|LTE_ROAMING|LTE_ENABLED) continue ;; esac
    if env_has "$tpl" "$k"; then val[$k]=$(env_get "$tpl" "$k"); fi
    if env_has "$ENVF" "$k"; then val[$k]=$(env_get "$ENVF" "$k"); fi
    if [[ -n "$CONFIG" ]] && env_has "$CONFIG" "$k"; then val[$k]=$(env_get "$CONFIG" "$k"); fi
    for v in "${SETS[@]}"; do [[ "${v%%=*}" == "$k" ]] && val[$k]=${v#*=}; done
  done
  # the hotspot password: never the template's placeholder; a random one when none was given
  if [[ -z "${val[AP_PSK]:-}" || "${val[AP_PSK]}" == changeit ]]; then
    val[AP_PSK]=$(openssl rand -base64 24 | tr -dc 'A-Za-z0-9' | cut -c1-16)
    GENERATED_PSK=${val[AP_PSK]}
  fi
  [[ "${val[AP_PSK]}" =~ ^[[:print:]]{8,63}$ ]] || die "AP_PSK must be 8 to 63 printable ASCII characters"
  [[ -n "${val[AP_SSID]:-}" && ${#val[AP_SSID]} -le 32 ]] || die "AP_SSID must be 1 to 32 characters"
  # the Wi-Fi country: the one set for this Pi (raspi-config / Imager put it on the kernel command
  # line) unless one was given or is already installed
  if ! env_has "$ENVF" AP_COUNTRY && { [[ -z "$CONFIG" ]] || ! env_has "$CONFIG" AP_COUNTRY; } && [[ " ${SETS[*]:-} " != *" AP_COUNTRY="* ]]; then
    local rd; rd=$(sed -n 's/.*cfg80211\.ieee80211_regdom=\([A-Z][A-Z]\).*/\1/p' /proc/cmdline)
    [[ -n "$rd" ]] && val[AP_COUNTRY]=$rd
  fi
  [[ "${val[AP_COUNTRY]:-}" =~ ^[A-Z]{2}$ ]] || die "AP_COUNTRY must be a two-letter country code"
  [[ "${val[DEVICE_HOST]:-}" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$ ]] || die "DEVICE_HOST is not a host name"
  [[ "${val[AP_SUBNET]:-}" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || die "AP_SUBNET must be the first three octets (172.16.0)"
  [[ "${val[LTE_RECOVERY]:-on}" =~ ^(on|off)$ ]] || die "LTE_RECOVERY must be on or off"
  [[ "${val[LTE_RECOVERY_POWER_CYCLE]:-auto}" =~ ^(auto|on|off)$ ]] || die "LTE_RECOVERY_POWER_CYCLE must be auto, on or off"
  # the template's text, with the lines whose value differs replaced; keys it lacks appended
  out=$(mktemp)
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Z_][A-Z0-9_]*)= ]]; then
      k=${BASH_REMATCH[2]}
      tv=$(env_get "$tpl" "$k")
      if [[ -n "${val[$k]+x}" && "${val[$k]}" != "$tv" ]]; then line="$k=$(sh_quote "${val[$k]}")"; fi
    fi
    printf '%s\n' "$line"
  done < "$tpl" > "$out"
  declare -A in_tpl=()
  for k in "${keys[@]}"; do in_tpl[$k]=1; done
  for k in "${all[@]}"; do
    case "$k" in LTE_APN|LTE_USER|LTE_PASSWORD|LTE_ROAMING|LTE_ENABLED) continue ;; esac
    [[ -n "${in_tpl[$k]:-}" ]] || extra+=("$k")
  done
  if [[ ${#extra[@]} -gt 0 ]]; then
    printf '\n# settings kept from the installed env, --config and --set\n' >> "$out"
    for k in "${extra[@]}"; do printf '%s=%s\n' "$k" "$(sh_quote "${val[$k]}")" >> "$out"; done
  fi
  # the hotspot password is in it: root and the API (user tesla) only
  put_file "$out" "$ENVF" 0640 root:tesla
  rm -f "$out"
  # LTE: the APN and its credentials, through the same tool as the settings page
  local apn user pass roam
  apn=$(setting LTE_APN); user=$(setting LTE_USER); pass=$(setting LTE_PASSWORD); roam=$(setting LTE_ROAMING)
  if [[ -n "$apn$user$pass$roam" ]]; then
    track /etc/teslalinux/lte.env
    LTE_APN=$apn LTE_USER=$user LTE_PASSWORD=$pass LTE_ROAMING=$roam python3 -c '
import json, os
e = os.environ
lte = {"apn": e["LTE_APN"], "user": e["LTE_USER"], "enabled": True,
       "roaming": e["LTE_ROAMING"].lower() in ("1", "true", "yes", "on")}
if e["LTE_PASSWORD"]:
    lte["password"] = e["LTE_PASSWORD"]
print(json.dumps({"lte": lte}))' | /usr/local/bin/teslalinux-network apply boot || warn "the LTE settings were not applied (teslalinux-network)"
  fi
}

# NetworkManager keyfiles of wired, Wi-Fi and mobile profiles: [ipv6] method=disabled (see step_network)
nm_ipv6_py() { # check|apply FILE: check exits 3 when the profile still has IPv6 on
  python3 - "$@" <<'PY'
import configparser, sys
mode, f = sys.argv[1], sys.argv[2]
p = configparser.ConfigParser(interpolation=None, strict=False)
p.optionxform = str
p.read(f)
if p.get("connection", "type", fallback="") not in ("ethernet", "802-3-ethernet", "wifi", "802-11-wireless", "gsm", "bluetooth"):
    sys.exit(0)
if p.get("ipv6", "method", fallback="") == "disabled":
    sys.exit(0)
if mode == "check":
    sys.exit(3)
if not p.has_section("ipv6"):
    p.add_section("ipv6")
p.set("ipv6", "method", "disabled")
with open(f, "w") as out:
    p.write(out, space_around_delimiters=False)
PY
}
nm_ipv6_off() { # FILE...
  local f
  for f in "$@"; do
    [[ -f "$f" ]] || continue
    nm_ipv6_py check "$f" && continue
    track "$f"
    nm_ipv6_py apply "$f" || { warn "could not turn IPv6 off in $f"; continue; }
    chmod 0600 "$f"
  done
}

step_network() {
  REBOOT_REQUIRED=1
  local ap sub
  ap=$(cfg AP_IFACE); sub=$(cfg AP_SUBNET)
  track /etc/hostapd/hostapd.conf /etc/dnsmasq.conf /etc/nftables.conf
  /usr/local/bin/teslalinux-render --root / --layout pios --env "$ENVF" --only net
  put_str /etc/NetworkManager/conf.d/teslalinux-unmanaged.conf 0644 "[keyfile]\nunmanaged-devices=interface-name:$ap\n"
  # USB modems that are network cards (HiLink sticks, phones over USB tethering: the network drivers
  # of teslalinux-uplink's MODEM_DRIVERS) get DHCP from a profile of their own. NetworkManager's own
  # automatic profile is not made while another wired profile could take the device, and the Imager's
  # Ethernet profile names no interface, so the stick stayed without an address. The higher
  # autoconnect priority wins over such a profile; teslalinux-uplink picks the default route itself.
  put_text /etc/NetworkManager/system-connections/teslalinux-usb-modem.nmconnection 0600 <<'EOF'
[connection]
id=teslalinux-usb-modem
uuid=a95b6979-4948-4f46-b7c7-bdcb626e7caf
type=ethernet
autoconnect=true
autoconnect-priority=10
multi-connect=3

[match]
driver=cdc_ether;cdc_ncm;huawei_cdc_ncm;rndis_host;

[ipv4]
method=auto
route-metric=700

[ipv6]
method=disabled
EOF
  # IPv4 only. The stack needs no IPv6, and a network that advertises an IPv6 route leading nowhere
  # (a home router with only a local fd00:: prefix) makes apps that try IPv6 first hang or fail: Waze's
  # first request (GeoConfig) got NoRouteToHost / timeouts on IPv6 and Waze exited, without trying IPv4.
  # With no IPv6 address on any interface, name lookups return IPv4 addresses only. Loopback keeps
  # IPv6 (Java's sockets are dual-stack); NetworkManager would switch IPv6 back on for every profile
  # that asks for it, so its default and our profiles say disabled.
  put_str /etc/NetworkManager/conf.d/teslalinux-ipv6.conf 0644 '[connection]\nipv6.method=disabled\n'
  nm_ipv6_off /etc/NetworkManager/system-connections/*.nmconnection
  if nmcli -t -f RUNNING general 2>/dev/null | grep -qx running; then nmcli connection reload >/dev/null 2>&1 || true; fi
  put_text /etc/systemd/system/teslalinux-ap-addr.service 0644 <<EOF
[Unit]
Description=teslalinux: static address on $ap
DefaultDependencies=no
# the Wi-Fi driver (brcmfmac on the Pi) creates $ap only after sysinit: wait for the device itself
BindsTo=sys-subsystem-net-devices-$ap.device
After=sys-subsystem-net-devices-$ap.device
Before=hostapd.service dnsmasq.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/rfkill unblock wlan
ExecStart=/usr/sbin/ip addr replace $sub.1/24 dev $ap
ExecStart=/usr/sbin/ip link set $ap up
[Install]
WantedBy=sys-subsystem-net-devices-$ap.device
EOF
  put_str /etc/sysctl.d/90-teslalinux.conf 0644 'net.ipv4.ip_forward=1\nnet.core.rmem_max=8388608\nnet.core.wmem_max=8388608\nnet.ipv6.conf.all.disable_ipv6=1\nnet.ipv6.conf.default.disable_ipv6=1\nnet.ipv6.conf.lo.disable_ipv6=0\n'
  sysctl -q -p /etc/sysctl.d/90-teslalinux.conf >/dev/null 2>&1 || true
  if [[ -e /etc/sysctl.d/91-teslalinux-vm.conf ]]; then track /etc/sysctl.d/91-teslalinux-vm.conf; rm -f /etc/sysctl.d/91-teslalinux-vm.conf; fi
  # hostapd, dnsmasq and nginx serve the car on the hotspot and need no uplink, but Debian's units
  # order them after network.target / network-online.target, that is after NetworkManager (about 4 s
  # on a Pi 4, its netplan regeneration included): the hotspot and the page came up at 11 s although
  # the hotspot's address is set at 6.7 s. A drop-in cannot take an After= away, so these are the
  # vendor units with only those targets removed, regenerated from them on every run (the step's
  # inputs include them); uninstall removes them and the vendor units apply again.
  local u
  for u in hostapd dnsmasq nginx; do
    if [[ -L /etc/systemd/system/$u.service ]]; then unit_set unmask "$u.service"; fi
  done
  local tmpd; tmpd=$(mktemp -d)
  python3 - "$tmpd" <<'PY'
import os, re, sys
out_dir = sys.argv[1]
drop = {"network.target", "network-online.target"}
for u in ("hostapd", "dnsmasq", "nginx"):
    src = f"/usr/lib/systemd/system/{u}.service"
    if not os.path.isfile(src):
        src = f"/lib/systemd/system/{u}.service"
    if not os.path.isfile(src):
        continue
    out = [f"# teslalinux (tools/pios/install.sh): {src} without network.target / network-online.target",
           "# (the car's hotspot needs no uplink); regenerated from it on every install run"]
    section = ""
    for line in open(src).read().splitlines():
        m = re.match(r"\s*\[(.+)\]\s*$", line)
        if m:
            section = m.group(1)
        elif section == "Unit":
            m = re.match(r"(After|Before|Wants|Requires|BindsTo|PartOf|Requisite)=(.*)$", line)
            if m:
                units = [w for w in m.group(2).split() if w not in drop]
                if not units:
                    continue
                line = "%s=%s" % (m.group(1), " ".join(units))
        out.append(line)
    with open(os.path.join(out_dir, f"{u}.service"), "w") as f:
        f.write("\n".join(out) + "\n")
PY
  for u in hostapd dnsmasq nginx; do
    if [[ -f "$tmpd/$u.service" ]]; then put_file "$tmpd/$u.service" "/etc/systemd/system/$u.service" 0644; fi
  done
  rm -rf "$tmpd"
  put_str /etc/systemd/system/dnsmasq.service.d/teslalinux.conf 0644 '[Unit]\nAfter=teslalinux-ap-addr.service\nWants=teslalinux-ap-addr.service\n'
  put_str /etc/systemd/system/hostapd.service.d/teslalinux.conf 0644 '[Unit]\nAfter=teslalinux-ap-addr.service\nWants=teslalinux-ap-addr.service\n[Service]\nRestart=always\nRestartSec=1\n'
  # LTE: ModemManager off the critical path
  put_str /etc/systemd/system/ModemManager.service.d/teslalinux.conf 0644 '[Unit]\nAfter=hostapd.service nginx.service\n'
  reload_units_if_changed
}

step_tls() {
  local b=/usr/share/teslalinux/tls
  install -d -m 0755 "$STATE_DIR/tls-state"
  # the shared car certificate as published when this release was built (pack-dist.sh), so the car
  # page works before the Pi's first uplink; teslalinux-tls init installs a pair only if it passes
  # every check and is newer than the one installed, and teslalinux-tls-fetch.timer keeps it current
  rm -rf "$b"
  if [[ -s "$PAYLOAD/tls/current/fullchain.pem" || -s "$PAYLOAD/tls/standby/fullchain.pem" ]]; then
    install -d -m 0700 "$b"
    cp -r "$PAYLOAD/tls/." "$b/"
    chmod -R go-rwx "$b"
  else
    warn "this release carries no certificate pairs: the Pi fetches them on its first uplink (self-signed until then)"
  fi
  # no nginx test/reload here: step_web renders the site, tests it and restarts nginx next
  TLS_NO_RELOAD=1 /usr/local/bin/teslalinux-tls init
}

step_web() {
  local f
  install -d /var/www/teslalinux
  rsync -a --delete "$PAYLOAD/web/" /var/www/teslalinux/
  # stamp ?v=<hash> and precompress .gz when installing from an unstamped repo checkout (no-op if pack-dist.sh already did it)
  if [[ -f "$PAYLOAD/tools/web/prepare-web.py" && ! -f /var/www/teslalinux/js/core/app.js.gz ]]; then
    python3 "$PAYLOAD/tools/web/prepare-web.py" /var/www/teslalinux >/dev/null || warn "prepare-web.py failed; serving uncompressed assets"
  fi
  track /etc/nginx/sites-available/teslalinux /etc/nginx/sites-enabled/teslalinux /etc/nginx/sites-enabled/default /etc/teslalinux/display.env
  for f in teslalinux-tls.inc teslalinux-mime.inc teslalinux-static.inc teslalinux-app.inc teslalinux-nocache.inc teslalinux-api.inc teslalinux-ws.inc; do
    track "/etc/nginx/$f"
  done
  /usr/local/bin/teslalinux-render --root / --layout pios --env "$ENVF" >/dev/null
  ln -sfn /etc/nginx/sites-available/teslalinux /etc/nginx/sites-enabled/teslalinux
  rm -f /etc/nginx/sites-enabled/default
  local nginx_out
  nginx_out=$(nginx -t 2>&1) || { printf '%s\n' "$nginx_out" | sed 's/^/  /'; die "nginx -t failed"; }
  printf '%s\n' "$nginx_out" | sed 's/^/  /'
  reload_units_if_changed
  systemctl restart nginx
}

step_audio() {
  REBOOT_REQUIRED=1
  # the sink the app plays into (the default sink); its sound goes to the car (audio.py records its
  # monitor for the car page's stream), hence the form factor: ATL's AudioManager reports it as the
  # car's audio bus (AudioDeviceInfo.TYPE_BUS)
  put_text /etc/pipewire/pipewire.conf.d/teslalinux-sink.conf 0644 <<'EOF'
context.objects = [
  { factory = adapter
    args = { factory.name = support.null-audio-sink node.name = "android" node.description = "Car"
             device.form-factor = "car" media.class = Audio/Sink
             object.linger = true audio.position = [ FL FR ] audio.rate = 48000
             priority.session = 3000 priority.driver = 3000 }
  }
]
EOF
  # the Pi's own outputs (the 3.5 mm jack, USB sound cards) are seen, never the default sink ("android"
  # stays it): audio.py carries the app's sound to one of them when Settings > Audio asks for it.
  # HDMI never has anything attached; no Bluetooth
  put_text /etc/wireplumber/wireplumber.conf.d/teslalinux.conf 0644 <<'EOF'
wireplumber.profiles = {
  main = {
    monitor.alsa-midi = disabled
    monitor.bluez = disabled
    monitor.v4l2 = disabled
    monitor.libcamera = disabled
  }
}
monitor.alsa.properties = {
  # no other sound server competes for the cards: no D-Bus device reservation
  alsa.reserve = false
}
monitor.alsa.rules = [
  { matches = [ { device.name = "~alsa_card.platform-.*hdmi.*" } ]
    actions = { update-props = { device.disabled = true } } }
  { matches = [ { node.name = "~alsa_output.*" } ]
    actions = { update-props = { priority.session = 1000 priority.driver = 1000 session.suspend-timeout-seconds = 3 } } }
  { matches = [ { node.name = "~alsa_input.*" } ]
    actions = { update-props = { priority.session = 1000 priority.driver = 1000 } } }
]
EOF
  # ALSA "default" -> PipeWire: ATL's AudioTrack (snd_pcm_open "default") reaches the null sink
  put_str /etc/asound.conf 0644 '# teslalinux: every ALSA client plays through PipeWire\npcm.!default { type pipewire }\nctl.!default { type pipewire }\n'
  # PipeWire runs as system units for tesla in /run/tesla (teslalinux-pipewire*.service), no user session
  loginctl disable-linger tesla 2>/dev/null || true
}

step_display() {
  local m; m=$(model)
  # Pi 4: tacomp renders with GLES on V3D (/dev/dri/renderD128) and encodes on the VPU's V4L2 M2M
  # encoder (/dev/video11; TACOMP_ENCODER comes from display.env, m2m-jpeg by default); the app's GTK
  # draws with its GL renderer ("ngl": GTK 4.18 removed "gl")
  log "  $m: WLR_RENDERER=gles2, GSK_RENDERER=ngl"
  put_str /etc/systemd/system/tacomp.service.d/20-model.conf 0644 "# teslalinux install: $m\n[Service]\nEnvironment=WLR_RENDERER=gles2\n"
  put_str /etc/systemd/system/teslalinux-atl.service.d/20-model.conf 0644 "# teslalinux install: $m\n[Service]\nEnvironment=GSK_RENDERER=ngl\n"
  # the test VM's software-rendering drop-ins (tools/debian/carstack.sh --vm) never belong on a Pi
  local f
  for f in /etc/systemd/system/tacomp.service.d/50-vm.conf /etc/systemd/system/teslalinux-atl.service.d/50-vm.conf; do
    if [[ -e "$f" ]]; then track "$f"; rm -f "$f"; UNIT_CHANGED=1; fi
  done
  reload_units_if_changed
}

step_appupdate() {
  local tl=none f
  [[ -x "$PREFIX/bin/tlplay" ]] && tl="$PREFIX/bin/tlplay"
  for f in /usr/local/bin/tlplay /usr/local/bin/teslalinux-appupdate /etc/systemd/system/teslalinux-appupdate.service \
           /etc/systemd/system/teslalinux-appupdate.timer /etc/systemd/system/teslalinux-appupdate-boot.service \
           /etc/systemd/system/teslalinux-appupdate-health.service /etc/NetworkManager/dispatcher.d/91-teslalinux-appupdate \
           /etc/sudoers.d/teslalinux-appupdate; do
    track "$f"
  done
  sh "$PAYLOAD/tools/appupdate/install.sh" --tlplay "$tl" --no-enable
  UNIT_CHANGED=1
  # a first install has no installed app to compare the signer with: Waze's is pinned
  put_str /etc/teslalinux/appupdate.env 0644 "# teslalinux install: the signing certificate a first Waze install must have\nAPPUPDATE_FIRST_SIGNER=$WAZE_SIGNER\n"
  # the update source (the settings page changes it later): APKPure when asked for or when there is
  # a downloader, uploads only with --waze none or without tlplay
  local settings="$STATE_DIR/state/appupdate.json" src=""
  case "$WAZE_MODE" in
    apkpure) src=apkpure ;;
    none) src=manual ;;
    *) if [[ ! -f "$settings" && $tl == none ]]; then src=manual; fi ;;
  esac
  if [[ $tl == none && $src == apkpure ]]; then src=manual; fi
  if [[ -n "$src" ]]; then
    SRC=$src python3 -c '
import json, os, sys
p = sys.argv[1]
try:
    s = json.load(open(p))
except (OSError, ValueError):
    s = {}
s["source"] = os.environ["SRC"]
json.dump(s, open(p, "w"), indent=1, sort_keys=True)' "$settings"
    chown tesla:tesla "$settings"; chmod 0644 "$settings"
    log "  update source: $src"
  fi
  # a version pin (--waze-version): the download below and every later check fetch exactly it
  if [[ -n "$WAZE_PIN" ]]; then
    local name=""
    # its name, when it is one tools/apps/waze-map-pacing.py is verified for (VERIFIED_NAMES)
    name=$(python3 -c 'import importlib.util, sys
s = importlib.util.spec_from_file_location("p", sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
print(getattr(m, "VERIFIED_NAMES", {}).get(int(sys.argv[2]), ""))' "$LIB/apps/waze-map-pacing.py" "$WAZE_PIN" 2>/dev/null || true)
    if [[ $WAZE_PIN == latest ]]; then
      /usr/local/bin/teslalinux-appupdate pin latest >/dev/null
    else
      /usr/local/bin/teslalinux-appupdate pin "$WAZE_PIN" $name >/dev/null
    fi
    [[ -f "$settings" ]] && { chown tesla:tesla "$settings"; chmod 0644 "$settings"; }
    log "  Waze version: ${name:-$WAZE_PIN}"
  fi
}

apk_signer() { # APK: the verified signer (APK Signature Scheme v3/v2), or nothing
  python3 -c 'import sys; sys.path.insert(0, "/usr/local/lib/teslalinux/apps"); import apk_verify; print(apk_verify.verify(sys.argv[1], 32)[1])' "$1" 2>/dev/null || true
}
step_waze() {
  local installed=""
  [[ -f "$APPS/com.waze/base.apk" ]] && installed=1
  case "$WAZE_MODE" in
    apk)
      local t; t=$(mktemp -d); chmod 0755 "$t"
      if [[ -d "$APK" ]]; then cp "$APK"/*.apk "$t/"; else cp "$APK" "$t/"; fi
      chmod -R a+rX "$t"
      local base="$t/base.apk"
      if [[ ! -d "$APK" ]]; then unzip -p "$APK" base.apk > "$t/.base-check.apk" 2>/dev/null && base="$t/.base-check.apk"; fi
      if [[ -f "$base" ]]; then
        local sg; sg=$(apk_signer "$base")
        if [[ "$sg" != "$WAZE_SIGNER" ]]; then
          rm -rf "$t"; die "--apk: base.apk is not Waze signed by Waze's certificate (signer ${sg:-unverifiable})"
        fi
      fi
      rm -f "$t/.base-check.apk"
      local src="$t"; [[ -d "$APK" ]] || src="$t/$(basename "$APK")"
      runuser -u tesla -- env APPS_DIR="$APPS" sh "$LIB/apps/install-app.sh" "$src" --no-restart
      rm -rf "$t" "$TESLA_HOME"/.cache/art/*/*base* 2>/dev/null || true
      WAZE_STATUS="installed from $(basename "$APK")"
      ;;
    apkpure)
      if [[ ! -x /usr/local/bin/tlplay ]]; then
        warn "tlplay is not in this dist: no download. Install Waze with --apk PATH, or upload it on the car page (Settings)."
        WAZE_STATUS="not installed (no downloader in this dist; use --apk or the car page's upload)"
        return 0
      fi
      log "  APKPure: looking up Waze (verified against Waze's signer, staged for the next start)"
      local out rc=0
      out=$(set -a; . /etc/teslalinux/appupdate.env; set +a; /usr/local/bin/teslalinux-appupdate stage --force 2>&1) || rc=$?
      printf '%s\n' "$out" | tail -5 | sed 's/^/  /'
      if [[ $rc != 0 && -z "$installed" ]]; then
        warn "Waze was not downloaded now; the updater retries hourly (teslalinux-appupdate status), or use --apk / the car page's upload"
        WAZE_STATUS="pending download (teslalinux-appupdate status)"
      else
        WAZE_STATUS=$(printf '%s\n' "$out" | tail -1)
      fi
      ;;
    *)
      if [[ -n "$installed" ]]; then WAZE_STATUS="installed"
      else WAZE_STATUS="not installed: upload it on the car page (Settings), or run again with --apk PATH or --waze apkpure"; fi
      ;;
  esac
}

step_prewarm() {
  [[ $PREWARM == 1 ]] || { log "  skipped (--no-prewarm)"; return 0; }
  # ART builds its boot image (the core libraries, AOT) on the first start of any VM; dalvikvm
  # creates the VM before it looks for a class, so a run without one leaves the image in the cache
  # the app's later starts use (ATL uses the same default boot class path). A few minutes on a Pi 4.
  # This step runs when the dist changed or no image exists: whatever is cached is stale, unless
  # `prepare` made it for this dist while the app ran (art_switch took it in): then it is kept, and the
  # app's code too while the app is the one it was compiled with.
  local c="$TESLA_HOME/.cache/art" cur compiled=0
  cur=$(readlink -f "$PREFIX")
  if [[ "$(art_stamp "$c" dist)" == "$cur" ]] && ls "$c"/*/*boot*.art >/dev/null 2>&1; then
    if [[ "$(art_stamp "$c" compiled)" == 1 && "$(art_stamp "$c" app)" == "$(app_key)" ]]; then
      # the override jars were made by this release's tools before step files installed them: newer
      # than those again, or the launcher would make them anew and ART throw the compiled code away
      find "$TESLA_HOME/.cache/teslalinux/app-overrides" -name '*.jar' -exec touch {} + 2>/dev/null || true
      log "  ART's boot image and the app's code were prepared while the app ran: kept"
      return 0
    fi
    log "  ART's boot image was prepared while the app ran; the app changed since: compiling it"
  else
    rm -rf "$c"
    install -d -o tesla -g tesla "$TESLA_HOME/.cache" "$TESLA_HOME/android-data"
    log "  building ART's boot image as tesla (a few minutes on a Pi 4)"
    # -Ximage: the location ATL's runtime uses. ART names the cached image after the image location;
    # dalvikvm alone derives it from its own real path (/opt/teslalinux.d/<dist>/bin/../lib/art/..),
    # ATL from where libart.so was loaded (/opt/teslalinux/lib/art/..), so without this the app's
    # first start built a second image of its own (checked on a Pi 4: ATL takes this one as it is)
    run_progress "building the boot image" runuser -u tesla -- env -i HOME="$TESLA_HOME" \
      PATH="$PREFIX/bin:/usr/bin:/bin" LD_LIBRARY_PATH="$PREFIX/lib" \
      ANDROID_DATA="$TESLA_HOME/android-data" timeout 1800 "$PREFIX/bin/dalvikvm" \
      "-Ximage:$PREFIX/lib/art/../java/dex/art/oat/boot.art" || true
    rm -f "$PROGRESS_OUT"
    if ls "$TESLA_HOME"/.cache/art/*/*boot*.art >/dev/null 2>&1; then
      log "  boot image ready ($(du -sh "$TESLA_HOME/.cache/art" | cut -f1))"
    else
      warn "no boot image was built now; the app's first start builds it"
      return 0
    fi
  fi
  # then the runtime's own code and the app's, as their first start would compile them (the launcher's
  # --compile: android.atl.TlPrewarm in the same class loaders); about 3 minutes for Waze on a Pi 4,
  # which the first start in the car no longer spends
  if [[ -f /var/lib/teslalinux/apps/com.waze/base.apk ]]; then
    log "  compiling Waze as tesla (about 3 minutes on a Pi 4)"
    local t0=$SECONDS
    if run_progress "compiling Waze" runuser -u tesla -- env -i HOME="$TESLA_HOME" PATH=/usr/bin:/bin \
          ATL_PREFIX="$PREFIX" timeout 1800 /usr/local/bin/teslalinux-atl --compile; then
      log "  Waze compiled in $((SECONDS - t0)) s"
      compiled=1
    else
      tail -5 "$PROGRESS_OUT" | sed 's/^/  /'
      warn "Waze was not compiled now; its first start compiles it"
    fi
    rm -f "$PROGRESS_OUT"
  fi
  # whose cache this is (art_switch keeps it for going back to this dist)
  printf 'dist=%s\napp=%s\ncompiled=%s\n' "$cur" "$(app_key)" "$compiled" > "$c/.teslalinux"
}

step_trim() {
  REBOOT_REQUIRED=1
  # off the boot path; disabled, not stopped (this session may depend on some of them until the reboot)
  # (bluetooth.service and hciuart.service stay: Waze's tunnel beacons need bluetoothd, step_enable)
  local trim_units=(NetworkManager-wait-online.service systemd-networkd-wait-online.service apt-daily.timer apt-daily-upgrade.timer
           man-db.timer e2scrub_all.timer rpi-eeprom-update.service raspi-config.service avahi-daemon.service avahi-daemon.socket
           triggerhappy.service triggerhappy.socket cups.service cups.socket serial-getty@ttyS0.service)
  local -a trim_states=() units=()
  local i u
  mapfile -t trim_states < <(systemctl is-enabled "${trim_units[@]}" 2>/dev/null || true)
  if [[ ${#trim_states[@]} -eq ${#trim_units[@]} ]]; then
    for i in "${!trim_units[@]}"; do
      [[ "${trim_states[$i]}" == enabled ]] && units+=("${trim_units[$i]}")
    done
  else
    for u in "${trim_units[@]}"; do
      [[ "$(unit_state "$u")" == enabled ]] && units+=("$u")
    done
  fi
  [[ ${#units[@]} -eq 0 ]] || unit_set disable "${units[@]}"
  # cloud-init (Raspberry Pi Imager's first-boot settings) has done its work by now
  if [[ -d /etc/cloud && ! -e /etc/cloud/cloud-init.disabled ]]; then track /etc/cloud/cloud-init.disabled; touch /etc/cloud/cloud-init.disabled; fi
  # Pi OS's NetworkManager (Ubuntu's netplan patches) writes every netplan-defined connection (the
  # Imager's Ethernet and Wi-Fi) back to /etc/netplan at each start, and each write runs netplan
  # generate and a systemd daemon-reload: about 5 s of a Pi 4 boot, in front of network.target and so
  # of hostapd, dnsmasq and nginx. The same connections as keyfiles (same UUID and settings) skip it;
  # NetworkManager writes connections made later (nmcli) as keyfiles too.
  local y uuid src name dst moved=0
  if compgen -G '/etc/netplan/90-NM-*.yaml' >/dev/null; then
    netplan generate 2>/dev/null || true
    for y in /etc/netplan/90-NM-*.yaml; do
      uuid=${y##*/90-NM-}; uuid=${uuid%.yaml}
      src=$(grep -lx "uuid=$uuid" /run/NetworkManager/system-connections/netplan-*.nmconnection 2>/dev/null | head -1 || true)
      if [[ -z "$src" ]]; then warn "netplan connection $uuid has no generated keyfile; left in netplan"; continue; fi
      name=$(sed -n 's/^id=netplan-//p' "$src" | head -1 | tr -c 'A-Za-z0-9._\n-' '_' || true)
      dst=/etc/NetworkManager/system-connections/${name:-$uuid}.nmconnection
      [[ -e "$dst" ]] && dst=/etc/NetworkManager/system-connections/${name:-x}-$uuid.nmconnection
      track "$dst" "$y"
      (umask 077; sed 's/^id=netplan-/id=/' "$src" > "$dst")
      nm_ipv6_off "$dst"  # IPv4 only (step_network)
      rm -f "$y"
      moved=$((moved + 1))
    done
    if ((moved)); then
      netplan generate 2>/dev/null || true
      nmcli connection reload >/dev/null 2>&1 || true
      log "  NetworkManager: $moved netplan connection(s) now keyfiles in /etc/NetworkManager/system-connections"
    fi
  fi
  # journald in RAM, small: no fs sync at boot, less SD wear
  put_str /etc/systemd/journald.conf.d/teslalinux.conf 0644 '[Journal]\nStorage=volatile\nRuntimeMaxUse=16M\n'
  # udev settle is a common 1-3 s sink; nothing here waits for it
  put_str /etc/systemd/system/systemd-udev-settle.service.d/teslalinux.conf 0644 '[Service]\nExecStart=\nExecStart=/bin/true\n'
  unit_set mask systemd-random-seed.service
  # noatime, commit=30 on the root file system
  if grep -qE '^[^#].*[[:space:]]/[[:space:]]+ext4[[:space:]]+defaults,noatime[[:space:]]' /etc/fstab; then
    track /etc/fstab
    sed -i 's|^\([^#][^[:space:]]*[[:space:]]\{1,\}/[[:space:]]\{1,\}ext4[[:space:]]\{1,\}\)defaults,noatime|\1noatime,commit=30|' /etc/fstab
  fi
  # the performance governor (mains-powered; schedutil's ramp costs boot time)
  put_text /etc/systemd/system/teslalinux-cpufreq.service 0644 <<'EOF'
[Unit]
Description=teslalinux: performance governor
DefaultDependencies=no
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'for g in /sys/devices/system/cpu/cpufreq/policy*/scaling_governor; do echo performance > $g; done'
[Install]
WantedBy=sysinit.target
EOF
  reload_units_if_changed
}

# the boot partition is FAT: no owners or modes to set, the file is rewritten in place
put_boot() { # SRC DEST
  cmp -s "$1" "$2" && return 0
  track "$2"
  cat "$1" > "$2"
  sync "$2" 2>/dev/null || sync
  REBOOT_REQUIRED=1
}
step_boot() {
  local bd cfgf cmdf rtc block tmp
  bd=$(boot_dir); cfgf="$bd/config.txt"; cmdf="$bd/cmdline.txt"
  [[ -f "$cfgf" && -f "$cmdf" ]] || die "no $cfgf / $cmdf"
  rtc=$(rtc_detect)
  # the fast-boot and codec settings of host/rpi4/config.txt for the Pi 4, as one marked block at the
  # end (later lines win); no hdmi_* (nothing is ever attached), the RTC overlay only when one answers
  block="# >>> teslalinux (tools/pios/install.sh rewrites this block) >>>
[pi4]
boot_delay=0
boot_delay_ms=0
disable_splash=1
initial_turbo=60
arm_boost=1"
  if ! grep -qE '^[[:space:]]*dtoverlay=vc4-kms-v3d' "$cfgf"; then block+=$'\ndtoverlay=vc4-kms-v3d'; fi
  block+="
# the VPU's V4L2 M2M encoder (/dev/video11) and Mesa V3D share CMA; 256 MB covers 1088x832
dtoverlay=cma,cma-256
gpu_mem=128
camera_auto_detect=0
display_auto_detect=0
# the 3.5 mm jack (a speaker for the app's sound, Settings > Audio); its card adds nothing measurable at boot
dtparam=audio=on
# Bluetooth stays on (no disable-bt): Waze's tunnel beacons (docs/BEACONS.md). Its firmware loads in
# the kernel off the critical path; hotspot and car page came up no later than without it (Pi 4, Nov 23)
dtparam=i2c_arm=on
enable_uart=0"
  if [[ $rtc == yes ]]; then block+=$'\n# DS3231 RTC on I2C-1 (found at 0x68): TLS works before the uplink sets the clock\ndtoverlay=i2c-rtc,ds3231'; fi
  block+=$'\n[all]\n# <<< teslalinux <<<'
  tmp=$(mktemp)
  awk '/^# >>> teslalinux/ { skip = 1; next } /^# <<< teslalinux <<</ { skip = 0; next } !skip' "$cfgf" > "$tmp"
  printf '%s\n' "$block" >> "$tmp"
  put_boot "$tmp" "$cfgf"
  # the kernel command line: quiet + loglevel=3, and usb-storage leaves LTE sticks in their storage mode
  # to usb_modeswitch (host/teslalinux-usb-quirks; one line, everything else stays)
  local line; line=$(head -1 "$cmdf")
  local new=$line t
  for t in quiet loglevel=3; do [[ " $new " == *" $t "* ]] || new="$new $t"; done
  new=$(/usr/local/bin/teslalinux-usb-quirks cmdline "$new")
  printf '%s\n' "$new" > "$tmp"
  put_boot "$tmp" "$cmdf"
  rm -f "$tmp"
  # now too, for a stick plugged in before the reboot
  /usr/local/bin/teslalinux-usb-quirks apply || warn "usb-storage quirks take effect after the reboot"
  # the RTC sets the system clock at boot
  if [[ $rtc == yes ]]; then
    put_str /etc/udev/rules.d/85-teslalinux-hwclock.rules 0644 'KERNEL=="rtc0", RUN+="/usr/sbin/hwclock --hctosys --utc"\n'
    [[ "$(unit_state fake-hwclock.service)" == enabled ]] && unit_set disable fake-hwclock.service
    log "  DS3231 RTC found on i2c-1"
  elif [[ $rtc == unknown ]]; then
    log "  RTC: I2C comes up after the reboot; run the installer again then to detect a DS3231"
  else
    log "  no RTC on i2c-1: the clock is set once an uplink exists (TLS errors until then)"
  fi
}

step_enable() {
  reload_units_if_changed
  if [[ -L /etc/systemd/system/hostapd.service && "$(readlink /etc/systemd/system/hostapd.service 2>/dev/null)" == /dev/null ]]; then
    systemctl unmask hostapd >/dev/null 2>&1 || true
  fi
  # reenable only when an earlier install left the sysinit.target link, or the unit is not yet enabled
  if [[ -L /etc/systemd/system/sysinit.target.wants/teslalinux-ap-addr.service ]] || [[ "$(unit_state teslalinux-ap-addr.service)" != enabled ]]; then
    unit_set reenable teslalinux-ap-addr.service
  fi
  local en=(hostapd.service dnsmasq.service nftables.service NetworkManager.service
    ModemManager.service nginx.service systemd-timesyncd.service "${UNITS[@]}"
    teslalinux-appupdate.timer teslalinux-appupdate-boot.service teslalinux-appupdate-health.service
    teslalinux-release-update.timer teslalinux-release-update-boot.service teslalinux-release-update-health.service)
  [[ $TRIM == 1 ]] && en+=(teslalinux-cpufreq.service)
  # bluetoothd for the apps' LE scanning (Waze's tunnel beacons); earlier installs disabled it
  case "$(unit_state bluetooth.service)" in ''|not-found) ;; *) en+=(bluetooth.service) ;; esac
  unit_set enable "${en[@]}"
  # a soft block (Pi OS images keep one saved for the onboard controller) keeps the adapter off;
  # systemd-rfkill saves the unblocked state at shutdown
  rfkill unblock bluetooth >/dev/null 2>&1 || true
  # NetworkManager.service's [Install] has Also=NetworkManager-wait-online.service, so enabling it
  # undoes the trim: network-online.target then waits for NetworkManager (about 14 s on a Pi 4) and
  # dnsmasq (Requires=network-online.target in Debian's unit) and nginx come up only after it
  if [[ $TRIM == 1 && "$(unit_state NetworkManager-wait-online.service)" == enabled ]]; then
    unit_set disable NetworkManager-wait-online.service
  fi
  if [[ -n "$(tls_base_url)" ]]; then unit_set enable teslalinux-tls-fetch.timer; fi
  # an earlier provisioning's certificate daemon unit; the timer replaces it
  if [[ -f /etc/systemd/system/teslalinux-tls.service ]]; then
    unit_set disable teslalinux-tls.service; track /etc/systemd/system/teslalinux-tls.service; rm -f /etc/systemd/system/teslalinux-tls.service
    UNIT_CHANGED=1
  fi
  reload_units_if_changed
}

summary() {
  local host ssid psk sub
  host=$(cfg DEVICE_HOST); ssid=$(cfg AP_SSID); sub=$(cfg AP_SUBNET)
  echo
  log "installed: dist $(manifest_get version)${DIST_RELEASE:+ ($DIST_RELEASE)} in $(readlink -f "$PREFIX")"
  log "hotspot: SSID '$ssid' on $(cfg AP_IFACE), country $(cfg AP_COUNTRY), Pi at $sub.1"
  if [[ -n "${GENERATED_PSK:-}" ]]; then
    log "hotspot password (generated, write it down): $GENERATED_PSK"
  else
    log "hotspot password: unchanged (AP_PSK in $ENVF)"
  fi
  log "car page: https://$host/ (in the car's browser, on the hotspot)"
  log "Waze: ${WAZE_STATUS:-unchanged}"
  local served; served=$(cat /etc/teslalinux/tls/served 2>/dev/null || echo none)
  if [[ "$served" == current || "$served" == standby ]]; then
    log "certificate: the shared $host certificate ($served slot), kept current from $(tls_base_url)"
  else
    log "certificate: self-signed until the Pi fetches the shared one from $(tls_base_url) (first uplink)"
  fi
  log "log: $LOG"
  log "after the reboot: sudo teslalinux doctor"
}

cmd_install() {
  parse_install_args "$@"
  [[ $EUID -eq 0 ]] || die "run as root (sudo)"
  banner
  mkdir -p "$LOG_DIR"
  LOG="$LOG_DIR/install-$RUN_TS.log"
  # root only: the summary at the end holds the hotspot password
  install -m 0600 /dev/null "$LOG"
  exec > >(tee -a "$LOG") 2>&1
  log "teslalinux install $RUN_TS ($(model))"
  preflight
  RUN_DIST_BEFORE=$(readlink -f "$PREFIX" 2>/dev/null || true)
  resolve_dist
  run_step dist
  if [[ -n "$PAYLOAD_OVERRIDE" ]]; then PAYLOAD=$(readlink -f "$PAYLOAD_OVERRIDE"); else PAYLOAD="$PREFIX/share/teslalinux"; fi
  [[ -f "$PAYLOAD/tools/pios/install.sh" && -d "$PAYLOAD/host/phase1-pios" ]] || die "no payload in $PAYLOAD (an incomplete dist?)"
  DIST_RELEASE=$(manifest_get release)
  run_step packages
  run_step user
  run_step files
  run_step config
  run_step network
  run_step tls
  run_step web
  run_step audio
  run_step display
  run_step appupdate
  run_step waze
  run_step prewarm
  if [[ $TRIM == 1 ]]; then run_step trim; fi
  run_step boot
  run_step enable
  mkdir -p "$(dirname "$REBOOT_FLAG")"; touch "$REBOOT_FLAG"
  mkdir -p "$(dirname "$REBOOT_NEEDED_FILE")"
  printf '%s\n' "$REBOOT_REQUIRED" > "$REBOOT_NEEDED_FILE"
  log "static health check"
  doctor_static || true
  summary
  case "$REBOOT" in
    yes) log "rebooting"; systemctl reboot ;;
    no) log "reboot to start the car stack: sudo reboot" ;;
    ask) if ask "Reboot now to start the car stack?"; then log "rebooting"; systemctl reboot; else log "reboot to start the car stack: sudo reboot"; fi ;;
  esac
}

# ================================================================ doctor
DOC_FAIL=0 DOC_WARN=0
ok() { printf '  \033[32mOK\033[0m    %s\n' "$*"; }
bad() { printf '  \033[31mFAIL\033[0m  %s\n' "$*"; DOC_FAIL=$((DOC_FAIL + 1)); }
meh() { printf '  \033[33mWARN\033[0m  %s\n' "$*"; DOC_WARN=$((DOC_WARN + 1)); }
info() { printf '  INFO  %s\n' "$*"; }

doctor_static() {
  local f out
  [[ "$(getconf PAGESIZE)" == 4096 ]] && ok "page size 4096" || bad "page size $(getconf PAGESIZE)"
  if [[ -L "$PREFIX" && -x "$PREFIX/bin/android-translation-layer" ]]; then ok "dist $(manifest_get version) at $(readlink -f "$PREFIX")"
  else bad "no dist at $PREFIX"; fi
  [[ -x "$PREFIX/tacomp/bin/tacomp" ]] && ok "tacomp" || bad "no $PREFIX/tacomp/bin/tacomp"
  local elfs=()
  for f in "$PREFIX/bin/android-translation-layer" "$PREFIX/bin/dalvikvm" "$PREFIX/tacomp/bin/tacomp" "$PREFIX"/lib/art/*.so "$PREFIX"/lib/java/dex/*/natives/*.so; do
    [[ -f "$f" ]] && elfs+=("$f")
  done
  if [[ ${#elfs[@]} -gt 0 ]]; then
    out=$(ldd "${elfs[@]}" 2>/dev/null | grep 'not found' || true)
    [[ -z "$out" ]] || bad "missing libraries: $(echo "$out" | awk '{ print $1 }' | sort -u | tr '\n' ' ')"
  fi
  [[ -e /dev/dri/renderD128 ]] && ok "GPU render node /dev/dri/renderD128" || meh "no /dev/dri/renderD128 (vc4-kms-v3d; after the reboot?)"
  [[ -e /dev/video11 ]] && ok "V4L2 M2M encoder /dev/video11" || meh "no /dev/video11 (bcm2835-codec; tacomp falls back to CPU JPEG)"
  local nginx_chk
  if nginx_chk=$(nginx -t 2>&1); then ok "nginx -t"; else bad "nginx -t: $(printf '%s\n' "$nginx_chk" | tail -1)"; fi
  python3 -c 'import websockets, cryptography' 2>/dev/null && ok "python3-websockets & cryptography" || bad "python3 cannot import websockets or cryptography (PalGate gates, Grok's token check)"
  [[ -x "$PREFIX/bin/teslalinux-carkey" ]] && ok "teslalinux-carkey installed" || meh "no $PREFIX/bin/teslalinux-carkey (Settings > Tesla cannot reach the car)"
  if [[ -e "$STATE_DIR/carkey/private.pem" ]]; then
    [[ "$(stat -c '%a %U' "$STATE_DIR/carkey/private.pem")" == "600 root" ]] && ok "car key root-only" || bad "$STATE_DIR/carkey/private.pem is not 0600 root"
  fi
  [[ -x "$PREFIX/bin/cloudflared" ]] && ok "cloudflared $("$PREFIX/bin/cloudflared" --version 2>/dev/null | awk '{ print $3; exit }')" || meh "no $PREFIX/bin/cloudflared (Grok remote control cannot connect)"
  if [[ "$(sed -n 's/^TESLALINUX_GROK_ENABLED=//p' /etc/teslalinux/grok.env 2>/dev/null)" == 1 ]]; then
    [[ "$(stat -c '%a %U' /etc/teslalinux/grok/tunnel.env 2>/dev/null)" == "600 root" ]] && ok "Grok tunnel token root-only" || bad "Grok remote control is on but /etc/teslalinux/grok/tunnel.env is missing or not 0600 root"
  fi
  if [[ -f "$ENVF" ]]; then
    [[ "$(stat -c '%a %U:%G' "$ENVF")" == "640 root:tesla" ]] && ok "$ENVF mode 0640 root:tesla" || meh "$ENVF is $(stat -c '%a %U:%G' "$ENVF") (0640 root:tesla expected)"
    [[ "$(cfg AP_PSK)" != changeit ]] && ok "hotspot password set" || bad "AP_PSK is the placeholder 'changeit'"
  else bad "no $ENVF"; fi
  local u st check_units=("${UNITS[@]}" hostapd.service dnsmasq.service nftables.service nginx.service teslalinux-ap-addr.service teslalinux-appupdate.timer)
  local -a unit_states=()
  mapfile -t unit_states < <(systemctl is-enabled "${check_units[@]}" 2>/dev/null || true)
  if [[ ${#unit_states[@]} -eq ${#check_units[@]} ]]; then
    local i
    for i in "${!check_units[@]}"; do
      st="${unit_states[$i]}"
      [[ "$st" == enabled ]] || bad "${check_units[$i]} is ${st:-missing}, not enabled"
    done
  else
    for u in "${check_units[@]}"; do
      st=$(unit_state "$u")
      [[ "$st" == enabled ]] || bad "$u is ${st:-missing}, not enabled"
    done
  fi
  ok "units checked"
  if [[ -f "$APPS/com.waze/base.apk" ]]; then ok "Waze $(sed -n 's/.*"versionName":"\([^"]*\)".*/\1/p' "$APPS/com.waze/installed.json" 2>/dev/null) installed"
  elif [[ -f "$STATE_DIR/appupdate/pending/base.apk" ]]; then ok "Waze staged; installs at the next start"
  else meh "Waze is not installed (car page upload, --apk or --waze apkpure)"; fi
  if ls "$TESLA_HOME"/.cache/art/*/*boot*.art >/dev/null 2>&1; then ok "ART boot image"; else info "no ART boot image yet (the first app start builds it)"; fi
  if /usr/local/bin/teslalinux-android-cacerts --check >/dev/null 2>&1; then ok "apps' CA store (/etc/ssl/certs/android)"
  else bad "apps' CA store missing or stale: every app HTTPS connection fails (teslalinux-android-cacerts)"; fi
  grep -q '^# >>> teslalinux' "$(boot_dir)/config.txt" && ok "boot config block" || meh "no teslalinux block in $(boot_dir)/config.txt"
  if [[ -x /usr/local/bin/teslalinux-usb-quirks ]]; then
    local miss
    if ! miss=$(/usr/local/bin/teslalinux-usb-quirks check "$(head -1 "$(boot_dir)/cmdline.txt")"); then
      meh "usb-storage may race usb_modeswitch for LTE sticks ($miss not in usb-storage.quirks of $(boot_dir)/cmdline.txt; run the installer again)"
    elif ! miss=$(/usr/local/bin/teslalinux-usb-quirks check "$(cat /proc/cmdline)") && [[ "$(cat /sys/module/usb_storage/parameters/quirks 2>/dev/null)" != *"12d1:1f01:i"* ]]; then
      meh "usb-storage quirks for LTE sticks are in cmdline.txt; they take effect after the reboot"
    else ok "usb-storage leaves LTE sticks in their storage mode to usb_modeswitch"; fi
  fi
}

doctor_live() {
  local u failed
  failed=$(systemctl --failed --no-legend --plain 2>/dev/null | awk '{ print $1 }' | tr '\n' ' ')
  [[ -z "${failed// }" ]] && ok "no failed units" || bad "failed units: $failed"
  for u in teslalinux-ap-addr hostapd dnsmasq nftables nginx tacomp teslalinux-api teslalinux-gps teslalinux-audio teslalinux-pipewire teslalinux-wireplumber teslalinux-dbus teslalinux-gates teslalinux-grok teslalinux-carkey teslalinux-carsync; do
    [[ "$(systemctl is-active "$u" 2>/dev/null)" == active ]] || bad "$u is $(systemctl is-active "$u" 2>/dev/null)"
  done
  ok "core units checked"
  local car
  car=$(curl -s -m 3 http://127.0.0.1:8086/state 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["link"], "-", d["message"])' 2>/dev/null)
  info "car link: ${car:-no answer from teslalinux-carkey}"
  local ap; ap=$(cfg AP_IFACE)
  local hs; hs=$(hostapd_cli -i "$ap" status 2>/dev/null | sed -n 's/^state=//p')
  [[ "$hs" == ENABLED ]] && ok "hotspot on $ap ($(hostapd_cli -i "$ap" status 2>/dev/null | sed -n 's/^ssid\[0\]=//p'))" || bad "hostapd on $ap: ${hs:-no answer}"
  info "network: $(nmcli -t -f DEVICE,TYPE,STATE device 2>/dev/null | grep -v ':unmanaged$' | tr '\n' ' ')"
  info "certificate: $(/usr/local/bin/teslalinux-tls status 2>/dev/null | tr -d '\n' | cut -c1-200)"
  info "app updates: $(/usr/local/bin/teslalinux-appupdate status 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); s=d.get("state",{}); print(d.get("source"), s.get("lastResult"), "-", s.get("lastMessage"))' 2>/dev/null || echo '?')"
  info "release updates: $(/usr/local/bin/teslalinux-release-update status 2>/dev/null | python3 -c 'import json,sys; s=json.load(sys.stdin)["state"]; print(s.get("lastResult"), "-", s.get("lastMessage"))' 2>/dev/null || echo '?')"
  local co; co=$(mktemp)
  if python3 "$LIB/check/check.py" --addr 127.0.0.1 --https-port 443 --http-port 80 --env "$ENVF" --expect-display >"$co" 2>&1; then
    ok "web stack (check.py)"
  else
    bad "web stack (check.py): $(grep -iE 'fail|error' "$co" | head -3 | tr '\n' ' ')"
  fi
  rm -f "$co"
  local fr; fr=$(mktemp -d)
  if timeout 30 python3 "$LIB/check/ws-client.py" --out "$fr" --frames 1 --wait 3 >/dev/null 2>&1 && [[ -n "$(ls "$fr" 2>/dev/null)" ]]; then
    ok "a frame from tacomp ($(ls "$fr" | head -1))"
  else
    bad "no frame from tacomp's display socket"
  fi
  rm -rf "$fr"
  if [[ -f "$APPS/com.waze/base.apk" ]]; then
    local st mark
    st=$(systemctl is-active teslalinux-atl 2>/dev/null || true)
    mark=$(journalctl -b -u teslalinux-atl -o cat --no-pager -q -g MainScreenVisible 2>/dev/null | tail -1 || true)
    if [[ -n "$mark" ]]; then
      ok "Waze reached its main screen this boot"
    elif [[ "$st" == active ]]; then
      info "Waze is running (restarts: $(systemctl show -p NRestarts --value teslalinux-atl)); its main-screen marker is only logged at debug level"
    else
      bad "teslalinux-atl is $st"
    fi
  fi
}

cmd_doctor() {
  local static=0
  [[ "${1:-}" == --static ]] && static=1
  [[ $EUID -eq 0 ]] || die "run as root (sudo teslalinux doctor)"
  log "doctor: $(model)"
  doctor_static
  if [[ $static == 1 ]]; then :
  elif [[ -e "$REBOOT_FLAG" ]]; then info "installed but not rebooted yet: the running checks follow the reboot"
  else doctor_live; fi
  log "doctor: $DOC_FAIL failed, $DOC_WARN warnings"
  [[ $DOC_FAIL == 0 ]]
}

# ================================================================ status / rollback / uninstall
cmd_status() {
  echo "dist:      $(readlink -f "$PREFIX" 2>/dev/null || echo none) ($(manifest_get version))"
  echo "dists:     $(ls -1 "$DISTS" 2>/dev/null | tr '\n' ' ')"
  echo "backups:   $(ls -1 "$BACKUP_ROOT" 2>/dev/null | tr '\n' ' ')"
  echo "steps:"
  [[ -f "$STATE" ]] && sed 's/^/  /' "$STATE" || echo "  (none)"
}

# restore one backup set: replaced files back, created files removed, units to their recorded state
restore_set() { # DIR [first-only-map-name]
  local set=$1 kind p st
  while IFS=$'\t' read -r kind p st; do
    case "$kind" in
      replaced)
        [[ -n "${DONE_PATH[$p]:-}" ]] && continue; DONE_PATH[$p]=1
        mkdir -p "$(dirname "$p")"
        if [[ -L "$set/files$p" || -L "$p" ]]; then rm -f "$p"; cp -a "$set/files$p" "$p"
        # in place (the boot partition is FAT: no owners to restore there)
        else cp -a "$set/files$p" "$p" 2>/dev/null || cp "$set/files$p" "$p"; fi ;;
      created)
        [[ -n "${DONE_PATH[$p]:-}" ]] && continue; DONE_PATH[$p]=1
        rm -f "$p" ;;
      unit)
        [[ -n "${DONE_UNIT[$p]:-}" ]] && continue; DONE_UNIT[$p]=1
        case "$st" in
          masked) systemctl mask "$p" >/dev/null 2>&1 || true ;;
          enabled) systemctl unmask "$p" >/dev/null 2>&1; systemctl enable "$p" >/dev/null 2>&1 || true ;;
          disabled|indirect) systemctl unmask "$p" >/dev/null 2>&1; systemctl disable "$p" >/dev/null 2>&1 || true ;;
          *) systemctl unmask "$p" >/dev/null 2>&1; systemctl disable "$p" >/dev/null 2>&1 || true ;;
        esac ;;
    esac
  done < <(grep -v '^#' "$set/MANIFEST")
}

stop_stack() {
  systemctl stop teslalinux-appupdate.timer teslalinux-appupdate.service teslalinux-release-update.timer 2>/dev/null || true
  systemctl stop "${APP_UNITS[@]}" 2>/dev/null || true
}

cmd_rollback() {
  YES=0
  [[ "${1:-}" == --yes || "${1:-}" == -y ]] && YES=1
  [[ $EUID -eq 0 ]] || die "run as root"
  local set; set=$(ls -1d "$BACKUP_ROOT"/2* 2>/dev/null | tail -1)
  [[ -n "$set" ]] || die "no backup set to roll back to"
  local before; before=$(cat "$set/dist.before" 2>/dev/null || true)
  log "roll back the install run of $(basename "$set"): its file changes, and the dist to ${before:-(unchanged)}"
  if [[ -z "$before" ]]; then
    warn "that run was the first install: rolling it back is the same as uninstall"
    die "use: sudo teslalinux uninstall"
  fi
  [[ -d "$before" ]] || die "the previous dist $before is gone"
  ask "Roll back?" || die "stopped"
  mkdir -p "$LOG_DIR"; LOG="$LOG_DIR/rollback-$RUN_TS.log"; exec > >(tee -a "$LOG") 2>&1
  stop_stack
  declare -gA DONE_PATH=() DONE_UNIT=()
  restore_set "$set"
  local cur; cur=$(readlink -f "$PREFIX" 2>/dev/null || true)
  ln -sfn "$before" "$PREFIX.new"; mv -T "$PREFIX.new" "$PREFIX"
  ldconfig
  # the previous dist's own ART cache, kept at the install (nothing to compile again); its override
  # jars newer than the tools just restored, or the launcher makes them anew at the start (~50 s on a
  # Pi 4) and ART compiles the app again if they come out different
  art_switch "$cur" "$(readlink -f "$before")"
  find "$TESLA_HOME/.cache/teslalinux/app-overrides" -name '*.jar' -exec touch {} + 2>/dev/null || true
  mv "$set" "$BACKUP_ROOT/rolled-back-$(basename "$set")"
  # every step runs again on the next install
  rm -f "$STATE"
  systemctl daemon-reload
  log "rolled back to $(readlink -f "$PREFIX"); reboot to restart the stack (sudo reboot)"
}

cmd_uninstall() {
  local keep=0
  YES=0
  while [[ $# -gt 0 ]]; do
    case "$1" in --keep-data) keep=1 ;; --yes|-y) YES=1 ;; *) die "unknown option $1" ;; esac; shift
  done
  [[ $EUID -eq 0 ]] || die "run as root"
  if [[ $keep == 1 ]]; then
    log "uninstall: system files and units back to before the first install; the app, its data, the settings and the certificates stay"
  else
    log "uninstall: everything, including the app, its data, the settings, the certificates and the tesla user"
  fi
  ask "Uninstall teslalinux?" || die "stopped"
  local pk; pk=$(manifest_get packages)
  stop_stack
  systemctl stop teslalinux-tls-fetch.timer hostapd dnsmasq 2>/dev/null || true
  # Grok remote control: its tunnel (enabled by teslalinux-set-grok, not by an install run), its
  # settings and the root-only token
  systemctl disable --now "${OPTIONAL_UNITS[@]}" teslalinux-grok.service 2>/dev/null || true
  rm -rf /etc/teslalinux/grok /etc/teslalinux/grok.env
  # Share diagnostics (teslalinux-set-diagnostics, not an install run): the journal back in RAM, the
  # kept one deleted
  if [[ -f /etc/systemd/journald.conf.d/zz-teslalinux-diagnostics.conf ]]; then
    rm -f /etc/systemd/journald.conf.d/zz-teslalinux-diagnostics.conf
    systemctl restart systemd-journald.service 2>/dev/null || true
    rm -rf /var/log/journal
  fi
  # every backup set, oldest first: the first record of a path or unit is its state before teslalinux
  declare -gA DONE_PATH=() DONE_UNIT=()
  local set d b sets=()
  # chronological, rolled-back sets at their own time
  mapfile -t sets < <(for d in "$BACKUP_ROOT"/2* "$BACKUP_ROOT"/rolled-back-*; do
    [[ -d "$d" ]] || continue; b=$(basename "$d"); printf '%s %s\n' "${b#rolled-back-}" "$d"; done | sort | awk '{ print $2 }')
  for set in "${sets[@]}"; do
    log "  restoring from $(basename "$set")"
    restore_set "$set"
  done
  # what is teslalinux's as a whole
  rm -rf "${OWNED_DIRS[@]}" "$SELF" "$PREFIX" "$DISTS" /etc/ld.so.conf.d/teslalinux.conf /system/fonts
  rmdir /system 2>/dev/null || true
  ldconfig
  if [[ $keep == 0 ]]; then
    rm -rf /etc/teslalinux "$STATE_DIR" "$LOG_DIR" "$TESLA_HOME"
    userdel tesla 2>/dev/null || true
  else
    rm -rf "$BACKUP_ROOT" "$STATE"
  fi
  systemctl daemon-reload
  log "done. The packages it installed stay (they may be used by other things); to remove them:"
  log "  sudo apt-get remove ${RUNTIME_PKGS[*]} $pk   (check the list first)"
  log "reboot to leave the hotspot configuration behind: sudo reboot"
}

main() {
  # this script may arrive through a pipe (curl | bash): nothing below may read the rest of it
  exec 0</dev/null
  local cmd=install
  # the installed copy (/usr/local/sbin/teslalinux) without arguments only explains itself
  if [[ $# -eq 0 && "$(basename "$0")" == teslalinux ]]; then usage; exit 0; fi
  case "${1:-}" in
    install|prepare|doctor|status|rollback|uninstall|__art-build) cmd=$1; shift ;;
    -h|--help|help) usage; exit 0 ;;
  esac
  case "$cmd" in
    install) cmd_install "$@" ;;
    prepare) cmd_prepare "$@" ;;
    __art-build) cmd_art_build "$@" ;;
    doctor) cmd_doctor "$@" ;;
    status) cmd_status ;;
    rollback) cmd_rollback "$@" ;;
    uninstall) cmd_uninstall "$@" ;;
  esac
}

main "$@"
