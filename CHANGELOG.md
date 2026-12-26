# Changelog

All notable changes to teslalinux, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the versions follow
[Semantic Versioning](https://semver.org/).

<!--
This file is the one source of the release notes: the GitHub Release of a tag v* is the section of
that version (`python3 tools/changelog/changelog.py notes`, .github/workflows/release.yml).
Each "### Topic" starts with its summary, one line in italics. "### Platform" is for developers.
Date a version's heading ("- YYYY-MM-DD" instead of "- Unreleased") when its tag is pushed.
Changes not in a release yet go under "## [Unreleased]" until that section becomes the next
version's.
-->

## [Unreleased]

### All of Waze's settings in the car

*Car mode. Settings > Waze > Waze's settings.*

- Every setting of Waze's phone app is now in our settings page, with Waze's own icons and words,
  and Settings search finds them. Before, only the few Waze offers in a car were there.
- Change Waze's voice and your car icon, add and remove toll and HOV passes, and remove recent
  locations.
- Log in to Waze with your email and the code it sends you, while parked. Switching accounts and
  logging out ask first.
- Waze's web pages (terms, privacy, invite a friend) show a code to open them on your phone.
- A few settings still need Phone mode and say so: notifications, calendars, navigation history and
  deleting the account.
- Needs Waze 5.29.0. With other versions the page shows Waze's car settings, as before.

### Platform

*Grok's MCP endpoint runs on the official MCP Python SDK, and loads only when Grok is turned on.*

- Grok remote control's endpoint is now built on the official MCP Python SDK instead of grok's own
  protocol code. It serves the same tools and the same protocol revisions, behind the same checks
  (the Cloudflare Access token and the Origin). The SDK is loaded the first time remote control is
  turned on, so a device that does not use Grok starts as before and its Grok service uses less
  memory than before (about 31 MB instead of 35 MB). With Grok on, the service uses about 75 MB.
- The dist carries the SDK in `/opt/teslalinux/lib/python`, pinned with its hashes
  (`tools/mcpsdk`).
- `tools/cardrive` drives the car display for tests from the device: a command line and an MCP
  server that read the app's screen (ATL's new inspector, `ATL_INSPECT_PORT`) and the car template,
  tap by text, type, scroll and take screenshots.

## [1.0.3] - 2026-12-25

Waze keeps its data and its sign-in through updates and power cuts.

### Waze no longer goes back to old data

*A good Waze update could be undone when the car started, and Waze's newest data went with it.*

- After an update, the device checks that Waze starts. When the network time arrived during that
  check, a good update could count as failed: the device went back to the older Waze and an older
  copy of its data. The check now ignores changes of the clock. It also passes when Waze waits for
  you, for example with "Start a new drive?". Versions refused by mistake are tried again.
- Turning the car off in the middle of an update, or while the device goes back to an older version,
  is safe now, for Waze and for teslalinux itself. The next start finishes what was cut short.

### Waze stays signed in

*Your Waze sign-in now has a second copy on the device.*

- If Waze's sign-in is ever lost or damaged, the device puts it back at the next start. Signing out
  in Waze deletes the copy.
- If your Waze is signed out now, sign in once more after this update: set Settings > Waze interface
  to Phone, sign in, and set it back to Car.

### Platform

- `teslalinux-appupdate` and `teslalinux-release-update` count their health checks in the device's
  running time instead of the wall clock. A board without a battery clock starts hours behind, and the
  check ended as "no its car map screen within 900 s" as soon as the time was set.
- Installs and rollbacks record what they do before they do it and are finished at the next start.
  Waze's data copy counts only once all of it is on the disk, and swaps are one step
  (`renameat2(RENAME_EXCHANGE)`). Starts that the car cuts short no longer count against a release.
- `teslalinux-login-guard`: the second copy of Waze's credentials file and its keystore key, with one
  log line per start in the saved logs.
- ATL at f3f46cb4: one `SharedPreferences` object per file for every thread, as in AOSP (two threads
  could each get their own and overwrite each other's values), `deleteSharedPreferences()` deletes
  the backup file too, and a keystore key file that cannot be read is never replaced by a new key.

## [1.0.2] - 2026-12-22

Waze stays signed in when the car turns off.

### Waze stays signed in

*Turning the car off no longer signs Waze out.*

- When the car cut the power soon after Waze saved something, Waze could come back signed out and
  without some of its settings. What it saves is now safely stored at once. If your Waze is signed
  out now, sign in once more after this update.

### Platform

- ATL at 1f7247bf: `SharedPreferences` and AndroidKeyStore files are synced to the disk before the old
  copy goes. The sync was missing, so a power cut within about 30 s of a save left empty files.
  `SharedPreferencesImpl` and `QueuedWork` are AOSP's: `apply()` writes on a thread of its own, and
  change listeners are called. `tools/debian/atl-tests/prefs` checks it with a simulated power cut.

## [1.0.1] - 2026-12-20

Waze keeps its voice directions when the connection drops as it starts.

### Waze keeps its voice

*Voice directions no longer stop for a whole drive when the connection drops as Waze starts.*

- Waze now remembers its voice across restarts of the device. It used to look it up online at every
  start, a minute after signing in, and when the connection dropped at that moment (driving out of
  an underground car park, the hotspot switching between LTE and Wi-Fi) it stayed silent until it
  was restarted. Now it has its voice as soon as it starts, also with no connection, from the
  second start after this update on.
- A new or changed voice is ready in about a second instead of a minute, and choosing a voice
  with a download (Settings > Voice and sound in the Phone interface) now works.

### Platform

- ATL at 053fada8: `Context.getCacheDir()` and `getCodeCacheDir()` are `<data dir>/cache` and
  `<data dir>/code_cache` as in AOSP (they were in `/tmp/atl_cache`, emptied at every boot), and
  `DownloadManager` notifies content observers of `content://downloads/my_downloads/<id>` and
  `all_downloads/<id>` on every change, with `query()`'s Cursor registered for them (Waze waits on
  that observer for its voice files and gave up after 60 s).

## [1.0.0] - 2026-12-13

teslalinux 1.0: newer Waze, a new Graphite look with suggestions on the map, the settings on your
phone, and quicker updates and starts.

### Quicker updates

*Settings > Updates.*

- Most updates now download about 2 MB instead of about 60 MB. When the runtime underneath
  (Android Translation Layer, the compositor, the libraries) is the same, only teslalinux's own
  files come down. Such an update takes effect by restarting the car's services, in about a
  second, without restarting the device, unless it changes the hotspot, the sound setup or the
  system's packages. The update to 1.0 itself is a full one with a restart, as before.
- A Waze update is compiled in the background while Waze keeps running, so it installs in seconds
  and starts as quickly as any other time. Installing an app update copies less, and an update
  that needs no new system packages skips the package manager.

### Quicker starts

*Waze, the sound and the settings page.*

- Waze and the sound wait less for the network's time at start: the time is asked for as soon as a
  connection passes traffic, and without a connection they share one wait instead of each waiting
  in turn.
- The settings page reads the device's state faster.
- The car's browser keeps the page's files between visits and gets them compressed.

### Newer Waze

*Waze 5.28 and 5.29 keep the car page's speedometer, Graphite and the map frame rate.*

- Waze 5.28 and 5.29 report the speed differently (with the unit and average speed zones); the car
  page's speedometer reads both. 5.29 starts under ATL (it now needs the system health service and
  the SoC fields of Build). Graphite has its own entries for 5.29, whose map files changed and colour
  the route labels themselves. The map frame rate setting knows 5.29's frame limiter.

### Settings on your phone

*Settings > Connections > Your phone.*

- The device's settings now open on a phone too. On the car's screen, Show codes gives two QR codes:
  the first joins the phone to the hotspot, the second opens the settings
  (`https://car.alexahub.dev/phone.html`). Add the page to the phone's home screen to keep it at
  hand; it works while the phone is connected to the hotspot.
- The phone has the same settings as the car's screen, except the ones the car's screen keeps for
  itself (the car interface's look, voice search). The picture's format and size are shown but are
  changed on the car's screen.
- Made for phones and foldables: the cover screen, the unfolded screen, and half folded (the list of
  settings on one side of the fold, the setting on the other).

### Graphite navigation

*Choose Graphite under Settings > Appearance > Panel style.*

- Navigate and Saved places sit together on the map. During a drive, search and alternate
  routes sit beside End Trip when Waze offers them.
- Speed appears beside the next turn by default. If you chose Bottom right, the trip panel
  moves to the left to leave room for the speedometer.
- Graphite map colours use a pale grey background by day and brighter main roads on charcoal
  at night. The route is blue in both, and so is Waze's "Best" label on it by day.

### In-car settings

*Choose In-car under Settings > Appearance > Settings appearance.*

- Controls brings display mode, GPS, route following and sound together. The bell opens Overview.
  Standard stays the default. The car and phone each remember their own choice.

### Settings, rearranged

*Both layouts, on the car's screen and on the phone.*

- A new Appearance section has everything about looks: the settings layout, panel style, day and
  night, panel size, the speedometer and map colours. Waze keeps its interface, language, typing
  while driving and its own settings.
- Map frame rate and map sharpness are in Display now, beside the refresh rate.
- The two position settings sit together under Tesla > Position: from the car's browser, and the
  car's own GPS.
- Sound: Car and Both turn the car's sound on by themselves, and each place has its own volume.
  The separate switch for the car's browser sound is gone. "Pi speaker" is now Device speaker.
- The sections are in the same order in both layouts, and Google Play sits with Waze's updates.

### Suggestions on the map

*With the Car interface, once Home or Work is saved in Waze.*

- When nothing else is on the map, Waze's suggestions (Home and Work) sit under Navigate. A tap
  starts the drive there, as on an Android Auto screen.

### What's new

*The car's screen, once, after the update.*

- The first time the car page opens on 1.0, a few slides show what changed. They never appear
  while the car is moving, and each browser sees them once.

### Fixed

- With the Car interface (Settings > Waze interface > Car), a Waze update no longer goes back to
  the old version after 15 minutes. The check after an update waited for Waze's phone screen, which
  the Car interface never shows, so every update was undone and that version was not offered
  again. The check now waits for Waze's map in the Car interface.
- Waze 5.29 no longer closes when a drive starts (Go now on the route). Its new trip panel measures
  text down to the end of the last line, which ATL refused.
- With the Car interface, the car page no longer keeps retrying its voice connection after Waze
  starts. ATL's speech service opened with Waze's phone screen, which the Car interface never
  shows, so until the first voice search the page knocked on a closed port every few seconds.
- The Grok page of the settings no longer slides sideways on a phone when a request in its log
  has a long word.

### Platform

- Releases carry a payload tarball (`teslalinux-payload-*.tar.zst`: `share/teslalinux` alone) beside
  the dist, and the MANIFEST names it (`payload_tarball=`) with the runtime's hash
  (`runtime_sha256=`, every file outside `share/teslalinux` with its mode) and
  `installer_features=prepare,payload,hotswitch`. `install.sh prepare` builds ART's boot image and
  the app's code for the new dist while the app runs; a payload update hard-links the runtime from
  the running dist. `/run/teslalinux/reboot-needed` says whether the install changed what only a
  restart applies; otherwise `relsystem.py` restarts the car's units in place.
- `teslalinux-appupdate` precompiles a staged Waze in a private mount namespace (`unshare`) and
  keeps the result only for the runtime and boot image it was made against.
- `/api/status` and `/api/network` probe in parallel behind a 3 s cache (`teslalinux-network state`
  reads LTE and Wi-Fi in one call). Versioned web assets (`?v=<hash>`, `tools/web/prepare-web.py`)
  are served immutable and precompressed (`gzip_static`).
- Builds: `NOCLEAN=1` keeps build directories (`vm-deb.sh build --fast`), step stamps include each
  step's code, `BUILD_PARALLEL=1` runs three tracks (opt-in); `release.yml` caches the built prefix
  and apt downloads, and can use a prebuilt CI image (`ci-image.yml`, `TL_CI_IMAGE`).
- ATL's car-app host serves the suggestion host (`ISuggestionHost`: `suggestions` on
  `/sockets/carapp`, a tapped one comes back as `suggestion`) and `CarContext.startCarApp` /
  `CarPendingIntent` (`IStartCarApp`). In ATL, `PendingIntent` is `Parcelable` (a binder token, as
  in AOSP), and an explicit broadcast (one naming a component) reaches only the manifest receiver
  it names.

## [0.9.6] - 2026-12-12

Waze has sound from the first start of the day, and the speaker keeps its volume.

### Waze has sound from the first start of the day

*The speaker on the device (Settings > Sound > Pi speaker).*

- After the car was parked for the night, Waze could start without sound on the speaker until the
  device was restarted (restarting Waze did not help). The sound path was set up on the clock the
  device was switched off with, and the time from the internet then moved it hours forward. The
  sound path now waits for the right time too, like Waze, and is started again by itself when the
  time comes only later.

### The speaker keeps its volume

*The speaker on the device.*

- The speaker came up at the same volume at every start (half of its own scale on a Jabra Speak2),
  whatever it was turned to with its own buttons. The device now remembers the level you last set
  with the speaker's buttons and gives it back at the next start.

## [0.9.5] - 2026-12-10

Saved logs reach the developer as your report, and two fixes for the diagnostics.

### Saved logs reach the developer as your report

*Settings > Device > Logs.*

- With Share diagnostics on, **Save logs now** also sends the logs to the developer, with what you
  typed under "What happened?" as the report's title. The row shows the code to tell the
  developer. Each report stands on its own. With Share diagnostics off, saving works as before.

### Fixed

- A car page that went away while waiting for an answer (a reload, the gates' long poll) no longer
  makes the settings service log an error (and report it, with Share diagnostics on).
- Reports carry the release's package version again (Sentry kept the tag `dist` to itself; it is
  `dist_version` now).

## [0.9.4] - 2026-12-10

The map fills the car's browser window, without black bars.

### No black bars around the map

*The car page.*

- The map now fills the car's browser window. Its picture was 1088x832, a little wider than the
  Model 3's and Y's window, which left a thin black band at the top and bottom. It is now
  1072x832, the window's own shape, so there is no band and nothing of Waze is cut off.
  (Waze restarts once after the update, when the car page first applies the new size.)

## [0.9.3] - 2026-12-10

The car link connects at home, problems can reach the developer by themselves (opt-in), and the
device can be restarted from the Settings front page.

### The car link connects at home

*Settings > Tesla.*

- Parked at home, the device could not connect to the car over Bluetooth while it was on the home
  Wi-Fi: the Wi-Fi stick's 2.4 GHz radio, right next to the Bluetooth antenna, keeps a new
  Bluetooth connection from being established. The device now pauses that Wi-Fi for a few
  seconds to connect to the car, then joins it again. The car's own Wi-Fi and the LTE stick
  stay on.

### Diagnostics: problems reach the developer by themselves (opt-in)

*Settings > Device > Diagnostics, and a button on the map.*

- **Share diagnostics with the developer** (off until you turn it on): when something goes wrong
  (Waze crashes or freezes, a service fails, the car link or a gate fails, the Pi overheats or gets
  too little power), the device sends a report with its logs to the developer by itself.
- With it on, a bug button among the map's buttons sends the logs at any time: the panel says what
  they contain (where the car drove, the car's VIN) before anything is sent, and shows a code to
  tell the developer afterwards.
- With it on, the device keeps its logs across restarts, so what happened before a freeze, a
  restart or a power cut is no longer lost. Turning it off deletes what was kept.
- Saved logs hold much more: the restarts before this one, Bluetooth and the car link, Wi-Fi
  signal and band, the mobile connection, temperatures and power, processes and memory, sound,
  the settings and the gates. Never the passwords, logins or tokens.
- **Waze debug logging** (off until you turn it on): Waze's own log at its most detailed, to find
  a problem with its voice guidance, routes or map.
- See docs/DIAGNOSTICS.md.

### Restart the device from the Settings front page

*Settings > Overview.*

- Quick controls now have **Restart the device** next to Restart Waze (two taps, about half a
  minute; the page reconnects by itself).

### Platform

- `teslalinux-carkey` pauses NetworkManager's connected 2.4 GHz Wi-Fi clients for one more
  connection try after `le-connection-abort-by-local` (HCI 0x3e), at most every 5 minutes.
- Send logs: `GET/POST /api/logsSend`, `services/api/sentrylogs.py` (one Sentry event with the
  snapshot as its attachment, one envelope, standard library only; the event is tagged with the
  code). The DSN comes from the dist's MANIFEST (`sentry_dsn=`, written by `pack-dist.sh` from the
  release workflow's secret `SENTRY_DSN`) or `TESLALINUX_SENTRY_DSN`.
- Diagnostics: `host/teslalinux-diag` (`teslalinux-diag.service`, enabled only while Share
  diagnostics is on) follows the journal and the firmware's throttling flags and reports by rule
  (fingerprinted, rate-limited, logs attached to errors); `host/teslalinux-set-diagnostics` (root,
  sudoers) writes `/etc/teslalinux/diagnostics.env`, the journald drop-in
  `zz-teslalinux-diagnostics.conf` (Storage=persistent, 200 MB) and the unit's state;
  `GET/POST /api/diagnostics`; `/api/logsSend` needs Share diagnostics on; `teslalinux-atl` writes
  Waze's `General/Log level` row in `waze_config.db` for Waze debug logging.

## [0.9.2] - 2026-12-10

The car page shows clearly when a gate opened, or why it did not.

### You can see that the gate opened

*The car page.*

- When a gate opens, a large card in the middle of the map says so: the gate's name and "opened"
  in green, how (automatically as you arrived, or from this screen), and a bar that runs out in 6
  seconds. A gate that did not open shows in red with the reason, for 10 seconds. A tap hides it.
- A gate that opened (or failed) while the car page was closed shows when the page opens, once,
  with how long ago (up to 3 minutes back).

### Platform

- `GET /api/gatesEvents` answers with `now`, the device's clock, so the page tells an event's
  age without trusting its own; the page remembers the last event it showed (`localStorage`).

## [0.9.1] - 2026-12-10

Switches for setting the clock from the car and for the gates using the car's position.

### Switches for the car's clock and the gates' position

*Settings > Tesla, Settings > Gates.*

- **Set the clock from the car** (Settings > Tesla, on): turn off to take the time from the
  internet only. The row shows where the clock came from at this start.
- **Use the car's position when this page is closed** (Settings > Gates > Opening on arrival,
  on): turn off to open gates by themselves only while the car page is open. The row shows whose
  position the gates use now.

### Platform

- `carsync.json` has `carClock` (`/api/carLink`, with `clock: {fromCar, network}` in its state);
  `teslalinux-carkey` honours it. The gates' `settings.json` has `carPosition`
  (`POST /api/gatesSettings {"carPosition"}`); `gps.py`'s gates feed lines name their source as a
  seventh field, and carkey reads every second for the gates only while it is on.

## [0.9.0] - 2026-12-10

Waze no longer freezes on the first start of the day, the time can come from the car itself, and
gates open by themselves without the car page.

### Waze no longer freezes on the first start of the day

*Starting up.*

- Waze stayed frozen after the first start of a drive until the device was restarted. A device
  without a battery clock starts with the time it was switched off at; the time from the internet
  then moved the clock forward by however long the car was parked, and Waze replayed every timer
  tick it had "missed" (a night parked: hours of them).
- Waze now starts once the clock is set from the internet, which takes about 14 seconds from power
  on with the LTE stick (it was 37: the time is now asked for as soon as the stick or Wi-Fi is up).
  Without a signal it starts after 30 seconds at most, and is restarted by itself when the clock
  is set later, instead of freezing.
- With a working battery clock (RTC) nothing waits: Waze starts as before.
- With the car linked (Settings > Tesla), the time also comes from the car itself over Bluetooth,
  about 2 seconds after the link is up: Waze starts on the right time in a garage without signal
  too.

### Gates open by themselves without the car page

*Settings > Gates.*

- A gate set to open when you arrive now opens with the car page closed: the position then comes
  from the car itself over Bluetooth (Settings > Tesla), whether or not Waze uses the car's GPS.
  While the car page is open, its position is used, as before.

### Platform

- `teslalinux-atl` waits for systemd-timesyncd's first synchronisation (`TESLALINUX_CLOCK_WAIT`,
  default 30 s; skipped when `/sys/class/rtc/rtc0` is past the saved clock) and records the clock
  the app started with; `teslalinux-clockguard.service` (timerfd with `TFD_TIMER_CANCEL_ON_SET`)
  restarts the app when the clock moves more than `TESLALINUX_CLOCK_JUMP` (120 s) from it; the
  NetworkManager hook `93-teslalinux-clock` restarts systemd-timesyncd when an uplink comes up
  before the first synchronisation (it retried only every 30 s).
- `teslalinux-carkey` sets the clock from `DriveState`/`LocationState.timestamp` (two answers that
  run with the device's monotonic clock, only forward, before timesyncd) and leaves
  `/run/teslalinux-carkey/clock-from-car`, which the launcher's wait also ends on; it reads the
  location every second while a gate has auto-open on.
- `gps.py` has a gates feed (9992): the browser's fixes, the car's while the browser sent none for
  3 s; carsync sends every car fix, `"app": "false"` when Waze does not use the car's position;
  `teslalinux-gates` reads that feed instead of Waze's (9997).

## [0.8.1] - 2026-11-30

Waze's voice prompts play to the end and keep coming for the whole drive, and updates use the
Wi-Fi the device is on.

### Waze's voice prompts play to the end

*Navigation.*

- Waze's spoken instructions are no longer cut off. Waze builds a prompt from short recorded
  pieces ("400 meters", "turn left", "and then", ...); the end of each piece was dropped, up to
  half a second, so short pieces were not heard at all.
- Waze keeps speaking for the whole drive. After a few pieces it could fall silent until it was
  restarted: one piece never finished playing, and every later prompt waited behind it.
- **Saved logs** (Settings > Device > Logs) now include Waze's own log, which records what its
  voice guidance decides, for example when it chooses not to speak.

### Updates use the Wi-Fi the device is on

*Settings > Updates.*

- When the device has joined a Wi-Fi network (Settings > Connections > Backup Wi-Fi) or has
  Ethernet, Teslalinux and Waze updates download through it, also while the car's internet keeps
  going over LTE. Before, they waited for Wi-Fi although it was connected.
- **Update over mobile data**: one setting for Teslalinux and Waze updates, off by default. On,
  they also download over LTE by themselves. It replaces Waze's own "Download over LTE".

### Platform

*For developers.*

- `teslalinux-appupdate`'s `download_route`: an unmetered default route first, then a working
  unmetered uplink beside it from teslalinux-uplink's state (`side_uplink`), then LTE when
  `allowMetered` allows it. The download is bound to that interface: `tlplay --interface`
  (reqwest's `ClientBuilder::interface`) and, in `teslalinux-release-update`, a urllib opener whose
  sockets use SO_BINDTODEVICE. The release updater follows `allowMetered` too. The
  NetworkManager hooks start the updaters again 45 s after a link comes up, once teslalinux-uplink
  has checked it.
- ATL c6dd171c: `AudioTrack.stop()` on a streaming track lets the queued frames play out, as
  AudioFlinger does (it used `snd_pcm_drop`, and ExoPlayer stops a clip right after writing its
  last frames); a static track still stops at once; frames written while stopped wait for
  `play()`; `play()` starts from the state stop, pause or an underrun left; the head position
  reads an underrun stream as fully presented (it read an uninitialized delay).
- ATL 24829da8: `MediaCodec.flush()` takes back every buffer, as AOSP's does (the input buffers
  the client holds are offered again after `start()`, callbacks posted before the flush are
  dropped). It returned only the queued ones, so a codec ExoPlayer reused through `flush()` for
  the next clip in the same format never offered input again; Waze's SoundManager waited for that
  clip forever.
- `teslalinux-logs save` adds the app's own log files (`<data>/*/spdlog*.logdata`, the last 8 MB
  each) as `log/<app>/`.

## [0.8.0] - 2026-11-25

The faster map frame rate works on Waze 5.28, the newest, and pairing with the car says how to
give the device's key its name.

This is also the first published build of everything in [0.7.0](CHANGELOG.md), whose build failed:
Waze follows the route you set on the car's own screen, updates no longer take Waze away for
minutes, logs can be saved to look at later, and the USB speaker keeps its volume after a restart.

### The faster map frame rate checked on Waze 5.28

*Settings > Waze > Map frame rate.*

- Waze 5.28.0.0, the newest, has the same frame limiter as 5.27.5, so **Full** and **Automatic**
  work on it and no longer say "may not work". Measured on a Pi 4 at 1088x832 while driving: 33.5
  frames/s with Full against Waze's own 30.
- 5.28 can be chosen as the Waze version to stay on (Settings > Updates).
- Waze 5.25 and 5.26 have a different frame limiter and keep Waze's own 30 frames/s. The car page's
  speedometer is not available on 5.28 yet: Waze changed where it reports the speed.

### Pairing with the car, clearer

*Settings > Tesla.*

- The car lists the device's key without a name ("Unknown key"): Tesla's key protocol carries
  none. Pairing now says to rename it Teslalinux in the car's Controls > Locks (the pencil next to
  it).
- The link's messages read as sentences.

### Platform

*For developers.*

- `build-dist.sh` builds `teslalinux-carkey` with `-buildvcs=false`: in CI, git refuses the
  checkout (another user owns it), so Go's VCS stamp failed the 0.7.0 and first 0.8.0 builds. The
  dist's MANIFEST already names the commit.

## [0.7.0] - 2026-11-25

Waze follows the route you set on the car's own screen, updates stop taking Waze away for minutes,
and the device can keep its logs for later.

### Waze follows the car's own route

*Settings > Tesla, new.*

- Pair the device with the car once (the VIN, then your key card on the car's own prompt). It
  becomes a read-only key of the car, read over Bluetooth: it cannot unlock or drive the car.
- Start a route on the car's own map and Waze drives to the same place; when the car's route ends,
  so does Waze's drive (car interface).
- Optional: Waze uses the car's own GPS instead of the browser's position.

### Updates no longer take Waze away for minutes

*Teslalinux updates, from the release after this one on.*

- A new release is now made ready in the background while Waze keeps working: unpacked, its
  packages downloaded, and Waze compiled for it. Switching to it then takes about a minute instead
  of several, and the device does it when the car is not connected, or at the next start.
- When a release is ready while the car page is open, a notice says so. While you drive it only
  tells you; parked, it offers **Switch now**.
- Going back to the previous release no longer compiles Waze again.
- This release itself still installs the old way: the device's updater learns the new way from it.

### Save the logs to look at later

*Settings > Device > Logs, new.*

- The device keeps its log in memory, so a restart or the car cutting its power loses it. **Save**
  keeps a snapshot on the device (with an optional note on what happened); each one downloads later
  from any browser on the hotspot. The newest 20 are kept.

### The USB speaker keeps its volume after a restart

*Pi speaker.*

- A USB speaker with its own volume (a Jabra Speak2) reported its lower level again a few seconds
  after each start, and that level stuck. The device now keeps the speaker at full for its first
  30 seconds; the Pi speaker volume in Settings > Sound sets the level.

### A test sound in Settings > Sound

*Hear whether the sound path works.*

- **Play** sends a short chime from the device the way Waze's voice goes (the car, the Pi speaker,
  or both), and starts the car's sound stream.

### "Starting Waze" no longer covers Waze

*The car page, after a fresh install.*

- A new Waze opens on its welcome and terms screens before any map, and the "Starting Waze" panel
  waited for the map, so it covered those screens for good. The panel now also goes away when the
  display shows that Waze is drawing, and stays away for that start.

### Graphite, the speedometer and the map frame rate on more Waze versions

*Other Waze versions than the checked ones: "May not work", and you can still turn them on.*

- Graphite map colours apply when Waze's palette files are the checked ones or still hold every line
  they change; otherwise Waze keeps its own colours.
- The car page's speedometer and the Automatic and Full map frame rates work when the device finds
  the same code in the installed Waze, under the checked version's names or its own. Waze 5.25 and
  5.26 get the speedometer this way; their map frame rate code differs, so they keep Waze's own.
- Settings shows one short line for these instead of the list of checked versions.

### Smaller fixes

*The car page.*

- The car's keyboard covers the bottom of the picture instead of shrinking or moving it.
- The car's position reaches Waze even when the page opens without a GPS fix (a garage, a tunnel).
- Sound in the car's browser is on by default on a new install.

### Platform

*For developers.*

- New services: `teslalinux-carkey` (Go, Tesla's vehicle-command over BlueZ; the dist build needs
  `golang-go`) and `teslalinux-carsync`. New helper `teslalinux-logs`. `install.sh prepare`, and the
  dist's MANIFEST lists `installer_features=prepare` (docs/SYSTEM-UPDATES.md, docs/TESLA-LINK.md).

## [0.6.4] - 2026-11-24

A fresh install of 0.6.3 stopped halfway; this one completes.

### Fresh installs work again

*Installing Teslalinux on a new device.*

- 0.6.3's release left out one of its own files (the LTE stick's start-up fix), so a new install
  stopped at its "files" step. The file is in the release now. Devices already on 0.6.3 were not
  affected.

## [0.6.3] - 2026-11-24

Grok can do what Waze's car screen does, the map no longer freezes while you move it, and the LTE
stick comes up after every restart.

### LTE after a restart

*Settings > Connections.*

- On some starts the LTE stick stayed a USB drive and the device had no LTE until it was unplugged.
  The system no longer reads the stick as a drive while it starts, which was what got in the way.
  Should it still get stuck, the device notices within about 10 seconds and switches the USB power
  off and on; the backup Wi-Fi drops for a few seconds while that happens.
- Modem details say so when this board cannot switch its USB power off and on.

### The map no longer freezes while you move it

*Car and phone map.*

- Moving the map over new streets could freeze it for one or two seconds at a time, most of all
  in the first minutes after Waze started. Each Hebrew or Arabic label made Waze's map look
  through about twenty fonts before it found the right one. It now goes straight to it: on a
  Pi 4, no frame over 100 ms while panning, where there were 15 a minute. The labels keep their
  usual letters.

### Grok does what Waze's car screen does

*Settings > Grok, docs/GROK.md.*

- Stops: add a stop during a drive, or give `navigate_to` several places in order. Waze's car
  screen takes one stop per drive and cannot remove one; Grok says so.
- Routes: list the routes Waze offers, choose one, avoid tolls, ferries or freeways, and start the
  drive Waze shows in its preview.
- Waze's sound, zoom and center-on-car, its alerts' buttons, its recent and saved places, a
  place's card.
- Read without touching Waze: the next turn and lanes, the speed and the limit, Waze's alerts, what
  its screen shows, the car's position, the device's connection.
- Any way of naming a place: an address in any language, Waze, Google, Apple, OpenStreetMap, Bing
  or HERE links (short Google links are followed), coordinates in any common form, Plus Codes,
  geohashes, Israeli grid pairs, Home, Work, "my last destination". The answer says how it read it.
- PalGate gates: list them, and open one when you allow it (Settings > Grok > Let Grok open gates,
  off by default) and the request confirms it.
- Faster: the device keeps one connection to Waze and remembers its screens per Waze version, so
  reading tools answer at once and actions no longer start from the top. Reports' categories come
  back instantly.
- Waze's own refusals ("Something went wrong") come back as they are, without a long wait.

### The car page shows the stop

*Car mode, both looks, day and night.*

- With a stop on the drive the trip card shows Waze's "1 stop" and the destination's name.
- A place's card no longer cuts its buttons short ("Add a s..."): two that do not fit side by side
  stack.

### A tidier Connect Cloudflare

*Settings > Grok > Connect, and the pages after the Cloudflare sign-in.*

- The Connect button is Cloudflare orange and sits in its row like the other buttons.
- The pages the device shows after you allow Teslalinux on Cloudflare (choose a domain, set up,
  not set up) now use the settings page's own look, by day and by night: your domains as rows
  with a "Use this" button, and what the device set up as a list.
- Settings > Grok > Connect works like linking PalGate: the code to scan with a phone on the car's
  Wi-Fi, the steps, a countdown, and "New code" when it runs out. A spinner holds the code's place
  while it is made, instead of an empty white box. "Continue with Cloudflare here" signs in on this
  screen.

### Platform

- Connect Cloudflare asks for the narrower tunnel permission, Cloudflare One Connector: cloudflared
  Write. The OAuth client in the dashboard must carry it.

## [0.6.1] - 2026-11-24

A friendlier installer: it shows it is working during the long steps.

### The installer shows it is working

*Installing or updating on the Pi.*

- The long steps (the package lists, ART's boot image, compiling Waze) show a running timer instead
  of minutes of silence, and say how long they usually take.
- No more "ignored null byte" warning while Waze is compiled.
- It starts with a little pink car with a bow, on a terminal only.

## [0.6.0] - 2026-11-24

Teslalinux now updates itself from Settings. Grok can file Waze reports, Grok's setup takes one
Cloudflare sign-in instead of an API token, and the backup Wi-Fi joins phone hotspots.

### Connect Cloudflare with one sign-in

*Settings > Grok > Connect Cloudflare.*

- Set up Grok remote control by signing in to Cloudflare, here or on a phone on the car's Wi-Fi.
- No API token to make: the device sets everything up, then gives the permission back.
- The API token way is still there, under Advanced.

### Ask Grok to report to Waze

*Car mode. Say "report police" or "there's a pothole".*

- Grok can send Waze reports: police, crashes, hazards, traffic, blocked lanes, bad weather,
  animals, map issues, and closures while driving.
- It uses Waze's own Report screens out of sight. Waze's "Thanks!" shows on the car screen.
- The kinds are the ones Waze offers right now. Each report shows in Settings > Grok.

### Teslalinux updates itself

*Settings > Updates > Teslalinux. On by default.*

- The Pi checks for a new release once a day and shows its notes.
- It downloads over Wi-Fi or Ethernet only. On LTE you can tap "Download over mobile data".
- It installs while the car is not connected, at the next start, or when you tap "Install now".
- If the new release does not start correctly, the Pi goes back to the previous one by itself.
  "Go back" does the same by hand.

### Backup Wi-Fi joins phone hotspots, and connects on request

*Settings > Connections > Backup Wi-Fi.*

- The backup Wi-Fi now joins WPA3 networks, such as an iPhone's hotspot. Before, it never connected
  to them.
- Each saved network has a Connect button. It shows when it is connecting, then the signal, or why
  it did not connect: wrong password, not in range, or no answer.
- A network you add is joined right away.
- Networks saved before this update keep working on WPA2. For WPA3, add the network again with its
  password.

### Platform

#### Added

- `POST /api/wifiConnect` and `GET /api/wifiConnect` (`teslalinux-network wifi-connect`): join a
  saved backup Wi-Fi network now and follow the attempt.
- `teslalinux-release-update` (docs/SYSTEM-UPDATES.md): GitHub's releases API, the release's own
  SHA256SUMS and install.sh, a health check after the restart, rollback with the installer's backup
  set. The dist's MANIFEST records the repository it was released from (`release_repo=`).

#### Fixed

- The app's own Mesa is used only where a V3D GPU exists. In the Debian VM the car map was blank.
- The backup Wi-Fi keeps the network's password (root only) and gives it to NetworkManager. With
  only the WPA2 key, NetworkManager still offered SAE and wpa_supplicant chose it on WPA2/WPA3
  networks, then failed ("SAE: No password available").

## [0.5.0] - 2026-11-24

Grok in the car can now drive Waze: start and end navigation, search places and read the trip.
The car page is down to the map and Settings.

### Ask Grok to drive Waze

*Settings > Grok. Off until you turn it on.*

- Grok in the car can start navigation, search places with Waze, tell you the arrival time and
  the next turn, and end the drive.
- It reaches the device through a Cloudflare Tunnel on your own domain. Only you can sign in.
- The device can set up Cloudflare for you with an API token it uses once and does not keep.
- Settings > Grok shows the connection and everything Grok asked for.
- Searching keeps the car screen's panels as they are. Waze's map may show the results for a few
  seconds.
- Phone mode: navigation only. Search, trip and stop need Car mode.

### Tesla Android's old pages are gone

*The car page is the map and Settings.*

- The About, Release Notes and Credits pages and the bar at the bottom are removed. The map's
  settings button opens Settings, and "Map" goes back.
- The "Display Type" question (main or rear display) is gone. The page always drives the car's
  main screen.
- Settings > Updates shows the Teslalinux version installed.
- Settings > This device has one line with the version, the licence (GPL-3.0) and a link to the
  source.

### Platform

#### Added

- `services/grok`: a remote MCP server for Waze (Streamable HTTP, revisions 2025-03-26 to
  2026-07-28) on loopback, behind a Cloudflare Tunnel and Access with Managed OAuth. Every request
  needs a valid Access JWT. Tests in `services/grok/test/`, docs in `docs/GROK.md`.
- cloudflared 2026.10.7 in the dist (`build-dist.sh cloudflared`), run by
  `teslalinux-cloudflared.service` only while remote control is on. The tunnel token is root-only.
- ATL: the car app channel takes `navigate` (a NAVIGATE intent for the car session) and `hold`
  (screens worked on out of sight), and sends the trip. A loopback intent channel starts view
  intents in Phone mode, as `am start` does.

## [0.4.0] - 2026-11-24

PalGate gate buttons, Waze Beacons in tunnels, a smoother map, and much faster starts after
switching modes.

### Open PalGate gates from the car

*Settings > Gates.*

- Link the device once in Settings > Gates: scan the code with the PalGate app on your phone
  (Device Linking > Link a Device).
- A gate button sits next to the settings and sound buttons. With one gate it opens right away;
  with several you pick one.
- Choose which gates show, their order and names, and which output a two-output gate uses.
- Open on arrival, per gate and off by default: the gate opens when you drive towards it, and
  only once until you leave.
- Your PalGate details stay on the device.

### Waze Beacons in tunnels

*Uses the Pi's Bluetooth or a USB adapter.*

Some tunnels (in Boston, New York, Chicago and elsewhere) have Bluetooth beacons for Waze. Waze
now picks them up, so your position keeps moving underground. Bluetooth only listens: it can't
pair or connect, and startup isn't any slower.

### New map buttons

*Both interfaces.*

The settings and sound buttons are now real map buttons, the same size as Waze's and lined up
with them, and they no longer cover Waze's buttons or cards. The settings icon is now sliders, so
it isn't mistaken for Waze's gear.

### Typing while driving

*Car mode. Settings > Waze > While driving.*

Off by default, like Android Auto: the search field doesn't take typing while the car moves, but
voice search still works. Turn it on to let a passenger type.

### Model 3 screen emulation

*Settings > This device > Debug.*

Shows the car page in a desktop browser at the Model 3's screen size and pixel density, for
testing without the car.

### Smoother map

*Car mode. Settings > Waze interface > Map frame rate.*

- New default, Automatic: up to 60 fps while the map moves, Waze's usual 30 when it's still.
  Driving is as smooth as Full (about 47 fps on a Pi 4), and standing still uses half the CPU and
  GPU. If you picked Waze's own or Full before, that's kept.
- The map is about 6% faster with a patched Mesa graphics driver that ships with the app.
- Automatic and Full need Waze 5.27.5; other versions keep Waze's own rate.

### Faster starts after switching modes

*Both interfaces.*

Switching between phone and car mode, or changing the map frame rate, no longer recompiles Waze:
it's back on the map in 6 to 9 seconds instead of about 2 minutes. After an install or update,
Waze is compiled during the install, so the first start is fast too.

### Startup screen

*Both interfaces.*

While Waze loads, the car screen says whether it's being prepared, starting or restarting instead
of staying black. When Waze is being prepared there's a progress bar with a time estimate.

### Waze's settings in Settings

*Car mode. Settings > Waze > Waze's settings.*

- Waze's own car settings (roads to avoid, toll passes, vehicle type, sound, account and more) are
  now inside our settings page, and changes go straight to Waze.
- Leaving the page puts Waze back on the map, also when you close the browser or drive out of
  Wi-Fi range.
- Waze hides its settings while it navigates. The page says so and offers to end the drive.

### Speedometer

*Car mode. Settings > Waze interface > Speedometer.*

The speed and speed limit are now drawn by the car page, bottom right next to the map buttons, in
the same look as the rest. The speed turns red over the limit. Show speed and limit, limit only or
nothing, and optionally move it under the directions. Needs Waze 5.27.5; other versions and phone
mode keep Waze's own speedometer.

### Car keyboard by default, voice search off

*Settings > Waze > Keyboard, and Settings > Sound > Voice search button.*

- Typing uses the car's keyboard by default; it has a mic for dictation. Waze's built-in keyboard
  is still there, and an existing choice is kept.
- The mic button in car mode search is now off by default. Tesla's browser has no speech
  recognition, so it never worked in the car.

### Voice search in phone mode

*Settings > Sound > Voice search button.*

Waze's mic button works in phone mode when voice search is on and the browser supports it.

### New settings page

*Settings.*

- Seven sections instead of eleven: Overview, Waze, Display, Sound, Connections, Updates and This
  device.
- Overview shows at a glance whether the car, internet, GPS and Waze are working.
- Bigger controls for the touchscreen, and a search across all settings.
- Changes that need a Waze restart are collected so you restart once. Hotspot and LTE changes wait
  until you apply them.
- This device shows how long the last startup took.

### Smaller turn card

*Car mode.*

The next-turn card is about a fifth shorter, and the exit and road signs before street names are
readable now.

### Map text size and Pi speaker

*Settings > Waze > Map text size, and Settings > Sound.*

- Changing the map text size no longer restarts Waze.
- Waze's voice can play on a speaker plugged into the Pi (USB or the headphone jack), in the car,
  or both, with its own volume.

### Fixes

*Smaller things.*

- Phone mode: the vehicle picker drew its pictures twice too large and lost their names.
- Long lists on narrow screens no longer start under the scroll arrows.

### Platform

#### Added

- `services/gates`: a PalGate linked-device client behind `/api/gates*`, with auto-open from the
  GPS feed. Tests in `services/gates/test/`, docs in `docs/GATES.md`. Needs `python3-cryptography`.
- Bluetooth: `bluez` is installed and enabled, and the `tesla` user may only use BlueZ discovery
  (`docs/BEACONS.md`). Tests in `tools/debian/atl-tests/bluetooth/`.
- Mesa 26.3.1 with two V3D patches, built into `/opt/teslalinux/mesa` and used by the app
  (`TESLALINUX_APP_MESA=system` uses Pi OS's instead). Checked by `tools/debian/v3d-mesa-test.c`.
- ATL: Bluetooth LE scanning over BlueZ's D-Bus API.
- ATL: the full GLES 1.0 to 3.2 Java API, `Surface.lockCanvas` on a `SurfaceTexture`, and keystore
  RSA and EC keys.
- ATL: real audio outputs from PipeWire (`AudioManager` devices and callbacks).
- ATL: all colour-filter blend modes, hairlines, `Paint.getFillPath`, RTL layouts.
- ATL: network state from NetworkManager and ModemManager (LTE is metered), manifest permissions,
  `SurfaceTexture` streaming, presentation timestamps, `StorageStatsManager`, Choreographer frame
  data.
- ATL: bitmap pixel access as on Android, GLUtils, `drawVertices`/`drawBitmapMesh`, the missing
  Matrix natives.
- ATL: accessibility delegates, hover, drag and generic motion listeners, `PathInterpolator`,
  keyframe animations.
- ATL: IME insets and `adjustResize`, `KeyCharacterMap`, EGL 1.5 surface queries, and the Java
  natives that had no C code (`tools/debian/atl-tests/natives/`).
- libcore is dexed with D8, so its own lambdas work.
- Car-app channel: the `speedometer` and `appSettings` messages (docs/UPSTREAM-NOTES.md);
  `tools/apps/waze-speedometer.py`.
- `ATLFrameRateLimiter` and `tools/apps/waze-map-pacing.py`, with the policy picked at run time by
  `ATL_FRAME_RATE` (`boost`, `display`, `app`).
- One class path for every mode, so ART doesn't recompile on a switch. `teslalinux-atl --compile`
  compiles with the same overrides.
- `GET /api/appState` `start`: startup state and compile progress for the startup screen.
- `tools/debian/pi-bench.py --procs --gpu --per-second` and `tools/debian/carapp-probe.py`.

#### Fixed

- `AssetManager.destroy()` was a stub, so asset managers and their APKs were never freed (about
  560 MB per 300 managers). They are freed now. Tests in `tools/debian/atl-tests/assets/`.
- RTL text alignment in text views.
- `Bitmap.copy`, a KHR_debug callback leak, and `new EditText(context)` not being focusable.
- Bitmap resources are scaled from their density directory, as on Android (the vehicle picker).

## [0.3.1] - 2026-11-20

Graphite map colours for Waze 5.27, the version a new install gets.

### Graphite map colours on Waze 5.27

*Settings > Waze interface > Map colours > Graphite.*

The Graphite map colours were checked with Waze 5.25 only, so with Waze 5.27.5 the map kept Waze's
own colours. They are now checked with 5.27.5 too (day and night, on the map, while driving and in
the route overview) and apply to it. The route preview's bubbles and the position arrow still keep
Waze's own colours, as before.

### Platform

#### Changed

- `host/appstyle/waze-map-graphite.json`: Waze 5.27.5.0 (versionCode 1030750) verified for the
  Graphite map palette (its four skin files are 5.25.0.1's, byte for byte; docs/MAP-COLOURS.md).

## [0.3.0] - 2026-11-20

The first release run on real hardware: a Raspberry Pi 4 with Raspberry Pi OS, where Waze now
starts, reaches its servers and streams to the car. Its map is much smoother (up to 49 pictures a
second instead of 29), the hotspot and the car page come up in about 8 seconds, and the car
interface gains voice search, map size, map sharpness and panel size settings. Waze can now be
kept on one version, and the settings menu works on the car's screen.

### Waze on a real Raspberry Pi

*The first install on Raspberry Pi hardware (a Pi 4 with a fresh Raspberry Pi OS); everything
before was tested in the build VM, which hid all of these.*

- Waze 5.27, the version a new install and the daily update now download, closed about 15 seconds
  after every start. It runs again.
- The screen stayed black: the Pi's hardware picture encoder never answered, and the stream
  stopped for good. It now gets the picture in a form it can read, and if it ever fails, the Pi
  switches to its processor for the picture instead of stopping.
- Waze could not reach any of its servers ("certificate verify failed"), and once it could, it
  crashed on its second connection to a server. Apps now make secure connections with Android's
  own component for them (Conscrypt), as on a phone: they work, a connection to a server already
  seen is set up in about half the time and a third of the processor time, and the faster
  encryption for the Pi's processor is used.
- Waze waited on IPv6 connections that lead nowhere on some networks (a home router with only a
  local IPv6 prefix) and gave up. The Pi now uses IPv4 only.
- The car's position is sent to Waze from the start (it was off until switched on in Settings).
- In Phone mode, the map beside search results, a place card or a route stayed black for 3 to 7
  seconds every time it opened. It now shows within a second.
- In Phone mode, "Connect calendar" froze Waze: the screen stayed on its last picture and nothing
  answered. Screens that open over Waze's map without covering it (Waze's permission and calendar
  screens) now leave the map running underneath, as on a phone.
- White was light grey in the picture from the Pi's hardware encoder. The colours are now exact,
  and making each picture takes the Pi half the processor time it did.
- Waze's map is smoother: about 26 pictures a second instead of 21 at the full 1088x832 (Waze
  idle on its map). The map now goes to the screen as it is, instead of being drawn again under
  Waze's panels for every picture.

### Smoother map

*Waze's car map: up to 49 pictures a second instead of 29, and each reaches the car sooner.
Measured on a Raspberry Pi 4 at its standard speed, in Car mode, on a road route.*

- Every picture Waze draws now reaches the car. The Pi used to copy each picture back from its
  graphics chip before encoding it, and when Waze drew quickly, that wait lost most of them; the
  encoder now reads the picture where the graphics chip drew it.
- The graphics chip no longer does work that changes nothing. Waze's map stopped and restarted its
  picture three times while drawing it, and cleared pictures that were already clear. At the car's
  Native size (1184x928) the map went from 19 to 26 pictures a second.
- Settings > Waze interface > **Map frame rate** (Car mode). Waze draws its map at most 30 times a
  second, as it does to save a phone's battery. "Full" lets it draw as often as the Pi manages, up
  to the display's 60. At the standard size (832x608) the car then gets about 49 pictures a second
  instead of 29. It is for the Waze version it was checked with (5.27.5); with another version Waze
  keeps its own rate, and the setting says so. Waze restarts when it is changed.
- A picture reaches the car in about 20 ms at the standard size and 60 ms at Native, instead of up
  to 75 and 150: Waze can no longer queue pictures faster than the graphics chip draws them, the
  same limit Android sets.

### The hotspot and the car page come up sooner

*Measured on a Raspberry Pi 4 with a fresh Raspberry Pi OS install.*

- The car hotspot could come up without its address (172.16.0.1): the address was set before the
  Wi-Fi chip was ready, so the car could join the network but not reach the page. It now waits
  for the Wi-Fi chip.
- The Pi boots in 12 seconds instead of 22; the hotspot is up about 8 seconds after power-on and
  the car page right after it, instead of about 21.
- Waze's first start after an install no longer builds the runtime's core library image again.
- Waze's first start after an install or a Waze update no longer spends about three minutes
  preparing Waze's code: the installer and the updater do it beforehand (measured: 199 s during the
  install, none at the first start).
- An LTE stick that works as a network card (a Huawei HiLink stick such as the E3372) got no
  address on a Pi set up with Raspberry Pi Imager, so the Pi had no mobile internet and kept
  resetting the stick. It now connects by itself (tested: E3372 on 4G).

### Voice search

*In Hebrew or English, with the microphone and speech recognition of the browser the car page is
open in.*

- In the car interface, the search field has a microphone button: speak a place, the words appear
  as they are heard and Waze searches when you stop speaking. It works while the car moves, when
  typing is off.
- Settings > Waze interface: "Voice language" (Hebrew or English, kept by each browser) and "Test
  the microphone", which listens once and shows what it heard. A browser without speech
  recognition says so there.

### Map size

*Settings > Waze interface > Map size, in Car mode.*

Waze's street names, road signs, report icons, position arrow and speedometer can now be drawn
larger (or smaller) on the map, to match the car page's large panels: Smaller, Default, Larger or
Largest. The map changes at once, without restarting Waze; the speedometer, which Waze sizes only
when it creates it, follows the next time Waze starts. The panels on the screen keep their size.
The browser keeps the choice, and every car page that is open follows the latest one.

### Map sharpness

*Settings > Waze interface > Map sharpness, in Car mode.*

Waze's map can be drawn in fewer pixels and scaled up to the screen: Full, 90%, 80% or 70%. Waze
lays it out exactly as at full size, so it only looks a little softer, and it moves more smoothly
at the car's Native size (measured on a Pi 4: 26 pictures a second at Full, 30 at 90%, 36 at 80%).
The panels drawn over the map stay sharp. Each browser keeps its own choice.

### Panel size

*Settings > Waze interface > Panel size, in Car mode.*

The panels and buttons the car page draws over the map (turn card, trip card, search, lists, the
route preview, the map buttons) can now be smaller, or a little larger: Smallest, Smaller, Default
or Larger. The screen redraws at once, and Waze keeps its car and route in the map area the panels
leave free. Waze's map keeps its own size (see Map size). Each browser keeps its own choice.

### GPU speed

*Settings > Device > GPU speed.*

Waze's map is drawn by the Pi's graphics chip, and that is what limits how smoothly it moves. The
chip can now run faster: Standard (500 MHz, the Pi's own), Faster (600 MHz, needs a heatsink) or
Fastest (700 MHz, needs a heatsink and a fan; it also raises the chip's voltage a little). The
choice applies at the next restart; the tile shows the chip's clock and temperature now, and says
when the Pi has slowed itself down because of heat.

### Keep one Waze version

*Settings > App updates > Waze version.*

Waze can stay on one version instead of updating to each new one: "Stay on 5.27.5.0", the version
the Full map frame rate works on, or on the installed version. A Pi with an older Waze downloads
exactly that version and stops there; one with a newer Waze keeps it and stops updating, because
Waze's data cannot go back to an older version. "Latest" updates as before. A new install can
start pinned with `--waze-version 1030750`.

### Settings menu on the car's screen

*The list of settings pages on the left was missing in the car's browser.*

On a screen as narrow as the car's (773 points wide on a Model 3), the menu shrank to an empty
strip above the settings and none of its pages could be opened. It now stays beside the settings,
a little narrower, and scrolls on its own; the settings scroll separately, so the menu stays in
view. Phone-sized screens get the menu as one row that scrolls sideways.

### Known issues

*What does not work yet.*

- Map frame rate "Full" works with Waze 5.27.5 only; with another version Waze keeps its own 30
  pictures a second (Settings > App updates > Waze version keeps 5.27.5).
- Graphite map colours were checked with Waze 5.25 only, so with 5.27, the version a new install
  gets, the map keeps Waze's own colours (Muted works with any version).
- Graphite look (experimental): the route bubbles in route preview and the position arrow keep
  Waze's own colours, which Waze sets in its code, not in its map colours.
- Waze's own microphone button in Phone mode does nothing yet; voice search works from the car
  interface's search field.
- Phone mode: the Account and login screen does not scroll.
- Some outlines drawn by the app may be missing: Paint.getFillPath (stroke to outline) is not
  implemented yet.

### Platform

#### Added

In ATL (the fork):

- Car-app host: a map scale on the display's density (`{"type":"mapScale","scale":S}` from the car
  page, 0.5 to 2). The car display's density, the display's times the scale, goes to the app as the
  `SurfaceContainer`'s dpi and as the `CarContext` configuration's density (with the screen size in
  dp at that density); when it changes, the app hears `onConfigurationChanged` and gets its surface
  again (`onSurfaceDestroyed`, `onSurfaceAvailable` at the new dpi, the visible and stable areas), as
  a host does when it replaces its surface. The `surface` message carries `mapDpi`; the host reports
  the scale as state (`{"type":"mapScale","scale":S,"set":B}`) so that every page agrees.
- Speech recognition: the default `SpeechRecognizer` is the car page's browser
  (`android/speech/TlSpeechChannel.java`, a WebSocket on `ATL_SPEECH_CHANNEL_PORT`, 9994 behind
  nginx's `/sockets/speech`; protocol in docs/UPSTREAM-NOTES.md "Speech recognition").
  `isRecognitionAvailable` is true while a page that can recognise speech is connected; a session
  gets `onReadyForSpeech`, `onBeginningOfSpeech`, `onEndOfSpeech`, partial results, results with
  confidences, and the page's errors as `SpeechRecognizer.ERROR_*`; segmented sessions end with
  `onSegmentResults` and `onEndOfSegmentedSession` (added, API 33, with `RecognizerIntent`'s audio
  source and segmented-session extras; a request with the caller's own audio gets `ERROR_CLIENT`).
  Old language codes (`iw`, `in`, `ji`) become BCP 47 ones. `android.atl.ATLWebSocketServer`: the
  WebSocket server it runs on. PackageManager lists it for `android.speech.RecognitionService` as a
  framework service under the class name of Google's recognition service (Waze accepts no other, as
  microG names its services after Google's; nothing of Google's runs or is contacted), and
  `queryIntentServicesAsUser` answers for the one user (it returned null). Waze's own microphone
  button in the phone interface does not reach a recognizer yet: a tap on it calls no Android API.
- `src/libandroid/gl_passes.c`: an app's `glFenceSync` goes into the command stream at its
  context's next flush (glFlush, glFinish, eglSwapBuffers, eglMakeCurrent, eglReleaseThread,
  eglWaitGL/eglWaitClient, or a wait that needs it), for a context alone in its share group, as Mesa
  asks its drivers to do (`PIPE_FLUSH_DEFERRED`) and v3d does not; a status query or a zero-timeout
  wait without `GL_SYNC_FLUSH_COMMANDS_BIT` reports it unsignalled until then. A clear is left out
  when every buffer it clears holds exactly that value: a full clear (no scissor, full write masks,
  draw buffer 0 only) of a complete framebuffer whose level-0 2D texture or renderbuffer attachments
  nothing has written since (draws, blits, partial clears, invalidation, uploads, copies, storage,
  image units, EGL images and deletion are followed; the decisions read the GL's own state). Only for
  contexts that never shared objects; an `eglGetProcAddress` name that could write a texture without
  a wrapper turns it off. `ATL_GL_DEFER_FENCES=0`, `ATL_GL_SKIP_CLEARS=0`; counts with
  `ATL_DEBUG_GL_PASSES=1`.
- `egl.c`: eglSwapBuffers waits for the GPU fence of the frame before last (`ATL_SWAP_GPU_FRAMES`,
  0 to 3, default 1: the release fence wait of Android's buffer queue), at most 1 s.
- `ATL_APP_CLASS_OVERRIDES`: dex files or jars in front of the primary app's classes on its class
  loader (as ghax.jar's), for a class changed on the device for one verified app version.

In teslalinux:

- Settings > Waze interface > Map frame rate (`TESLALINUX_MAP_PACING=app|full` in
  `/etc/teslalinux/interface.env`, `teslalinux-set-app-interface pacing ...`, `/api/appInterface`
  `mapPacing` and `mapPacingSupport`): with "full" the launcher makes
  `~tesla/.cache/teslalinux/app-overrides/com.waze-<versionCode>-map-pacing.jar` from the installed
  APK with `tools/apps/waze-map-pacing.py` (Waze 5.27.5's map loop `com.waze.map.de` 33 -> 17 ms and
  frame limiter `com.waze.bq.a` / `map.opengl.m` 30 -> 60 frames/s, each literal checked) and passes
  it as `ATL_APP_CLASS_OVERRIDES`; again when base.apk is newer than the jar. The installer and the
  dist carry the tool.
- tacomp's output buffers come from the CMA dma-heap and go to the V4L2 encoder as DMABUF, with no
  read-back; a frame goes to the encoder when its GPU fence signals (`services/display/README.md`,
  "CMA output buffers"; `TACOMP_CMA=0` turns it off).
- Car-app host render scale (`{"type":"renderScale","scale":S}` from the car page, 0.5 to 1): the
  map surface's buffers are that fraction of the display's size (`SurfaceHolder.setFixedSize`, now
  as AOSP, with `setSizeFromLayout`), scaled up by GTK or the compositor, and the app gets that
  size with its density scaled alike, so its layout is unchanged; gestures and the visible area
  reach it in its surface's pixels. A new scale gives the app a new surface (the old one destroyed),
  as a host replacing its surface does: the app keeps drawing into the window surface it made.
  SurfaceView keeps its view's size apart from its surface's (`tlViewSize`).
- `host/teslalinux-set-gpu-speed` (root, one sudoers rule; `GET/POST /api/gpuSpeed`): the V3D clock
  as a marked block of the firmware's `config.txt` after the installer's (`v3d_freq=600`, or
  `v3d_freq=700` with `over_voltage=2`, the values Tesla Android's guide used), the choice in
  `/etc/teslalinux/gpu.env`; `status` reports the clock the firmware booted with
  (`vcgencmd get_config`), the clock now, the temperature and the throttling flags.
- A Waze version pin in `teslalinux-appupdate` (`pinVersionCode`/`pinVersionName` in its settings,
  `teslalinux-appupdate pin VERSIONCODE [NAME] | latest`, `install.sh --waze-version`,
  `POST /api/appUpdateSettings`, whose `GET` lists `pinChoices`; docs/APP-UPDATES.md "Version pin"):
  the pinned version is fetched with `tlplay download --version-code` instead of the latest, never
  a downgrade, a newer waiting download is dropped, an upload still installs; a changed pin starts a
  check.
- The settings page's sidebar stays a column at the car's width (`css/app.css`; upstream's wrapped
  strip at 820 px and below got a zero-height grid row); sidebar and content scroll separately.

Tools, tests and docs:

- `tools/debian/atl-tests/`: checks of the car display's density and of a CarContext's resources
  taking it on at create and on a configuration change.
- `tools/changelog/changelog.py`: an `## [Unreleased]` section shows on the car page as
  "Unreleased".
- Pi measuring tools in `tools/debian/`: `pi-bench.py` (frames a Pi delivers on a driven route, with
  temperature, throttling and clocks), `gpu-trace.sh`/`.py` (a timeline of V3D's jobs per client and
  ring from the DRM scheduler tracepoints), `gpu-split.sh` (GPU time per process from DRM fdinfo),
  `swaptime.c` (an app's frame work and swap waits, LD_PRELOAD), `glpasses.c` (an app's render
  passes, one frame at a time: framebuffers and attachments, clears, draws, blits, what each samples,
  LD_PRELOAD), `gl-passes-test.c` (ATL's clear and fence rules against the GL's own results).

#### Fixed

- ATL's Java GL bindings: `GLES20.glDrawElements` drew `type` vertices (it passed the type as the
  count), `glDeleteTextures` deleted the names 4 x `offset` entries on; both now as Android. They
  and `GLUtils.texImage2D`, `GL10.glDrawArrays` and the Java EGL context calls go through ATL's
  wrappers, as an app's native calls do.
- ATL's `eglGetProcAddress` handed out Mesa's own entry points, so an app that looked up
  `glBindFramebuffer` drew into nothing when it bound framebuffer 0; it now hands out ATL's
  wrapper of a name wherever there is one, as an import or `dlsym` gets.
- ATL's eglSwapBuffers bound the next buffer even when the app had its own framebuffer bound
  (EGL leaves the bindings alone); it now does so only for the default framebuffer.
- tacomp converts each frame to JPEG's full-range YUV 4:2:0 on the GPU before reading it back
  (`yuv_readback`: one pass into an RGBA target a quarter as wide and 1.5 times as tall whose bytes
  are the I420 planes, chroma averaged over each 2x2 block by linear filtering), for the hardware
  JPEG encoder (`YU12` input) and for libjpeg-turbo (`tjCompressFromYUV`); H.264 keeps RGB. The
  Pi's codec converted RGB input to limited-range YCbCr whatever the V4L2 colorspace said (its
  driver never passes one to the firmware), and browsers decode a JPEG as full range: white came out
  233. Now 255, the CPU encoder's colours within 1. The read-back is 1.5 bytes a pixel instead of
  4: measured on a Pi 4 with Waze idle and one viewer, tacomp 23% of a core instead of 54% (1.1%
  instead of 2.4% a frame), the whole Pi 19% busy instead of 29%. `TACOMP_YUV=0` turns it off.
- tacomp stops cleanly: it removed none of its listeners before the display was destroyed, and
  wlroots' xdg-shell asserts on that, so every restart ended in an abort and a core dump.
- SurfaceView frames are offloaded (ATL `libandroid/egl.c`, `widgets/android_view_SurfaceView.c`):
  each of a surface's buffers is exported once as a dmabuf (`eglExportDMABUFImageMESA`; on the Pi
  4 ABGR8888 with the Broadcom UIF modifier) and every frame goes to GTK as a `GdkDmabufTexture`,
  drawn through a `GtkGraphicsOffload`. GTK puts it in a Wayland subsurface below the window (the
  app's views over it) and stops redrawing the window for each frame; the GL texture path remains
  for buffers that cannot be exported and frames GTK does not offload, `ATL_SURFACE_OFFLOAD=0`
  turns it off. `SurfaceHolder.setFormat` is AOSP's (RGB_565, opaque, until the app asks for alpha)
  and an opaque surface goes as XBGR8888: GTK offloads no texture with alpha below the window.
  tacomp offers `wp_viewporter`, without which GTK creates no subsurfaces. Measured on a Pi 4 with
  the V3D job trace (Waze idle on its map, 1088x832): GTK's 11 ms of GPU work a frame is gone,
  tacomp composites the two layers in 3 ms, 25.6 frames/s instead of 21.2; Waze's own rendering,
  about 33 ms a frame on the GPU, is now nearly all of it. `SurfaceHolder.setKeepScreenOn` sets the
  view's keepScreenOn, as AOSP.
- The app's code is compiled before its first start: `teslalinux-atl --compile` runs ATL's
  `android.atl.TlPrewarm` with the class path and VM options `android-translation-layer` uses, which
  opens api-impl.jar, the app's APKs (ghax.jar first, api-impl's loader as parent, as
  `ATLLoadedApp.loadFromPath`) and gstub.jar in the class loaders the app runs in, so art_standalone's
  dex2oat makes what the first start would have made (checked on a Pi 4: no dex2oat for Waze or the
  runtime at its next start). The installer runs it after the boot image (`step_prewarm`),
  `teslalinux-appupdate` after installing an update, before the health window starts.
  `TlPrewarm` ends with `System.exit`: dalvikvm's DestroyJavaVM runs libjavacore's `JNI_OnUnload` on
  the runtime's shutdown thread, where `JavaVM::GetEnv` fails and it aborts.
- `Activity.getSplashScreen()`, `android.window.SplashScreen` and `SplashScreenView` (AOSP, API 31)
  in ATL: Waze 5.27 calls `getSplashScreen()` while it starts and ended with `NoSuchMethodError`.
  No starting window is drawn on this platform, so no splash screen is ever handed over; exit
  animation listeners behave as in AOSP for an activity started without one.
- EGL in ATL (`src/libandroid/egl.c`): `eglGetCurrentSurface` and framebuffer 0 follow the
  context's real binding. ATL's record of the surface a context draws to was only written when one
  of its own window surfaces became current; making the context current with a pbuffer, or
  destroying the surface, left it behind. Waze's map engine takes `eglGetCurrentSurface` as the
  fallback surface it makes current between windows, so after a map view was recreated (Phone mode:
  search, place card, route) it got the destroyed one: `EGL_BAD_SURFACE` on every frame, and the
  new view's map black for about 3 s. Framebuffer 0 could also bind a freed surface's buffers.
  Pbuffers (Wayland has none: a window surface stands in) of the default 0x0 size get one pixel
  instead of failing, and their window and `wl_surface` are destroyed with them.
- Translucent and floating activities in ATL (`windowIsTranslucent`, `windowIsFloating`; AOSP
  `ActivityRecord.occludesParent`): the activity below stays visible, started and paused (it was
  stopped, and restarted with onStart afterwards), and its window stays on the screen under theirs
  (their decor is a layer over its page; a floating one is centred, dims with
  `backgroundDimEnabled`, and finishes on a touch outside with `windowCloseOnTouchOutside`, which
  is now read from the theme). Waze's `RequestPermissionActivity` and `CalendarApprovedActivity`
  are translucent and floating: "Connect calendar" stopped `MainActivity`, Waze took that for going
  to the background and stopped its map, and the screen kept its last frame. An activity that
  finishes in `onCreate` is now destroyed (it never got onDestroy).
  `tools/debian/atl-tests/lifecycle/`: results of activities that finish at once, a translucent
  activity over another, and the started-activity count; `embed/mkapk.py` takes more activities
  and their framework themes.
- Pi installer (`tools/pios/install.sh`, also `host/phase1-pios/provision.sh`):
  - `teslalinux-ap-addr.service` binds to the Wi-Fi device (`BindsTo=`/`WantedBy=` its `.device`)
    instead of running in `sysinit.target`: on a Pi 4, brcmfmac creates wlan0 about 1.5 s after the
    unit ran, so `ip addr` failed and hostapd served a network without an address. An earlier
    install's `sysinit.target` link is replaced (`systemctl reenable`).
  - `NetworkManager-wait-online` stays disabled: enabling `NetworkManager.service` turned it back on
    (its `[Install]` has `Also=NetworkManager-wait-online.service`), which put dnsmasq
    (`Requires=network-online.target` in Debian's unit) and nginx about 14 s into the boot.
  - The Imager's netplan connections (`/etc/netplan/90-NM-*.yaml`) become NetworkManager keyfiles
    with the same UUIDs and settings (both are backed up and restored by `teslalinux rollback` and
    `uninstall`): Pi OS's NetworkManager (Ubuntu's netplan patches) wrote each one back to YAML at
    every start, each time with `netplan generate` and a systemd daemon-reload, 5 s of the boot.
    NetworkManager now starts in 3.7 s instead of 9.
  - A NetworkManager profile for USB modems that are network cards
    (`teslalinux-usb-modem.nmconnection`: `match.driver` cdc_ether, cdc_ncm, huawei_cdc_ncm,
    rndis_host, DHCP, `multi-connect`, autoconnect priority 10). NetworkManager makes no automatic
    profile for a new wired device while another profile without an interface name could take it,
    and the Imager's Ethernet profile has none, so a HiLink stick stayed "disconnected" and
    teslalinux-uplink's recovery power-cycled it in a loop.
  - hostapd, dnsmasq and nginx start without waiting for `network.target` /
    `network-online.target` (that is, for NetworkManager): copies of Debian's units with only those
    removed in `/etc/systemd/system`, regenerated from the vendor units on every run. Hotspot at
    7.7 s and nginx at 8.2 s after power-on instead of 11.
  - IPv4 only: `disable_ipv6` on every interface but loopback, and `ipv6.method=disabled` as
    NetworkManager's default and in its wired, Wi-Fi and mobile profiles. A LAN that advertises an
    IPv6 default route with only a ULA prefix made IPv6 connections hang or fail
    (`NoRouteToHostException`), and Waze's first request (GeoConfig) gave up without trying IPv4.
  - `teslalinux-android-cacerts`: the system CAs as `/etc/ssl/certs/android`, Conscrypt's system
    CA store (AOSP's layout: one PEM per CA, named by `openssl x509 -subject_hash_old`), run by the
    installer and from `/etc/ca-certificates/update.d/`; `teslalinux doctor` checks it.
  - ART's boot image is built at ATL's image location (`dalvikvm -Ximage:`): it was cached under
    dalvikvm's own path, so the app's first start built a second one.
- tacomp's V4L2 M2M encoder (`m2m-jpeg`, `m2m-h264`) on a Pi 4:
  - It is given the frame's pixels (the GPU read-back the CPU path uses) for its own MMAP buffers,
    not the output buffer's dmabuf: the codec (`bcm2835-codec`, vb2-dma-contig) needs contiguous,
    linear memory and V3D render buffers are neither; it took them and never produced a picture.
  - The pixel formats are the codec's: `AB24` for B G R X memory, `BGR4` for R G B X (it has no
    `XR24`, and its firmware reads these two with red and blue the other way round from their V4L2
    definitions).
  - The encode loop waits at most 2 s for a picture (it waited forever, so one stuck frame stopped
    the stream for good); a failed encoder hands over to the CPU path.
- The car's position is on by default (`persist.tesla-android.gps.is_active`, upstream's default
  is 0): the app is a navigator, and a fresh install gave Waze no position until GPS was switched
  on in Settings.
- art_standalone runs dex2oat for an app with its class loader context
  (`tools/debvm/patches/art_standalone-dex2oat-context.py`): its first-launch compile left the
  context out, so the oat file never matched the app's class loader, ART rejected it on every
  start (an app class that duplicates a framework class, as Waze has, fails the collision check)
  and ran the extracted dex without compiled code; the stale file also counted as up to date and
  was never rebuilt. APKs without code (resource splits) are no longer sent to dex2oat.
- Conscrypt (AOSP android-15.0.0_r36, with its BoringSSL) is ART's TLS provider, as on Android,
  instead of the wolfSSL JSSE provider art_standalone bundles: build steps `boringssl` and
  `conscrypt` (pins in `versions.env`), `tools/debvm/patches/art_standalone-conscrypt.py` (AOSP's
  provider list, Conscrypt on the boot class path in place of wolfssljni), `conscrypt-platform.py`
  (the CA store directory, as `ANDROID_ROOT` stays unset; the file-descriptor socket by default:
  the SSLEngine-based one AOSP defaults to costs twice the CPU here,
  `-Dcom.android.org.conscrypt.useEngineSocketByDefault=true` goes back), `conscrypt-aconfig.py`,
  and `conscrypt-libandroidio.cpp` (AOSP's libandroidio on libjavacore's close monitor, so closing
  a socket from another thread, OkHttp's cancel, wakes a blocked read: 0.3 s instead of the 10 s
  timeout). In ATL: AOSP's `X509TrustManagerExtensions` (it returned the chain unchecked), and
  `android.net.ssl.SSLSockets` and the Conscrypt classes come from the boot class path. wolfJSSE
  failed on a Pi: it trusted no CA (it reads only a Java keystore, which needs a JRE), and it hands
  one cached `SSLSession` to every connection that resumes a server and re-points it at the newest,
  so OkHttp read a null cipher suite and null peer certificates and Waze 5.27 crashed; it never
  actually resumed, even with session tickets built in. Measured on a Pi 4 (loopback, per
  connection): full handshake 7.5 ms / 5.4 ms CPU (wolfJSSE 13.0 / 10.1), resumed 4.2 / 2.2
  (wolfJSSE never resumed), 149 of 150 parallel connections resumed; AES-128-GCM 41 MB/s (16),
  ChaCha20 preferred where there is no AES hardware (the Pi 4's CPU has none).
  `tools/debian/tls-check/run.sh`: provider, h2, sequential and parallel resumption, cancel, trust
  manager extensions and the CA store.
- HTTP/2: apps that set ALPN through `SSLParameters` (OkHttp 5, so Waze) always fell back to
  HTTP/1.1 (art_standalone builds the wolfSSL JSSE provider without its `SSLParameters` bridge and
  drops the failure silently). Conscrypt negotiates h2 (`tls-check` checks it through OkHttp's own
  calls); measured on the map's tile host: one connection instead of five. The `wolfjsse` build
  step (`tools/debvm/patches/wolfjsse-sslparameters.py`, the bridge and a `decoupleParams` fix)
  keeps the wolfSSL provider, still in the dist for apps that ask for it by name, correct too.
- Release builds always started cold ("Cache not found", 5% ccache hits, art_standalone alone
  10 minutes): a run can only restore caches of its own ref and of the default branch, and every
  release is a new tag. `release.yml` now also builds (and publishes nothing) on pushes to main that
  change what it compiles, which keeps a cache tag builds can use. `build-dist.sh` puts every
  compile through ccache itself when it is installed, so the build VM (which had none) and CI build
  the same way; `guest-provision.sh` installs it in both modes. The art step also rebuilds when
  wolfSSL's version or flags change (it compiles wolfssljni's JNI library against wolfSSL's
  headers).

## [0.2.0] - 2026-11-12

The car interface. In Car mode Waze shows the screens it was made to show on a car's display, and
the car page draws them over Waze's map, sized for a touch screen at arm's length. Phone mode, Waze
as on a phone, stays the default. This release also brings a second, lighter look for those screens,
Graphite (experimental), with map colours to match.

### Car mode

*Settings > Waze interface > Car.*

Choose Car and only Waze restarts, in a few seconds; your places and settings are the same in both
modes, and every open car page follows the change by itself. Waze then draws only its map and sends
every other screen the way it does to a car display; the car page draws them over the map. Choose
Phone to go back.

![Settings > Waze interface: from Car to Phone and back](docs/media/car-interface-switch.gif)

- Before driving: the Drive now panel with recent places, saved places behind the bookmark button,
  and search with live results as you type; the place card (opening hours, rating, address,
  distance); the route preview with alternate routes and their times, and Go now with its countdown.
- Driving: a turn card with the maneuver, the distance, the road name and the lanes, and the step
  after it ("Then"); the trip estimate (minutes, arrival time, distance) with a button to end the
  drive; Waze's spoken prompts as before.
- Settings and messages: Waze's car settings, lists with sections, switches and choices, paging on
  long lists, alerts and short messages.
- The map: touches still reach Waze directly (drag, pinch and tap work as in Phone mode); the map
  buttons (zoom, recentre) fold into one ± button over the bare map; when a panel covers the turn
  card, the next step shows as a small pill.
- While the car moves, as on any car display: long lists are shortened and typing in search is
  turned off (Waze's own driving restrictions, from the car's speed).

![Searching in Car mode: the map with the Drive now panel, the search screen and live results](docs/media/car-search.gif)

![Route preview with alternate routes, choosing one, then Go](docs/media/car-route-preview.gif)

![A simulated drive in Tel Aviv, sped up: turn card with lanes, the next step and the trip estimate](docs/media/car-navigation.gif)

### Day and night

*Settings > Waze interface > Day and night.*

Automatic (the default) follows the sun at the car's position: the map turns dark after sunset and
light again in the morning. Day and Night fix it. Waze's map and the Graphite panels switch at the
same moment.

![Day and night: the map and its buttons follow the light](docs/media/car-day-night.gif)

### Graphite look (experimental)

*Settings > Waze interface > Car interface style.*

Rounded, the default, draws dark rounded panels. Graphite is flat and quieter: frosted panels with a
soft edge, light by day and dark by night, in the Inter typeface; the page's own mute and settings
buttons follow it. Graphite is experimental in this release: its colours and details may still
change, and a few things Waze draws itself keep Waze's colours (see Known issues).

- Driving: one turn card with the lanes and the step after it, and a trip card with the arrival
  time, the minutes and distance left, and End drive.
- The map buttons stand in slim frosted columns at the right edge; search opens as a card over the
  live map, with the keyboard under it; lists have thin dividers between rows.
- The choice is kept by the browser, like the display settings, and applies at once.

![Graphite by day with Graphite map colours: the map and its frosted button column, search with live results, the route preview with alternate routes](docs/media/car-graphite-search.gif)

![Graphite on a simulated drive in Tel Aviv, sped up: the turn card with lanes, the trip card with the arrival time, then the destination](docs/media/car-graphite-navigation.gif)

![Graphite from day to night during a drive: the panels and Waze's map switch together](docs/media/car-graphite-night.gif)

### Map colours

*Settings > Waze interface > Map colours, with the Graphite look.*

- Muted (the default) shows Waze's map in calm neutral greys with the route in Graphite's blue, by
  day and by night; traffic, speed limits, report pins and the speedometer keep their colours. Only
  the car page's picture changes.
- Graphite: Waze draws its map in Graphite's own palette (neutral land and roads, the route in
  Graphite's blue), day and night. Waze's files are never changed: when Waze starts, it is handed a
  recoloured copy of its colour file in memory, and only for Waze versions verified with this
  palette (today 5.25.0.1). For any other version Settings says so and the map falls back to Muted.
  Switching Graphite on or off restarts Waze.
- Waze's own shows the map exactly as Waze draws it.

Phone mode always shows Waze's own colours.

### Release notes in the car

*This page now shows Teslalinux's own releases.*

The Release Notes page used to show the history of Tesla Android, the project Teslalinux is forked
from. It now lists Teslalinux's releases, generated from the project's changelog (CHANGELOG.md).

### Smaller fixes

*Things that were in the way.*

- In Car mode, the page's mute and settings buttons no longer cover the top of Waze's buttons at
  the top right: those now start just below them.
- The notice about a temporary certificate no longer covers the first buttons of the bottom bar on
  the app pages, and in Car mode it sits at the bottom centre, clear of End drive.

### Known issues

*What does not work yet.*

- Car mode: Waze 5.25 sends no arrival screen; at the destination the drive simply ends and the map
  comes back, without the arrival summary some car displays show.
- Rounded look: the panels keep their dark style in daytime; only the map and its buttons switch to
  day colours.
- Graphite look (experimental): the route bubbles in route preview ("Best" and the current route)
  keep Waze's own colours, purple by day and cyan by night, because Waze sets them in its code, not
  in its map colours; the position arrow keeps Waze's light blue for the same reason.
- Muted map colours need the h264 renderer (Settings > Display > Renderer); with MJPEG the map keeps
  Waze's own colours.
- Waze keeps redrawing its map while nothing moves, so the display stream sends frames even when
  the picture is still (more CPU and Wi-Fi use than needed).
- Phone mode: the Account and login screen does not scroll.
- Some outlines drawn by the app may be missing: Paint.getFillPath (stroke to outline) is not
  implemented yet.

### Platform

#### Added

In ATL (the fork, `1235b18e`):

- Car-app host (enabled by the launcher in Car mode): binds the app's
  `CarAppService`, handshakes at API level 9, gives the app a map surface sized to the free area the
  car page reports, answers constraints, vehicle data and day/night, and sends every template as JSON
  on `/sockets/carapp` (port 9995 behind nginx); the car page sends back clicks, selections,
  toggles, search, back and map gestures. `ATL_CAR_DAY_NIGHT=day|night` or a `dayNight` message
  overrides the sun. Documented in `docs/UPSTREAM-NOTES.md`, "Car app templates"; the upstream
  protocols are unchanged.
- The car's night mode for the car page: `{"type":"dayNight","night":B}` on `/sockets/carapp`
  (state: a page that connects later gets it too); the page sends the driver's choice back as
  `{"type":"dayNight","mode":"auto|day|night"}`.
- `--background` start: the app starts without an activity (Application and providers only), as
  Android does for a service binding.
- Android platform pieces: system apps from `system/{app,priv-app}` with privapp allowlists; a uid
  per package and the platform as uid 1000; Binder calling identity across any number of parties;
  permission checks per uid; `createPackageContext` per package; `android.car` (Car,
  CarAppFocusManager, CarDrivingStateManager, CarUxRestrictionsManager, CarNavigationStatusManager)
  backed by ATLCarService; SurfaceControl, SurfaceControlViewHost and SurfacePackage with embedded
  windows; a real ServiceManager; services with AOSP semantics (bind, unbind, rebind, start ids);
  virtual displays; a platform signature made at build time.
- File overlays (`ATL_FILE_OVERLAYS=<manifest.json>`, `file_overlays.c`, a read-only open hook in
  bionic_translation): an app's read-only opens of a listed file get an in-memory copy with text
  replacements, only when the package, versionCode and the file's sha256 match a verified entry;
  writes always reach the real file.

In the car page (`web/`):

- `web/js/carapp/`: the renderer (`carapp-renderer.js`), the channel (`carapp-controller.js`),
  `carapp.css`, `host-style.json` (sizes taken from the AOSP Templates Host by
  `tools/carhost/host-style.py`) and `test.html` with sample templates; a Material Symbols subset
  for the maneuver glyphs.
- The Graphite look (`.carapp-graphite` in `carapp.css`, a few structural branches in
  `carapp-renderer.js`), with Inter (SIL OFL, `web/fonts/Inter-*-car.woff2`, subsets).
- `web/js/display/map-tone.js`: the muted map colours as a pass in the h264 renderers' WebGL draw
  (WebCodecs and Broadway).

On the Pi:

- Settings > Waze interface: `GET/POST /api/appInterface`, the root helper
  `host/teslalinux-set-app-interface` (one sudoers rule), and `TESLALINUX_APP_INTERFACE` in the
  launcher (`--background`, `ATL_CAR_HOST`, `ATL_IS_AUTOMOTIVE`).
- Graphite map colours: `host/appstyle/waze-map-graphite.json` (the palette and its verified Waze
  versions) passed as a file overlay; the API reports whether the installed version is supported;
  `tools/appstyle/mapskin.py check|add|preview` and `docs/MAP-COLOURS.md` describe how to verify a
  new Waze version.

Tools, tests and docs:

- `tools/debian/atl-tests/`: runtime tests for services, calling identity, the platform package,
  virtual displays, system apps, uids, permissions and SurfaceControlViewHost embedding (84 checks
  plus a GTK embedding test); `docs/ARCHITECTURE.md` section 4.7.
- `tools/carhost/`: a reproducible build of the AOSP Templates Host (pinned commit and checksums)
  with its privapp allowlist, for the system-app path.
- `CHANGELOG.md` and `tools/changelog/changelog.py`: the car page's release notes and the GitHub
  Release body are generated from this file; `pack-dist.sh` refuses stale release notes.
- `docs/media/`: the GIFs above.

#### Changed

- ATL pinned to `1235b18e` (from `125a433c`).
- New runtime package `webp-pixbuf-loader` (app icons in WebP) on Raspberry Pi OS, the Alpine image
  and the development VMs.
- The release workflow uses this changelog's section of the pushed tag as the release notes, with
  the GIFs linked at the tag.

#### Fixed

- VectorDrawable: `android:fillType="evenOdd"` (outlines with holes were filled solid) and gradient
  fills and strokes (drawn as one colour), as AOSP draws them.
- `IntentFilter.match` ignored an action mismatch; installed and system APK manifests were read
  from the wrong file; `queryIntentServices` fell back to the app's own services.

## [0.1.2] - 2026-11-11

### Certificate updates in a few bytes

*The Pi downloads the car's certificate only when it changes.*

The issuer publishes a small DNS record with the fingerprints of the current certificates. The Pi
checks it every hour (about 200 bytes instead of 11 KB every 6 hours) and downloads only a slot
that changed, verified exactly as before. A full download still happens at most every 6 hours as a
fallback, and whenever the served certificate is in the last quarter of its life.

### LTE that recovers by itself

*A stuck LTE stick is brought back without unplugging it.*

A Huawei E3372 (HiLink) that lost coverage often never reconnects until it is plugged in again.
When LTE has coverage but no internet for 90 seconds, the Pi now steps up one action at a time:
mobile data off and on, restart the stick, re-enumerate it on USB, and as a last resort power cycle
the USB port (by default only when the stick is the only USB device). At least 2 minutes between
steps, 15 minutes after a full round, and nothing at all without coverage, with a SIM problem,
while a preferred Wi-Fi works, or with `LTE_RECOVERY=off`. ModemManager modems get the same steps.

The car page's Status shows the stick: operator, network type, signal bars and radio values,
connection and roaming, data this session and this month, SIM problems and the last recovery
action.

### Waydroid is gone

*Waze runs under ATL on plain Raspberry Pi OS, nothing else.*

The old Android-container design (Waydroid, LXC, its network bridge and boot flags) is removed
from the installer, the services and the docs. There is no Android image and no container on the
Pi.

### Platform

#### Added

- `host/tls/renew.sh` keeps the TXT record `_car-certs.alexahub.dev`
  (`v=1 active=<slot> current=<sha256> standby=<sha256> t=<time>`) through the Cloudflare API;
  `teslalinux-tls fetch` reads it with `delv` (DNSSEC-validated where the zone is signed, `dig` as
  fallback) and treats the answer as untrusted: it only decides whether to download. New runtime
  package `bind9-dnsutils`. Design and threat model: `docs/CAR-STACK-READINESS.md`, section 4.
- `teslalinux-uplink`: the recovery ladder through the stick's HiLink API, sysfs and `uhubctl`
  (new runtime package), or NetworkManager/mmcli for ModemManager modems; the stick's status in
  `/api` for the car page.

#### Changed

- `docs/ARCHITECTURE.md` rewritten for the system as it is (data path, ATL, host, network,
  certificate, app updates, install and releases); README and service docs updated.
- `provision.sh` enables `teslalinux-atl.service`; the display script restarts the compositor
  instead of editing container properties.

#### Removed

- `android/` (container properties, package trim, first-boot bake), `waydroid-session.service`,
  the lxc/waydroid/gbinder packages, the veth/bridge modules, the container subnet masquerade in
  nftables and the container-only boot flags (cgroup, psi).

#### Fixed

- `install.sh` no longer drops every `LTE_*` setting from the configuration, only those that
  belong in `lte.env`.
- The certificate workflow's staging runs succeed when their issuances do (they publish nothing).

## [0.1.1] - 2026-11-11

### One address for every car

*https://car.alexahub.dev/ works out of the box.*

The Tesla browser opens only pages with a publicly trusted certificate, and the connection ends on
the Pi. Every Pi now serves the same certificate for `car.alexahub.dev` (as Tesla Android does with
its images), renewed automatically by this project and kept up to date on the Pi without a new
release. A new installation works in the car right away: the release carries the current
certificate. No per-device key, request or `--tls-key` option any more.

### Hebrew text and the compass

*Fixes in the app runtime.*

- Text in Hebrew (and other scripts) now uses Android's font fallback order, so it is drawn in
  Noto Sans Hebrew like on a phone.
- Waze's compass sometimes drew empty after a size change; views are now invalidated when their
  size changes, as on Android.

### Platform

#### Added

- `.github/workflows/tls-certs.yml` and `host/tls/renew.sh`: every 3 hours two slots, `current` and
  `standby`, are checked; a slot that is missing, revoked or due gets a fresh P-256 key and a Let's
  Encrypt certificate over DNS-01 on Cloudflare, passes the Pi's own checks and is published to R2;
  `active.json` names the slot to serve.
- `host/tls/teslalinux-tls`: fetches both slots whenever the Pi is online, accepts a pair only if
  the key matches, the names are exact, the chain verifies and it is newer, installs it atomically
  and serves the active slot; self-signed only without any trusted pair.
- `pack-dist.sh` bundles the published pair in the release; `install.sh` installs it.

#### Changed

- ATL pinned to `125a433c` (from `f2e34a51`): fonts from Android's `fonts.xml` fallback chain for
  fontconfig, and AOSP `setFrame` invalidation on GTK size changes.
- The release workflow: every action is GitHub's own and pinned to a full commit SHA; the build
  job only reads, and a short publish job (gh CLI) is the only one allowed to write the release.

## [0.1.0] - 2026-11-11

### First public release

*Waze in the Tesla browser, from a Raspberry Pi 4 running plain Linux.*

The car joins the Pi's Wi-Fi hotspot and opens the car page. The page shows Waze's screen,
streamed by a small Wayland compositor, sends your touches back, and passes the car's GPS
position and Waze's sound between the car and the Pi. Waze runs under the Android Translation
Layer (Android's framework reimplemented on GTK 4 with a standalone ART runtime): no Android image,
no Google Play services, no container.

- Waze end to end: map, search with the on-screen keyboard or the car's keyboard, places, routes,
  turn-by-turn navigation with voice prompts, settings and dialogs.
- The car's GPS drives Waze's position, with the car's speed and heading.
- Sound: Waze's voice plays in the car's browser.
- Internet through a USB LTE stick, backup Wi-Fi or Ethernet, with the hotspot for the car.

### Install with one command

*Raspberry Pi OS Lite 64-bit, nothing compiled on the Pi.*

`install.sh` from the release sets up the hotspot, the LTE modem, the web page and Waze
(`--waze apkpure` downloads it, `--apk FILE` installs a bundle you downloaded), keeps a backup of
every system file it replaces, and can be run again at any time. Afterwards
`teslalinux doctor | status | rollback | uninstall`.

### Waze updates itself

*Daily checks, verified downloads, rollback.*

The Pi checks for a new Waze every day, downloads it only on unmetered connections (or over LTE if
you allow it), verifies that it carries Waze's original signature, and installs it when the car is
not connected or at the next boot, with a health check and an automatic rollback. You can also
upload an app bundle from the car page (Settings > App updates).

### The car page

*Tesla Android's page, as Teslalinux.*

The car page is Tesla Android's web app with Teslalinux's name and settings: Status, Display,
Wi-Fi and LTE, Audio, GPS, Language and region, Keyboard and App updates.

### Platform

#### Added

- `services/display/`: tacomp, a headless wlroots 0.20 compositor streaming JPEG or H.264 (V4L2
  M2M) on `:9091/sockets/display` and turning `:9999/sockets/touchscreen` into `wl_touch`.
- `services/gps/`, `services/audio/`, `services/api/`: browser geolocation to ATL's
  LocationManager, PipeWire to FLAC fMP4, and `/api/*` state and display reconfiguration. The
  upstream ports, frame formats and messages are unchanged (`docs/UPSTREAM-NOTES.md`).
- The ATL fork (`Alexa-RR/android_translation_layer`, pinned at `f2e34a51`: upstream merged up to
  `45e675b8`) with everything Waze needs, built by `tools/debvm/build-dist.sh` and released as a
  prebuilt runtime by `.github/workflows/release.yml` on an arm64 runner (Debian trixie).
- `tools/pios/install.sh`, `tools/apps/` (installs the original signed split APKs, checks signer
  and versionCode, keeps the previous version), `tools/appupdate/` (`tlplay`, `teslalinux-appupdate`).
- The Alpine image (`tools/image/`, `docs/ALPINE-IMAGE.md`), a second, experimental target.

[Unreleased]: https://github.com/Alexa-RR/teslalinux/compare/v1.0.3...HEAD
[1.0.3]: https://github.com/Alexa-RR/teslalinux/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/Alexa-RR/teslalinux/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/Alexa-RR/teslalinux/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.9.6...v1.0.0
[0.9.6]: https://github.com/Alexa-RR/teslalinux/compare/v0.9.5...v0.9.6
[0.9.5]: https://github.com/Alexa-RR/teslalinux/compare/v0.9.4...v0.9.5
[0.9.4]: https://github.com/Alexa-RR/teslalinux/compare/v0.9.3...v0.9.4
[0.9.3]: https://github.com/Alexa-RR/teslalinux/compare/v0.9.2...v0.9.3
[0.9.2]: https://github.com/Alexa-RR/teslalinux/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/Alexa-RR/teslalinux/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/Alexa-RR/teslalinux/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.6.4...v0.7.0
[0.6.4]: https://github.com/Alexa-RR/teslalinux/compare/v0.6.3...v0.6.4
[0.6.3]: https://github.com/Alexa-RR/teslalinux/compare/v0.6.1...v0.6.3
[0.6.1]: https://github.com/Alexa-RR/teslalinux/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/Alexa-RR/teslalinux/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Alexa-RR/teslalinux/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/Alexa-RR/teslalinux/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/Alexa-RR/teslalinux/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Alexa-RR/teslalinux/releases/tag/v0.1.0
