"""cardrive's MCP server (official MCP Python SDK, stdio): the car display's app as tools.

Run on the machine with the app, reached over ssh:  ssh HOST /path/to/cardrive.py mcp
The SDK comes from the dist's lib/python, or from lib/python beside this file (tools/cardrive/push.sh).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.join(HERE, "lib", "python"), "/opt/teslalinux/lib/python"):
    if os.path.isdir(os.path.join(p, "mcp")):
        sys.path.insert(1, p)
        break

from mcp.server import MCPServer  # noqa: E402
from mcp.server.mcpserver import Image  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from mcp_types import ToolAnnotations  # noqa: E402

import actions  # noqa: E402
from drive import Driver, DriveError  # noqa: E402

INSTRUCTIONS = """Drives the app (Waze under ATL) on the car display of a teslalinux test machine.

Start with `screen`: it lists the app's elements with refs (#N) and, in the Car interface, the car
template's elements (cN). Act with `tap` (a ref, text on screen, or X,Y display pixels), `scroll`,
`type_text`, `key`, and in the Car interface `car_click`, `car_back`, `car_search`. Every action
waits until the screen settles and returns the new screen, so you rarely need `screen` between
steps. Refs are valid until the next screen read. Use `screenshot` to see pixels (maps, colours,
layout problems the tree cannot show)."""

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
ACT = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

mcp = MCPServer("cardrive", instructions=INSTRUCTIONS, log_level="WARNING")
d = Driver()


async def _run(coro):
    try:
        return await coro
    except DriveError as e:
        raise ToolError(str(e))


@mcp.tool(annotations=READ)
async def screen(all: bool = False) -> str:
    """What is on the car display now: the app's windows as an outline of elements (ref #N, class,
    text, @x,y center, flags k=clickable lk=long-clickable ed=text field sc=scrollable f=focused
    sel=selected dis=disabled), the focused view, and in the Car interface the car template (refs cN).
    all=true includes hidden views."""
    return await _run(d.render(all=all))


@mcp.tool(annotations=READ)
async def screenshot(width: int = 800) -> Image:
    """The display's current picture as JPEG, scaled to `width` pixels (0 = full size, 1088 wide on
    the test Pi). Display pixel = screenshot pixel x (1088 / width)."""
    return Image(data=await _run(d.frame(width)), format="jpeg")


@mcp.tool(annotations=ACT)
async def tap(target: str, long: bool = False, settle: bool = True) -> str:
    """Taps `target`: a ref from the last screen read ("#12"), text shown on screen (exact match
    first, then substring; the tappable ancestor is hit), or display pixels "X,Y". long=true holds
    700 ms. Returns what was tapped and the screen after it settled."""
    return await _run(actions.tap(d, target, long=long, settle=settle))


@mcp.tool(annotations=ACT)
async def scroll(direction: str, target: str | None = None, amount: float = 0.6) -> str:
    """Scrolls the content `direction` (up, down, left, right; down shows what is below) with a
    finger drag across `amount` of the element `target` (a ref or text; default: the top window)."""
    return await _run(actions.scroll(d, direction, target, amount))


@mcp.tool(annotations=ACT)
async def swipe(x1: int, y1: int, x2: int, y2: int, ms: int = 400) -> str:
    """A one-finger drag between display pixels, taking `ms` milliseconds."""
    return await _run(actions.swipe(d, x1, y1, x2, y2, ms))


@mcp.tool(annotations=ACT)
async def pinch(cx: int, cy: int, from_distance: int, to_distance: int, ms: int = 600) -> str:
    """Two fingers around cx,cy moving from `from_distance` to `to_distance` pixels apart
    (apart: zoom in; together: zoom out)."""
    return await _run(actions.pinch(d, cx, cy, from_distance, to_distance, ms))


@mcp.tool(annotations=ACT)
async def type_text(text: str, enter: bool = False) -> str:
    """Types text into the focused text field (tap the field first); enter=true presses Enter after."""
    return await _run(actions.type_text(d, text, enter=enter))


@mcp.tool(annotations=ACT)
async def key(name: str) -> str:
    """Presses a key: enter, backspace, tab or escape (escape is Back in the app)."""
    return await _run(actions.key(d, name))


@mcp.tool(annotations=READ)
async def wait_for(text: str, timeout: float = 10.0, gone: bool = False) -> str:
    """Waits until `text` is on screen (app tree or car template), or with gone=true until it left;
    returns the screen."""
    return await _run(actions.wait_for(d, text, timeout, gone))


@mcp.tool(annotations=ACT)
async def car_click(target: str) -> str:
    """Car interface: activates a car template element, a ref ("c4") or its text. Rows and actions
    are clicked, toggles switched. Returns the template that answered it."""
    return await _run(actions.car_click(d, target))


@mcp.tool(annotations=ACT)
async def car_back() -> str:
    """Car interface: Back (the app pops its top screen)."""
    return await _run(actions.car_back(d))


@mcp.tool(annotations=ACT)
async def car_search(text: str, submit: bool = False) -> str:
    """Car interface: types into the car template's search field; submit=true searches."""
    return await _run(actions.car_search(d, text, submit))


@mcp.tool(annotations=READ)
async def app_logs(lines: int = 80, grep: str | None = None, since: str | None = None) -> str:
    """The app service's journal: the last `lines` lines, optionally only those matching `grep`
    (a regex, case ignored), since a journalctl time ("-5min", "14:30")."""
    return await _run(d.logs(lines, grep, since))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
async def app_restart() -> str:
    """Restarts the app service and waits until the app answers again (up to 5 minutes; Waze takes
    1-3 minutes on a Pi 4). Returns the first screen."""
    return await _run(actions.restart(d))


@mcp.tool(annotations=READ)
def status() -> dict:
    """The app service's state, the interface (phone or car) and where cardrive connects."""
    return d.status()


def main():
    mcp.run("stdio")


if __name__ == "__main__":
    main()
