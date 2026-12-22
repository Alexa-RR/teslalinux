# The Waze settings adapter

Serves all of Waze's own settings, and its email login, to the car page in the Car interface,
without opening any of Waze's phone screens. The messages are described in
`docs/UPSTREAM-NOTES.md` ("The app's whole settings tree", "The app's login").

ATL's car-app host loads the adapter (`ATLAppSettings`, `ATLAppSettingsProvider` in
`android/atl/carhost`). `teslalinux-atl` sets, in the Car interface only:

| Variable | What |
|---|---|
| `ATL_APP_SETTINGS_PROVIDER` | the adapter's class, `org.teslalinux.waze.WazeSettings` |
| `ATL_APP_SETTINGS_PATH` | its dex jar in the dist (`lib/java/dex/teslalinux/waze-settings.jar`) |
| `ATL_APP_SETTINGS_MAP` | the name map of the installed Waze version |

The jar is loaded in a class loader of its own under Waze's, so Waze's compiled code does not
depend on it. None of Waze's code is in it: it reaches Waze by reflection.

## Sources

| Class | What |
|---|---|
| `WazeSettings` | the tree: pages, switches, choices, sliders, text fields, icons, and their changes |
| `WazeLogin` | the login with an email address and a code |
| `WazeVoice` | "Current voice", as a selector |
| `WazePasses` | "Toll and HOV passes", as a page of switches |
| `WazeCars` | "Car icon", as a selector with pictures |
| `WazeRecents` | "Recent locations", each with a remove action |
| `WazeLinks` | the rows that open a web page or hand a link to another app, with the address |
| `WazeClearEvents` | "Remove saved addresses", with Waze's confirmation |

## Name maps

Waze's code is obfuscated and its names change with every build, so `maps/<versionCode>.json`
holds the names for one version. The adapter checks every class, method, field and string of the
map against the installed Waze before it uses them:

- Without a map, or when the main names (`classes`, `methods`, `fields`, `codes`) do not fit, the
  tree is reported as unsupported and the car page shows the settings of Waze's car screens.
- When one of the other sections (`login`, `voice`, `passes`, `cars`, `recents`, `links`,
  `clearEvents`) is missing or does not fit, only its rows are left as rows Waze shows on a phone.

A method's key is its class's key and a role (`"node.title": "t"`). Strings are named by their
resource names, which stay the same between versions; the texts come from Waze, in its language.

## Building

`build.sh` compiles the sources against ATL's classes and converts them with the pinned D8. The
dist build runs it as the step `appsettings` of `tools/debvm/build-dist.sh`, after `atl`.
