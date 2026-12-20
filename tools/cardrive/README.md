# cardrive: drive the car display for tests

cardrive drives the app on the car display the same way the car page does, but from the machine
that runs it (a Pi, or the Debian VM). It reads what is on screen as text, acts on it, and waits
until the screen settles. Use it from the command line, or as an MCP server so that an agent can
test the app quickly. Everything runs on the device; the workstation only needs ssh.

| Source | What it gives |
|---|---|
| ATL's inspector (`ATL_INSPECT_PORT`, `android/atl/Inspector.java` in the ATL fork) | the app's windows (activities, dialogs, popups), top one last: View trees with Compose semantics inside (texts, test tags, roles, clickable/scrollable/focused/checked), bounds in display pixels |
| the car host (`:9995`) | in the Car interface: the template the car page draws (rows, actions, toggles, search) |
| tacomp (`:9999` touch, `:9996` keyboard, `:9091` display) | taps, drags, pinches, text and keys; the current picture (H.264 decoded with ffmpeg) |

## Set up a device

1. Turn the inspector on. It is off unless the app is started with the variable set:

   ```sh
   echo ATL_INSPECT_PORT=9989 | sudo tee -a /etc/teslalinux/atl.env
   sudo systemctl restart teslalinux-atl
   ```

   The server listens on 127.0.0.1 only and reads the screen on the app's main thread. On a
   runtime older than the inspector, `atl-jar.sh --push HOST` builds api-impl.jar from the fork
   and installs it (Java changes only; it keeps `api-impl.jar.dist` for going back).

2. Copy cardrive over: `tools/cardrive/push.sh HOST`. This copies cardrive, grok's car host link
   and the MCP SDK (`tools/mcpsdk`, pinned wheels with their hashes checked) into `~/cardrive`. The
   device needs python3-websockets and ffmpeg (the dist installs both).

## Command line

```sh
ssh HOST cardrive/cardrive.py screen              # the outline: refs #N (app), cN (car template)
ssh HOST cardrive/cardrive.py tap "Where to?"     # by text, by ref (#15), or X,Y; prints the new screen
ssh HOST cardrive/cardrive.py type Dizengoff
ssh HOST cardrive/cardrive.py scroll down "#29"
ssh HOST cardrive/cardrive.py wait "View routes" 30
ssh HOST cardrive/cardrive.py car-click c3        # Car interface: a row, action or toggle
ssh HOST cardrive/cardrive.py shot /tmp/s.jpg 800
```

`cardrive.py help` lists every command.

## MCP server

To use it, give your MCP client this command as a stdio server:

```sh
ssh -o BatchMode=yes HOST cardrive/cardrive.py mcp
```

This uses stdio over ssh, so no port is opened. The server is built on the official MCP Python SDK.
Its tools: `screen`, `screenshot`, `tap`, `scroll`, `swipe`, `pinch`, `type_text`, `key`,
`wait_for`, `car_click`, `car_back`, `car_search`, `app_logs`, `app_restart` and `status`. Every
action waits until the screen settles and then returns the new outline, so a test rarely needs a
separate read. Refs stay valid until the next read.

The server takes about 6 s to start on a Pi 4 (importing the SDK). After that, reading the screen
takes 50 to 100 ms, and a screenshot takes about 1 s.

## How "settled" and "covered" work

- **Settled**: neither the app's outline nor the car template changed for 0.5 s (at most 5 s;
  otherwise the action says the screen is still changing). A loading spinner keeps a screen
  changing.
- **Covered**: an element a finger cannot reach is left out of the outline and of tap-by-text
  (`screen(all=true)` lists it). That means an element under a dialog's window, under a later
  activity, or under something drawn later in the same window that takes touches over its center.
  Waze opens its search screen and sheets over the start screen this way.
- In the Car interface the picture is the map alone: the car page draws the template over it in
  the browser.

## Tests

`python3 -m unittest tools/cardrive/test_screen.py` checks the outline, refs, covering and the car
template, without a device.
