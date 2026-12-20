#!/usr/bin/env python3
"""cardrive: drive the app on the car display for testing, from the machine that runs it.

  cardrive.py mcp                          an MCP server on stdin/stdout (for an agent: ssh HOST cardrive.py mcp)
  cardrive.py screen [--all]               what is on screen: the app's elements with refs (#N), the car template (cN)
  cardrive.py tap TARGET [--long]          TARGET: X,Y | #N | text on screen; prints the screen once it settled
  cardrive.py swipe X1 Y1 X2 Y2 [MS]
  cardrive.py scroll up|down|left|right [TARGET]
  cardrive.py pinch CX CY D1 D2 [MS]
  cardrive.py type TEXT [--enter]          into the focused field (tacomp's keyboard socket)
  cardrive.py key enter|backspace|tab|escape
  cardrive.py wait TEXT [SECONDS] [--gone]
  cardrive.py car                          the car template alone
  cardrive.py car-click TARGET             cN | text: a row, action or toggle of the car template
  cardrive.py car-back
  cardrive.py car-search TEXT [--submit]
  cardrive.py shot FILE.jpg [WIDTH]        the display's picture (H.264 decoded with ffmpeg)
  cardrive.py logs [LINES] [GREP]
  cardrive.py restart                      restart the app service and wait until it answers
  cardrive.py status

Set CARDRIVE_HOST to drive another machine's sockets (they listen on loopback: use an ssh tunnel).
The app tree needs ATL_INSPECT_PORT in /etc/teslalinux/atl.env (the app reads it at start).
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _flag(args, name):
    if name in args:
        args.remove(name)
        return True
    return False


async def run_cli(argv):
    from drive import Driver, DriveError
    import actions

    d = Driver()
    a = list(argv)
    cmd = a.pop(0) if a else "help"
    try:
        if cmd == "screen":
            print(await d.render(all=_flag(a, "--all")))
        elif cmd == "tap":
            long = _flag(a, "--long")
            print(await actions.tap(d, " ".join(a), long=long))
        elif cmd == "swipe":
            print(await actions.swipe(d, *map(int, a[:5])))
        elif cmd == "scroll":
            print(await actions.scroll(d, a[0], " ".join(a[1:]) or None))
        elif cmd == "pinch":
            print(await actions.pinch(d, *map(int, a[:5])))
        elif cmd == "type":
            enter = _flag(a, "--enter")
            print(await actions.type_text(d, " ".join(a), enter=enter))
        elif cmd == "key":
            print(await actions.key(d, a[0]))
        elif cmd == "wait":
            gone = _flag(a, "--gone")
            secs = float(a[1]) if len(a) > 1 else 10.0
            print(await actions.wait_for(d, a[0], secs, gone))
        elif cmd == "car":
            car = await d.car_screen(wait=3.0)
            print(car.render() if car else "(the car host is not reachable: Phone interface, or the app is starting)")
        elif cmd == "car-click":
            await d.car_screen(wait=3.0)
            print(await actions.car_click(d, " ".join(a)))
        elif cmd == "car-back":
            await d.car_screen(wait=3.0)
            print(await actions.car_back(d))
        elif cmd == "car-search":
            submit = _flag(a, "--submit")
            await d.car_screen(wait=3.0)
            print(await actions.car_search(d, " ".join(a), submit))
        elif cmd == "shot":
            data = await d.frame(int(a[1]) if len(a) > 1 else 0)
            with open(a[0], "wb") as f:
                f.write(data)
            print("%s: %d bytes" % (a[0], len(data)))
        elif cmd == "logs":
            print(await d.logs(int(a[0]) if a else 80, a[1] if len(a) > 1 else None))
        elif cmd == "restart":
            print(await actions.restart(d))
        elif cmd == "status":
            print(d.status())
        else:
            print(__doc__.strip())
            return 0 if cmd in ("help", "-h", "--help") else 2
    except DriveError as e:
        print("cardrive: " + str(e), file=sys.stderr)
        return 1
    finally:
        await d.close()
    return 0


def main():
    if sys.argv[1:2] == ["mcp"]:
        import mcpserver
        mcpserver.main()
        return
    sys.exit(asyncio.run(run_cli(sys.argv[1:])))


if __name__ == "__main__":
    main()
