// teslalinux: Waze's own settings tree in Settings > Waze (docs/UPSTREAM-NOTES.md). The first
// page lives in the group. All other pages share a sheet, including choices and text editors.
// The app owns the values; paths, unlike the node objects, survive a new revision.
(function (global) {
  "use strict";

  const UI = global.TAHtml.SettingsUI;
  const { h, icon } = UI;
  const SETTLE_MS = 2500;
  // Waze downloads a voice or a car picture before it is the driver's; the host gives up after 60 s.
  const DOWNLOAD_MS = 75000;
  // Rows drawn at first and with every scroll to the end: Waze lists over a thousand passes.
  const PAGE_ROWS = 60;
  // Waze exposes its audio player as a page, a Voice and sound group and a map shortcut.
  const AUDIO_PLAYER = new Set(["music_controls", "media_control", "enable_audio_apps"]);
  const label = (s) => h("span", { dir: "auto" }, s);
  const cap = (car) => car.restrictions?.active && car.restrictions.maxItems > 0 ? car.restrictions.maxItems : Infinity;
  const options = (n) => n.options || (n.children || []).filter((x) => x.type === "CHOICE_OPTION");
  const selected = (n) => options(n).find((x) => x.selected)?.id;
  // The app also sends very long lists (including all languages) as inline choices.
  const longList = (n) => options(n).length > 8;
  const picker = (n) => n?.type === "SELECTOR" || (n?.type === "CHOICE" && longList(n));
  const isLink = (n) => n?.type === "CUSTOM" && n.kind === "LINK" && Boolean(n.url);
  // An activation or an action has no value of its own in the tree.
  const oneShot = (change) => Boolean(change.activate || change.action);
  function matches(n, change) {
    if (!n || !change || oneShot(change)) return false;
    if (change.option !== undefined) return selected(n) === change.option;
    return Object.keys(change).every((key) => n[key] === change[key]);
  }
  // "espanol" finds "Español", and "dan english" finds "English (UK) - Dan".
  const fold = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const words = (n) => [n.title, n.subtitle, ...options(n).map((x) => x.title)].join(" ");
  const terms = (text) => fold(text).split(/\s+/).filter(Boolean);
  const hit = (n, query) => {
    const text = fold(words(n));
    return query.every((w) => text.includes(w));
  };
  const images = (car, n) => options(n).map((x) => car.appIcon(x.icon));

  // Resolve the path through pages only (groups don't add a Back step). Search and the
  // renderer see the same lists, including the host's limit while driving.
  function indexTree(root, car) {
    const entries = new Map();
    const visit = (node, pages, names, disabled) => {
      const off = disabled || node.enabled === false;
      const children = node.type === "PAGE" || node.type === "GROUP"
        ? (node.children || []).filter((x) => !AUDIO_PLAYER.has(x.id) && !AUDIO_PLAYER.has(x.link?.split(".").pop()))
        : [];
      const rows = children.slice(0, cap(car));
      entries.set(node.path, { node, pages, names, off, rows, capped: children.length > rows.length });
      const next = node.type === "PAGE" ? [...pages, node.path] : pages;
      const titles = node !== root && node.title ? [...names, node.title] : names;
      for (const child of rows) visit(child, next, titles, off);
    };
    visit(root, [], ["Waze"], false);
    return entries;
  }

  class SettingsTree {
    static search(car) {
      const root = car.settingsTree?.root;
      if (!root || car.restrictions?.noKeyboard) return [];
      const hits = [];
      const entries = indexTree(root, car);
      const seen = new Set();
      for (const { node, names, pages, off } of entries.values()) {
        if (node === root || node.link || !node.title || off ||
            ["GROUP", "SEPARATOR", "SEARCH_BAR", "FREE_TEXT", "USER_IMAGE"].includes(node.type)) continue;
        // The page of all passes repeats the driver's own and the local ones.
        const pass = node.type === "TOGGLE" && pages.some((p) => p.split(".").pop() === "subscriptions");
        if (pass && seen.has(node.id)) continue;
        if (pass) seen.add(node.id);
        // Keep section headings searchable, but show only the pages a driver opens.
        const trail = ["Waze", ...pages.slice(1).map((p) => entries.get(p).node.title)];
        hits.push({ title: node.title, keys: words(node).toLowerCase() + " " + names.join(" "), path: node.path,
          trail: trail.join(" › "), icon: node.icon != null ? car.appIcon(node.icon) : null });
      }
      return hits;
    }

    constructor(car, o) {
      this.car = car;
      this.o = o;
      this.el = h("section", { class: "group waze-tree", "data-group": "wazeapp", "data-id": "waze.appsettings" });
      this.stack = [];
      this.pending = new Map();
      this.errors = new Map();
      this.done = new Set();
      this.watch();
    }

    watch() {
      this.el.classList.add("waze-tree");
      this.stop = this.car.watchSettingsTree((m) => this.receive(m));
      this.receive(this.car.settingsTree);
    }

    destroy() {
      this.close();
      this.stop?.();
      this.stop = null;
      this.legacy?.closeSheet();
      if (this.legacy) this.car.closeAppSettings();
      this.legacy = null;
      for (const p of this.pending.values()) this.clear(p);
      this.errors.clear();
    }

    // The car templates have no tree paths. Open their separate settings session only on
    // request, or automatically on versions without the tree.
    carSettings(manual) {
      this.close();
      this.el.classList.remove("waze-tree");
      this.root = null;
      this.entries = null;
      for (const p of this.pending.values()) this.clear(p);
      if (manual) {
        this.stop();
        this.stop = null;
      }
      this.legacy = new global.TLCarAppSettingsView(this.car, this.o);
      const group = this.legacy.element();
      if (manual) {
        group.querySelector("h2").textContent = "Car settings";
        this.el.replaceChildren(UI.button("Back to all settings", () => {
          this.destroy();
          this.watch();
        }, "btn--quiet", "chevron_left"), group);
        this.el.scrollIntoView({ block: "start" });
      } else {
        this.el.replaceChildren(group);
      }
    }

    receive(m) {
      if (m?.type === "settingsResult") {
        const p = [...this.pending.values()].find((x) => x.seq === m.seq);
        if (!p) return;
        if (!m.ok) this.fail(p, m.error || "Waze didn’t apply this change.");
        else {
          p.accepted = true;
          this.check(p);
        }
        this.draw();
        return;
      }
      const tree = this.car.settingsTree;
      if (!tree?.available || !tree.root) {
        if (this.legacy && tree && !tree.pending) return;
        for (const p of this.pending.values()) this.clear(p);
        this.close();
        this.root = null;
        this.entries = null;
        if (this.legacy) {
          this.legacy.closeSheet();
          this.car.closeAppSettings();
          this.legacy = null;
        }
        if (tree && !tree.pending) this.carSettings(false);
        else this.el.replaceChildren(h("div", { class: "waze-app-wait", role: "status" }, h("span", { class: "spin" }), "Opening Waze’s settings…"));
        return;
      }
      if (this.legacy) {
        this.legacy.closeSheet();
        this.car.closeAppSettings();
        this.legacy = null;
      }
      this.entries = indexTree(tree.root, this.car);
      // A late revision can still confirm a value after the timeout, or bring a list that
      // could not be loaded.
      for (const [path, error] of this.errors) {
        const n = this.entries.get(path)?.node;
        if (matches(n, error.change) || (error.listed && options(n || {}).length > error.listed)) this.errors.delete(path);
      }
      // The app reports an error in one tree only.
      if (this.seen !== tree) {
        this.seen = tree;
        for (const [path, { node }] of this.entries) {
          if (!node.error) continue;
          const p = this.pending.get(path);
          if (p) this.fail(p, node.error);
          else this.errors.set(path, { message: node.error, listed: options(node).length });
        }
      }
      if (!this.root || this.root.path !== tree.root.path) {
        this.close();
        this.el.classList.add("waze-tree");
        this.root = this.frame(tree.root.path);
        const carSettings = UI.row({ title: "Car settings", detail: "Open Waze’s Android Auto settings.", control: UI.tapValue("", () => this.carSettings(true)) });
        carSettings.querySelector("button").setAttribute("aria-label", "Car settings");
        this.el.replaceChildren(h("h2", { class: "group-title" }, "Waze's settings"), this.root.box, carSettings);
      }
      const gone = this.stack.findIndex((f) => !this.entries.has(f.path) || !this.entries.has(f.from));
      if (gone >= 0) this.stack.splice(gone);
      if (this.login && global.TLCarAppLogin.blocked(this.car)) this.endLogin();
      if (this.asking?.path && this.entries.get(this.asking.path)?.off !== false) this.asking.finish(false);
      for (const p of this.pending.values()) this.check(p);
      this.draw();
      if (this.target) this.reveal(this.target);
    }

    // An acknowledgement and the matching value may arrive in either order. An activation
    // has no value, so its result alone settles it. Unrelated revisions never settle a write.
    change(n, change) {
      if (this.pending.has(n.path) || this.entries?.get(n.path)?.off !== false) return;
      if (n.type === "EDIT_TEXT" && this.car.restrictions?.noKeyboard) return;
      const p = { path: n.path, change, rev: this.car.settingsTree.rev, seq: this.car.changeSetting(n.path, change) };
      this.errors.delete(p.path);
      this.pending.set(p.path, p);
      p.wait = setTimeout(() => {
        p.slow = true;
        this.draw();
      }, 350);
      this.settle(p, SETTLE_MS);
      this.draw();
    }

    settle(p, ms) {
      clearTimeout(p.timeout);
      p.timeout = setTimeout(() => {
        this.fail(p, "Waze hasn’t confirmed this change.");
        this.draw();
        if (this.car.settingsTree?.available) this.car.requestSettingsTree();
      }, ms);
    }

    check(p) {
      const n = this.entries?.get(p.path)?.node;
      const c = p.change;
      if (!p.accepted) return;
      if (!oneShot(c)) {
        if (this.car.settingsTree.rev <= p.rev) return;
        // A voice or a car picture: chosen, but not the app's until it is downloaded. When the
        // app gives up it sends the tree with the old one still selected.
        if (n?.loading) {
          if (!p.loading) this.settle(p, DOWNLOAD_MS);
          p.loading = true;
          return;
        }
        if (!matches(n, c)) {
          if (p.loading && n) this.fail(p, "Waze couldn’t download this. Check the connection and try again.");
          return;
        }
      }
      this.clear(p);
      if (c.activate) {
        this.done.add(p.path);
        setTimeout(() => {
          this.done.delete(p.path);
          this.draw();
        }, 3000);
      }
      if (this.stack.at(-1)?.path === p.path && (picker(n) || n?.type === "EDIT_TEXT")) this.back();
    }

    clear(p) {
      clearTimeout(p.wait);
      clearTimeout(p.timeout);
      this.pending.delete(p.path);
    }

    fail(p, message) {
      this.clear(p);
      this.errors.set(p.path, { message, change: p.change });
    }

    feedback(row, n) {
      const error = this.errors.get(n.path);
      const status = UI.status(row);
      const off = this.entries.get(n.path)?.off || (n.type === "EDIT_TEXT" && this.car.restrictions?.noKeyboard);
      const p = this.pending.get(n.path);
      if (p?.loading || (!p && n.loading && options(n).length > 1)) status.pending("Downloading…");
      else if (p?.slow) status.pending();
      else if (error) status.err(error.message, off || !error.change ? null : () => this.change(n, error.change));
      else if (this.done.has(n.path)) status.ok("Done", true);
      else status.clear();
    }

    frame(path, from) {
      return { path, from, box: h("div", { class: "group-body" }), scroll: 0, limit: PAGE_ROWS };
    }

    // The app's own question before a change that takes something away. It covers the sheet (or
    // the settings page, for a row outside it) and leaves the row as it was unless confirmed.
    ask(q, path) {
      this.asking?.finish(false);
      const host = this.sheet?.sheet || this.el.closest("#page-settings");
      const from = document.activeElement;
      const behind = Array.from(host.children).filter((el) => !el.inert);
      return new Promise((resolve) => {
        const finish = (yes) => {
          if (this.asking?.finish !== finish) return;
          this.asking = null;
          document.removeEventListener("keydown", key, true);
          el.remove();
          for (const x of behind) x.inert = false;
          resolve(yes);
          // a switch is disabled until its answer is in
          setTimeout(() => { if (from?.isConnected && !this.asking) from.focus({ preventScroll: true }); });
        };
        const key = (e) => {
          if (e.key !== "Escape") return;
          e.stopImmediatePropagation();
          finish(false);
        };
        const cancel = UI.button(q.cancel || "Cancel", () => finish(false));
        // A double tap on the row must not answer the question that opens under the finger.
        const asked = performance.now();
        const confirm = UI.button(q.confirm, () => { if (performance.now() - asked > 500) finish(true); }, "btn--danger");
        const el = h("div", { class: "tree-ask", onclick: (e) => { if (e.target === el && performance.now() - asked > 500) finish(false); } },
          h("div", { class: "tree-ask-box", role: "alertdialog", "aria-modal": "true", "aria-label": q.title,
            "aria-describedby": q.message ? "waze-tree-ask" : null },
            h("h3", { dir: "auto" }, q.title),
            q.message ? h("p", { id: "waze-tree-ask", dir: "auto" }, q.message) : null,
            h("div", { class: "tree-ask-foot" }, cancel, confirm)));
        this.asking = { finish, path };
        for (const x of behind) x.inert = true;
        document.addEventListener("keydown", key, true);
        host.append(el);
        cancel.focus({ preventScroll: true });
      });
    }

    // Each frame keeps its filter and scroll position. Links return to the row followed,
    // even when their destination is in a different branch.
    open(n) {
      let dest = n;
      const seen = new Set();
      while (dest.link) {
        if (seen.has(dest.path)) return;
        seen.add(dest.path);
        const entry = this.entries.get(dest.link);
        if (!entry || entry.off) return;
        dest = entry.node;
      }
      if (dest.path === this.root.path || this.stack.some((f) => f.path === dest.path)) return;
      this.stack.push(this.frame(dest.path, n.path));
      this.draw();
    }

    back() {
      if (this.asking) return this.asking.finish(false);
      if (this.login) return this.login.back();
      const last = this.stack.pop();
      this.draw();
      this.focusRow(this.stack.at(-1) || this.root, last.from);
    }

    close() {
      this.asking?.finish(false);
      this.endLogin();
      this.stack = [];
      if (!this.sheet) return;
      const p = this.sheet;
      this.sheet = null;
      this.current = null;
      if (this.background) this.background.inert = false;
      this.background = null;
      global.visualViewport?.removeEventListener("resize", this.resize);
      global.visualViewport?.removeEventListener("scroll", this.resize);
      if (p.sheet.isConnected) p.finish(null);
    }

    // Login has its own Back stack in the app. Keep it above our pages even if signing in
    // replaces or removes the original login row in the next settings tree.
    startLogin(n) {
      if (this.login || global.TLCarAppLogin.blocked(this.car)) return;
      this.login = new global.TLCarAppLogin(this.car, () => {
        this.endLogin();
        this.draw();
        this.focusRow(this.stack.at(-1) || this.root, n.path);
      }, (q) => this.ask(q));
      this.draw();
      // Starting a "switch" logs out at once. For a driver who is logged in, "login" only shows
      // the account; logging out and switching are asked about there.
      this.login.start("login");
    }

    endLogin() {
      if (this.login) this.asking?.finish(false);
      this.login?.destroy();
      this.login = null;
    }

    focusRow(frame, path, highlight) {
      const el = Array.from(frame.box.querySelectorAll("[data-path]")).find((r) => r.dataset.path === path);
      if (!el) return;
      el.querySelector("button, input")?.focus({ preventScroll: true });
      if (highlight) {
        el.scrollIntoView({ block: "center" });
        el.classList.add("flash");
      }
    }

    reveal(path) {
      this.target = path;
      if (!this.entries) return;
      this.target = null;
      const entry = this.entries.get(path);
      if (!entry) return;
      this.asking?.finish(false);
      this.endLogin();
      this.stack = entry.pages.slice(1).map((p) => this.frame(p, p));
      if (this.root.input) this.root.input.value = "";
      (this.stack.at(-1) || this.root).until = path;
      this.draw();
      this.focusRow(this.stack.at(-1) || this.root, path, true);
    }

    makeSheet() {
      const p = this.sheet = UI.openSheet({ title: "Waze", body: [] });
      p.sheet.classList.add("waze-app-sheet", "waze-tree");
      p.sheet.tabIndex = -1;
      this.background = this.el.closest(".st-app:not([inert])");
      if (this.background) this.background.inert = true;
      const head = p.sheet.querySelector(".sheet-head");
      const back = UI.button("Back", () => this.back(), "btn--quiet", "chevron_left");
      back.querySelector(".icon").classList.add("flip");
      head.prepend(back);
      this.heading = head.querySelector("h2");
      this.body = p.sheet.querySelector(".sheet-body");
      this.resize = () => {
        const v = global.visualViewport;
        if (v && this.sheet) {
          p.sheet.style.setProperty("--tree-top", v.offsetTop + "px");
          p.sheet.style.setProperty("--tree-height", v.height + "px");
          // The car keyboard can leave less than half of the sheet visible.
          const input = document.activeElement;
          if (input?.matches(".field input") && this.body.contains(input)) {
            input.scrollIntoView({ block: "nearest" });
          }
        }
      };
      this.resize();
      global.visualViewport?.addEventListener("resize", this.resize);
      global.visualViewport?.addEventListener("scroll", this.resize);
      p.then(() => {
        if (this.sheet !== p) return;
        const from = this.stack[0]?.from;
        this.close();
        if (from) this.focusRow(this.root, from);
      });
    }

    draw() {
      if (!this.root || !this.entries || this.legacy) return;
      this.page(this.root);
      const f = this.login || this.stack.at(-1);
      if (!f) return this.close();
      if (!this.sheet) this.makeSheet();
      if (this.login) {
        if (this.current !== f) {
          if (this.current) this.current.scroll = this.body.scrollTop;
          this.current = f;
          this.body.replaceChildren(f.box);
          this.sheet.sheet.append(f.foot);
          this.body.scrollTop = 0;
          this.heading.replaceChildren(h("small", null, "Waze"), label("Account and login"));
          this.sheet.sheet.setAttribute("aria-label", "Waze account and login");
          this.sheet.sheet.focus({ preventScroll: true });
        }
        return;
      }
      const n = this.entries.get(f.path).node;
      const title = (isLink(n) && n.pageTitle) || n.title;
      const changed = this.current !== f;
      if (changed) {
        if (this.current) this.current.scroll = this.body.scrollTop;
        this.current = f;
        this.body.replaceChildren(f.box);
        this.sheet.sheet.querySelector(".sheet-foot")?.remove();
      }
      const trail = [this.root, ...this.stack.slice(0, -1)].slice(-2).map((x) => this.entries.get(x.path).node.title).filter(Boolean);
      const parent = h("small", { dir: "auto" }, trail.length > 1 ? h("span", null, trail[0] + " › ") : null, trail.at(-1));
      this.heading.replaceChildren(parent, label(title));
      this.sheet.sheet.setAttribute("aria-label", title || "Waze");
      const scroll = changed ? f.scroll : this.body.scrollTop;
      if (n.type === "EDIT_TEXT") this.editor(f, n);
      else if (picker(n)) this.selector(f, n);
      else if (isLink(n)) this.link(f, n);
      else this.page(f);
      this.body.scrollTop = scroll;
      if (changed) {
        if (n.type === "EDIT_TEXT") f.input.focus();
        else {
          this.sheet.sheet.focus({ preventScroll: true });
          if (picker(n)) f.box.querySelector('[aria-checked="true"]')?.scrollIntoView({ block: "center" });
        }
      }
    }

    // Keep unaffected rows mounted. In particular a new tree must not dismiss the keyboard,
    // interrupt a drag or put a horizontally scrolled list of vehicles back at the start.
    sync(box, rows) {
      const keep = new Set(rows);
      for (const el of Array.from(box.children)) if (!keep.has(el)) el.remove();
      rows.forEach((el, i) => {
        if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
      });
    }

    filter(f, n, update) {
      if (!f.input) {
        f.input = h("input", { type: "search", class: "settings-field-input", autocomplete: "off", spellcheck: "false", dir: "auto" });
        f.input.addEventListener("input", update);
        f.filter = h("div", { class: "pick-filter waze-app-search" }, f.input);
      }
      f.input.disabled = Boolean(this.car.restrictions?.noKeyboard);
      if (f.input.disabled) f.input.value = "";
      f.input.placeholder = f.input.disabled ? "Search while parked" : n.hint || n.title || "Filter";
      f.input.setAttribute("aria-label", f.input.placeholder);
      return f.filter;
    }

    page(f) {
      const entry = this.entries.get(f.path);
      const findSearch = (group) => {
        for (const n of group.rows) {
          if (n.type === "SEARCH_BAR") return n;
          const nested = n.type === "GROUP" && findSearch(this.entries.get(n.path));
          if (nested) return nested;
        }
      };
      const search = findSearch(entry);
      const rows = search ? [this.filter(f, search, () => {
        f.limit = PAGE_ROWS;
        this.page(f);
      })] : [];
      const q = search ? terms(f.input.value) : [];
      const old = new Map(Array.from(f.box.children, (el) => [el.dataset.path, el]));
      let more = false;
      let count = 0;
      const add = (group) => {
        const gutter = group.rows.some((r) => r.icon != null);
        for (const n of group.rows) {
          if (more) return;
          if (n.type === "SEARCH_BAR") continue;
          const item = this.entries.get(n.path);
          if (n.type === "GROUP") {
            const at = rows.length;
            add(item);
            if (n.title && rows.length > at) rows.splice(at, 0, h("h3", { class: "waze-app-sub", dir: "auto" }, n.title));
            continue;
          }
          if (q.length && !hit(n, q)) continue;
          if (count >= f.limit && !f.until) {
            more = true;
            return;
          }
          count++;
          if (n.path === f.until) {
            f.until = null;
            f.limit = Math.max(f.limit, count + PAGE_ROWS / 2);
          }
          const prev = old.get(n.path);
          const off = group.off || n.enabled === false || item.off || (n.link && this.entries.get(n.link)?.off !== false);
          const p = this.pending.get(n.path);
          // A change six pages down doesn't replace that page's ancestor buttons.
          const data = n.type === "PAGE" ? [n.title, n.subtitle, n.icon, n.link, n.value, n.login, n.flow] : n;
          const key = JSON.stringify([data, gutter, off, this.car.restrictions, p?.seq, p?.slow, p?.loading, this.errors.get(n.path), this.done.has(n.path),
            this.car.appIcon(n.icon), images(this.car, n)]);
          if (prev && prev.treeKey === key) {
            rows.push(prev);
            continue;
          }
          const el = this.row(n, gutter, off, p);
          el.treeKey = key;
          el.dataset.path = n.path;
          if (prev) {
            const cards = n.type === "CARD_SELECTOR" && prev.querySelector(".tree-cards");
            if (cards) el.cardScroll = cards.scrollLeft;
          }
          rows.push(el);
        }
        if (group.capped) rows.push(this.parked());
      };
      add(entry);
      f.until = null;
      if (entry.node.loading) rows.push(this.wait());
      else if (q.length && rows.length === 1) rows.push(h("p", { class: "results-empty" }, "No matches."));
      if (more) rows.push(this.end(f));
      const focus = document.activeElement;
      const active = f.box.contains(focus) && focus.closest("[data-path]");
      this.sync(f.box, rows);
      for (const el of rows) {
        if (el.cardScroll != null) {
          el.querySelector(".tree-cards").scrollLeft = el.cardScroll;
          delete el.cardScroll;
        }
      }
      if (active && !focus.isConnected) {
        if (rows.includes(active) || rows.some((el) => el.dataset.path === active.dataset.path)) this.focusRow(f, active.dataset.path);
        else this.sheet?.sheet.focus({ preventScroll: true }); // the row went, such as a place removed
      }
    }

    wait() {
      return h("div", { class: "waze-app-wait", role: "status" }, h("span", { class: "spin" }), "Loading…");
    }

    // The end of the rows drawn so far: more are drawn before the driver scrolls to it.
    end(f) {
      if (!f.end) {
        f.end = h("div", { class: "tree-end", "aria-hidden": "true" });
        const watch = new IntersectionObserver((seen) => {
          if (!seen.at(-1).isIntersecting || !f.end.isConnected) return;
          f.limit += PAGE_ROWS;
          this.page(f);
          // Only a change is reported: a fast fling can reach the new end before it was seen to
          // move away. Observing it again always reports where it is.
          watch.unobserve(f.end);
          watch.observe(f.end);
        }, { root: f === this.root ? null : this.body, rootMargin: "900px 0px" });
        watch.observe(f.end);
      }
      return f.end;
    }

    parked() {
      return h("p", { class: "group-note" }, "Waze shows the rest while the car is parked.");
    }

    // The phone settings drawables already have their final colours, even for monochrome icons.
    picture(n, gutter) {
      const src = n.icon != null && this.car.appIcon(n.icon);
      const cls = "waze-app-icon" + (n.type === "USER_IMAGE" ? " tree-avatar" : "");
      if (src) return h("img", { class: cls, src, alt: "" });
      return gutter ? h("span", { class: cls, "aria-hidden": "true" }) : null;
    }

    row(n, gutter, off, p) {
      if (n.type === "FREE_TEXT") return h("p", { class: "waze-app-message", dir: "auto" }, n.title);
      if (n.type === "SEPARATOR") return h("div", { class: "tree-separator", role: "separator" });
      const c = p?.change || {};
      const blocked = n.login ? global.TLCarAppLogin.blocked(this.car) : this.car.restrictions?.noKeyboard && n.type === "EDIT_TEXT";
      const disabled = off || Boolean(p) || blocked;
      let detail = n.subtitle;
      let control;
      let stack = false;
      const tap = (value, fn) => {
        const button = UI.tapValue(value || "", fn);
        button.setAttribute("aria-label", [n.title, value].filter(Boolean).join(", "));
        button.firstElementChild.dir = "auto";
        button.disabled = disabled;
        return button;
      };
      if (n.login) {
        if (blocked) detail = "Account changes are available while parked.";
        control = tap("", () => this.startLogin(n));
      } else switch (picker(n) ? "SELECTOR" : n.type) {
        case "PAGE":
        case "SELECTOR":
        case "EDIT_TEXT": {
          const value = n.type === "EDIT_TEXT" ? n.text || (n.hint === n.title ? "" : n.hint)
            : n.type === "CHOICE" ? options(n).find((x) => x.selected)?.title : n.value;
          if (blocked) detail = "Edit while parked.";
          const long = value && value.length > 18;
          if (long && detail !== value) detail = [value, detail].filter(Boolean).join("\n");
          control = tap(long ? "" : value, () => this.open(n));
          break;
        }
        case "TOGGLE":
          control = UI.toggle(c.checked ?? n.checked, async (checked) => {
            if (!checked && n.confirmOff) {
              control.querySelector("input").checked = true; // still on while the question is open
              if (!(await this.ask(n.confirmOff, n.path))) return;
            }
            this.change(n, { checked });
          }, n.title);
          control.querySelector("input").disabled = disabled;
          break;
        case "SLIDER":
          stack = true;
          control = UI.slider({ ...n, value: c.value ?? n.value, label: n.title, onChange: (value) => this.change(n, { value }) });
          control.input.disabled = disabled;
          break;
        case "CHOICE":
        case "CARD_SELECTOR":
          stack = true;
          control = this.choices(n, disabled);
          break;
        case "USER_IMAGE":
          break;
        default:
          if (n.phoneOnly) control = UI.value("Phone mode only");
          else if (isLink(n)) control = tap("", () => this.open(n));
          else if (n.activatable && n.confirm) {
            control = UI.button(n.confirm.confirm, async () => {
              if (await this.ask(n.confirm, n.path)) this.change(n, { activate: true });
            });
            control.setAttribute("aria-label", n.title);
            control.disabled = disabled;
          } else if (n.activatable) control = tap("", () => this.change(n, { activate: true }));
          else if (n.kind !== "PLACE" && !detail) detail = "Unavailable in the Car interface.";
      }
      // What else can be done to the node, in the app's words (a recent place: Remove).
      if (n.actions?.length) {
        const actions = n.actions.map((a) => {
          const b = UI.button(a.title, async () => {
            if (!a.confirm || await this.ask(a.confirm, n.path)) this.change(n, { action: a.id });
          }, "btn--quiet");
          b.setAttribute("aria-label", a.title + ", " + n.title);
          b.disabled = disabled;
          return b;
        });
        control = h("div", { class: "tree-actions" }, control, actions);
      }
      const image = this.picture(n, gutter);
      const el = UI.row({ title: [image, label(n.title)], control, stack, dim: off, detail: detail ? label(detail) : null });
      el.classList.add("waze-app-row");
      if (image) el.classList.add("tree-picture");
      this.feedback(el, n);
      return el;
    }

    choices(n, disabled, q = []) {
      const all = options(n);
      // A long list of pictures (Waze's car icons) is chosen by eye: tiles, not rows.
      const grid = picker(n) && longList(n) && all.every((x) => x.icon != null);
      const cards = grid || n.type === "CARD_SELECTOR";
      const list = all.slice(0, cap(this.car)).filter((x) => hit(x, q));
      const waiting = this.pending.get(n.path)?.slow;
      const current = this.pending.get(n.path)?.change.option ?? selected(n);
      const choose = (x) => {
        if (x.id === current) {
          if (picker(n)) this.back();
        } else this.change(n, { option: x.id });
      };
      if (n.type === "CHOICE" && list.length === all.length && list.length >= 2 && list.length <= 3 &&
          list.every((x) => !x.subtitle && x.icon == null && x.title?.length <= 12)) {
        return UI.segmented(list.map((x) => ({ value: x.id, label: x.title, disabled: disabled || x.enabled === false })),
          current, (option) => this.change(n, { option }), { label: n.title });
      }
      const box = h("div", { class: grid ? "tree-grid" : cards ? "tree-cards" : "waze-app-list", role: "radiogroup", "aria-label": n.title });
      const gutter = all.some((x) => x.icon != null);
      for (const x of list) {
        const on = x.id === current;
        const mark = on && waiting ? h("span", { class: "spin tick" }) : null;
        const b = h("button", { type: "button", class: cards ? "tile" : "pick", role: "radio", "aria-checked": String(on),
          disabled: disabled || x.enabled === false, onclick: () => choose(x) }, this.picture(x, gutter));
        if (cards) b.append(h("span", { class: "tile-name" }, label(x.title), mark || icon("check_circle", "tick")));
        else b.append(h("span", { class: "waze-app-pick-text" }, label(x.title),
          x.subtitle ? h("small", { dir: "auto" }, x.subtitle) : null), mark || icon(on ? "check" : ""));
        box.append(b);
      }
      if (!list.length && q.length) box.append(h("p", { class: "results-empty" }, "No matches."));
      if (n.loading && all.length < 2) box.append(this.wait());
      if (all.length > cap(this.car)) box.append(this.parked());
      return box;
    }

    selector(f, n) {
      const rows = [];
      if (longList(n)) rows.push(this.filter(f, { title: "Filter" }, () => {
        this.body.scrollTop = 0;
        this.draw();
      }));
      const q = rows.length ? terms(f.input.value) : [];
      const p = this.pending.get(n.path);
      const off = this.entries.get(n.path).off || Boolean(p) || (n.loading && options(n).length > 1);
      const key = JSON.stringify([n, q, off, cap(this.car), p?.seq, p?.slow, images(this.car, n)]);
      if (key !== f.choiceKey) {
        f.choiceKey = key;
        rows.push(h("div", { class: "row-status", "aria-live": "polite" }), this.choices(n, off, q));
        this.sync(f.box, rows);
      }
      this.feedback(f.box, n);
    }

    // The car's browser has the map to keep on screen, and Waze's pages are made for a phone: the
    // address goes there by its camera.
    link(f, n) {
      const key = JSON.stringify([n.url, n.text]);
      if (f.linkKey === key) return;
      f.linkKey = key;
      const code = h("div", { class: "phone-link-qr", role: "img", "aria-label": "QR code of " + n.url }, h("span", { class: "spin" }));
      const lead = h("p", { class: "tree-link-lead" }, "Point your phone’s camera at the code to open this page there.");
      f.box.replaceChildren(h("div", { class: "tree-link" }, code, lead,
        n.text ? h("p", { class: "tree-link-text", dir: "auto" }, n.text)
          : h("p", { class: "tree-link-url", dir: "ltr" }, n.url.replace(/^https?:\/\/(www\.)?/, ""))));
      Promise.resolve().then(() => this.o.qr(n.url)).then((r) => r?.qr, () => null).then((svg) => {
        if (svg) code.innerHTML = svg;
        else {
          code.remove();
          lead.textContent = "Open this address on your phone.";
        }
      });
    }

    editor(f, n) {
      const off = this.entries.get(n.path).off || this.car.restrictions?.noKeyboard;
      const pending = this.pending.has(n.path);
      if (!f.input) {
        f.box.classList.add("field");
        f.input = h("input", { class: "settings-field-input", type: "text", dir: "auto", autocomplete: "off",
          spellcheck: "false", autocorrect: "off", autocapitalize: "off", "aria-label": n.title });
        f.input.value = n.text || "";
        const save = () => {
          if (!f.save.disabled && f.input.reportValidity()) this.change(n, { text: f.input.value });
        };
        f.input.addEventListener("keydown", (e) => {
          if (e.key === "Enter" && !e.isComposing) save();
        });
        f.help = h("div", { class: "field-help", dir: "auto" });
        f.save = UI.button("Save", save, "btn--primary");
        f.box.append(f.input, f.help, h("div", { class: "row-status", "aria-live": "polite" }));
        f.cancel = UI.button("Cancel", () => this.back());
        this.sheet.sheet.append(h("div", { class: "sheet-foot" }, f.cancel, f.save));
      }
      if (n.maxLength > 0) f.input.maxLength = n.maxLength;
      else f.input.removeAttribute("maxlength");
      f.input.placeholder = n.hint || "";
      f.input.disabled = Boolean(off);
      f.input.readOnly = pending;
      f.cancel.disabled = pending;
      f.save.disabled = Boolean(off || pending);
      f.help.textContent = off ? "Edit while parked." : n.subtitle || "";
      this.feedback(f.box, n);
    }
  }

  global.TLCarAppSettingsTree = SettingsTree;
})(window);
