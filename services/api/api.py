#!/usr/bin/env python3
"""teslalinux /api on 127.0.0.1:8081: upstream's tesla-android-configuration-manager, route for route.

Mirrors upstream/android-external-tesla-android-configuration-manager/tesla-android-configuration-manager.cpp
so the vendored frontend in web/ runs unchanged:

* GET  /api/configuration   flat JSON of the persist.tesla-android.* properties as numbers (cpp:394-421)
* GET  /api/displayState    width/height/density/refreshRate/quality/resolutionPreset/renderer/
                            isResponsive/isH264/isHeadless/isRearDisplay* as numbers (cpp:591-615);
                            isRearDisplayEnabled/isRearDisplayPrioritised are always 0 (see REAR_DISPLAY_FIELDS)
* POST /api/displayState    JSON with the nine display fields as numbers, else 500 (cpp:617-669); the
                            two rear-display fields may be left out and are not kept (a number
                            when sent, as upstream checks); then the display is reconfigured
                            (configure_virtual_display, cpp:184-268)
* POST /api/<setting>       the raw text/plain body becomes the property value, reply "OK" (cpp:423-590)
* GET  /api/deviceInfo      cpu_temperature, serial_number, device_model, is_modem_detected,
                            is_carplay_detected, release_type, ota_url (cpp:358-384)
* GET  /api/health          200, empty body (cpp:386-388)
* GET  /api/openUpdater     upstream opens Android's system-update screen; see do_GET
* OPTIONS on every route    204 preflight (cpp:160-165); every response carries the CORS headers of
                            the post-routing handler (cpp:673-678)

An addition that changes no upstream shape (a new route, read-only, public data):
* GET /api/certificate  the state of the car's TLS certificate as written by host/tls/teslalinux-tls
                        (served slot, expiry, per-slot status, last fetch result; lastCheck,
                        lastChange, checkSource "dns" | "full") plus daysLeft; the launcher warns
                        from it. There is no write route for anything TLS.

The app updater (tools/appupdate/teslalinux-appupdate, docs/APP-UPDATES.md), new routes only:
* GET  /api/appUpdate          settings + state: installed/latest/pending version, last check and result,
                               "update server unavailable since", rollback notices
* POST /api/appUpdateSettings  JSON with any of source ("apkpure" | "manual" | "play"), autoUpdate,
                               allowMetered, playEnabled (bools), dispenserUrl ("" = Aurora's default,
                               else https://...), pinVersionCode (0 = the latest; else download exactly
                               that version and no newer one) with pinVersionName; 500 on anything else.
                               A changed pin starts a check at once. GET's "pinChoices" lists the
                               versions the page offers to pin: the ones the Map frame rate "Full" is
                               verified for (tools/apps/waze-map-pacing.py) and the installed one
* POST /api/appUpdateCheck     check now (`teslalinux-appupdate kick --force` through one sudoers rule)
* POST /api/appUpdateUpload?name=FILE   a bundle (.apkm/.xapk/.apks/.zip/.apk, at most 400 MB) streamed
                               into `teslalinux-appupdate receive-upload` (root, sudoers); answers its
                               verification result as JSON {ok, state, message}

The GPU speed (new routes only):
* GET  /api/gpuSpeed   {"speed": "standard"|"faster"|"fastest", "pendingRestart": B, "gpuMHz": N,
                       "temperatureC": T, "throttled": "0x..."} (teslalinux-set-gpu-speed status)
* POST /api/gpuSpeed   JSON {"speed": ...}: teslalinux-set-gpu-speed (one sudoers rule) writes the
                       choice and the firmware's config.txt; it applies at the next restart

The keyboard (new routes only):
* GET  /api/keyboard   {"mode": "builtin" | "device"}: the app's own on-screen keyboard, or the keyboard
                       of the device showing the page (the page then types through tacomp's
                       /sockets/keyboard; the default, without a choice in keyboard.env)
* POST /api/keyboard   JSON {"mode": ...}: `teslalinux-set-keyboard` (one sudoers rule) writes
                       /etc/teslalinux/keyboard.env and restarts the app if the choice changed

Where the app's sound plays (new routes only):
* GET  /api/audioOutput   {"output": "car"|"pi"|"both", "volume": 0..100 (the Pi speaker's), "speaker":
                          the Pi output the sound goes to ({name, description, kind: "usb"|"jack"|"other"},
                          null in "car" or when there is none), "speakers": the Pi's outputs (preferred
                          first), "playing": whether that output plays now, "running": whether
                          teslalinux-audio (services/audio/audio.py) has reported}
* POST /api/audioOutput   JSON {"output"?: ..., "volume"?: 0..100}: written to the settings file
                          teslalinux-audio follows (/var/lib/teslalinux/state/audio.json, within half a
                          second, no restart); answers the new state; 500 on anything else
* POST /api/audioTest     (any body) a short chime played into the sink the app plays into, so it goes
                          wherever the app's sound goes; {"seconds": its length, "already": a chime
                          was still playing (no second one), "audio": GET /api/audioOutput's answer};
                          500 when PipeWire's player cannot start

The app's interface (new routes only):
* GET  /api/appInterface  {"interface": "phone" | "car"}: the app's phone screens, or its car interface
                          (the page then draws the app's car templates from /sockets/carapp);
                          "mapColours": "graphite" | "muted" | "app" | null (not chosen yet), and
                          "mapSkin": whether the graphite map palette applies to the installed app
                          version (map_skin_status: its versionCode and unpacked files against the
                          verified list of host/appstyle/waze-map-graphite.json, docs/MAP-COLOURS.md);
                          "speedometerSupport": whether the car page draws the speedometer for the
                          installed app version (speedometer_status: tools/apps/waze-speedometer.py's
                          verified list, or the jar the launcher made for another version) and the
                          speedometer settings the app uses (sign style, over-the-limit offset);
                          each with "state": "verified", or "unverified" when it works for a version
                          nobody checked (it may not work)
* POST /api/appInterface  JSON {"interface": ...} and/or {"mapColours": ...}: `teslalinux-set-app-interface`
                          (one sudoers rule) writes /etc/teslalinux/interface.env and restarts the app
                          if what it starts with changed

The settings page's Status, Network and System update sections (new routes only):
* GET  /api/status        what the device is connected to now: the hotspot (SSID, channel, the car and
                          other clients with signal and DHCP name), the internet uplink (interface, LTE /
                          Wi-Fi / Ethernet, address, bytes since boot, reachability), the LTE modem
                          (HiLink web API or ModemManager: operator, technology, signal), open car pages,
                          the last GPS fix, the app, and the system (OS, kernel, uptime, load, memory,
                          disk, CPU temperature, Pi throttling, system.boot: how long this start
                          took, from host/teslalinux-boottime's file, with the last starts, and
                          system.teslalinux: the release and build installed, from the dist's MANIFEST,
                          null without one)
* GET  /api/network       hotspot name and country (the password is never sent; only GET /api/phoneLink's
                          Wi-Fi code carries it, to a device already on the hotspot), LTE settings
                          (APN, user, roaming, enabled; no password) from `teslalinux-network lte-state`
* POST /api/network       JSON {when: "now"|"boot", hotspot: {ssid, psk, country}, lte: {apn, user,
                          password, roaming, enabled, clearPassword}}: `teslalinux-network apply` (root,
                          sudoers) writes the env file / LTE profile; answers {ok, message}
* GET  /api/wifiScan      the networks the backup Wi-Fi card sees (`teslalinux-network wifi-scan`)
* GET  /api/phoneLink     where a phone opens these settings (web/phone.html): {"url":
                          https://DEVICE_HOST/phone.html, "ssid": the hotspot's name, "qr": the url as
                          an SVG QR code, "wifiQr": the hotspot as a Wi-Fi QR code a phone's camera
                          joins (WIFI:T:WPA;S:...;P:...;;)}. The Wi-Fi code holds the hotspot password,
                          so it goes only to a device on the hotspot itself (nginx's X-Real-IP in
                          AP_SUBNET), which knew the password to get there; elsewhere (the backup
                          Wi-Fi's network, no header) it is null. Both null without
                          services/gates/tlqr.py. The password is never in the answer as text
* GET  /api/qr?text=T     T, a web address the page shows for a phone to open (up to 213 bytes), as an SVG
                          QR code: {"qr": SVG}, null when it is longer or without services/gates/tlqr.py;
                          400 without a text
  POST /api/network's "wifi": {enabled, prefer: "lte"|"wifi", add: {ssid, psk, hidden, open}, remove}: the
                          backup Wi-Fi (a second card joins a saved network; host/teslalinux-uplink routes
                          through it when LTE has no internet); /api/status's "failover" is that daemon's state.
                          GET's wifi.networks[].keyOnly: saved before the password was kept (WPA2 only);
                          wifi.cardState: NetworkManager's state of the card (connecting while it joins)
* POST /api/wifiConnect   JSON {ssid}: join that saved network now (`teslalinux-network wifi-connect`, root,
                          sudoers; NetworkManager activation on the backup card), started in the background;
                          {ok, message} at once, ok false with the reason when it cannot start (no card,
                          switched off, not saved)
* GET  /api/wifiConnect   the last attempt (/run/teslalinux/wifi-connect.json): {ssid, state: "connecting"|
                          "connected"|"failed", result: "connected"|"wrong-password"|"not-found"|"needs-password"|
                          "timeout"|"no-address"|"failed", message in plain words with NetworkManager's reason,
                          signalPercent/signalDbm, started, finished} or null, plus "current": the network the
                          card is on now ({ssid, signalDbm} from teslalinux-uplink, or null)
* GET  /api/systemUpdate  the OS updater's state (teslalinux-system-update: apt or apk), updates
                          available, last check/upgrade, reboot needed, log tail, current uplink kind
* POST /api/systemUpdate  JSON {action: "check"|"upgrade"|"reboot"}; 409 while a run is going on
* GET  /api/releaseUpdate the Teslalinux release updater (host/teslalinux-release-update, docs/SYSTEM-UPDATES.md):
                          supported (or why not), the installed, available, downloaded and previous release,
                          the release notes, phase, download progress, last check and result, notices
* POST /api/releaseUpdate JSON {action: "check"|"download"|"downloadMetered"|"installNow"|"goBack"} or
                          {autoUpdate: bool}: the helper (root, one sudoers rule) records it and runs; {ok, message}

Saved logs (host/teslalinux-logs), new routes only:
* GET  /api/logs          the saved snapshots, newest first: [{name, size, at, reason}]
* POST /api/logs          JSON {"action": "save", "reason"?} | {"action": "delete", "name"}: the root
                          helper (one sudoers rule); {ok, message, name (the new one), logs}; a save
                          with Share diagnostics on also goes to the developer as the driver's
                          report (sentCode, or sendError, in the answer)
* GET  /api/logsFile?name=NAME   one snapshot (tar.gz) as a download; 404 for any other name
* GET  /api/logsSend      {"available": the map's Send logs shows: the release can send logs (a Sentry DSN
                          in its MANIFEST) and Share diagnostics is on}
* POST /api/logsSend      JSON {"note"?: text}: a new snapshot, sent to the developer's Sentry project
                          (services/api/sentrylogs.py): {ok, message, code (for the developer)}
* GET  /api/diagnostics   {canShare, share, wazeDebug}: Settings > Device > Diagnostics (both off until set)
* POST /api/diagnostics   JSON {"share"?: bool, "wazeDebug"?: bool}: the root helper
                          (host/teslalinux-set-diagnostics, one sudoers rule): {ok, message, ...state}

The car's own link (docs/TESLA-LINK.md), new routes only:
* GET  /api/carLink       {"running": teslalinux-carkey answers, "car": its state (the VIN, "link":
                          off|searching|connected|notPaired|asleep|error, "message", the car's route
                          ("drive") and GPS ("location")) or null, "settings": {"follow", "carGps",
                          "carClock"}, "sync": {"sent": the destination last handed to the app,
                          "lastAction", "gpsFeeding"}, "clock": {"fromCar": the car's time it was set
                          to at this start (ISO) or null, "network": set from the network}}
* POST /api/carLink       JSON {"vin": ...} | {"action": "pair"|"forget"} (to teslalinux-carkey) |
                          {"follow"?: bool, "carGps"?: bool, "carClock"?: bool} (carsync.json):
                          {ok, message, state}

PalGate gates (services/gates/gates.py, docs/GATES.md), new routes only:
* GET/POST /api/gates*    forwarded unchanged to teslalinux-gates on 127.0.0.1:8082 (TESLALINUX_GATES_URL):
                          the linked account (masked), the gates and their settings, linking with a QR
                          code, opening, auto-open events (a long poll of at most 25 s). The account's
                          token stays in that service; 503 while it is not running

Settings are stored by tlprops (property names and string values as upstream). The hotspot band,
channel and offline-mode switches take effect at the next boot (host/teslalinux-render), exactly as
the frontend says ("Apply it during the next system startup?").
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import sentrylogs
import tlprops as tp

PORT = int(os.environ.get("TESLALINUX_API_PORT", "8081"))
BIND = os.environ.get("TESLALINUX_API_BIND", "127.0.0.1")
APPLY_DISPLAY = os.environ.get("TESLALINUX_APPLY_DISPLAY", "/usr/local/bin/teslalinux-apply-display")
# teslalinux extension (not in upstream's API): restart the app from the settings page
RESTART_APP = os.environ.get("TESLALINUX_RESTART_APP", "/usr/local/bin/teslalinux-restart-app")
# teslalinux extension: the device's language/region and time zone (settings page, "Language & region")
SET_LOCALE = os.environ.get("TESLALINUX_SET_LOCALE", "/usr/local/bin/teslalinux-set-locale")
SET_KEYBOARD = os.environ.get("TESLALINUX_SET_KEYBOARD", "/usr/local/bin/teslalinux-set-keyboard")
SET_GPU_SPEED = os.environ.get("TESLALINUX_SET_GPU_SPEED", "/usr/local/bin/teslalinux-set-gpu-speed")
# teslalinux extension: Share diagnostics and Waze debug logging (Settings > Device > Diagnostics)
SET_DIAGNOSTICS = os.environ.get("TESLALINUX_SET_DIAGNOSTICS", "/usr/local/bin/teslalinux-set-diagnostics")
DIAG_ENV = os.environ.get("TESLALINUX_DIAG_ENV", "/etc/teslalinux/diagnostics.env")
GPU_SPEEDS = ("standard", "faster", "fastest")
KEYBOARD_ENV = os.environ.get("TESLALINUX_KEYBOARD_ENV", "/etc/teslalinux/keyboard.env")
KEYBOARD_MODES = ("builtin", "device")
SET_APP_INTERFACE = os.environ.get("TESLALINUX_SET_APP_INTERFACE", "/usr/local/bin/teslalinux-set-app-interface")
INTERFACE_ENV = os.environ.get("TESLALINUX_INTERFACE_ENV", "/etc/teslalinux/interface.env")
APP_INTERFACES = ("phone", "car")
# the car map's colours: graphite (ATL's file overlay of the app's palette: verified versions, and
# others where its replacements fit), muted (the car page recolours the stream), app (the app's own)
MAP_COLOURS = ("graphite", "muted", "app")
# the car map's frame rate: auto (the default: the display's 60 while the map moves, Waze's own 30 while it
# is still), app (Waze's own, 30 frames/s) or full (the display's 60 all the time); the launcher gives the
# app a class made by tools/apps/waze-map-pacing.py (verified versions, and others with the same code),
# whose policy it sets
MAP_PACINGS = ("auto", "app", "full")
MAP_PACING_DEFAULT = "auto"
MAP_PACING_TOOLS = tuple(p for p in (
    os.environ.get("TESLALINUX_MAP_PACING_TOOL"),
    "/usr/local/lib/teslalinux/apps/waze-map-pacing.py",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools", "apps", "waze-map-pacing.py"),
) if p)
# the car page's speedometer (the app's readings through ATL's car-app host: verified versions, and
# others with the same code)
SPEEDOMETER_TOOLS = tuple(p for p in (
    os.environ.get("TESLALINUX_SPEEDOMETER_TOOL"),
    "/usr/local/lib/teslalinux/apps/waze-speedometer.py",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools", "apps", "waze-speedometer.py"),
) if p)
APP_PACKAGE = "com.waze"
APP_DIR =os.environ.get("TESLALINUX_APP_DIR", "/var/lib/teslalinux/apps/" + APP_PACKAGE)
# where the launcher (host/phase1-pios/teslalinux-atl, as the app's user, as this service runs) keeps the
# class override jars the two tools made, and NAME.none where a tool found nothing in this version
APP_OVERRIDE_DIR = os.environ.get("TESLALINUX_APP_OVERRIDE_DIR",
                                  os.path.join(os.path.expanduser("~"), ".cache", "teslalinux", "app-overrides"))
# ATL's data directory for the app: ANDROID_APP_DATA_DIR/<base APK name>_ (main.c)
APP_DATA_DIR = os.path.join(os.environ.get("ANDROID_APP_DATA_DIR", "/var/lib/tesla/android/waze"), "base.apk_")
MAP_SKIN_MANIFESTS = tuple(p for p in (
    os.environ.get("TESLALINUX_MAP_SKIN_MANIFEST"),
    "/usr/local/lib/teslalinux/appstyle/waze-map-graphite.json",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "host", "appstyle", "waze-map-graphite.json"),
) if p)
LOCALE_ENV = os.environ.get("TESLALINUX_LOCALE_ENV", "/etc/teslalinux/locale.env")
# the helper restarts services as root: through one sudoers rule (host setup), off for tests
APPLY_SUDO = os.environ.get("TESLALINUX_APPLY_SUDO", "1") != "0"
CERT_STATE = os.environ.get("TESLALINUX_CERT_STATE", "/var/lib/teslalinux/tls-state/tls.json")
APPUPDATE = os.environ.get("TESLALINUX_APPUPDATE", "/usr/local/bin/teslalinux-appupdate")
APPUPDATE_STATE = os.environ.get("TESLALINUX_APPUPDATE_STATE", "/var/lib/teslalinux/appupdate/state.json")
APPUPDATE_SETTINGS = os.environ.get("TESLALINUX_APPUPDATE_SETTINGS", "/var/lib/teslalinux/state/appupdate.json")
# where the app's sound plays (services/audio/audio.py reads the settings and writes its status)
AUDIO_SETTINGS = os.environ.get("TESLALINUX_AUDIO_SETTINGS", "/var/lib/teslalinux/state/audio.json")
AUDIO_STATUS = os.environ.get("TESLALINUX_AUDIO_STATUS",
                              os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/run/tesla"), "teslalinux-audio.json"))
AUDIO_OUTPUTS = ("car", "pi", "both")
# the test sound (POST /api/audioTest): PipeWire's player, into the sink the app plays into
AUDIO_TEST_PLAYER = os.environ.get("TESLALINUX_AUDIO_TEST_PLAYER", "pw-play")
AUDIO_APP_SINK = os.environ.get("TESLALINUX_AUDIO_APP_SINK", "android")
AUDIO_DEFAULTS = {"output": "car", "volume": 80}
# how long the device took to start (host/teslalinux-boottime writes it once per boot)
BOOTTIME_STATE = os.environ.get("TESLALINUX_BOOTTIME_STATE", "/var/lib/teslalinux/state/boottime.json")
BOOT_ID_FILE = os.environ.get("TESLALINUX_BOOT_ID", "/proc/sys/kernel/random/boot_id")
# the Teslalinux release installed: the dist's MANIFEST (tools/debvm/pack-dist.sh), in the prefix
# tools/pios/install.sh links to the active dist
DIST_MANIFEST = os.environ.get("TESLALINUX_DIST_MANIFEST", "/opt/teslalinux/MANIFEST")
# PalGate gates: services/gates/gates.py serves /api/gates* on loopback; this forwards them
GATES_URL = os.environ.get("TESLALINUX_GATES_URL", "http://127.0.0.1:8082")
# the car's own link (services/carkey, root) and the follow service (services/carsync)
CARKEY_URL = os.environ.get("TESLALINUX_CARKEY_URL", "http://127.0.0.1:8086")
CARSYNC_SETTINGS = os.environ.get("TESLALINUX_CARSYNC_SETTINGS", "/var/lib/teslalinux/state/carsync.json")
CARSYNC_STATUS = os.environ.get("TESLALINUX_CARSYNC_STATUS",
                                os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/run/tesla"), "teslalinux-carsync.json"))
# carClock: teslalinux-carkey sets the clock from the car's (it reads this file, as root)
CARSYNC_DEFAULTS = {"follow": True, "carGps": False, "carClock": True}
# where the device's clock came from at this start: the car (teslalinux-carkey's mark, with the car's
# time) or the network (systemd-timesyncd's mark)
CAR_CLOCK_MARK = os.environ.get("TESLALINUX_CAR_CLOCK_MARK", "/run/teslalinux-carkey/clock-from-car")
TIMESYNC_MARK = os.environ.get("TESLALINUX_TIMESYNC_MARK", "/run/systemd/timesync/synchronized")

ENV = tp.load_env()
_lock = threading.Lock()
_apply_lock = threading.Lock()

# POST /api/<route> -> property; the body is stored verbatim like property_set(key, req.body)
TEXT_ROUTES = {
    "overrideReleaseType": tp.RELEASE_TYPE,
    "overrideOtaUrl": tp.OTA_URL,
    "gpsState": tp.GPS_ACTIVE,
    "browserAudioState": tp.AUDIO_ENABLED,
    "browserAudioVolume": tp.AUDIO_VOLUME,
    "softApBand": tp.BAND_TYPE,
    "softApChannel": tp.CHANNEL,
    "softApChannelWidth": tp.CHANNEL_WIDTH,
    "softApState": tp.SOFTAP_ENABLED,
    "offlineModeState": tp.OFFLINE,
    "offlineModeTelemetryState": tp.OFFLINE_TELEMETRY,
    "offlineModeTeslaFirmwareDownloads": tp.OFFLINE_FIRMWARE,
}
# upstream property_set() rejects values longer than PROPERTY_VALUE_MAX - 1 (91 bytes)
PROPERTY_VALUE_MAX = 92

CONFIGURATION_KEYS = (tp.BAND_TYPE, tp.CHANNEL, tp.CHANNEL_WIDTH, tp.SOFTAP_ENABLED, tp.OFFLINE,
                      tp.OFFLINE_TELEMETRY, tp.OFFLINE_FIRMWARE, tp.AUDIO_ENABLED, tp.AUDIO_VOLUME,
                      tp.GPS_ACTIVE, tp.GPS_HW)
DISPLAY_FIELDS = (("width", tp.VD_WIDTH), ("height", tp.VD_HEIGHT), ("density", tp.VD_DENSITY),
                  ("resolutionPreset", tp.VD_PRESET), ("renderer", tp.VD_RENDERER),
                  ("isResponsive", tp.VD_RESPONSIVE), ("isH264", tp.VD_H264), ("refreshRate", tp.VD_REFRESH),
                  ("quality", tp.VD_QUALITY))
# Upstream can show the app on a rear display (a second Android display the browser asks for once);
# this device drives the car's main screen only, so displayState reports the rear display off and a
# POST's values for it are checked but not kept
REAR_DISPLAY_FIELDS = ("isRearDisplayEnabled", "isRearDisplayPrioritised")
ROUTES_GET = {"configuration", "displayState", "deviceInfo", "health", "openUpdater", "certificate", "appState",
              "appUpdate", "locale", "keyboard", "appInterface", "status", "network", "systemUpdate", "wifiScan",
              "gpuSpeed", "audioOutput", "carLink", "releaseUpdate", "wifiConnect", "logs", "logsFile", "logsSend", "diagnostics", "phoneLink",
              "qr"}
ROUTES_POST = set(TEXT_ROUTES) | {"displayState", "appRestart", "appUpdateSettings", "appUpdateCheck", "appUpdateUpload",
                                  "locale", "keyboard", "appInterface", "network", "systemUpdate", "gpuSpeed",
                                  "audioOutput", "audioTest", "carLink", "releaseUpdate", "wifiConnect", "logs", "logsSend", "diagnostics"}


def props():
    with _lock:
        return tp.load(ENV)


def set_props(changes):
    with _lock:
        tp.save_changes(changes)


# ---------------------------------------------------------------------------- deviceInfo

def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace").strip("\0\n ")
    except OSError:
        return None


def cpu_temperature():
    # get_cpu_temperature(): thermal_zone0 in millidegrees, -1 if unreadable
    v = _read("/sys/class/thermal/thermal_zone0/temp")
    try:
        return int(v) // 1000
    except (TypeError, ValueError):
        return -1


def serial_number():
    # get_serial_number(): fscanf("%x") of the devicetree serial into a uint32, printed %08x
    s = _read("/sys/firmware/devicetree/base/serial-number")
    if s:
        try:
            return "%08x" % (int(s, 16) & 0xFFFFFFFF)
        except ValueError:
            pass
    mid = _read("/etc/machine-id") or _read("/var/lib/dbus/machine-id")
    return mid[:8] if mid else "00000000"


def device_model():
    # ro.product.model upstream is "rpi4" / "cm4" (the frontend maps those two to marketing names)
    model = _read("/sys/firmware/devicetree/base/model") or ""
    if "Compute Module 4" in model:
        return "cm4"
    if "Raspberry Pi 4" in model or "Raspberry Pi 400" in model:
        return "rpi4"
    if "Compute Module 5" in model:
        return "cm5"
    if "Raspberry Pi 5" in model:
        return "rpi5"
    return model or os.uname().machine


# USB network drivers of the modems upstream supports (docs/UPSTREAM-NOTES.md "LTE modems"). Upstream
# probes the HiLink web UI (192.168.1.1/192.168.8.1:80) plus eth1/eth2 because on Android every modem
# becomes ethN; on Linux the interface's driver says it directly.
MODEM_DRIVERS = {"cdc_ether", "cdc_ncm", "huawei_cdc_ncm", "rndis_host", "qmi_wwan", "cdc_mbim", "ipheth"}


def modem_detected():
    try:
        names = os.listdir("/sys/class/net")
    except OSError:
        return 0
    for name in names:
        drv = os.path.realpath("/sys/class/net/%s/device/driver" % name)
        if os.path.basename(drv) in MODEM_DRIVERS and (_read("/sys/class/net/%s/operstate" % name) or "") != "down":
            return 1
    return 0


def usb_present(vendor, product):
    # is_usb_device_present(): scan /sys/bus/usb/devices for idVendor/idProduct
    base = "/sys/bus/usb/devices"
    try:
        entries = os.listdir(base)
    except OSError:
        return 0
    for e in entries:
        if _read(os.path.join(base, e, "idVendor")) == vendor and _read(os.path.join(base, e, "idProduct")) == product:
            return 1
    return 0


def device_info(p):
    return {
        "cpu_temperature": cpu_temperature(),
        "serial_number": serial_number(),
        "device_model": device_model(),
        "is_modem_detected": modem_detected(),
        "is_carplay_detected": 1 if (usb_present("1314", "1520") or usb_present("1314", "1521")) else 0,
        "release_type": p.get(tp.RELEASE_TYPE, "release"),
        "ota_url": p.get(tp.OTA_URL, ""),
    }


# ---------------------------------------------------------------------------- display

def encoder_for(renderer):
    # renderer 0 = MJPEG into <img>; 1 = H.264 WebCodecs; 2 = H.264 Broadway. tacomp's m2m-* modes use
    # the Pi's V4L2 encoders; where there is none (the test VM), m2m-jpeg falls back to the CPU JPEG
    # path and m2m-h264 to software H.264 (x264), so an H.264 renderer always gets H.264.
    return "m2m-jpeg" if renderer == 0 else "m2m-h264"


_display_pending = {"args": None}
_display_cond = threading.Condition()
DISPLAY_SETTLE_S = float(os.environ.get("TESLALINUX_DISPLAY_SETTLE", "1.5"))


def _display_worker():
    """Applies display states one at a time, each only after DISPLAY_SETTLE_S without a newer one:
    a page that resizes several times in a row (fullscreen, rotation, a phone's address bar) posts
    a state per step, and each applied state restarts the compositor and the app; only the last
    one counts (upstream's configure_virtual_display applies them as they come, but its resize does
    not restart the app)."""
    while True:
        with _display_cond:
            while _display_pending["args"] is None:
                _display_cond.wait()
            # settle: wait until no newer state arrived for the settle time
            while True:
                args = _display_pending["args"]
                _display_cond.wait(DISPLAY_SETTLE_S)
                if _display_pending["args"] is args:
                    break
            _display_pending["args"] = None
        cmd = ["sudo", "-n", APPLY_DISPLAY] + args if APPLY_SUDO and os.geteuid() != 0 else [APPLY_DISPLAY] + args
        with _apply_lock:
            try:
                subprocess.run(cmd, check=False, timeout=120)
            except (OSError, subprocess.SubprocessError) as e:
                print("teslalinux-api: %s failed: %s" % (APPLY_DISPLAY, e), flush=True)


threading.Thread(target=_display_worker, daemon=True, name="display-apply").start()


def apply_display(p):
    """configure_virtual_display(): resize the compositor (and the app on it) to the new state,
    after the state settled (see _display_worker)."""
    args = [str(tp.atoi(p[tp.VD_WIDTH])), str(tp.atoi(p[tp.VD_HEIGHT])), str(tp.atoi(p[tp.VD_DENSITY])),
            str(tp.atoi(p[tp.VD_REFRESH])), encoder_for(tp.atoi(p[tp.VD_RENDERER])), str(tp.atoi(p[tp.VD_QUALITY]))]
    with _display_cond:
        _display_pending["args"] = args
        _display_cond.notify_all()


_restart_lock = threading.Lock()
_restart_state = {"requested": 0.0, "pending": False}


def restart_app():
    """POST /api/appRestart: restart the app's service (teslalinux-restart-app, as root through one
    sudoers rule). Asynchronous like apply_display: the reply goes out before the app is gone. A
    request while one restart is still running is folded into it."""
    with _restart_lock:
        if _restart_state["pending"]:
            return
        _restart_state["pending"] = True
        _restart_state["requested"] = time.time()
    cmd = ["sudo", "-n", RESTART_APP] if APPLY_SUDO and os.geteuid() != 0 else [RESTART_APP]

    def run():
        try:
            subprocess.run(cmd + ["restart"], check=False, timeout=120)
        except (OSError, subprocess.SubprocessError) as e:
            print("teslalinux-api: %s failed: %s" % (RESTART_APP, e), flush=True)
        finally:
            with _restart_lock:
                _restart_state["pending"] = False

    threading.Thread(target=run, daemon=True).start()


def app_state():
    """GET /api/appState: {"state": active|activating|inactive|failed|restarting|unknown, "requested": unix
    time of the last restart request or 0}. The service state needs no privileges to read."""
    with _restart_lock:
        pending, requested = _restart_state["pending"], _restart_state["requested"]
    state = "restarting" if pending else "unknown"
    if not pending:
        try:
            out = subprocess.run([RESTART_APP, "status"], capture_output=True, text=True, timeout=10).stdout
            state = (out.strip().splitlines() or ["unknown"])[-1] or "unknown"
        except (OSError, subprocess.SubprocessError):
            pass
    return {"state": state, "requested": int(requested)}


# ---------------------------------------------------------------------------- the app's start (car page overlay)
# What the car page shows over the display while the app is not drawing yet (js/display/app-state-overlay.js):
# GET /api/appState adds "start" (below), and ?wait=SEQ holds the reply until it changes (long poll).
# The pieces:
#   - the launcher's state file (host/phase1-pios/teslalinux-atl, host/teslalinux-app-log-watch.py): the
#     app's process, when it started, its first picture and its map;
#   - ART compiling the app: a dex2oat process for one of the app's files (its APKs, the launcher's
#     override jars), found in /proc. dex2oat writes its output only at its very end (measured on a Pi 4:
#     the 262 MB oat of Waze 5.27.5 in the last 15 of 105 s), so its progress is its CPU time against the
#     CPU time the last complete compile of the same file took on this device (it compiles the same code
#     with the same threads: the time grows evenly, about 3.3 cores' worth a second on a Pi 4), kept in
#     COMPILE_TIMES. Without a record (the first compile on this device) there is no estimate.
#   - the service (systemctl, only around a start or a stop): restarting after the app stopped, stopped.
APP_STATE_FILE = os.environ.get("TESLALINUX_APP_STATE", "/run/tesla/teslalinux-app-state.json")
APP_OVERRIDE_DIR = os.environ.get("TESLALINUX_APP_OVERRIDE_DIR", os.path.expanduser("~/.cache/teslalinux/app-overrides"))
COMPILE_TIMES = os.environ.get("TESLALINUX_COMPILE_TIMES", os.path.expanduser("~/.cache/teslalinux/compile-times.json"))
APP_UNIT = os.environ.get("TESLALINUX_APP_UNIT", "teslalinux-atl.service")
APP_STATE_WAIT = 25  # longest a ?wait request is held, seconds
_CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def _boot_time():
    try:
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("btime "):
                    return int(line.split()[1])
    except OSError:
        pass
    return int(time.time() - time.monotonic())


def _proc_stat(pid):
    """(cpu seconds, start time as unix time) of a process, or None when it is gone"""
    try:
        with open("/proc/%d/stat" % pid) as f:
            raw = f.read()
    except OSError:
        return None
    rest = raw[raw.rfind(")") + 2:].split()  # the fields after "pid (comm)"; state is rest[0] (field 3)
    try:
        cpu = (int(rest[11]) + int(rest[12])) / _CLK_TCK  # utime, stime: fields 14, 15
        start = _BOOT_TIME + int(rest[19]) / _CLK_TCK     # starttime: field 22
    except (IndexError, ValueError):
        return None
    return cpu, start


_BOOT_TIME = _boot_time()


class AppStartWatch:
    """The app's start as the car page shows it. A thread scans /proc for the app's dex2oat every second
    while a page asks or a compile runs (every 3 s otherwise, so a compile at install time is measured
    too) and records each complete compile's time; app_start() assembles the state."""

    def __init__(self):
        self.cond = threading.Condition()
        self.seq = 1
        self.state = None
        self.last_ask = 0.0
        self.compiles = {}  # pid -> {"dex", "oat", "start", "cpu", "seen", "firstOat"}
        self._times = None  # COMPILE_TIMES, read at the first use
        self.pid_info = {}  # the app's process -> {"restarts", "crashed", "compiled"} from the service at its start
        self.last_running_restarts = None

    # ---- compiles
    @property
    def times(self):
        if self._times is None:
            self._times = _read_json(COMPILE_TIMES) or {}
        return self._times

    def _ours(self, dex):
        return dex.startswith(APP_DIR.rstrip("/") + "/") or dex.startswith(APP_OVERRIDE_DIR.rstrip("/") + "/")

    def scan(self):
        now = time.time()
        seen = set()
        try:
            pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
        except OSError:
            pids = []
        for pid in pids:
            info = self.compiles.get(pid)
            if info is None:
                try:
                    with open("/proc/%d/comm" % pid) as f:
                        if not f.read().startswith("dex2oat"):
                            continue
                    with open("/proc/%d/cmdline" % pid, "rb") as f:
                        args = f.read().decode("utf-8", "replace").split("\0")
                except OSError:
                    continue
                opt = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in args if a.startswith("--") and "=" in a}
                dex, oat = opt.get("--dex-file", ""), opt.get("--oat-file", "")
                if not dex or not self._ours(dex):
                    continue
                st = _proc_stat(pid)
                if st is None:
                    continue
                info = {"dex": dex, "oat": oat, "start": st[1], "cpu": st[0], "seen": now, "firstOat": self._size(oat)}
                self.compiles[pid] = info
            else:
                st = _proc_stat(pid)
                if st is None:
                    continue
                info["cpu"], info["seen"] = st[0], now
            seen.add(pid)
        for pid in [p for p in self.compiles if p not in seen]:
            self._finished(self.compiles.pop(pid))
        return bool(self.compiles)

    @staticmethod
    def _size(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0

    def _finished(self, info):
        """a compile ended: kept as the estimate for the next one when it completed (its oat written
        whole after it started, larger than the stub dex2oat writes first); a compile stopped part way
        (the app restarted) is not a measure"""
        try:
            st = os.stat(info["oat"])
        except OSError:
            return
        if st.st_mtime < info["start"] or st.st_size <= max(info["firstOat"], 0) or info["cpu"] < 1:
            return
        self.times[info["dex"]] = {"cpu": round(info["cpu"], 1), "wall": round(max(st.st_mtime, info["seen"]) - info["start"], 1),
                                   "oatSize": st.st_size, "at": int(time.time())}
        try:
            os.makedirs(os.path.dirname(COMPILE_TIMES), exist_ok=True)
            tmp = COMPILE_TIMES + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.times, f, indent=1)
            os.replace(tmp, COMPILE_TIMES)
        except OSError as e:
            print("teslalinux-api: %s: %s" % (COMPILE_TIMES, e), flush=True)

    def compile_state(self, now):
        """the app's compile now, the largest file first: progress from CPU time against the last one"""
        if not self.compiles:
            return None
        info = max(self.compiles.values(), key=lambda i: (self.times.get(i["dex"]) or {}).get("cpu", 0) or i["cpu"])
        est = self.times.get(info["dex"])
        elapsed = max(0.0, now - info["start"])
        out = {"file": os.path.basename(info["dex"]), "files": len(self.compiles), "elapsed": round(elapsed),
               "cpu": round(info["cpu"]), "estimate": None, "fraction": None, "remaining": None, "overdue": False}
        if est and est.get("cpu"):
            out["estimate"] = {"cpu": est["cpu"], "wall": est.get("wall")}
            frac = info["cpu"] / est["cpu"]
            out["fraction"] = round(min(frac, 0.99), 3)
            if frac >= 1:
                out["overdue"] = True
            else:
                # the rate it is going at now (cores' worth a second), the last one's when just started
                rate = info["cpu"] / elapsed if elapsed >= 5 else (est["cpu"] / est["wall"] if est.get("wall") else 1)
                out["remaining"] = round((est["cpu"] - info["cpu"]) / max(rate, 0.3))
        return out

    # ---- the service, around a start or a stop
    @staticmethod
    def service():
        try:
            out = subprocess.run(["systemctl", "show", APP_UNIT, "-p", "ActiveState", "-p", "SubState", "-p", "MainPID",
                                  "-p", "NRestarts"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        v = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        try:
            return {"active": v.get("ActiveState", ""), "sub": v.get("SubState", ""), "pid": int(v.get("MainPID") or 0),
                    "restarts": int(v.get("NRestarts") or 0)}
        except ValueError:
            return None

    @staticmethod
    def _alive(pid):
        return bool(pid) and os.path.exists("/proc/%d" % pid)

    def app_start(self):
        now = time.time()
        st = _read_json(APP_STATE_FILE) or {}
        pid = st.get("pid") if isinstance(st.get("pid"), int) else 0
        compile_now = self.compile_state(now)
        out = {"phase": "running", "interface": st.get("interface"), "started": st.get("started"),
               "steps": {"process": False, "compile": "none", "firstFrame": None, "mapReady": None},
               "compile": compile_now, "crashed": False}
        svc = None
        if not self._alive(pid) or st.get("exited"):
            # between two starts, or stopped: the service says which (the launcher writes its record
            # within a second or two of its start)
            svc = self.service()
            if svc and svc["active"] in ("active", "activating", "reloading") and svc["pid"]:
                pid = svc["pid"]
                st = {"pid": pid}
                out["started"] = None
            elif svc and (svc["sub"] in ("auto-restart",) or svc["active"] == "activating"):
                out["phase"] = "restarting"
                out["crashed"] = True
                return out
            else:
                # no app installed: the page's own upload screen says so, not a stopped app
                installed = os.path.exists(os.path.join(APP_DIR, "base.apk"))
                out["phase"] = ("stopped" if installed else "noApp") if svc else "unknown"
                return out
        info = self.pid_info.get(pid)
        if info is None:
            svc = svc or self.service()
            restarts = svc["restarts"] if svc else 0
            crashed = self.last_running_restarts is not None and restarts > self.last_running_restarts
            info = self.pid_info[pid] = {"restarts": restarts, "crashed": crashed, "compiled": False}
            for old in [p for p in self.pid_info if p != pid]:
                del self.pid_info[old]
        if compile_now:
            info["compiled"] = True
        out["steps"]["process"] = True
        out["steps"]["compile"] = "running" if compile_now else ("done" if info["compiled"] else "none")
        out["steps"]["firstFrame"] = st.get("firstFrame")
        out["steps"]["mapReady"] = st.get("mapReady")
        out["crashed"] = info["crashed"]
        if st.get("firstFrame"):
            out["phase"] = "running"
            self.last_running_restarts = info["restarts"]
            info["crashed"] = False
            out["crashed"] = False
        elif compile_now:
            out["phase"] = "compiling"
        else:
            out["phase"] = "starting"
        if out["started"] and out["phase"] != "running":
            # while it starts only: a running app's state stays the same, so a long poll waits
            out["elapsed"] = round(now - out["started"])
        return out

    # ---- the thread and the long poll
    def tick(self):
        compiling = self.scan()
        busy = compiling or time.time() - self.last_ask < 30
        if busy:
            state = self.app_start()
            with self.cond:
                if state != self.state:
                    self.state = state
                    self.seq += 1
                    self.cond.notify_all()
        return 1.0 if busy else 3.0

    def run(self):
        while True:
            try:
                delay = self.tick()
            except Exception as e:  # never let the watcher die: the page would wait forever
                print("teslalinux-api: app start watch: %s" % e, flush=True)
                delay = 3.0
            time.sleep(delay)

    def get(self, wait_seq=None):
        """the state and its sequence number; with WAIT_SEQ the current one, after it changes from that"""
        with self.cond:
            self.last_ask = time.time()
            if self.state is None:
                self.state = self.app_start()
                self.seq += 1
            if wait_seq is not None and wait_seq == self.seq:
                self.cond.wait_for(lambda: self.seq != wait_seq, timeout=APP_STATE_WAIT)
            return dict(self.state, seq=self.seq)


_app_start_watch = AppStartWatch()
threading.Thread(target=_app_start_watch.run, daemon=True, name="app-start-watch").start()


def app_state_full(wait_seq=None):
    """GET /api/appState: the service state as before ("state", "requested") and "start": the app's start
    for the car page's overlay (phase running | compiling | starting | restarting | stopped | unknown,
    the interface, the steps: process up, compile none | running | done, firstFrame, mapReady as unix
    times, the compile's progress, whether the app had stopped by itself, seq). ?wait=SEQ: the reply
    waits until "start" differs from the one numbered SEQ (at most 25 s); "state" is then derived from
    the start's phase instead of asking the service."""
    start = _app_start_watch.get(wait_seq)
    if wait_seq is None:
        out = app_state()
    else:
        with _restart_lock:
            pending, requested = _restart_state["pending"], _restart_state["requested"]
        derived = {"running": "active", "compiling": "active", "starting": "active", "restarting": "activating",
                   "stopped": "inactive"}.get(start["phase"], "unknown")
        out = {"state": "restarting" if pending else derived, "requested": int(requested)}
    out["start"] = start
    return out


# ---------------------------------------------------------------------------- app updates

APPUPDATE_DEFAULTS = {"source": "apkpure", "autoUpdate": True, "allowMetered": False, "playEnabled": False, "dispenserUrl": "",
                      "pinVersionCode": 0, "pinVersionName": ""}
# the same rules as teslalinux-appupdate's load_settings (it checks again before use)
VERSION_NAME_RE = re.compile(r"[0-9][0-9A-Za-z._-]{0,31}")
MAX_VERSION_CODE = (1 << 31) - 1
APPUPDATE_SOURCES = ("apkpure", "manual", "play")
APPUPDATE_MAX_UPLOAD = int(os.environ.get("TESLALINUX_APPUPDATE_MAX_UPLOAD", str(400 << 20)))
APPUPDATE_DEFAULT_DISPENSER = "https://auroraoss.com/api/auth"
# the same rule as teslalinux-appupdate's valid_dispenser_url (it checks again before use)
DISPENSER_RE = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%!$&'()*+,;=:@/-]*)?")
_appupdate_lock = threading.Lock()


def _read_json(path):
    try:
        with open(path) as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def appupdate_settings():
    s = dict(APPUPDATE_DEFAULTS)
    raw = _read_json(APPUPDATE_SETTINGS) or {}
    for k in ("autoUpdate", "allowMetered", "playEnabled"):
        if isinstance(raw.get(k), bool):
            s[k] = raw[k]
    if raw.get("source") in APPUPDATE_SOURCES:
        s["source"] = raw["source"]
    if isinstance(raw.get("dispenserUrl"), str) and (raw["dispenserUrl"] == "" or DISPENSER_RE.fullmatch(raw["dispenserUrl"])):
        s["dispenserUrl"] = raw["dispenserUrl"]
    pin = raw.get("pinVersionCode")
    if _valid_version_code(pin):
        s["pinVersionCode"] = pin
        if isinstance(raw.get("pinVersionName"), str) and VERSION_NAME_RE.fullmatch(raw["pinVersionName"]):
            s["pinVersionName"] = raw["pinVersionName"]
    return s


def _valid_version_code(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 < v <= MAX_VERSION_CODE


def appupdate_pin_choices(installed):
    """The versions the settings page offers to pin: those the "Full" map frame rate is verified for,
    then the installed one, each once, with why it is offered."""
    out, seen = [], set()
    for v in map_pacing_status().get("verifiedVersions") or []:
        if _valid_version_code(v.get("versionCode")) and v["versionCode"] not in seen:
            seen.add(v["versionCode"])
            out.append({"versionCode": v["versionCode"], "versionName": v.get("versionName"), "reason": "mapPacing"})
    if installed and _valid_version_code(installed.get("versionCode")) and installed["versionCode"] not in seen:
        out.append({"versionCode": installed["versionCode"], "versionName": installed.get("versionName"), "reason": "installed"})
    return out


def appupdate_state():
    """GET /api/appUpdate: what the settings page shows. The updater's state file is root's, world-readable;
    nothing secret is in it (the dispensed Play login lives in /etc/teslalinux/play, root only)."""
    st = _read_json(APPUPDATE_STATE) or {}

    def ver(v):
        return {"versionCode": v.get("versionCode"), "versionName": v.get("versionName")} if isinstance(v, dict) else None
    return {
        "settings": appupdate_settings(),
        "defaultDispenser": APPUPDATE_DEFAULT_DISPENSER,
        "installed": ver(st.get("installed")),
        "latest": ver(st.get("latest")),
        "pending": ver(st.get("pending")),
        "health": ver(st.get("health")),
        "lastCheck": st.get("lastCheck") or 0,
        "lastCheckOk": st.get("lastCheckOk") or 0,
        "lastResult": st.get("lastResult") or "never-run",
        "lastMessage": st.get("lastMessage") or "",
        "serverUnavailableSince": st.get("serverUnavailableSince"),
        "nextTryAt": st.get("nextTryAt") or 0,
        "notices": (st.get("notices") or [])[-5:],
        "bad": st.get("bad") or {},
        "upload": _read_json(os.path.join(os.path.dirname(APPUPDATE_STATE), "upload.json")),
        "maxUpload": APPUPDATE_MAX_UPLOAD,
        "pinChoices": appupdate_pin_choices(ver(st.get("installed"))),
    }


def set_appupdate_settings(req):
    """POST /api/appUpdateSettings: False (-> 500) unless every given field is valid."""
    if not isinstance(req, dict) or not req or set(req) - set(APPUPDATE_DEFAULTS):
        return False
    for k in ("autoUpdate", "allowMetered", "playEnabled"):
        if k in req and not isinstance(req[k], bool):
            return False
    if "source" in req and req["source"] not in APPUPDATE_SOURCES:
        return False
    if "dispenserUrl" in req:
        u = req["dispenserUrl"]
        if not isinstance(u, str) or len(u) > 256 or not (u == "" or DISPENSER_RE.fullmatch(u)):
            return False
    if "pinVersionCode" in req and not (req["pinVersionCode"] == 0 and not isinstance(req["pinVersionCode"], bool)
                                        or _valid_version_code(req["pinVersionCode"])):
        return False
    if "pinVersionName" in req and not (isinstance(req["pinVersionName"], str)
                                        and (req["pinVersionName"] == "" or VERSION_NAME_RE.fullmatch(req["pinVersionName"]))):
        return False
    with _appupdate_lock:
        s = appupdate_settings()
        pin_before = s["pinVersionCode"]
        if "pinVersionCode" in req and "pinVersionName" not in req:
            req = dict(req, pinVersionName="")  # a name that belonged to the previous pin
        if req.get("pinVersionCode") == 0:
            req = dict(req, pinVersionName="")
        s.update(req)
        d = os.path.dirname(APPUPDATE_SETTINGS)
        os.makedirs(d, exist_ok=True)
        tmp = APPUPDATE_SETTINGS + ".tmp"
        with open(tmp, "w") as f:
            json.dump(s, f)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, APPUPDATE_SETTINGS)
    if s["pinVersionCode"] != pin_before and s["autoUpdate"]:
        appupdate_check_now()  # the pinned version (or the latest) is looked up and fetched now
    return True


def appupdate_upload(handler, length, name):
    """POST /api/appUpdateUpload?name=FILE: the body (a bundle, up to APPUPDATE_MAX_UPLOAD) is streamed
    straight into `teslalinux-appupdate receive-upload` running as root (one sudoers rule), which stores
    it root-only, unpacks, verifies and stages it. This process never writes the file anywhere. Returns
    (http status, result dict)."""
    name = re.sub(r"[^A-Za-z0-9._ ()+-]", "_", os.path.basename(name or "bundle"))[:120] or "bundle"
    base = [APPUPDATE, "receive-upload", "--size", str(length), "--name", name]
    cmd = ["sudo", "-n"] + base if APPLY_SUDO and os.geteuid() != 0 else base
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    except OSError as e:
        return 500, {"ok": False, "state": "error", "message": "cannot start the updater: %s" % e}
    left, broken = length, False
    while left > 0:
        buf = handler.rfile.read(min(1 << 20, left))
        if not buf:
            break
        left -= len(buf)
        if not broken:
            try:
                proc.stdin.write(buf)
            except (BrokenPipeError, OSError):
                broken = True  # keep draining the request so the connection stays usable
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        out, _ = proc.communicate(timeout=900)
    except subprocess.TimeoutExpired:
        proc.kill()
        return 500, {"ok": False, "state": "error", "message": "verification took too long"}
    try:
        res = json.loads(out.decode("utf-8", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 500, {"ok": False, "state": "error", "message": "the updater gave no result (exit %d)" % proc.returncode}
    if left:
        res = {"ok": False, "state": "rejected", "message": "the upload ended early (%d bytes missing)" % left}
    return 200, res


def appupdate_check_now():
    """POST /api/appUpdateCheck: the updater runs as root; one sudoers rule allows exactly this command."""
    cmd = ["sudo", "-n", APPUPDATE, "kick", "--force"] if APPLY_SUDO and os.geteuid() != 0 else [APPUPDATE, "kick", "--force"]

    def run():
        try:
            subprocess.run(cmd, check=False, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            print("teslalinux-api: %s failed: %s" % (APPUPDATE, e), flush=True)

    threading.Thread(target=run, daemon=True).start()


# languages/regions offered on the settings page (Android's own locale list is per app; this is the
# set Waze and the car's markets need, the current value is always offered too)
LOCALES = ("en_US", "en_GB", "en_IL", "en_AU", "en_CA", "en_IE", "en_NZ", "en_IN", "en_ZA", "he_IL", "ar_IL",
           "ar_AE", "ar_SA", "ru_RU", "ru_IL", "uk_UA", "de_DE", "de_AT", "de_CH", "fr_FR", "fr_BE", "fr_CA",
           "fr_CH", "it_IT", "es_ES", "es_MX", "es_AR", "pt_PT", "pt_BR", "nl_NL", "nl_BE", "pl_PL", "cs_CZ",
           "sk_SK", "hu_HU", "ro_RO", "bg_BG", "el_GR", "tr_TR", "sv_SE", "nb_NO", "da_DK", "fi_FI", "is_IS",
           "et_EE", "lv_LV", "lt_LT", "sl_SI", "hr_HR", "sr_RS", "ja_JP", "ko_KR", "zh_CN", "zh_TW", "zh_HK",
           "th_TH", "vi_VN", "id_ID", "ms_MY", "hi_IN")
LOCALE_RE = re.compile(r"^[a-z]{2,3}(_[A-Z]{2}|_[0-9]{3})?$")
TZ_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+)*$")


def _env_file(path):
    out = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return out


def current_locale():
    """the values the app's launcher uses: locale.env, else the system's (as teslalinux-atl falls back)"""
    env = _env_file(LOCALE_ENV)
    loc = env.get("TESLALINUX_LOCALE") or _env_file("/etc/default/locale").get("LANG") or os.environ.get("LANG", "")
    loc = loc.split(".")[0].split("@")[0]
    if loc in ("C", "POSIX"):
        loc = ""
    tz = env.get("TESLALINUX_TIMEZONE", "")
    if not tz:
        try:
            tz = os.path.realpath("/etc/localtime").split("/zoneinfo/", 1)[1]
        except (OSError, IndexError):
            tz = ""
    return loc, tz


def locale_state():
    """GET /api/locale: {"locale", "timezone", "locales": [...], "timezones": [...]}"""
    loc, tz = current_locale()
    try:
        import zoneinfo
        zones = sorted(z for z in zoneinfo.available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/", "posix", "right")))
    except Exception:
        zones = []
    if tz and tz not in zones:
        zones.insert(0, tz)
    locales = list(LOCALES)
    if loc and loc not in locales:
        locales.insert(0, loc)
    return {"locale": loc, "timezone": tz, "locales": locales, "timezones": zones}


def set_locale(loc, tz):
    """POST /api/locale: validated here and again by the root helper, applied asynchronously"""
    cmd = ["sudo", "-n", SET_LOCALE] if APPLY_SUDO and os.geteuid() != 0 else [SET_LOCALE]

    def run():
        with _apply_lock:
            try:
                subprocess.run(cmd + [loc, tz], check=False, timeout=120)
            except (OSError, subprocess.SubprocessError) as e:
                print("teslalinux-api: %s failed: %s" % (SET_LOCALE, e), flush=True)

    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------------------- GPU speed

def gpu_speed_state():
    """GET /api/gpuSpeed: teslalinux-set-gpu-speed status (readable without root)"""
    try:
        out = subprocess.run([SET_GPU_SPEED, "status"], capture_output=True, text=True, timeout=10).stdout
        st = json.loads(out)
        if isinstance(st, dict) and st.get("speed") in GPU_SPEEDS:
            return st
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return {"speed": "standard", "pendingRestart": False, "gpuMHz": None, "temperatureC": None, "throttled": None}


# ---------------------------------------------------------------------------- saved logs

LOGS_HELPER = os.environ.get("TESLALINUX_LOGS_HELPER", "/usr/local/bin/teslalinux-logs")
LOGS_DIR = os.environ.get("TESLALINUX_LOGS_DIR", "/var/lib/teslalinux/logs")
LOG_NAME_RE = re.compile(r"^teslalinux-logs-[0-9]{8}-[0-9]{6}\.tar\.gz$")


def saved_logs():
    """GET /api/logs: [{name, size, at, reason}] newest first (the directory is root's, group tesla)"""
    out = []
    try:
        names = os.listdir(LOGS_DIR)
    except OSError:
        names = []
    for n in sorted(names, reverse=True):
        if not LOG_NAME_RE.match(n):
            continue
        try:
            st = os.stat(os.path.join(LOGS_DIR, n))
        except OSError:
            continue
        reason = ""
        try:
            with open(os.path.join(LOGS_DIR, n[:-7] + ".reason")) as f:
                reason = f.read(200).strip()
        except OSError:
            pass
        out.append({"name": n, "size": st.st_size, "at": int(st.st_mtime), "reason": reason})
    return out


def logs_action(req):
    """POST /api/logs {"action": "save", "reason"?} | {"action": "delete", "name"}: the root helper
    (host/teslalinux-logs, one sudoers rule). (ok, message, name or None); None for a bad request."""
    if not isinstance(req, dict):
        return None
    if req.get("action") == "save" and set(req) <= {"action", "reason"} and isinstance(req.get("reason", ""), str):
        args = ["save", req.get("reason", "")[:200]]
    elif req.get("action") == "delete" and set(req) == {"action", "name"} and isinstance(req["name"], str) \
            and LOG_NAME_RE.match(req["name"]):
        args = ["delete", req["name"]]
    else:
        return None
    cmd = ["sudo", "-n", LOGS_HELPER] if APPLY_SUDO and os.geteuid() != 0 else [LOGS_HELPER]
    try:
        r = subprocess.run(cmd + args, check=False, timeout=120, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "The logs were not saved: %s" % e, None
    if r.returncode != 0:
        return False, (r.stderr.strip().splitlines() or ["the helper failed"])[-1].replace("teslalinux-logs: ", ""), None
    if args[0] == "save":
        name = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else None
        return True, "Saved", name if name and LOG_NAME_RE.match(name) else None
    return True, "Deleted", None


def _manifest_fields():
    out = {}
    for line in (_read(DIST_MANIFEST) or "").splitlines():
        k, sep, v = line.partition("=")
        if sep and not k.startswith("#"):
            out[k.strip()] = v.strip()
    return out


def sentry_dsn():
    """where Send logs goes: TESLALINUX_SENTRY_DSN, else the release's (MANIFEST sentry_dsn=)"""
    return os.environ.get("TESLALINUX_SENTRY_DSN") or _manifest_fields().get("sentry_dsn", "")


def diagnostics_choices():
    """{share, wazeDebug} from diagnostics.env (teslalinux-set-diagnostics writes it; both off until set)"""
    out = {"share": False, "wazeDebug": False}
    for line in (_read(DIAG_ENV) or "").splitlines():
        k, _, v = line.partition("=")
        if k.strip() == "TESLALINUX_DIAG_SHARE":
            out["share"] = v.strip() == "1"
        elif k.strip() == "TESLALINUX_WAZE_DEBUG":
            out["wazeDebug"] = v.strip() == "1"
    return out


def diagnostics_state():
    """GET /api/diagnostics: {canShare: the release can send (a Sentry DSN), share, wazeDebug}"""
    return dict(diagnostics_choices(), canShare=sentrylogs.parse_dsn(sentry_dsn()) is not None)


def set_diagnostics(req):
    """POST /api/diagnostics {"share"?: bool, "wazeDebug"?: bool}: the root helper (one sudoers rule).
    (ok, message); None for a bad request."""
    if not isinstance(req, dict) or not req or set(req) - {"share", "wazeDebug"} \
            or not all(isinstance(v, bool) for v in req.values()):
        return None
    if req.get("share") and not sentrylogs.parse_dsn(sentry_dsn()):
        return False, "This release cannot send diagnostics."
    cmd = ["sudo", "-n", SET_DIAGNOSTICS] if APPLY_SUDO and os.geteuid() != 0 else [SET_DIAGNOSTICS]
    for key, word in (("share", "share"), ("wazeDebug", "waze-debug")):
        if key not in req:
            continue
        try:
            r = subprocess.run(cmd + [word, "on" if req[key] else "off"], check=False, timeout=60, capture_output=True, text=True)
        except (OSError, subprocess.SubprocessError) as e:
            return False, "Not saved: %s" % e
        if r.returncode != 0:
            return False, (r.stderr.strip().splitlines() or ["the helper failed"])[-1].replace("teslalinux-set-diagnostics: ", "")
    return True, "Saved"


def logs_send_state():
    """GET /api/logsSend: available = the map's Send logs button shows (the release can send, and
    the driver turned on Share diagnostics)"""
    return {"available": sentrylogs.parse_dsn(sentry_dsn()) is not None and diagnostics_choices()["share"]}


_send_lock = threading.Lock()


def _send_snapshot(dsn, name, note, message, rule, level="info"):
    """one saved snapshot (LOGS_DIR/name) as a Sentry event; its code. Raises sentrylogs.SendError."""
    m = _manifest_fields()
    tags = {"release_tag": m.get("release"), "dist_version": m.get("version"), "note": note, "rule": rule,
            "model": (_read("/proc/device-tree/model") or "").strip("\0 \n")}
    code = sentrylogs.send_event(dsn, message, tags, release=m.get("release"), level=level,
                                 path=os.path.join(LOGS_DIR, name), extra={"what happened": note} if note else None)
    print("teslalinux-api: logs %s sent, code %s" % (name, code), flush=True)
    return code


def report_saved_logs(name, reason):
    """Save logs now (POST /api/logs save) with Share diagnostics on: the driver's report of what
    happened goes to the developer as its own Sentry issue (its title is the driver's words; each
    one stands alone), with the snapshot attached. (code, None) when sent, (None, why) when not,
    (None, None) when sharing is off."""
    dsn = sentry_dsn()
    if not sentrylogs.parse_dsn(dsn) or not diagnostics_choices()["share"]:
        return None, None
    note = " ".join((reason or "").split())[:200]
    try:
        return _send_snapshot(dsn, name, note, "Driver's report: %s" % (note or "logs saved"), "manual", "warning"), None
    except sentrylogs.SendError as e:
        return None, str(e)


def logs_send(req):
    """POST /api/logsSend {"note"?}: a new snapshot sent to the developer's Sentry project.
    (ok, message, code or None); None for a bad request."""
    if not isinstance(req, dict) or set(req) - {"note"} or not isinstance(req.get("note", ""), str):
        return None
    dsn = sentry_dsn()
    if not sentrylogs.parse_dsn(dsn):
        return False, "Sending logs is not set up in this release.", None
    if not diagnostics_choices()["share"]:
        return False, "Turn on Share diagnostics in Settings > Device first.", None
    if not _send_lock.acquire(blocking=False):
        return False, "Already sending.", None
    try:
        note = " ".join(req.get("note", "").split())[:200]
        ok, msg, name = logs_action({"action": "save", "reason": ("sent: " + note) if note else "sent to the developer"})
        if not ok or not name:
            return False, msg if not ok else "The logs were not saved.", None
        try:
            code = _send_snapshot(dsn, name, note, "Logs sent from the car page", "send-logs")
        except sentrylogs.SendError as e:
            return False, str(e), None
        return True, "Sent", code
    finally:
        _send_lock.release()


def set_gpu_speed(speed):
    """POST /api/gpuSpeed: the root helper writes the choice and config.txt (next restart)"""
    cmd = ["sudo", "-n", SET_GPU_SPEED] if APPLY_SUDO and os.geteuid() != 0 else [SET_GPU_SPEED]
    with _apply_lock:
        try:
            subprocess.run(cmd + [speed], check=False, timeout=60, capture_output=True)
        except (OSError, subprocess.SubprocessError) as e:
            print("teslalinux-api: %s failed: %s" % (SET_GPU_SPEED, e), flush=True)


# ---------------------------------------------------------------------------- audio output

def audio_settings():
    s = dict(AUDIO_DEFAULTS)
    d = _read_json(AUDIO_SETTINGS) or {}
    if d.get("output") in AUDIO_OUTPUTS:
        s["output"] = d["output"]
    v = d.get("volume")
    if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100:
        s["volume"] = v
    return s


def audio_output_state():
    """GET /api/audioOutput: {"output": "car"|"pi"|"both", "volume": 0..100 (the Pi speaker's),
    "speaker": {name, description, kind: "usb"|"jack"|"other"} the Pi output the sound goes to (null
    in "car", or with none), "speakers": the Pi outputs there are (the preferred first), "playing":
    whether the Pi output plays now, "running": whether teslalinux-audio reported} (audio.py's status)"""
    s = audio_settings()
    st = _read_json(AUDIO_STATUS)
    out = {"output": s["output"], "volume": s["volume"], "speaker": None, "speakers": [], "playing": False,
           "running": st is not None}
    if st:
        speakers = [sp for sp in (st.get("speakers") or []) if isinstance(sp, dict)]
        out["speakers"] = speakers
        out["playing"] = bool(st.get("playing"))
        if s["output"] in ("pi", "both"):
            # the status may predate a change just made: the preferred output is what will be chosen
            sp = st.get("speaker") if st.get("output") == s["output"] else None
            out["speaker"] = sp if isinstance(sp, dict) else (speakers[0] if speakers else None)
    return out


def valid_audio_output_request(req):
    """POST /api/audioOutput body: {"output"?: "car"|"pi"|"both", "volume"?: 0..100}, at least one"""
    if not isinstance(req, dict) or not req or set(req) - {"output", "volume"}:
        return False
    if "output" in req and req["output"] not in AUDIO_OUTPUTS:
        return False
    if "volume" in req:
        v = req["volume"]
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 100:
            return False
    return True


def set_audio_output(req):
    """the settings file teslalinux-audio follows (it checks it twice a second)"""
    with _apply_lock:
        s = audio_settings()
        s.update(req)
        os.makedirs(os.path.dirname(AUDIO_SETTINGS), exist_ok=True)
        tmp = AUDIO_SETTINGS + ".tmp"
        with open(tmp, "w") as f:
            json.dump(s, f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, AUDIO_SETTINGS)


# A short two-note chime played into the sink the app plays into, so it goes wherever the app's sound
# goes (the car's stream, the Pi speaker, or both): the whole path is tested, not only the browser.
# It starts with a little silence: the car's stream starts its encoder when the page connects, and
# a chime that began at once could lose its first note.
AUDIO_TEST_LEAD_S = 0.3
AUDIO_TEST_NOTES = ((880.0, 0.0, 0.5), (1318.5, 0.22, 0.9))  # (Hz, start s, length s): A5 then E6
AUDIO_TEST_RATE = 48000
_audio_test = {"proc": None, "wav": None}
_audio_test_lock = threading.Lock()


def audio_test_wav():
    """the chime as a 48 kHz 16-bit stereo WAV (made once): each note a sine with a soft octave and an
    exponential fade, 5 ms attack so it does not click"""
    if _audio_test["wav"] is None:
        import io
        import math
        import struct
        import wave
        rate = AUDIO_TEST_RATE
        lead = int(AUDIO_TEST_LEAD_S * rate)
        total = lead + int(max(start + length for _, start, length in AUDIO_TEST_NOTES) * rate)
        mix = [0.0] * total
        for freq, start, length in AUDIO_TEST_NOTES:
            first, n = lead + int(start * rate), int(length * rate)
            for i in range(n):
                t = i / rate
                env = min(1.0, t / 0.005) * math.exp(-t * 6.0 / length)
                mix[first + i] += env * (math.sin(2 * math.pi * freq * t) + 0.25 * math.sin(4 * math.pi * freq * t))
        peak = max(abs(x) for x in mix) or 1.0
        frames = bytearray()
        for x in mix:
            s = int(x / peak * 0.5 * 32767)
            frames += struct.pack("<hh", s, s)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(frames))
        _audio_test["wav"] = buf.getvalue()
    return _audio_test["wav"]


def audio_test_seconds():
    return AUDIO_TEST_LEAD_S + max(start + length for _, start, length in AUDIO_TEST_NOTES)


def play_audio_test():
    """POST /api/audioTest: the chime into the app's sink with pw-play (PipeWire runs as this user in
    XDG_RUNTIME_DIR). One at a time: a press while it plays answers that one. Raises OSError when the
    player cannot start."""
    with _audio_test_lock:
        p = _audio_test["proc"]
        if p is not None and p.poll() is None:
            return {"seconds": audio_test_seconds(), "already": True}
        env = dict(os.environ)
        env.setdefault("XDG_RUNTIME_DIR", "/run/tesla")
        cmd = [AUDIO_TEST_PLAYER, "--target", AUDIO_APP_SINK, "-"]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             env=env)
        _audio_test["proc"] = p

    def feed():
        try:
            _, err = p.communicate(audio_test_wav(), timeout=audio_test_seconds() + 10)
            if p.returncode:
                print("teslalinux-api: test sound: %s exited %d: %s"
                      % (AUDIO_TEST_PLAYER, p.returncode, (err or b"").decode("utf-8", "replace").strip()), flush=True)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        except OSError as e:
            print("teslalinux-api: test sound: %s" % e, flush=True)
    threading.Thread(target=feed, daemon=True).start()
    return {"seconds": audio_test_seconds(), "already": False}


# ---------------------------------------------------------------------------- keyboard

def keyboard_state():
    """GET /api/keyboard: {"mode": "builtin"|"device"}: the app's own on-screen keyboard, or the keyboard
    of the device showing the page (teslalinux-set-keyboard; the page then uses /sockets/keyboard)"""
    mode = _env_file(KEYBOARD_ENV).get("TESLALINUX_KEYBOARD", "device")  # the default: the car's own
    return {"mode": mode if mode in KEYBOARD_MODES else "device"}


def set_keyboard(mode):
    """POST /api/keyboard: the root helper writes keyboard.env and restarts the app if it changed"""
    cmd = ["sudo", "-n", SET_KEYBOARD] if APPLY_SUDO and os.geteuid() != 0 else [SET_KEYBOARD]

    def run():
        with _apply_lock:
            try:
                subprocess.run(cmd + [mode], check=False, timeout=120)
            except (OSError, subprocess.SubprocessError) as e:
                print("teslalinux-api: %s failed: %s" % (SET_KEYBOARD, e), flush=True)

    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------------------- app interface

def app_interface_state(with_map_skin=False):
    """GET /api/appInterface: {"interface": "phone"|"car", "mapColours": "graphite"|"muted"|"app"|null,
    "mapSkin": map_skin_status()} (teslalinux-set-app-interface). mapColours null: never chosen on
    the device (the page keeps its own earlier choice)."""
    env = _env_file(INTERFACE_ENV)
    mode = env.get("TESLALINUX_APP_INTERFACE", "phone")
    colours = env.get("TESLALINUX_MAP_COLOURS")
    pacing = env.get("TESLALINUX_MAP_PACING")
    out = {"interface": mode if mode in APP_INTERFACES else "phone",
           "mapColours": colours if colours in MAP_COLOURS else None,
           "mapPacing": pacing if pacing in MAP_PACINGS else MAP_PACING_DEFAULT}
    if with_map_skin:
        out["mapSkin"] = map_skin_status()
        out["mapPacingSupport"] = map_pacing_status()
        out["speedometerSupport"] = speedometer_status()
    return out


def set_app_interface(mode=None, map_colours=None, map_pacing=None):
    """POST /api/appInterface: the root helper writes interface.env and restarts the app if what it
    starts with changed (the interface, or the map colours to or from "graphite", or the map's frame
    rate)"""
    cmd = ["sudo", "-n", SET_APP_INTERFACE] if APPLY_SUDO and os.geteuid() != 0 else [SET_APP_INTERFACE]
    calls = (([[mode]] if mode else []) + ([["map", map_colours]] if map_colours else [])
             + ([["pacing", map_pacing]] if map_pacing else []))

    def run():
        with _apply_lock:
            for args in calls:
                try:
                    subprocess.run(cmd + args, check=False, timeout=120)
                except (OSError, subprocess.SubprocessError) as e:
                    print("teslalinux-api: %s failed: %s" % (SET_APP_INTERFACE, e), flush=True)

    threading.Thread(target=run, daemon=True).start()


def map_skin_status():
    """Whether ATL's file overlay of the app's map palette (the "graphite" map colours) applies to the
    app as installed: the same check ATL makes when the app opens the files (file_overlays.c), against
    the manifest the launcher hands it (host/appstyle/waze-map-graphite.json, docs/MAP-COLOURS.md).
    state: "verified" (the installed version and its unpacked files are on the list), "pending" (the
    version is on the list; the app unpacks its files at its next start and ATL checks them then),
    "unverified" (it applies, but nobody checked the map with this version or these files: it may not
    work; the launcher's `mapskin.py effective` adds them for ATL: a file verified for another version,
    or one in which every replacement occurs once, or files not unpacked yet), "unverified-version"
    (another version, and no unpacked file it applies to), "unverified-files" (on the list, but the
    files on disk differ and it applies to none of them), "no-manifest", "not-installed"."""
    inst = _read_json(os.path.join(APP_DIR, "installed.json")) or {}
    vc, vn = inst.get("versionCode"), inst.get("versionName")
    out = {"supported": False, "versionCode": vc, "versionName": vn, "verifiedVersions": []}
    manifest = None
    for path in MAP_SKIN_MANIFESTS:
        manifest = _read_json(path)
        if manifest is not None:
            break
    entries = [e for e in (manifest or {}).get("overlays", []) if isinstance(e, dict) and e.get("package") == APP_PACKAGE]
    seen = set()
    for e in entries:
        for v in e.get("verified") or []:
            if isinstance(v, dict) and isinstance(v.get("versionCode"), int) and v["versionCode"] not in seen:
                seen.add(v["versionCode"])
                out["verifiedVersions"].append({"versionCode": v["versionCode"], "versionName": v.get("versionName")})
    if not entries:
        out["state"] = "no-manifest"
        return out
    if not isinstance(vc, int):
        out["state"] = "not-installed"
        return out
    listed = [e for e in entries if any(isinstance(v, dict) and v.get("versionCode") == vc for v in e.get("verified") or [])]
    # each entry's file: missing, verified (this version and these contents), applies (contents verified
    # for another version, or every replacement once in it: mapskin.py effective), or no
    # one state per file; a file with several entries (a Waze version that changed it has entries of
    # its own) takes the best of them, as the launcher uses the one that fits (mapskin.py effective)
    by_path = {}
    for e in entries:
        by_path.setdefault(e.get("path") or "", []).append(e)
    files = []
    for rel, group in by_path.items():
        path = rel if rel.startswith("/") else os.path.join(APP_DATA_DIR, rel)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            files.append("missing")
            continue
        sha = hashlib.sha256(data).hexdigest()
        state = "no"
        for e in group:
            pairs = [v for v in e.get("verified") or [] if isinstance(v, dict)]
            if any(v.get("versionCode") == vc and str(v.get("sha256", "")).lower() == sha for v in pairs):
                state = "verified"
                break
            if any(str(v.get("sha256", "")).lower() == sha for v in pairs) or "contents" in e \
                    or _skin_replaces(data, e.get("replace"), (manifest or {}).get("replacements")):
                state = "applies"
        files.append(state)
    present = [f for f in files if f != "missing"]
    if listed and all(f == "verified" for f in present):
        state = "verified" if len(present) == len(files) else "pending"
    elif not present or any(f in ("verified", "applies") for f in present):
        state = "unverified"
    else:
        state = "unverified-files" if listed else "unverified-version"
    out["state"] = state
    out["supported"] = state in ("verified", "pending", "unverified")
    return out


def _skin_replaces(data, replace, named):
    """ATL's rule for an overlay's text replacements (mapskin.py transform): every FROM occurs exactly
    once in DATA and no two overlap. REPLACE names a list of NAMED, or is a list of such names (their
    lists one after the other, mapskin.py replacements), or is the pairs themselves."""
    named = named or {}
    if isinstance(replace, str):
        pairs = named.get(replace)
    elif isinstance(replace, list) and replace and all(isinstance(x, str) for x in replace):
        lists = [named.get(x) for x in replace]
        pairs = None if any(not isinstance(x, list) for x in lists) else [p for x in lists for p in x]
    else:
        pairs = replace
    if not isinstance(pairs, list) or not pairs:
        return False
    spans = []
    for p in pairs:
        if not (isinstance(p, list) and len(p) == 2 and isinstance(p[0], str) and p[0]):
            return False
        src = p[0].encode()
        at = data.find(src)
        if at < 0 or data.find(src, at + 1) >= 0:
            return False
        spans.append((at, at + len(src)))
    spans.sort()
    return all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))


def map_pacing_status():
    """Whether the "auto" and "full" map frame rates apply to the app as installed: its versionCode
    against the versions tools/apps/waze-map-pacing.py knows (VERIFIED_AUTO: its one frame limiter
    class serves both; the launcher's run of the tool also checks the code itself and leaves the app
    alone if it differs; for another version it looks for the same code, see _unlisted).
    state: "verified" (for both), "unverified" (another version: may not work), "not-found",
    "no-tool", "not-installed"; "modes" names the choices that apply (["auto", "full"] or none)."""
    inst = _read_json(os.path.join(APP_DIR, "installed.json")) or {}
    vc, vn = inst.get("versionCode"), inst.get("versionName")
    out = {"supported": False, "versionCode": vc, "versionName": vn, "verifiedVersions": [], "modes": []}
    verified = None
    for path in MAP_PACING_TOOLS:
        if not os.path.isfile(path):
            continue
        try:
            spec = importlib.util.spec_from_file_location("waze_map_pacing", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            known = set(mod.VERIFIED_AUTO)
            verified = {"full": known, "auto": known}
            names = getattr(mod, "VERIFIED_NAMES", {})
            break
        except Exception as e:  # a broken tool: reported as missing, never a failed request
            print("teslalinux-api: %s: %s" % (path, e), flush=True)
    if verified is None:
        out["state"] = "no-tool"
        return out
    both = verified["full"] & verified["auto"]
    out["verifiedVersions"] = [{"versionCode": v, "versionName": names.get(v)} for v in sorted(both)]
    if not isinstance(vc, int):
        out["state"] = "not-installed"
        return out
    out["modes"] = [m for m in ("auto", "full") if vc in verified[m]]
    if vc in both:
        out["state"], out["supported"] = "verified", True
        return out
    _unlisted(out, vc, "map-auto")
    if out["supported"]:
        out["modes"] = ["auto", "full"]
    return out


def _unlisted(out, vc, kind):
    """OUT's state for an app version the tool does not list, from what the launcher's run of the tool
    left (host/phase1-pios/teslalinux-atl override_jar): its jar ("unverified": the same code found,
    it may not work), its .none marker ("not-found"), or neither yet ("unverified", "checked" false:
    the tool looks at the app's next start)"""
    base = os.path.join(APP_OVERRIDE_DIR, "%s-%d-%s" % (APP_PACKAGE, vc, kind))
    made = os.path.isfile(base + ".jar") and os.path.getsize(base + ".jar") > 0
    none = not made and os.path.exists(base + ".none")
    out["state"] = "not-found" if none else "unverified"
    out["supported"] = made
    out["checked"] = made or none


def _load_tool(paths, name):
    """the first of PATHS that loads as a module, or None"""
    for path in paths:
        if not os.path.isfile(path):
            continue
        try:
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        except Exception as e:  # a broken tool: reported as missing, never a failed request
            print("teslalinux-api: %s: %s" % (path, e), flush=True)
    return None


def speedometer_status():
    """Whether the car page draws the app's speedometer (Settings > Waze interface > Speedometer): the
    installed versionCode against the versions tools/apps/waze-speedometer.py knows (the launcher's run
    of the tool also checks the code and ATL, and leaves the app its own speedometer if either
    differs; for another version it looks for the same code, see _unlisted). state: "verified",
    "unverified" (another version: may not work), "not-found", "no-tool", "not-installed". With the app's own
    speedometer settings, as the app mirrors them (the tool's settings()): "signStyle" ("us": the US
    rectangle; "world": the round sign), "alertOffset" (when the speed counts as over the limit: above
    limit + limit * offset / 100 for an offset above 0, else above limit - offset), and "hidden"
    (whether the launcher has the app's own speedometer turned off)."""
    inst = _read_json(os.path.join(APP_DIR, "installed.json")) or {}
    vc, vn = inst.get("versionCode"), inst.get("versionName")
    out = {"supported": False, "versionCode": vc, "versionName": vn, "verifiedVersions": []}
    mod = _load_tool(SPEEDOMETER_TOOLS, "waze_speedometer")
    if mod is None:
        out["state"] = "no-tool"
        return out
    names = getattr(mod, "VERIFIED_NAMES", {})
    out["verifiedVersions"] = [{"versionCode": v, "versionName": names.get(v)} for v in sorted(mod.VERIFIED)]
    try:
        out.update(mod.settings(os.path.dirname(APP_DATA_DIR)))
    except Exception as e:
        print("teslalinux-api: speedometer settings: %s" % e, flush=True)
    if not isinstance(vc, int):
        out["state"] = "not-installed"
        return out
    if vc in mod.VERIFIED:
        out["state"], out["supported"] = "verified", True
    else:
        _unlisted(out, vc, "speedometer")
    return out


# ---------------------------------------------------------------------------- status

def _run(cmd, timeout=5):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _which(name):
    for d in os.environ.get("PATH", "/usr/sbin:/usr/bin:/sbin:/bin").split(":") + ["/usr/sbin", "/sbin"]:
        path = os.path.join(d, name)
        if os.access(path, os.X_OK):
            return path
    return None


_env_cache = {"mtime": None, "env": ENV}


def current_env():
    """/etc/teslalinux/env as it is now (the settings page changes it), re-read when the file changed"""
    try:
        mtime = os.stat(tp.ENV_PATH).st_mtime
    except OSError:
        return _env_cache["env"]
    if mtime != _env_cache["mtime"]:
        _env_cache["env"], _env_cache["mtime"] = tp.load_env(), mtime
    return _env_cache["env"]


def iface_ipv4(name):
    import fcntl
    import struct
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        return socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name[:15].encode()))[20:24])  # SIOCGIFADDR
    except OSError:
        return None
    finally:
        s.close()


def default_route():
    """(interface, gateway) of the lowest-metric IPv4 default route, from /proc/net/route"""
    best = None
    try:
        with open("/proc/net/route") as f:
            next(f)
            for line in f:
                c = line.split()
                if len(c) >= 7 and c[1] == "00000000" and int(c[3], 16) & 0x2:
                    gw = socket.inet_ntoa(bytes.fromhex(c[2])[::-1])
                    if best is None or int(c[6]) < best[2]:
                        best = (c[0], gw, int(c[6]))
    except (OSError, ValueError, StopIteration):
        return None, None
    return (best[0], best[1]) if best else (None, None)


def iface_kind(name):
    drv = os.path.basename(os.path.realpath("/sys/class/net/%s/device/driver" % name))
    if drv == "ipheth":
        return "phone"
    if drv in MODEM_DRIVERS or name.startswith("wwan"):
        return "lte"
    if os.path.isdir("/sys/class/net/%s/wireless" % name):
        return "wifi"
    return "ethernet"


def iface_bytes(name):
    rx, tx = _read("/sys/class/net/%s/statistics/rx_bytes" % name), _read("/sys/class/net/%s/statistics/tx_bytes" % name)
    try:
        return int(rx), int(tx)
    except (TypeError, ValueError):
        return None, None


_internet = {"at": 0.0, "value": None}


def internet_check():
    """Can the device reach the internet: a TCP connection to two public anycast resolvers, cached 15 s"""
    now = time.monotonic()
    if _internet["value"] is not None and now - _internet["at"] < 15:
        return _internet["value"]
    result = {"reachable": False, "latencyMs": None}
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        t0 = time.monotonic()
        try:
            socket.create_connection((host, port), timeout=2).close()
            result = {"reachable": True, "latencyMs": int((time.monotonic() - t0) * 1000)}
            break
        except OSError:
            continue
    _internet["at"], _internet["value"] = now, result
    return result


def _mmcli_json(args):
    try:
        return json.loads(_run(["mmcli", "-J"] + args, timeout=4) or "null")
    except ValueError:
        return None


def modemmanager_modem():
    """The first ModemManager modem (QMI/MBIM/serial LTE sticks): operator, technology, signal, state"""
    if not _which("mmcli"):
        return None
    lst = _mmcli_json(["-L"]) or {}
    paths = lst.get("modem-list") or []
    if not paths:
        return None
    m = (_mmcli_json(["-m", paths[0].rsplit("/", 1)[-1]]) or {}).get("modem") or {}
    gen, g3 = m.get("generic") or {}, m.get("3gpp") or {}
    sig = (gen.get("signal-quality") or {}).get("value")
    return {"source": "modemmanager", "model": " ".join(x for x in (gen.get("manufacturer"), gen.get("model")) if x and x != "--"),
            "state": gen.get("state"), "operator": g3.get("operator-name") if g3.get("operator-name") != "--" else None,
            "technology": ", ".join(t.upper() for t in (gen.get("access-technologies") or [])) or None,
            "signalPercent": int(sig) if str(sig).isdigit() else None, "registration": g3.get("registration-state")}


# Huawei HiLink CurrentNetworkType(Ex) values
HILINK_NET = {0: "No service", 1: "GSM", 2: "GPRS", 3: "EDGE", 4: "WCDMA", 5: "HSDPA", 6: "HSUPA", 7: "HSPA",
              8: "TD-SCDMA", 9: "HSPA+", 19: "LTE", 41: "WCDMA", 42: "HSDPA", 43: "HSUPA", 44: "HSPA", 45: "HSPA+",
              46: "DC-HSPA+", 61: "TD-SCDMA", 101: "LTE", 1011: "LTE CA", 111: "5G NSA", 112: "5G SA"}
HILINK_STATUS = {900: "connecting", 901: "connected", 902: "disconnected", 903: "disconnecting"}
_hilink = {"at": 0.0, "gw": None, "value": None}


def hilink_modem(gateway):
    """A USB "HiLink" modem (Huawei E3372 and kin: a router of its own, the upstream default): its web
    API at the gateway answers operator, network type and signal bars. Cached 10 s; None if no HiLink."""
    import urllib.request
    import xml.etree.ElementTree as ET
    now = time.monotonic()
    if _hilink["gw"] == gateway and now - _hilink["at"] < 10:
        return _hilink["value"]

    def get(path, headers):
        req = urllib.request.Request("http://%s%s" % (gateway, path), headers=headers)
        with urllib.request.urlopen(req, timeout=1.5) as r:
            root = ET.fromstring(r.read(16384))
        if root.tag == "error":
            raise ValueError(root.findtext("code"))
        return {c.tag: (c.text or "") for c in root}

    value = None
    try:
        headers = {}
        try:
            tok = get("/api/webserver/SesTokInfo", {})
            headers = {"Cookie": tok.get("SesInfo", ""), "__RequestVerificationToken": tok.get("TokInfo", "")}
        except (OSError, ValueError, ET.ParseError):
            pass
        st = get("/api/monitoring/status", headers)
        value = {"source": "hilink", "model": None, "operator": None,
                 "state": HILINK_STATUS.get(int(st.get("ConnectionStatus") or 0), st.get("ConnectionStatus")),
                 "technology": HILINK_NET.get(int(st.get("CurrentNetworkTypeEx") or st.get("CurrentNetworkType") or 0)),
                 "signalPercent": int(st["SignalIcon"]) * 20 if (st.get("SignalIcon") or "").isdigit() else None,
                 "registration": None}
        try:
            value["operator"] = get("/api/net/current-plmn", headers).get("FullName") or None
        except (OSError, ValueError, ET.ParseError):
            pass
        try:
            value["model"] = get("/api/device/basic_information", headers).get("devicename") or None
        except (OSError, ValueError, ET.ParseError):
            pass
    except (OSError, ValueError, ET.ParseError):
        value = None
    _hilink.update({"at": now, "gw": gateway, "value": value})
    return value


def lte_modem():
    """Whichever modem is there: a HiLink router behind a modem interface, else a ModemManager modem"""
    try:
        names = os.listdir("/sys/class/net")
    except OSError:
        names = []
    for name in names:
        if iface_kind(name) != "lte" or (_read("/sys/class/net/%s/operstate" % name) or "") == "down":
            continue
        gw = None
        try:
            with open("/proc/net/route") as f:
                for line in f:
                    c = line.split()
                    if c[0] == name and c[2] != "00000000":
                        gw = socket.inet_ntoa(bytes.fromhex(c[2])[::-1])
                        break
        except (OSError, ValueError):
            pass
        if gw:
            m = hilink_modem(gw)
            if m:
                m["interface"] = name
                return m
    m = modemmanager_modem()
    return m


def parse_iw_info(text):
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("ssid "):
            out["ssid"] = line[5:]
        elif line.startswith("channel "):
            m = re.match(r"channel (\d+) \((\d+) MHz\)(?:, width: (\d+) MHz)?", line)
            if m:
                out["channel"], out["frequencyMhz"] = int(m.group(1)), int(m.group(2))
                out["widthMhz"] = int(m.group(3)) if m.group(3) else None
        elif line.startswith("type "):
            out["mode"] = line[5:]
    return out


def parse_stations(text):
    stations, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^Station ([0-9a-f:]{17})", line)
        if m:
            cur = {"mac": m.group(1)}
            stations.append(cur)
            continue
        if cur is None or ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        if k == "signal":
            m = re.match(r"(-?\d+)", v)
            cur["signalDbm"] = int(m.group(1)) if m else None
        elif k == "connected time":
            cur["connectedSeconds"] = int(v.split()[0]) if v.split()[0].isdigit() else None
        elif k == "tx bitrate":
            cur["txMbps"] = float(v.split()[0]) if re.match(r"^[\d.]+", v) else None
        elif k == "rx bitrate":
            cur["rxMbps"] = float(v.split()[0]) if re.match(r"^[\d.]+", v) else None
        elif k == "inactive time":
            cur["inactiveMs"] = int(v.split()[0]) if v.split()[0].isdigit() else None
    return stations


DNSMASQ_LEASES = ("/var/lib/misc/dnsmasq.leases", "/var/lib/dnsmasq/dnsmasq.leases", "/tmp/dnsmasq.leases")


def dhcp_leases():
    out = {}
    for path in DNSMASQ_LEASES:
        try:
            with open(path) as f:
                for line in f:
                    c = line.split()
                    if len(c) >= 4:
                        out[c[1].lower()] = {"ip": c[2], "name": None if c[3] == "*" else c[3]}
            break
        except OSError:
            continue
    return out


def service_active(name):
    if os.path.isdir("/run/systemd/system"):
        return _run(["systemctl", "is-active", name], timeout=3).strip() == "active"
    return _run(["rc-service", name, "status"], timeout=3).find("started") >= 0


def hotspot_status(env):
    iface = env.get("AP_IFACE", "wlan0")
    present = os.path.isdir("/sys/class/net/" + iface)
    st = {"interface": iface, "present": present, "ssid": env.get("AP_SSID"), "running": False,
          "address": iface_ipv4(iface) if present else None, "clients": []}
    if not present:
        return st
    if _which("iw"):
        info = parse_iw_info(_run(["iw", "dev", iface, "info"], timeout=3))
        st.update({k: v for k, v in info.items() if k != "ssid"})
        st["running"] = info.get("mode") == "AP" and service_active("hostapd")
        if info.get("ssid"):
            st["ssid"] = info["ssid"]
        leases = dhcp_leases()
        for sta in parse_stations(_run(["iw", "dev", iface, "station", "dump"], timeout=3)):
            sta.update(leases.get(sta["mac"], {}))
            st["clients"].append(sta)
    return st


def established_on(port):
    """Established TCP connections to a local port (the page's display socket: one per open car page)"""
    n = 0
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(path) as f:
                next(f)
                for line in f:
                    c = line.split()
                    if len(c) > 3 and c[3] == "01" and int(c[1].rsplit(":", 1)[1], 16) == port:
                        n += 1
        except (OSError, ValueError, StopIteration):
            continue
    return n


GPS_FEED_PORT = int(os.environ.get("TESLALINUX_GPS_FEED_PORT", "9997"))


def gps_status():
    """The last fix the car sent (services/gps/gps.py hands the latest fix younger than 10 s to every new
    feed reader), or none"""
    try:
        s = socket.create_connection(("127.0.0.1", GPS_FEED_PORT), timeout=0.5)
    except OSError:
        return {"service": False, "fix": None}
    try:
        s.settimeout(0.4)
        data = b""
        while b"\n" not in data and len(data) < 512:
            chunk = s.recv(256)
            if not chunk:
                break
            data += chunk
    except OSError:
        pass
    finally:
        s.close()
    c = data.split(b"\n", 1)[0].decode("ascii", "replace").split()
    if len(c) < 6:
        return {"service": True, "fix": None}

    def f(x):
        try:
            v = float(x)
            return None if v != v else v
        except ValueError:
            return None
    return {"service": True, "fix": {"latitude": f(c[0]), "longitude": f(c[1]), "speedMps": f(c[2]),
                                     "bearing": f(c[3]), "accuracyM": f(c[4]),
                                     "ageSeconds": max(0, int(time.time() - int(c[5]) / 1000)) if c[5].isdigit() else None}}


def _read_throttled():
    if not _which("vcgencmd"):
        return None
    m = re.search(r"throttled=(0x[0-9a-fA-F]+)", _run(["vcgencmd", "get_throttled"], timeout=3))
    if not m:
        return None
    v = int(m.group(1), 16)
    # bits 0-3 now: under-voltage, frequency capped, throttled, soft temperature limit
    return {"underVoltage": bool(v & 1), "capped": bool(v & 2), "throttled": bool(v & 4),
            "softTempLimit": bool(v & 8), "sinceBoot": bool(v & 0xF0000)}


def system_status(throttled=None, _use_cached_throttled=False):
    mem = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                mem[k] = int(v.split()[0]) * 1024
    except (OSError, ValueError):
        pass
    try:
        vfs = os.statvfs("/")
        disk = {"total": vfs.f_blocks * vfs.f_frsize, "free": vfs.f_bavail * vfs.f_frsize}
    except OSError:
        disk = None
    try:
        uptime = int(float((_read("/proc/uptime") or "0").split()[0]))
    except ValueError:
        uptime = None
    try:
        load = [float(x) for x in (_read("/proc/loadavg") or "").split()[:3]]
    except ValueError:
        load = []
    if not _use_cached_throttled:
        throttled = _read_throttled()
    return {"hostname": socket.gethostname(), "os": os_name(), "kernel": os.uname().release,
            "model": _read("/sys/firmware/devicetree/base/model") or os.uname().machine,
            "uptimeSeconds": uptime, "load": load, "cpuTemperature": cpu_temperature(), "cpus": os.cpu_count(),
            "memory": {"total": mem.get("MemTotal"), "available": mem.get("MemAvailable")}, "disk": disk,
            "throttled": throttled, "boot": boot_status(), "teslalinux": dist_info()}


DIST_VALUE_RE = re.compile(r"[A-Za-z0-9._+-]{1,64}")


def dist_info():
    """status.system.teslalinux: the Teslalinux release installed, from the dist's MANIFEST
    ("release=v0.4.0", the tag it was published under, empty for a local pack; "version=", the
    dist's build name). None without a MANIFEST (an install from a repository copy, the Alpine
    image), so the page says no version is recorded."""
    text = _read(DIST_MANIFEST)
    if text is None:
        return None
    out = {"release": None, "version": None}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep and k in out and out[k] is None and DIST_VALUE_RE.fullmatch(v.strip()):
            out[k] = v.strip()
    return out


BOOT_KEYS = ("kernelSeconds", "userspaceSeconds", "hotspotSeconds", "pageSeconds", "appFrameSeconds", "appMapSeconds")


def boot_status():
    """status.system.boot: this start's milestones in seconds since the kernel's start (null: not
    reached, or not measured yet), whether they are final, and the last starts, newest first
    (host/teslalinux-boottime's file). None without a file (the measurement never ran)."""
    try:
        with open(BOOTTIME_STATE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    def num(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None

    cur = data.get("current") if isinstance(data.get("current"), dict) else {}
    # a record from an earlier boot is history only: this boot is not measured yet
    if cur.get("bootId") != (_read(BOOT_ID_FILE) or "").strip():
        cur = {}
    out = {"at": num(cur.get("at"))}
    out.update({k: num(cur.get(k)) for k in BOOT_KEYS})
    out["final"] = cur.get("final") is True
    out["firmwareCounted"] = cur.get("firmwareCounted") is True
    hist = data.get("history") if isinstance(data.get("history"), list) else []
    out["history"] = [{"at": num(h.get("at")), "pageSeconds": num(h.get("pageSeconds")),
                       "hotspotSeconds": num(h.get("hotspotSeconds")), "appFrameSeconds": num(h.get("appFrameSeconds")),
                       "appMapSeconds": num(h.get("appMapSeconds"))}
                      for h in hist[:10] if isinstance(h, dict)]
    return out


def os_name():
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        env = _env_file(path)
        if env.get("PRETTY_NAME"):
            return env["PRETTY_NAME"]
    return os.uname().sysname


STATUS_CACHE_TTL = float(os.environ.get("TESLALINUX_STATUS_CACHE_TTL", "3.0"))
NETWORK_CACHE_TTL = float(os.environ.get("TESLALINUX_NETWORK_CACHE_TTL", "3.0"))
_probe_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="tl-probe")
_status_cache_lock = threading.Lock()
_status_cache = {"at": 0.0, "key": None, "val": None, "gen": 0}
_network_cache_lock = threading.Lock()
_network_cache = {"at": 0.0, "lte": None, "wifi": None, "gen": 0}


def invalidate_status_caches():
    """After a change: the next read probes again. The generation counts changes, so a probe that was
    already running when the change came does not store what it read before it."""
    with _status_cache_lock:
        _status_cache["at"] = 0.0
        _status_cache["gen"] += 1
    with _network_cache_lock:
        _network_cache["at"] = 0.0
        _network_cache["gen"] += 1


def _status_probes(env):
    """Run the slow subprocess/network probes of /api/status in parallel with a short TTL cache,
    leaving fast file-backed fields (boot, dist, app, mem/disk/uptime) always live."""
    key = (env.get("AP_IFACE", "wlan0"), env.get("AP_SSID"))
    now = time.monotonic()
    with _status_cache_lock:
        if STATUS_CACHE_TTL > 0 and _status_cache["val"] is not None and _status_cache["key"] == key and now - _status_cache["at"] < STATUS_CACHE_TTL:
            return _status_cache["val"]
        gen = _status_cache["gen"]
    futs = {
        "throttled": _probe_pool.submit(_read_throttled),
        "hotspot": _probe_pool.submit(hotspot_status, env),
        "internet": _probe_pool.submit(internet_check),
        "modem": _probe_pool.submit(lte_modem),
        "gps": _probe_pool.submit(gps_status),
    }
    val = {k: f.result() for k, f in futs.items()}
    with _status_cache_lock:
        if _status_cache["gen"] == gen:
            _status_cache.update({"at": time.monotonic(), "key": key, "val": val})
    return val


def status():
    """GET /api/status: what the device is connected to right now, for the settings page's Status"""
    env = current_env()
    probes = _status_probes(env)
    iface, gw = default_route()
    uplink = None
    if iface:
        rx, tx = iface_bytes(iface)
        uplink = {"interface": iface, "kind": iface_kind(iface), "address": iface_ipv4(iface), "gateway": gw,
                  "rxBytes": rx, "txBytes": tx}
    return {"time": int(time.time()), "system": system_status(throttled=probes["throttled"], _use_cached_throttled=True),
            "hotspot": probes["hotspot"],
            "uplink": uplink, "internet": probes["internet"], "modem": probes["modem"], "failover": uplink_state(),
            "displayViewers": established_on(int(os.environ.get("TESLALINUX_DISPLAY_PORT", "9091"))),
            "gps": probes["gps"], "app": app_state()}


# ---------------------------------------------------------------------------- network settings

NETWORK = os.environ.get("TESLALINUX_NETWORK", "/usr/local/bin/teslalinux-network")
SSID_MAX = 32
PSK_RE = re.compile(r"^(?:[\x20-\x7e]{8,63}|[0-9A-Fa-f]{64})$")
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
APN_RE = re.compile(r"^(?:[A-Za-z0-9][A-Za-z0-9.-]{0,62})?$")
CRED_RE = re.compile(r"^[\x20-\x7e]{0,64}$")


def _root(cmd):
    return ["sudo", "-n"] + cmd if APPLY_SUDO and os.geteuid() != 0 else cmd


def _parse_json_or_none(text):
    try:
        return json.loads(text) if text and text.strip() else None
    except ValueError:
        return None


def _fetch_network_states():
    """Read both LTE and Wi-Fi state in one teslalinux-network invocation (falling back to parallel
    lte-state + wifi-state for older helpers or test stubs), with a short TTL cache."""
    now = time.monotonic()
    with _network_cache_lock:
        if NETWORK_CACHE_TTL > 0 and _network_cache["at"] > 0 and now - _network_cache["at"] < NETWORK_CACHE_TTL:
            return _network_cache["lte"], _network_cache["wifi"]
        gen = _network_cache["gen"]
    lte, wifi = None, None
    combined = _parse_json_or_none(_run(_root([NETWORK, "state"]), timeout=10))
    if isinstance(combined, dict) and ("lte" in combined or "wifi" in combined):
        lte, wifi = combined.get("lte"), combined.get("wifi")
    else:
        f_lte = _probe_pool.submit(_run, _root([NETWORK, "lte-state"]), 10)
        f_wifi = _probe_pool.submit(_run, _root([NETWORK, "wifi-state"]), 10)
        lte = _parse_json_or_none(f_lte.result())
        wifi = _parse_json_or_none(f_wifi.result())
    with _network_cache_lock:
        if _network_cache["gen"] == gen:
            _network_cache.update({"at": time.monotonic(), "lte": lte, "wifi": wifi})
    return lte, wifi


def network_state():
    """GET /api/network: hotspot name/country (never the password), LTE settings (password left out)"""
    env = current_env()
    iface = env.get("AP_IFACE", "wlan0")
    lte, wifi_raw = _fetch_network_states()
    wifi = dict(wifi_raw) if isinstance(wifi_raw, dict) else wifi_raw
    if isinstance(wifi, dict):
        live = (uplink_state() or {}).get("wifi") or {}
        wifi["ssid"], wifi["signalDbm"] = live.get("ssid"), live.get("signalDbm")
    return {"wifi": wifi,
            "hotspot": {"ssid": env.get("AP_SSID", ""), "country": env.get("AP_COUNTRY", ""),
                        "pskSet": bool(env.get("AP_PSK")), "interface": iface,
                        "present": os.path.isdir("/sys/class/net/" + iface)},
            "lte": lte, "modemDetected": bool(modem_detected()),
            "modemManager": bool(_which("mmcli")) and bool(_which("nmcli"))}


UPLINK_STATE = os.environ.get("TESLALINUX_UPLINK_STATE", "/run/teslalinux/uplink.json")


def uplink_state():
    """teslalinux-uplink's view: the uplink in use and why, each candidate's health, the backup Wi-Fi's
    network. None when the daemon does not run (or its state is older than a minute)."""
    st = _read_json(UPLINK_STATE)
    if not st or time.time() - (st.get("time") or 0) > 60:
        return None
    return st


def wifi_scan():
    """GET /api/wifiScan: the networks the backup Wi-Fi card sees (teslalinux-network wifi-scan, root)"""
    out = _run(_root([NETWORK, "wifi-scan"]), timeout=45)
    try:
        return json.loads(out)
    except ValueError:
        return {"iface": None, "networks": [], "error": "scan failed"}


WIFI_CONNECT_STATE = os.environ.get("TESLALINUX_WIFI_CONNECT_STATE", "/run/teslalinux/wifi-connect.json")
WIFI_CONNECT_STALE = 120  # an attempt "connecting" for longer than this died (the helper waits at most ~65 s)


def wifi_connect_state():
    """GET /api/wifiConnect: the last Connect attempt (written by the root helper, no secrets) and the
    network the backup card is on now"""
    st = _read_json(WIFI_CONNECT_STATE)
    if isinstance(st, dict) and st.get("state") == "connecting" and time.time() - (st.get("started") or 0) > WIFI_CONNECT_STALE:
        st.update(state="failed", result="failed", message="The attempt stopped without a result")
    live = (uplink_state() or {}).get("wifi") or {}
    current = {"ssid": live["ssid"], "signalDbm": live.get("signalDbm")} if live.get("ssid") else None
    if isinstance(st, dict):
        st.pop("pid", None)
    return {"attempt": st if isinstance(st, dict) else None, "current": current}


def wifi_connect(req):
    """POST /api/wifiConnect: start joining a saved network; (ok, message)"""
    if not isinstance(req, dict) or not isinstance(req.get("ssid"), str) or not 1 <= len(req["ssid"].encode("utf-8")) <= SSID_MAX \
            or any(ord(c) < 0x20 or ord(c) == 0x7f for c in req["ssid"]):
        return None, "invalid network name"
    try:
        r = subprocess.run(_root([NETWORK, "wifi-connect"]), input=json.dumps({"ssid": req["ssid"]}), capture_output=True,
                           text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    invalidate_status_caches()
    try:
        out = json.loads(r.stdout)
        return bool(out.get("ok")), str(out.get("message") or "")
    except (ValueError, AttributeError):
        return False, (r.stderr.strip().splitlines() or ["failed"])[-1].replace("teslalinux-network: ", "")


def valid_wifi_ops(w):
    if not isinstance(w, dict):
        return False
    if "enabled" in w and not isinstance(w["enabled"], bool):
        return False
    if "prefer" in w and w["prefer"] not in ("lte", "wifi"):
        return False
    if "remove" in w and not isinstance(w["remove"], str):
        return False
    add = w.get("add")
    if add is not None:
        if not isinstance(add, dict):
            return False
        ssid = add.get("ssid")
        if not isinstance(ssid, str) or not 1 <= len(ssid.encode("utf-8")) <= SSID_MAX \
                or any(ord(c) < 0x20 or ord(c) == 0x7f for c in ssid):
            return False
        psk = add.get("psk")
        if psk not in (None, "") and (not isinstance(psk, str) or not PSK_RE.match(psk)):
            return False
        for k in ("hidden", "open"):
            if k in add and not isinstance(add[k], bool):
                return False
    return True


def valid_network_request(req):
    if not isinstance(req, dict) or req.get("when") not in ("now", "boot"):
        return False
    hot, lte = req.get("hotspot"), req.get("lte")
    if "wifi" in req and not valid_wifi_ops(req["wifi"]):
        return False
    if hot is not None:
        if not isinstance(hot, dict):
            return False
        ssid = hot.get("ssid")
        if ssid is not None and (not isinstance(ssid, str) or not 1 <= len(ssid.encode("utf-8")) <= SSID_MAX
                                 or any(ord(c) < 0x20 or ord(c) == 0x7f for c in ssid)):
            return False
        psk = hot.get("psk")
        if psk not in (None, "") and (not isinstance(psk, str) or not PSK_RE.match(psk)):
            return False
        country = hot.get("country")
        if country is not None and (not isinstance(country, str) or not COUNTRY_RE.match(country)):
            return False
    if lte is not None:
        if not isinstance(lte, dict):
            return False
        for k, rx in (("apn", APN_RE), ("user", CRED_RE), ("password", CRED_RE)):
            if k in lte and (not isinstance(lte[k], str) or not rx.match(lte[k])):
                return False
        for k in ("roaming", "enabled", "clearPassword"):
            if k in lte and not isinstance(lte[k], bool):
                return False
    return True


def set_network(req):
    """POST /api/network: the root helper writes the env file / LTE profile; "now" also restarts the
    hotspot a moment after this reply. Returns (ok, message)."""
    try:
        r = subprocess.run(_root([NETWORK, "apply", req["when"]]), input=json.dumps(req), capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    if r.returncode != 0:
        return False, (r.stderr.strip().splitlines() or ["failed"])[-1].replace("teslalinux-network: ", "")
    invalidate_status_caches()
    return True, "ok"


# ---------------------------------------------------------------------------- system update

SYSUPDATE = os.environ.get("TESLALINUX_SYSUPDATE", "/usr/local/bin/teslalinux-system-update")
SYSUPDATE_DIR = os.environ.get("TESLALINUX_SYSUPDATE_DIR", "/var/lib/teslalinux/sysupdate")
SYSUPDATE_LOG = os.environ.get("TESLALINUX_SYSUPDATE_LOG", "/var/log/teslalinux/system-update.log")


def sysupdate_running():
    import fcntl
    try:
        fd = os.open(os.path.join(SYSUPDATE_DIR, "lock"), os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


LOG_CHUNK = 65536


def sysupdate_log(offset):
    """The run's log from byte OFFSET, whole lines only (a line still being written comes next time):
    (text, new offset, reset). An offset past the end means a new run started: it reads from 0."""
    try:
        with open(SYSUPDATE_LOG, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            reset = offset > size
            if reset:
                offset = 0
            f.seek(offset)
            data = f.read(LOG_CHUNK)
    except OSError:
        return "", 0, offset > 0
    end = data.rfind(b"\n")
    if end < 0:
        return "", offset, reset
    data = data[:end + 1]
    return data.decode("utf-8", "replace"), offset + len(data), reset


def sysupdate_state(log_from=None):
    """GET /api/systemUpdate[?log=OFFSET]: the helper's state file, whether a run is going on, its live
    progress, the log (its tail, or with ?log= the new lines since OFFSET, for the page's terminal), and
    what the device would download over (LTE data is metered)"""
    st = _read_json(os.path.join(SYSUPDATE_DIR, "state.json")) or {
        "phase": "idle", "lastCheck": 0, "lastUpgrade": 0, "available": [], "result": "", "message": ""}
    running = sysupdate_running()
    if not running:
        st["phase"] = "idle"  # a run cut short (power loss) leaves its phase behind
    st["running"] = running
    st["progress"] = _read_json(os.path.join(SYSUPDATE_DIR, "progress.json")) if running else None
    st["manager"] = "apt" if _which("apt-get") else ("apk" if _which("apk") else None)
    st["os"] = os_name()
    st["kernel"] = os.uname().release
    if log_from is not None:
        st["log"], st["logOffset"], st["logReset"] = sysupdate_log(log_from)
    else:
        try:
            with open(SYSUPDATE_LOG, "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 4096))
                st["logTail"] = f.read().decode("utf-8", "replace").splitlines()[-12:]
        except OSError:
            st["logTail"] = []
    iface, _gw = default_route()
    st["uplink"] = iface_kind(iface) if iface else None
    if "rebootRequired" not in st:
        st["rebootRequired"] = False
    return st


def sysupdate_action(action):
    """POST /api/systemUpdate {"action": check|upgrade|reboot}: (http code, message)"""
    try:
        r = subprocess.run(_root([SYSUPDATE, action]), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return 500, str(e)
    if r.returncode == 3:
        return 409, "an update is already running"
    if r.returncode != 0:
        return 500, (r.stderr.strip().splitlines() or ["failed"])[-1]
    return 200, "ok"


# ---------------------------------------------------------------------------- Teslalinux releases

RELEASE_UPDATE = os.environ.get("TESLALINUX_RELEASE_UPDATE", "/usr/local/bin/teslalinux-release-update")
RELEASE_UPDATE_DIR = os.environ.get("TESLALINUX_RELEASE_UPDATE_DIR", "/var/lib/teslalinux/release-update")
# POST /api/releaseUpdate {"action": ...}: the helper's command for each (exactly the sudoers rule's)
RELEASE_ACTIONS = {"check": ["check"], "download": ["download"], "downloadMetered": ["download", "--metered"],
                   "installNow": ["install-now"], "goBack": ["go-back"]}
RELEASE_PHASES = ("idle", "downloading", "preparing", "installing", "restarting", "health", "rolling-back")


def release_update_running():
    import fcntl
    try:
        fd = os.open(os.path.join(RELEASE_UPDATE_DIR, "lock"), os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def release_unsupported():
    """Why this device does not update itself to a release (as AOSP reports a missing feature), or None."""
    if (_env_file("/etc/os-release").get("ID") or "") == "alpine":
        return "The Alpine image is updated by writing a new image to its card. Releases install on Raspberry Pi OS."
    if not os.path.exists(RELEASE_UPDATE):
        return "This installation has no release updater. Install a release with install.sh to get it."
    return None


def release_update_state():
    """GET /api/releaseUpdate: the release updater's state (root's file, world-readable, nothing secret
    in it), the installed and previous release, the download's progress and whether a run is going on."""
    why = release_unsupported()
    st = _read_json(os.path.join(RELEASE_UPDATE_DIR, "state.json")) or {}
    why = why or st.get("unavailable")
    raw = _read_json(os.path.join(RELEASE_UPDATE_DIR, "settings.json")) or {}
    running = release_update_running()
    phase = st.get("phase") if st.get("phase") in RELEASE_PHASES else "idle"
    if not running and phase in ("downloading", "preparing", "installing", "rolling-back"):
        phase = "idle"  # a run cut short
    prog = _read_json(os.path.join(RELEASE_UPDATE_DIR, "progress.json")) if phase == "downloading" else None

    def rel(v):
        if not isinstance(v, dict) or not isinstance(v.get("tag"), str):
            return None
        return {"tag": v["tag"], "publishedAt": v.get("publishedAt"), "size": v.get("size"),
                "notes": v.get("notes") if isinstance(v.get("notes"), str) else ""}
    avail = rel(st.get("available"))
    pend = rel(st.get("pending"))
    if pend:
        # made ready while the app ran (host/teslalinux-release-update prepare): the install only switches
        raw_p = st["pending"]
        pend["prepared"] = raw_p.get("prepared") if isinstance(raw_p.get("prepared"), int) else None
        pend["prepareFailed"] = bool(raw_p.get("prepareFailed"))
    if pend and avail and avail["tag"] == pend["tag"]:
        pend["notes"] = avail["notes"]
    li = st.get("lastInstall") if isinstance(st.get("lastInstall"), dict) else {}
    inst = dist_info()
    prev = None
    if li.get("tag") and inst and li.get("tag") == inst.get("release") and isinstance(li.get("fromDist"), str) \
            and os.path.isdir(li["fromDist"]) and os.path.realpath(li["fromDist"]) != os.path.realpath(os.path.dirname(DIST_MANIFEST)):
        prev = li.get("from") or os.path.basename(li["fromDist"])
    else:
        prev = release_previous_from_backups()
    bad = st.get("bad") if isinstance(st.get("bad"), dict) else {}
    iface, _gw = default_route()
    return {
        "supported": why is None, "unsupportedReason": why,
        "settings": {"autoUpdate": raw.get("autoUpdate") if isinstance(raw.get("autoUpdate"), bool) else True},
        "installed": inst, "repo": st.get("repo"), "previous": prev,
        "available": avail, "pending": pend, "skipped": bad.get(avail["tag"]) if avail else None,
        "phase": phase, "running": running,
        "progress": {"bytes": prog.get("bytes"), "total": prog.get("total")} if isinstance(prog, dict) else None,
        "health": {"tag": st["health"].get("tag")} if isinstance(st.get("health"), dict) else None,
        "lastCheck": st.get("lastCheck") or 0, "lastCheckOk": st.get("lastCheckOk") or 0,
        "lastResult": st.get("lastResult") or "never-run", "lastMessage": st.get("lastMessage") or "",
        "notices": (st.get("notices") or [])[-5:],
        "uplink": iface_kind(iface) if iface else None,
    }


def release_previous_from_backups():
    """The release `teslalinux rollback` returns to (the installer's latest backup set's dist.before),
    when it is on disk and not the active one: its release tag or build name."""
    root = os.environ.get("TESLALINUX_BACKUP_ROOT", "/var/lib/teslalinux/backup")
    try:
        sets = sorted(n for n in os.listdir(root) if n[:1] == "2")
    except OSError:
        return None
    if not sets:
        return None
    before = (_read(os.path.join(root, sets[-1], "dist.before")) or "").strip()
    if not before or not os.path.isdir(before) or os.path.realpath(before) == os.path.realpath(os.path.dirname(DIST_MANIFEST)):
        return None
    for line in (_read(os.path.join(before, "MANIFEST")) or "").splitlines():
        if line.startswith("release=") and DIST_VALUE_RE.fullmatch(line[8:].strip()):
            return line[8:].strip()
    return os.path.basename(before)


def release_update_action(req):
    """POST /api/releaseUpdate {"action": check|download|downloadMetered|installNow|goBack} or
    {"autoUpdate": bool}: the helper (root, one sudoers rule) records the request and starts its
    service; (http code, message)"""
    if not isinstance(req, dict) or len(req) != 1:
        return 400, "invalid request"
    if "autoUpdate" in req:
        if not isinstance(req["autoUpdate"], bool):
            return 400, "invalid request"
        args = ["auto", "on" if req["autoUpdate"] else "off"]
    elif req.get("action") in RELEASE_ACTIONS:
        args = RELEASE_ACTIONS[req["action"]]
    else:
        return 400, "invalid request"
    why = release_unsupported()
    if why:
        return 409, why
    try:
        r = subprocess.run(_root([RELEASE_UPDATE] + args), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return 500, str(e)
    if r.returncode != 0:
        return 500, (r.stderr.strip().splitlines() or ["failed"])[-1]
    return 200, "ok"


# ---------------------------------------------------------------------------- certificate

def wifi_qr_text(ssid, psk):
    """the Wi-Fi network as phone cameras read it (the ZXing WIFI: format; \\ ; , : " escaped)"""
    esc = lambda v: re.sub(r'([\\;,:"])', r"\\\1", v)  # noqa: E731
    if not psk:
        return "WIFI:T:nopass;S:%s;;" % esc(ssid)
    return "WIFI:T:WPA;S:%s;P:%s;;" % (esc(ssid), esc(psk))


def phone_link_state(client_ip):
    """GET /api/phoneLink: the phone page's address on this device's name (the car's own page may be on
    fullscreen.DEVICE_HOST or an IP literal, so not the request's host), the hotspot to join first, and
    both as QR codes for the phone's camera; the hotspot's code only for a client on the hotspot"""
    env = current_env()
    url = "https://%s/phone.html" % (env.get("DEVICE_HOST") or "car.alexahub.dev")
    ssid, psk, subnet = env.get("AP_SSID", ""), env.get("AP_PSK", ""), env.get("AP_SUBNET", "")
    on_hotspot = bool(client_ip and subnet and client_ip.startswith(subnet + "."))
    try:
        import tlqr  # services/gates/tlqr.py, installed next to this file
    except ImportError:  # without it the page shows the address and the hotspot's name as text only
        tlqr = None
    qr = wifi_qr = None
    if tlqr:
        try:
            qr = tlqr.svg(url, module=6)
            if on_hotspot and ssid:
                wifi_qr = tlqr.svg(wifi_qr_text(ssid, psk), module=6)
        except ValueError:  # longer than the encoder's 213 bytes: the text instructions remain
            pass
    return {"url": url, "ssid": ssid, "qr": qr, "wifiQr": wifi_qr}


def qr_state(text):
    """GET /api/qr: a web address the page shows for a phone to open, as a QR code (null when it is too
    long for the encoder or the encoder is not there: the page shows the address as text)"""
    try:
        import tlqr
        return {"qr": tlqr.svg(text, module=6)}
    except (ImportError, ValueError):
        return {"qr": None}


def certificate_state():
    try:
        with open(CERT_STATE) as f:
            st = json.load(f)
    except (OSError, ValueError):
        return None
    if isinstance(st, dict) and isinstance(st.get("notAfter"), (int, float)):
        st["daysLeft"] = round((st["notAfter"] - time.time()) / 86400.0, 1)
    return st


# ---------------------------------------------------------------------------- PalGate gates

GATES_ROUTES_GET = {"gates", "gatesLink", "gatesEvents"}
GATES_ROUTES_POST = {"gatesLink", "gatesUnlink", "gatesRefresh", "gatesSettings", "gatesPosition", "gatesOpen"}
GATES_MAX_BODY = 65536


def gates_forward(method, path, body):
    """one /api/gates* request to teslalinux-gates, unchanged: (status, JSON body). The events route
    is a long poll of at most 25 s (nginx's proxy_read_timeout for /api is 30 s)."""
    import http.client
    u = urllib.parse.urlsplit(GATES_URL)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=35)
    try:
        conn.request(method, path, body=body if method == "POST" else None,
                     headers={"Content-Type": "application/json"} if method == "POST" else {})
        r = conn.getresponse()
        data = r.read()
        return r.status, data
    except (OSError, http.client.HTTPException):
        return 503, json.dumps({"ok": False, "message": "The gates service is not running."}).encode()
    finally:
        conn.close()


# ---------------------------------------------------------------------------- the car's own link

def carkey_call(method, path, body=None, timeout=25):
    """teslalinux-carkey (services/carkey, root): (status, JSON) or (None, None) when not running.
    A pair request waits on the car (up to 20 s there)."""
    import http.client
    u = urllib.parse.urlsplit(CARKEY_URL)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    try:
        conn.request(method, path, body=json.dumps(body).encode() if body is not None else None,
                     headers={"Content-Type": "application/json"} if body is not None else {})
        r = conn.getresponse()
        return r.status, json.loads(r.read() or b"null")
    except (OSError, http.client.HTTPException, ValueError):
        return None, None
    finally:
        conn.close()


def carsync_settings():
    s = dict(CARSYNC_DEFAULTS)
    d = _read_json(CARSYNC_SETTINGS) or {}
    for k in CARSYNC_DEFAULTS:
        if isinstance(d.get(k), bool):
            s[k] = d[k]
    return s


def car_link_state():
    """GET /api/carLink: the car's own link (teslalinux-carkey's state, null while it does not run),
    the follow settings, and what teslalinux-carsync did last"""
    _, st = carkey_call("GET", "/state", timeout=3)
    sync = _read_json(CARSYNC_STATUS) or {}
    try:
        with open(CAR_CLOCK_MARK) as f:
            from_car = f.read().strip()[:40] or None
    except OSError:
        from_car = None
    return {"running": isinstance(st, dict), "car": st if isinstance(st, dict) else None,
            "settings": carsync_settings(),
            "sync": {"sent": sync.get("sent"), "lastAction": sync.get("lastAction"),
                     "gpsFeeding": bool(sync.get("gpsFeeding"))},
            "clock": {"fromCar": from_car, "network": os.path.exists(TIMESYNC_MARK)}}


def set_car_link(req):
    """POST /api/carLink: {"vin": "..."} | {"action": "pair"|"forget"} | {"follow"?: bool, "carGps"?: bool}
    -> (ok, message); None for a request that is not one of those"""
    if not isinstance(req, dict) or not req:
        return None
    if set(req) == {"vin"} and isinstance(req["vin"], str) and len(req["vin"]) <= 32:
        code, res = carkey_call("POST", "/vin", {"vin": req["vin"]})
    elif set(req) == {"action"} and req["action"] in ("pair", "forget"):
        code, res = carkey_call("POST", "/" + req["action"], {})
    elif req and not set(req) - set(CARSYNC_DEFAULTS) and all(isinstance(v, bool) for v in req.values()):
        with _apply_lock:
            s = carsync_settings()
            s.update(req)
            os.makedirs(os.path.dirname(CARSYNC_SETTINGS), exist_ok=True)
            tmp = CARSYNC_SETTINGS + ".tmp"
            with open(tmp, "w") as f:
                json.dump(s, f)
            # teslalinux-carkey (root) reads carGps from it too
            os.chmod(tmp, 0o644)
            os.replace(tmp, CARSYNC_SETTINGS)
        return True, "Saved"
    else:
        return None
    if code is None:
        return False, "The car link service is not running."
    return bool(isinstance(res, dict) and res.get("ok")), (res or {}).get("message") or "No answer"


# ---------------------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "teslalinux-api"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b"", ctype=None, extra=()):
        self.send_response(code)
        # set_post_routing_handler (cpp:673-678)
        self.send_header("Allow", "GET, POST, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "X-Requested-With, Content-Type, Accept, Origin, Authorization")
        self.send_header("Access-Control-Allow-Methods", "OPTIONS, GET, POST, HEAD")
        for k, v in extra:
            self.send_header(k, v)
        if ctype:
            self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        try:
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # the page went away before its answer (a reload, a cancelled long poll such as
            # /api/gatesEvents): nobody to answer, and not an error of this service
            self.close_connection = True

    def _json(self, obj):
        self._send(200, json.dumps(obj, indent="\t").encode(), "application/json")

    def _ok(self):
        self._send(200, b"OK", "text/plain")  # handle_post_success

    def _error(self):
        self._send(500, b"Internal Server Error", "text/plain")  # handle_error

    def _route(self):
        path = self.path.split("?", 1)[0]
        return path[len("/api/"):] if path.startswith("/api/") else None

    def do_OPTIONS(self):
        route = self._route()
        if route in ROUTES_GET or route in ROUTES_POST or route in GATES_ROUTES_GET or route in GATES_ROUTES_POST:
            # handle_preflight (cpp:160-165)
            return self._send(204, b"", "text/plain; charset=utf-8", (("Access-Control-Max-Age", "1728000"),))
        self._send(404)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        route = self._route()
        p = props()
        if route == "health":
            # the body stays empty as upstream's; the app interface rides along as a header, so the
            # page's existing health checks notice a switch made from another device
            return self._send(200, extra=(("X-Teslalinux-App-Interface", app_interface_state()["interface"]),))
        if route == "configuration":
            return self._json({k: tp.atoi(p.get(k)) for k in CONFIGURATION_KEYS})
        if route == "displayState":
            ds = {name: tp.atoi(p.get(key)) for name, key in DISPLAY_FIELDS}
            ds["isHeadless"] = tp.atoi(p.get(tp.HEADLESS))
            ds.update(dict.fromkeys(REAR_DISPLAY_FIELDS, 0))
            order = ("width", "height", "density", "refreshRate", "quality", "resolutionPreset", "renderer",
                     "isResponsive", "isH264", "isHeadless", "isRearDisplayEnabled", "isRearDisplayPrioritised")
            return self._json({k: ds[k] for k in order})
        if route == "deviceInfo":
            return self._json(device_info(p))
        if route == "appState":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            w = (q.get("wait") or [None])[0]
            return self._json(app_state_full(int(w) if w and w.isdigit() else None))
        if route == "locale":
            return self._json(locale_state())
        if route == "gpuSpeed":
            return self._json(gpu_speed_state())
        if route == "keyboard":
            return self._json(keyboard_state())
        if route == "audioOutput":
            return self._json(audio_output_state())
        if route == "carLink":
            return self._json(car_link_state())
        if route == "appInterface":
            return self._json(app_interface_state(with_map_skin=True))
        if route == "appUpdate":
            return self._json(appupdate_state())
        if route == "status":
            return self._json(status())
        if route == "network":
            return self._json(network_state())
        if route == "wifiScan":
            return self._json(wifi_scan())
        if route == "phoneLink":
            return self._json(phone_link_state(self.headers.get("X-Real-IP")))
        if route == "qr":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            text = (q.get("text") or [""])[0]
            if not text:
                return self._send(400, b"no text", "text/plain")
            return self._json(qr_state(text))
        if route == "wifiConnect":
            return self._json(wifi_connect_state())
        if route == "systemUpdate":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            log_from = (q.get("log") or [None])[0]
            return self._json(sysupdate_state(int(log_from) if log_from and log_from.isdigit() else None))
        if route == "releaseUpdate":
            return self._json(release_update_state())
        if route == "logs":
            return self._json(saved_logs())
        if route == "logsSend":
            return self._json(logs_send_state())
        if route == "diagnostics":
            return self._json(diagnostics_state())
        if route == "logsFile":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            name = (q.get("name") or [""])[0]
            if not LOG_NAME_RE.match(name):
                return self._send(404, b"no such log", "text/plain")
            try:
                with open(os.path.join(LOGS_DIR, name), "rb") as f:
                    data = f.read()
            except OSError:
                return self._send(404, b"no such log", "text/plain")
            return self._send(200, data, "application/gzip",
                              (("Content-Disposition", 'attachment; filename="%s"' % name), ("Cache-Control", "no-store")))
        if route == "openUpdater":
            # Upstream runs `am start -a android.settings.SYSTEM_UPDATE_SETTINGS` on the Android
            # screen. This platform has no system-update activity (the car image is replaced as a
            # whole, apps through tools/apps/install-app.sh), so the request reports that absence
            # instead of pretending: the frontend logs the error and stays where it is.
            return self._send(501, b"no system updater on this device", "text/plain")
        if route == "certificate":
            st = certificate_state()
            return self._json(st) if st is not None else self._send(404)
        if route in GATES_ROUTES_GET:
            code, data = gates_forward("GET", self.path, None)
            return self._send(code, data, "application/json")
        self._send(404)

    def do_POST(self):
        route = self._route()
        if route == "appUpdateUpload":
            # streamed, not read into memory like the small settings bodies below
            if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length") is None:
                return self._send(411, b"Content-Length required", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= APPUPDATE_MAX_UPLOAD:
                self.close_connection = True
                return self._send(413, b"bundle too large or empty", "text/plain")
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            code, res = appupdate_upload(self, n, (q.get("name") or ["bundle"])[0])
            return self._send(code, json.dumps(res).encode(), "application/json")
        if route in GATES_ROUTES_POST:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= GATES_MAX_BODY:
                self.close_connection = True
                return self._send(413, b'{"ok": false, "message": "too large"}', "application/json")
            code, data = gates_forward("POST", self.path, self.rfile.read(n) if n else b"")
            return self._send(code, data, "application/json")
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n > 0 else b""
        if route in TEXT_ROUTES:
            value = body.decode("utf-8", "replace")
            if len(value.encode()) >= PROPERTY_VALUE_MAX or "\0" in value:
                return self._error()
            set_props({TEXT_ROUTES[route]: value})
            return self._ok()
        if route == "appRestart":
            restart_app()
            return self._ok()
        if route == "locale":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            if not isinstance(req, dict):
                return self._error()
            loc, tz = req.get("locale"), req.get("timezone")
            if not isinstance(loc, str) or not isinstance(tz, str) or not LOCALE_RE.match(loc) or not TZ_RE.match(tz) \
                    or not os.path.isfile(os.path.join("/usr/share/zoneinfo", tz)):
                return self._error()
            set_locale(loc, tz)
            return self._ok()
        if route == "gpuSpeed":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            if not isinstance(req, dict) or req.get("speed") not in GPU_SPEEDS:
                return self._error()
            set_gpu_speed(req["speed"])
            return self._json(gpu_speed_state())
        if route == "carLink":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            try:
                res = set_car_link(req)
            except OSError as e:
                print("teslalinux-api: car link settings not written: %s" % e, flush=True)
                return self._error()
            if res is None:
                return self._error()
            return self._json({"ok": res[0], "message": res[1], "state": car_link_state()})
        if route == "audioOutput":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            if not valid_audio_output_request(req):
                return self._error()
            try:
                set_audio_output(req)
            except OSError as e:
                print("teslalinux-api: audio settings not written: %s" % e, flush=True)
                return self._error()
            return self._json(audio_output_state())
        if route == "audioTest":
            try:
                played = play_audio_test()
            except OSError as e:
                print("teslalinux-api: test sound not played: %s" % e, flush=True)
                return self._error()
            played["audio"] = audio_output_state()
            return self._json(played)
        if route == "keyboard":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            if not isinstance(req, dict) or req.get("mode") not in KEYBOARD_MODES:
                return self._error()
            set_keyboard(req["mode"])
            return self._ok()
        if route == "appInterface":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            if (not isinstance(req, dict) or not ("interface" in req or "mapColours" in req or "mapPacing" in req)
                    or ("interface" in req and req["interface"] not in APP_INTERFACES)
                    or ("mapColours" in req and req["mapColours"] not in MAP_COLOURS)
                    or ("mapPacing" in req and req["mapPacing"] not in MAP_PACINGS)):
                return self._error()
            set_app_interface(req.get("interface"), req.get("mapColours"), req.get("mapPacing"))
            return self._ok()
        if route == "appUpdateSettings":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            try:
                ok = set_appupdate_settings(req)
            except OSError:
                return self._error()
            return self._ok() if ok else self._error()
        if route == "appUpdateCheck":
            appupdate_check_now()
            return self._ok()
        if route == "network":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            if not valid_network_request(req):
                return self._send(400, json.dumps({"ok": False, "message": "invalid settings"}).encode(), "application/json")
            ok, msg = set_network(req)
            return self._send(200 if ok else 500, json.dumps({"ok": ok, "message": msg}).encode(), "application/json")
        if route == "wifiConnect":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                req = None
            ok, msg = wifi_connect(req)
            code = 400 if ok is None else 200 if ok else 409  # 409: it cannot start (no card, switched off, not saved)
            return self._send(code, json.dumps({"ok": bool(ok), "message": msg}).encode(), "application/json")
        if route == "systemUpdate":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            if not isinstance(req, dict) or req.get("action") not in ("check", "upgrade", "reboot"):
                return self._error()
            code, msg = sysupdate_action(req["action"])
            return self._send(code, json.dumps({"ok": code == 200, "message": msg}).encode(), "application/json")
        if route == "logs":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            res = logs_action(req)
            if res is None:
                return self._error()
            out = {"ok": res[0], "message": res[1], "name": res[2]}
            # the driver's report to the developer, with Share diagnostics on
            if res[0] and res[2] and req.get("action") == "save":
                code, why = report_saved_logs(res[2], req.get("reason", ""))
                if code or why:
                    out.update(sentCode=code, sendError=why)
            out["logs"] = saved_logs()
            return self._json(out)
        if route == "logsSend":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            res = logs_send(req)
            if res is None:
                return self._error()
            return self._json({"ok": res[0], "message": res[1], "code": res[2]})
        if route == "diagnostics":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            res = set_diagnostics(req)
            if res is None:
                return self._error()
            return self._json(dict(diagnostics_state(), ok=res[0], message=res[1]))
        if route == "releaseUpdate":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            code, msg = release_update_action(req)
            return self._send(code, json.dumps({"ok": code == 200, "message": msg}).encode(), "application/json")
        if route == "displayState":
            try:
                req = json.loads(body.decode("utf-8") or "null")
            except (ValueError, UnicodeDecodeError):
                return self._error()
            if not isinstance(req, dict):
                return self._error()
            changes = {}
            for name, key in DISPLAY_FIELDS:
                v = req.get(name)
                # cJSON_IsNumber: true/false/strings are not numbers
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    return self._error()
                changes[key] = str(int(v))  # cJSON valueint truncates
            for name in REAR_DISPLAY_FIELDS:
                v = req.get(name)
                if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
                    return self._error()
            set_props(changes)
            self._ok()
            apply_display(props())
            return None
        self._send(404)


def main():
    srv = ThreadingHTTPServer((BIND, PORT), Handler)
    srv.daemon_threads = True
    srv.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    srv.serve_forever()


if __name__ == "__main__":
    main()
