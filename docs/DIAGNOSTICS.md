# Diagnostics

What the device can tell the developer, and how. Everything here is off until the driver turns it on
(Settings > Device > Diagnostics), and works only in a release built with the developer's Sentry
project (the release workflow's secret `SENTRY_DSN`).

## For the driver

- **Share diagnostics with the developer** (off by default). With it on:
  - when something goes wrong, the device sends a report with its logs to the developer by itself
    (see the list below);
  - the map gets a **Send logs** button (a bug): it says what the logs hold, sends them on Send, and
    shows a code (`7F3A 2C91`) to tell the developer;
  - **Save logs now** (Settings > Device > Logs) also sends the saved logs, with what the driver
    typed in "What happened?", as the driver's report: its own Sentry issue, titled with those
    words, and the code shown on the row;
  - the system journal is kept on disk (the last 200 MB) instead of only in RAM, so what came before
    a freeze, a restart or a power cut is not lost. Turning it off deletes what was kept.
- **Waze debug logging** (off by default): Waze's own log at its most detailed (its voice guidance,
  routing and map decisions). Waze restarts to take it; its log then reaches back only about 15
  minutes, so it is for finding a problem, not for every day. It works without sharing: the logs
  stay on the device (Settings > Device > Logs).

The logs hold what the device recorded, including where the car drove and the car's VIN (its last
6 characters). They never hold the hotspot or Wi-Fi passwords, the LTE login, tokens, or the
modem's numbers.

## For the developer

**Where things arrive:** the developer's Sentry project (the one whose DSN the release carries). A
tester's code is the `code` tag: search `code:7F3A2C91`. The log snapshot is the event's attachment
(a tar.gz).

**What is reported by itself** (`host/teslalinux-diag`, one Sentry issue per kind):

| Rule | When | Level, logs attached |
|---|---|---|
| `unit-failed` | a teslalinux service, the compositor, nginx, the hotspot, Bluetooth, NetworkManager, ModemManager or timesyncd failed or was killed (Waze's own crash included) | error, yes |
| `app-crash` | Waze's fatal errors (FATAL EXCEPTION, Fatal signal, SIGSEGV, Abort message) | error, yes |
| `traceback` | a Python traceback in a teslalinux service | error, yes |
| `clock-jump` | teslalinux-clockguard restarted Waze because the clock moved | warning |
| `undervoltage`, `storage`, `kernel-bug`, `oom`, `gpu` | the kernel's | warning or error |
| `carlink` | 4 failed connections to the car in 15 minutes while it was there, or the Wi-Fi paused for it did not come back | warning or error |
| `gate-failed` | a gate did not open | warning |
| `update-failed` | a release or app update rolled back or failed its health check | error |
| `manual` | the driver saved logs (Save logs now), with what happened in their words: each one its own issue | warning, yes |
| `throttled` | the firmware's under-voltage, throttling or temperature-limit flags (once a boot) | warning |

Each event carries the matched lines, the last 100 journal lines before it (Sentry's breadcrumbs),
the release, the device's model, its name and uptime. Every event (Send logs too) has the device's
id as Sentry's user (and the `device_id` tag): the last 8 characters of the Pi's serial number, so
one device's events go together and an issue shows how many devices it hits. The same kind is sent at most every 30
minutes (the repeats are counted in the next one), at most 20 events an hour, and at most one log
snapshot every 15 minutes.

**What a snapshot holds** (`host/teslalinux-logs`): this boot's journal and kernel log, the 3 boots
before it while the journal is kept, Waze's own log, the teslalinux log files, the app's, audio's,
car link's, gates' and updates' state, processes, memory and pressure, the firmware's clocks,
voltages and flags, the clock's source, the app's restarts, disks and USB, Bluetooth and the car's
device, Wi-Fi signal and band, LTE state, the hotspot's clients, the audio graph, the non-secret
settings, the boot configuration and the web server's errors.

**Pieces:** `services/api/sentrylogs.py` (one envelope per event, standard library only),
`GET/POST /api/logsSend` and `/api/diagnostics` (`services/api/api.py`), `host/teslalinux-set-diagnostics`
(the root helper: `diagnostics.env`, the journal drop-in `zz-teslalinux-diagnostics.conf`,
`teslalinux-diag.service`), `host/phase1-pios/teslalinux-atl` (Waze's log level in
`waze_config.db`), `web/js/logs/` (the map button). The DSN reaches the device in the dist's
MANIFEST (`sentry_dsn=`, `tools/debvm/pack-dist.sh`).

**Tests:** `python3 host/test/test_diag.py`, `python3 services/api/test/test_sentrylogs.py`,
`python3 services/api/test/test_api.py LogsSend`. On a device, `teslalinux-diag test` sends one
test event.
