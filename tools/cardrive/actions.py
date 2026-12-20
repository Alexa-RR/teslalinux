"""cardrive: the steps a test takes, shared by the command line and the MCP server. Each one acts,
waits until the screen settles, and answers with what it did and the screen as it is then, so a
driver never needs a separate read after a step."""
import asyncio
import time

from drive import DriveError

SETTLE_QUIET = 0.5
SETTLE_MOST = 5.0


async def _after(d, what, settle=True, show=True):
    if settle:
        took = await d.settle(SETTLE_QUIET, SETTLE_MOST)
        what += "; settled in %.1f s" % took if took is not None else "; still changing after %g s" % SETTLE_MOST
    if not show:
        return what
    return what + "\n\n" + await d.render()


async def tap(d, target, long=False, settle=True, show=True):
    async with d.lock:
        x, y, name = await d.resolve(target)
        await d.tap(x, y, long)
        return await _after(d, "%s %s at %d,%d" % ("long-pressed" if long else "tapped", name, x, y), settle, show)


async def swipe(d, x1, y1, x2, y2, ms=400, settle=True, show=True):
    async with d.lock:
        await d.swipe(x1, y1, x2, y2, ms)
        return await _after(d, "swiped %d,%d -> %d,%d in %d ms" % (x1, y1, x2, y2, ms), settle, show)


async def scroll(d, direction, target=None, amount=0.6, settle=True, show=True):
    """A finger drag that scrolls the content `direction` (down: shows what is below), inside the
    element target names (its visible box), or the middle of the screen."""
    if direction not in ("up", "down", "left", "right"):
        raise DriveError("direction must be up, down, left or right")
    async with d.lock:
        box = None
        if target:
            if d.last is None or not target.startswith("#"):
                await d.screen()
            app = d.last
            if app is not None:
                e = app.by_ref(int(target[1:])) if target.startswith("#") and target[1:].isdigit() else \
                    next(iter(app.find(target, clickable_first=False)), None)
                if e is None:
                    raise DriveError("no element %r to scroll in" % target)
                box = e.visible or e.bounds
        if box is None:
            box = [0, 0, 1072, 832]
            if d.last is not None and d.last.windows and d.last.windows[-1][2]:
                box = d.last.windows[-1][2]
        l, t, r, b = box
        cx, cy = (l + r) // 2, (t + b) // 2
        hy, hx = int((b - t) * amount / 2), int((r - l) * amount / 2)
        # content moves with the finger: to see what is below, the finger goes up
        x1, y1, x2, y2 = {"down": (cx, cy + hy, cx, cy - hy), "up": (cx, cy - hy, cx, cy + hy),
                          "right": (cx + hx, cy, cx - hx, cy), "left": (cx - hx, cy, cx + hx, cy)}[direction]
        await d.swipe(x1, y1, x2, y2, 450)
        return await _after(d, "scrolled %s (drag %d,%d -> %d,%d)" % (direction, x1, y1, x2, y2), settle, show)


async def pinch(d, cx, cy, d1, d2, ms=600, settle=True, show=True):
    async with d.lock:
        await d.pinch(cx, cy, d1, d2, ms)
        return await _after(d, "pinched at %d,%d from %d to %d px apart" % (cx, cy, d1, d2), settle, show)


async def type_text(d, text, enter=False, settle=True, show=True):
    async with d.lock:
        await d.type_text(text)
        if enter:
            await d.key("enter")
        return await _after(d, "typed %r%s" % (text, " and Enter" if enter else ""), settle, show)


async def key(d, name, settle=True, show=True):
    async with d.lock:
        await d.key(name)
        return await _after(d, "pressed " + name, settle, show)


async def wait_for(d, text, timeout=10.0, gone=False, show=True):
    t0 = time.monotonic()
    ok = await d.wait_for(text, timeout, gone)
    what = "%r %s after %.1f s" % (text, ("is gone" if gone else "appeared") if ok else
                                   ("is still there" if gone else "did not appear"), time.monotonic() - t0)
    if not ok:
        what = "timed out: " + what
    return await _after(d, what, settle=False, show=show)


async def car_click(d, target, settle=True, show=True):
    async with d.lock:
        if d.last_car is None or not target.strip().startswith("c"):
            await d.car_screen(wait=3.0)
        e = d.car_target(target)
        if e.kind == "checked":
            msg = {"type": "checked", "cb": e.cb, "checked": not e.checked}
        elif e.kind == "selected":
            msg = {"type": "selected", "cb": e.cb, "index": 0}
        elif e.kind == "click":
            msg = {"type": "click", "cb": e.cb}
        else:
            raise DriveError("c%d is a %s callback: use car_search for search fields" % (e.ref, e.kind))
        seq = d.car_seq()
        await d.car_act(msg)
        what = "%s c%d %s %r" % (msg["type"], e.ref, e.type, e.label)
        return await _car_after(d, what, seq, settle, show)


async def car_back(d, settle=True, show=True):
    async with d.lock:
        seq = d.car_seq()
        await d.car_act({"type": "back"})
        return await _car_after(d, "back", seq, settle, show)


async def car_search(d, text, submit=False, settle=True, show=True):
    async with d.lock:
        car = await d.car_screen(wait=3.0)
        cb = next((e.cb for e in (car.elements if car else []) if e.kind == "search"), None)
        if cb is None:
            raise DriveError("the car template has no search field")
        seq = d.car_seq()
        await d.car_act({"type": "search", "cb": cb, "text": text, "submit": bool(submit)})
        return await _car_after(d, "%s %r" % ("searched" if submit else "typed in the search field", text), seq, settle, show)


async def _car_after(d, what, seq, settle, show):
    lk = d._link()
    # the template answering the step: it usually comes within a few hundred ms
    if settle:
        await asyncio.to_thread(lk.wait, lambda: d.car_seq() != seq, 4.0)
    return await _after(d, what, settle, show)


async def restart(d):
    took = await d.restart()
    if took is None:
        return "restarted; the app did not answer within 300 s"
    return "restarted; the app answered after %.0f s\n\n%s" % (took, await d.render())
