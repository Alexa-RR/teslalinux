"""cardrive: what is on the car display, as text a test driver (person or program) can act on.

Two sources, both read without touching the app:
  * the app's own windows, from ATL's inspector (ATL_INSPECT_PORT, android/atl/Inspector.java):
    View trees with Compose semantics inside, bounds in display pixels;
  * the car app template (Car interface), from the car host's channel (:9995): Waze's screens as
    the car page draws them.

Each actionable or labelled element gets a ref (#3 for an app element, c3 for a template element),
valid until the next read: tap("#3") or car_click("c3") act on exactly what was read.
"""
import re

BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
CLIP = 80


def plain(s):
    if not isinstance(s, str):
        return None
    s = BIDI.sub("", s).replace("\n", " ").strip()
    return s or None


def short(s, n=CLIP):
    return s if len(s) <= n else s[: n - 1] + "…"


def intersect(a, b):
    l, t, r, bt = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return [l, t, r, bt] if l < r and t < bt else None


# ------------------------------------------------------------------ the app's windows


class Element:
    """One node of the app's screen worth naming: it has a label or can be acted on."""

    __slots__ = ("ref", "window", "depth", "cls", "id", "text", "hint", "desc", "tag", "role",
                 "bounds", "visible", "flags", "check", "label", "parent", "covered")

    def center(self):
        b = self.visible or self.bounds
        return (b[0] + b[2]) // 2, (b[1] + b[3]) // 2

    def names(self):
        return [v for v in (self.text, self.desc, self.hint, self.tag, self.id) if v]


def _cls(c):
    """AppClass<FrameworkBase> -> the framework base, which says what it is; Compose nodes keep theirs."""
    if not c:
        return "?"
    m = re.match(r"^(.*)<(.+)>$", c)
    return m.group(2) if m else c


class Screen:
    """The inspector's tree, flattened to the elements worth naming, top window last."""

    def __init__(self, tree, start=1):
        self.tree = tree or {}
        self.windows = []          # (kind, name, bounds)
        self.elements = []
        self._n = start
        for w in self.tree.get("windows") or []:
            wi = len(self.windows)
            self.windows.append((w.get("kind"), w.get("name"), w.get("b")))
            if w.get("root"):
                self._walk(w["root"], wi, w.get("b") or [0, 0, 1 << 16, 1 << 16], 0, None)
        self.focus = self.tree.get("focus")
        self._cover()

    def _cover(self):
        """Marks what a finger cannot reach: under a dialog's window, or under something drawn
        later in the same window that takes touches over the element's center (a sheet, a modal
        scrim: Waze opens its search screen over the start screen that way)."""
        for i, e in enumerate(self.elements):
            e.covered = False
            x, y = e.center()
            for wj in range(e.window + 1, len(self.windows)):
                kind, _, b = self.windows[wj]
                if kind == "dialog" or (b and b[0] <= x < b[2] and b[1] <= y < b[3]):
                    e.covered = True
                    break
            if e.covered:
                continue
            for o in self.elements[i + 1:]:
                if o.window != e.window or "k" not in o.flags or self._under(e, o):
                    continue
                v = o.visible
                if v[0] <= x < v[2] and v[1] <= y < v[3] and _area(v) >= _area(e.visible) and not self._under(o, e):
                    e.covered = True
                    break

    @staticmethod
    def _under(e, a):
        """Whether a is e's ancestor."""
        p = e.parent
        while p is not None:
            if p is a:
                return True
            p = p.parent
        return False

    def _walk(self, n, wi, clip, depth, parent):
        b = n.get("b") or [0, 0, 0, 0]
        vis = intersect(b, clip)
        text, hint, desc = plain(n.get("t")), plain(n.get("h")), plain(n.get("d"))
        tag, nid = plain(n.get("tag")), plain(n.get("id"))
        flags = [f for f in ("k", "lk", "ed", "sc", "sel", "f", "dis") if n.get(f)]
        check = n.get("ch")
        named = text or hint or desc or tag
        e = None
        if (named or flags or check or n.get("dialog") or n.get("popup")) and vis and not n.get("hidden"):
            e = Element()
            e.ref, e.window, e.depth, e.parent = self._n, wi, depth, parent
            self._n += 1
            e.cls, e.id, e.text, e.hint, e.desc, e.tag = _cls(n.get("c")), nid, text, hint, desc, tag
            e.role, e.bounds, e.visible, e.flags, e.check = n.get("r"), b, vis, flags, check
            e.label = None
            self.elements.append(e)
        kids = n.get("n") or []
        for k in kids:
            self._walk(k, wi, vis or clip, depth + (1 if e else 0), e or parent)
        if e and not named:
            # a container one taps (a row, a card): named by the text inside it
            inner = [x.text or x.desc for x in self.elements if x.parent is e and (x.text or x.desc)]
            if inner:
                e.label = " / ".join(inner[:3])

    def find(self, query, clickable_first=True):
        """Elements whose text, description, hint, test tag or id is query (case ignored), else
        those containing it; the top window first, then the ones that can be tapped."""
        q = query.strip().casefold()
        if not q:
            return []
        exact, part = [], []
        for e in self.elements:
            names = [s.casefold() for s in e.names()] + ([e.label.casefold()] if e.label else [])
            if any(s == q for s in names):
                exact.append(e)
            elif any(q in s for s in names):
                part.append(e)
        got = exact or part

        def rank(e):
            return (e.covered, -e.window, 0 if ("k" in e.flags or "lk" in e.flags or not clickable_first) else 1)
        return sorted(got, key=rank)

    def by_ref(self, ref):
        for e in self.elements:
            if e.ref == ref:
                return e
        return None

    def tap_point(self, e):
        """Where to tap for e: its own center, or (for a label inside something tappable) the
        center of the tappable ancestor's visible part, which is what a finger would hit."""
        a = e
        while a is not None and "k" not in a.flags and "lk" not in a.flags:
            a = a.parent
        return (a or e).center()

    def signature(self):
        """What changes when the screen changes (texts, states, layout), for waiting until it settles."""
        return tuple((e.cls, e.text, e.desc, e.hint, tuple(e.flags), e.check, tuple(e.bounds)) for e in self.elements) + \
            (tuple(w[0:2] for w in self.windows),)

    def texts(self):
        return [s for e in self.elements for s in (e.text, e.desc, e.hint, e.label) if s]

    def render(self, covered=False):
        """The outline; elements a finger cannot reach (covered) only when asked for."""
        if not self.windows:
            return "(no app window: the app is starting, or runs headless in the Car interface)"
        out = []
        hidden = 0
        for wi, (kind, name, b) in enumerate(self.windows):
            out.append("window %s %s %s" % (kind, (name or "").rsplit(".", 1)[-1], _box(b)))
            for e in (x for x in self.elements if x.window == wi):
                if e.covered and not covered:
                    hidden += 1
                    continue
                out.append("  " * (e.depth + 1) + _line(e) + (" covered" if e.covered else ""))
        if hidden:
            out.append("(%d elements under the top layer left out: screen(all=true) lists them)" % hidden)
        if self.focus:
            f = self.focus
            out.append("focus: %s%s%s" % (_cls(f.get("c")), " id=" + f["id"] if f.get("id") else "", " (text field)" if f.get("ed") else ""))
        return "\n".join(out)


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _box(b):
    return "[%d,%d %dx%d]" % (b[0], b[1], b[2] - b[0], b[3] - b[1]) if b else "[?]"


def _line(e):
    parts = ["#%d" % e.ref, e.role or e.cls]
    if e.text:
        parts.append(repr(short(e.text)))
    if e.desc and e.desc != e.text and e.desc != e.tag:
        parts.append("desc=" + repr(short(e.desc)))
    if e.hint:
        parts.append("hint=" + repr(short(e.hint)))
    if e.label:
        parts.append("(" + short(e.label) + ")")
    if e.tag:
        parts.append("tag=" + e.tag)
    if e.id:
        parts.append("id=" + e.id)
    x, y = e.center()
    parts.append("@%d,%d" % (x, y))
    fl = list(e.flags)
    if e.check:
        fl.append("checked=" + str(e.check))
    if fl:
        parts.append(" ".join(fl))
    return " ".join(parts)


# ------------------------------------------------------------------ the car app template

CALLBACKS = {
    "onClickDelegate": "click",
    "onCheckedChangeDelegate": "checked",
    "onSelectedDelegate": "selected",
    "searchCallbackDelegate": "search",
    "panModeDelegate": "pan",
}
TEXT_KEYS = ("title", "text", "header", "message", "label", "contentDescription", "searchHint", "initialSearchText")


def car_text(v):
    """A CarText (a string, or {"$":"CarText","text":S}) as plain text."""
    if isinstance(v, str):
        return plain(v)
    if isinstance(v, dict) and isinstance(v.get("text"), str):
        return plain(v["text"])
    return None


def icon_name(d):
    ic = d.get("icon")
    if isinstance(ic, dict):
        inner = ic.get("icon") if isinstance(ic.get("icon"), dict) else ic
        r = inner.get("resName")
        if isinstance(r, str):
            return r
    return None


class CarElement:
    __slots__ = ("ref", "kind", "cb", "type", "label", "depth", "checked")


class CarScreen:
    """A car app template (the TemplateWrapper the host sends) as an outline; each element with a
    callback gets a ref."""

    def __init__(self, wrapper, toasts=(), alert=None):
        self.wrapper = wrapper or {}
        self.inner = self.wrapper.get("template") or {}
        self.elements = []
        self.lines = []
        self._n = 1
        self.toasts = list(toasts)
        self.alert = alert
        if self.inner:
            self._node(self.inner, 0)
        if alert:
            self.lines.append("alert:")
            self._node(alert, 1)

    def stack(self):
        return [i.get("templateId") for i in self.wrapper.get("templateInfosForScreenStack") or [] if isinstance(i, dict)]

    def _node(self, d, depth):
        typ = d.get("$")
        texts = []
        for k in TEXT_KEYS:
            if k in d:
                t = car_text(d[k])
                if t:
                    texts.append(t)
        for t in d.get("texts") or []:
            s = car_text(t)
            if s:
                texts.append(s)
        icon = icon_name(d)
        cbs = [(CALLBACKS[k], d[k]["$cb"]) for k in CALLBACKS if isinstance(d.get(k), dict) and isinstance(d[k].get("$cb"), int)]
        show = typ and typ not in ("CarText", "CarIcon", "CarColor", "CarIconSpan", "OnClickDelegateImpl") or cbs
        mark = len(self.lines)
        if show:
            parts = []
            for kind, cb in cbs:
                e = CarElement()
                e.ref, e.kind, e.cb, e.type, e.depth = self._n, kind, cb, typ, depth
                e.label = texts[0] if texts else (icon or typ)
                e.checked = d.get("isChecked") if kind == "checked" else None
                self._n += 1
                self.elements.append(e)
                parts.append("c%d" % e.ref + ("" if kind == "click" else "(" + kind + ")"))
            line = "  " * depth + " ".join(parts + [typ or "?"])
            if texts:
                line += " " + " | ".join(repr(short(t)) for t in texts[:4])
            if icon:
                line += " icon=" + icon
            if "isChecked" in d:
                line += " checked=" + str(bool(d["isChecked"])).lower()
            if d.get("isLoading"):
                line += " loading"
            self.lines.append(line)
            depth += 1
        for k, v in d.items():
            if k in TEXT_KEYS or k == "texts" or k in CALLBACKS or k == "icon" or k == "$":
                continue
            if isinstance(v, dict):
                self._node(v, depth)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, dict):
                        self._node(x, depth)
        if show and not cbs and not texts and not icon and len(self.lines) == mark + 1 and depth > 1:
            # a node with nothing to say and nothing under it (styles, metadata): left out
            self.lines.pop()

    def find(self, query):
        q = query.strip().casefold()
        exact = [e for e in self.elements if (e.label or "").casefold() == q]
        return exact or [e for e in self.elements if q in (e.label or "").casefold()]

    def by_ref(self, ref):
        for e in self.elements:
            if e.ref == ref:
                return e
        return None

    def render(self):
        if not self.inner:
            return "(no car app template: Phone interface, or the car session has not started)"
        head = "template %s, screen stack depth %d" % (self.inner.get("$"), len(self.stack()))
        out = [head] + self.lines
        for t in self.toasts[-3:]:
            out.append("toast: " + repr(t))
        return "\n".join(out)
