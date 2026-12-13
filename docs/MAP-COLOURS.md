# Map colours: Waze's map in the Graphite look

Settings > Appearance > Map colours (car interface):

| Choice | What draws it | Restart |
|---|---|---|
| **Graphite** | Waze itself, with its map palette recoloured when it starts: pale grey by day, charcoal at night, a blue route and distinct street and freeway colours. Traffic, pins, reports and the speedometer stay Waze's. | the app restarts when it is switched on or off |
| **Muted (page)** | the car page, a shader pass over the video (`web/js/display/map-tone.js`), with the Graphite page style | none |
| **Waze's own** | Waze, unchanged | none |

The choice is kept on the device (`/etc/teslalinux/interface.env`, `TESLALINUX_MAP_COLOURS`, written by
`teslalinux-set-app-interface map graphite|muted|app` from `POST /api/appInterface`).

## How Graphite works: a runtime file overlay, nothing on disk changes

Waze's map palette is plain Lua: `waze/skins/default/skin_values.day.lua` and `skin_values.night.lua`
(and an `experiment/` copy the server can switch to, which only changes traffic colours), unpacked from
the APK into its data folder (`/var/lib/tesla/android/waze/base.apk_/`). `libwaze.so` reads them with
`fopen()`/`open()` through bionic_translation.

- **ATL** (our fork, `src/api-impl-jni/file_overlays.c`, `doc/Envs.md`): `ATL_FILE_OVERLAYS=<manifest>`
  is a general feature. The manifest lists, per file, the package, the path, the verified
  (versionCode, sha256 of the original) pairs, and text replacements. When the app opens a listed file
  read-only, ATL checks the running versionCode and the file's sha256 against the pairs, applies the
  replacements (each must occur exactly once), and hands the app a sealed in-memory copy (memfd). Any
  mismatch: the app reads its own file, and the log says why (`ATL file overlays: ...`, once per file).
  Writes (Waze unpacking a new version) always reach the real file.
- **bionic_translation** (`tools/atl-vm/patches/bionic_translation-waze.sh`): the open overlay hook
  (`libc_bio_set_open_overlay_func`) that read-only `open`, `open64`, `fopen`, `fopen64`, `freopen` and
  the fortified `__open_2` ask first.
- **teslalinux**: the manifest with the palette and the verified list,
  `host/appstyle/waze-map-graphite.json` (installed to `/usr/local/lib/teslalinux/appstyle/`); the
  launcher (`host/phase1-pios/teslalinux-atl`) passes it in the car interface when the choice is
  Graphite, as `mapskin.py effective` writes it for that start (`~/.cache/teslalinux/map-skin.json`,
  see "When Waze updates"); `services/api/api.py` reports in `GET /api/appInterface` `mapSkin` whether
  it applies to the installed Waze ("verified", or "unverified": it applies to a version nobody
  checked and may not work), and the settings page says so in one line.

Graphite uses a different road hierarchy in daylight and at night. Daytime freeways are darker
than the streets. At night, the brighter roads are the larger ones.

| Feature | Day | Night |
|---|---|---|
| Land | `#DEDFE0` | `#202227` |
| Street | `#FAFAFA` | `#41454C` |
| Freeway | `#B4B8BC` | `#767C84` |
| Water | `#AFB5BA` | `#12151A` |
| Route | `#106DE0` | `#2286EE` |

By day `global_color_mod`, the
tint Waze fades the 3D view's distance into, is the land colour instead of white, so the horizon does
not wash out. Every replacement keeps the file's length (stat() still describes the file on disk).

Not in the palette file, so Waze's own colours stay: the position arrow (a textured 3D model,
`skins/default/cars/arrow_model.obj` + `arrow_texture_normal.png`) and the route preview's ETA bubbles
("11 min / Best": libwaze puts the colour into its label request, `EtaLabelRequest.labelData.backgroundColor`,
purple by day and cyan by night, and Waze's Java side draws the bitmap with it). By day the car page
turns the purple bubble blue itself: with Graphite map colours and the Graphite page style it runs the
shader pass of `web/js/display/map-tone.js` with its `labelDay` tone, which moves only that purple
(`#5111AD`) to the route's blue and leaves every other colour within a tenth of a level.

## When Waze updates

`tools/appupdate` installs a new Waze as before. Graphite still applies to a version that is not on
the verified list, without anyone checking it: at every start the launcher runs
`mapskin.py effective`, which writes the manifest ATL gets with, for the installed versionCode, the
originals verified for other versions (a new Waze often keeps its palette files byte for byte: 5.25,
5.26 and 5.27 have the same four) and each file now on disk in which every replacement occurs exactly
once (the same text replacement; the file's length stays). Those pairs are marked `"unverified": true`
and Settings shows "May not work with Waze X.Y". A file whose replacements do not all occur gets no
pair: ATL leaves it alone and the map shows Waze's own palette for it; when none applies, the page
tones the map down (Muted, with the Graphite page style) and Settings says Graphite is not available
for that version. A file Waze unpacks anew at the first start of a new version is checked from the
next start on (ATL checks the sha256 of the file it opens). Nothing breaks either way.

## Checking a new Waze version and adding it (from "may not work" to verified)

On the device (or the VM) with the new version installed and started once (so its skin files are
unpacked), as root or the `tesla` user:

```sh
python3 /usr/local/lib/teslalinux/appstyle/mapskin.py check
```

It prints the installed versionCode, each skin file's sha256, whether that pair is verified, and
whether every replacement still occurs exactly once. Then:

1. Every file says "applies, not verified": the palette lines are unchanged in this version. If a
   replacement "occurs 0 times", Waze changed that line: compare the new file with the old one
   (`mapskin.py preview --out /tmp/p` shows what would be served) and adjust the replacement in the
   repo's manifest first.
2. Look at the result before trusting it: with the repo's manifest and the new pairs added to a copy
   (`mapskin.py add --manifest /tmp/m.json --version-name X.Y`), start the app with
   `TESLALINUX_MAP_SKIN_MANIFEST=/tmp/m.json` in `/etc/teslalinux/atl.env` and Graphite chosen, and
   check, day and night (Settings > Day and night), during a simulated drive
   (`tools/debian/gps-route.py`): the log says `applied` for the day and night files, land and roads are
   neutral greys, the route is blue, traffic colours and pins are Waze's, labels are readable, nothing
   is missing (water, parks, ramps, parking).
3. Add the pairs to the repo's manifest (`mapskin.py add --manifest host/appstyle/waze-map-graphite.json
   --data-dir <unpacked data folder> --version-code N --version-name X.Y`, or copy the lines from step
   2), commit, and release. Keep the older versions on the list while cars still run them.

Verified so far:
- Waze 5.25.0.1 (versionCode 1030736), all four files (day, night, and the experiment copies), on the
  Debian VM, Nov 12.
- Waze 5.27.5.0 (versionCode 1030750), all four files, on a Raspberry Pi 4, Nov 20. The four palette
  files are byte for byte those of 5.25.0.1 (the same sha256s). Checked in Car mode, day and night:
  the idle map, a drive and the route overview (grey land, white or dark roads, the palette's water
  and parks, alternative routes in light blue, labels readable; traffic, highway shields and pins
  Waze's own; the route preview's "Current" bubble Waze's purple or cyan, as on 5.25).
- Waze 5.28.0.0 (versionCode 1030752): the four files are byte for byte those of 5.27.5.0, so the
  existing entries apply ("applies, not verified" until someone checks it in a car).
- Waze 5.29.0.0 (versionCode 1030757), all four files, on the Debian VM. 5.29 changed the files and
  added hard-coded route label outlines (`labelOutline = rgb(...)` for Navigation, StopPoint, Shared
  and RouteDetour), so it has its own four entries ("... (5.29 on)"), whose `replace` names two lists:
  the palette and `graphite-day-route-labels` / `graphite-night-route-labels`. When several entries
  target one file, `mapskin.py effective` hands ATL only the best one for the installed version (the
  one verified for it, else one whose original sha256 matches the file on disk, else the one with
  the most replacements that apply).
