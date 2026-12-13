// teslalinux: "What's new", shown once per Teslalinux release on the car page after the device runs
// it (the release from the dist's MANIFEST, GET /api/status system.teslalinux.release). A few slides
// with screenshots of the release's main changes; the browser remembers the newest release whose
// slides it showed (localStorage), so each browser sees them once. A device that skipped a release
// still gets the slides of the newest one at or below its own. Never while the car moves: not in
// Drive or Reverse (the car's own link, GET /api/carLink), not while the car interface's driving
// restrictions apply, not while the browser's position moves faster than walking. It waits until
// parked, and steps aside (to come back later) when the car starts moving with it open.
// `?whatsnew` in the page's address shows it now, whatever the release (to preview the slides).
(function (global) {
  "use strict";

  const doc = global.document;
  const KEY = "teslalinux.whatsNew.seen";
  const MOVING_MPS = 2.5; // about 9 km/h
  const WAIT_MS = 15000;
  const WATCH_MS = 3000;

  // The newest release's slides. A release without new slides leaves this as it is: its devices
  // show these to a browser that has not seen them yet, and nothing to one that has.
  const RELEASE = {
    version: "1.0.0",
    title: "What's new in 1.0",
    slides: [
      {
        img: "whatsnew/1.0.0/graphite-day.webp",
        title: "Graphite",
        text: "Calm panels. More road.",
        where: "Settings > Appearance > Panel style",
      },
      {
        img: "whatsnew/1.0.0/graphite-night.webp",
        title: "Day and night",
        text: "Pale grey by day, charcoal at night.",
        where: "Settings > Appearance > Map colours",
      },
      {
        img: "whatsnew/1.0.0/suggestions.webp",
        title: "Home in one tap",
        text: "Saved places wait under Navigate.",
        where: "Car interface",
      },
      {
        img: "whatsnew/1.0.0/in-car-settings.webp",
        title: "In-car settings",
        text: "Big buttons, one screen.",
        where: "Settings > Appearance > Settings appearance",
      },
      {
        img: "whatsnew/1.0.0/phone.webp",
        portrait: true,
        title: "On your phone",
        text: "Scan the code. Same settings.",
        where: "Settings > Connections > Your phone",
      },
      {
        title: "Faster",
        text: "Less waiting, more driving.",
        list: [
          ["system_update", "Updates in a second", "Most are about 2 MB, with no reboot."],
          ["download_done", "Waze updates in seconds", "Prepared while Waze keeps running."],
          ["speed", "Quicker starts", "Waze and its sound are ready sooner."],
          ["navigation", "Waze 5.29", "Works with the newest Waze."],
        ],
      },
    ],
  };

  function el(tag, cls, text) {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function api(path) {
    return global.fetch("/api/" + path, { cache: "no-store", credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null);
  }

  /** "1.0.0" against "0.9.6": below 0, 0 or above 0; a missing part counts as 0 */
  function compare(a, b) {
    const pa = String(a).replace(/^v/, "").split(/[.-]/).map((x) => parseInt(x, 10) || 0);
    const pb = String(b).replace(/^v/, "").split(/[.-]/).map((x) => parseInt(x, 10) || 0);
    for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
      const d = (pa[i] || 0) - (pb[i] || 0);
      if (d) return d;
    }
    return 0;
  }

  function seen() {
    try {
      return global.localStorage.getItem(KEY) || "";
    } catch (_e) {
      return "";
    }
  }

  function remember(version) {
    try {
      global.localStorage.setItem(KEY, version);
    } catch (_e) {
      // private window: shown again next time
    }
  }

  class WhatsNew {
    constructor(release) {
      this.release = release;
      this.root = null;
      this.index = 0;
      this.speed = 0;
      this.speedAt = 0;
      this.geoWatch = null;
      this.timer = null;
    }

    async start() {
      const forced = /[?&]whatsnew\b/.test(global.location.search);
      if (!forced) {
        if (seen() && compare(seen(), this.release.version) >= 0) return;
        const st = await api("status");
        const t = st && st.system && st.system.teslalinux;
        const installed = t && typeof t.release === "string" ? t.release : "";
        // a build that is not a release, or a release older than the slides: nothing to show
        if (!installed || compare(installed, this.release.version) < 0) return;
      }
      this.watchSpeed();
      this.waitUntilParked();
    }

    /** the browser's own speed (the car's GPS through the car's browser), while the slides wait or show */
    watchSpeed() {
      const geo = global.navigator && global.navigator.geolocation;
      if (!geo || this.geoWatch !== null) return;
      try {
        this.geoWatch = geo.watchPosition((p) => {
          this.speed = p.coords && typeof p.coords.speed === "number" ? p.coords.speed : 0;
          this.speedAt = Date.now();
        }, () => {}, { enableHighAccuracy: true, maximumAge: 5000 });
      } catch (_e) {
        this.geoWatch = null;
      }
    }

    stopWatchingSpeed() {
      if (this.geoWatch !== null) global.navigator.geolocation.clearWatch(this.geoWatch);
      this.geoWatch = null;
    }

    async moving() {
      if (this.speedAt && Date.now() - this.speedAt < 30000 && this.speed > MOVING_MPS) return true;
      const car = global.TLCarApp;
      if (car && car.mode === "car" && car.restrictions && car.restrictions.active) return true;
      const link = await api("carLink");
      const gear = link && link.car && link.car.link === "connected" && link.car.drive ? link.car.drive.gear : "";
      return gear === "D" || gear === "R";
    }

    async waitUntilParked() {
      this.timer = null;
      if (doc.hidden || (await this.moving())) {
        this.timer = global.setTimeout(() => this.waitUntilParked(), WAIT_MS);
        return;
      }
      await this.preload();
      this.show();
    }

    /** the screenshots load before the slides open, so no slide shows an empty frame */
    preload() {
      const imgs = this.release.slides.filter((s) => s.img).map((s) => new Promise((done) => {
        const i = new Image();
        i.onload = i.onerror = done;
        i.src = s.img;
      }));
      return Promise.race([Promise.all(imgs), new Promise((done) => global.setTimeout(done, 8000))]);
    }

    /** night as the In-car settings choose it: their own Day or Night, else the car page's (the car
        interface's day and night), else the system's */
    night() {
      let mode = "";
      try {
        mode = global.localStorage.getItem("teslalinux.settingsDayNight") || "";
      } catch (_e) {
        mode = "";
      }
      if (mode === "day" || mode === "night") return mode === "night";
      const car = global.TLCarApp;
      if (car && car.mode === "car" && typeof car.isNight === "function") return car.isNight();
      return Boolean(global.matchMedia && global.matchMedia("(prefers-color-scheme: dark)").matches);
    }

    show() {
      if (this.root) return;
      const root = el("div", "tl-whatsnew" + (this.night() ? " night" : ""));
      root.setAttribute("role", "dialog");
      root.setAttribute("aria-modal", "true");
      root.setAttribute("aria-label", this.release.title);
      const card = el("div", "tl-wn-card");
      const close = el("button", "tl-wn-close material-symbols-rounded", "close");
      close.type = "button";
      close.setAttribute("aria-label", "Close");
      close.addEventListener("click", () => this.finish());
      this.stage = el("div", "tl-wn-stage");
      this.stage.append(...this.release.slides.map((s) => this.slide(s)));
      const foot = el("div", "tl-wn-foot");
      this.dots = el("div", "tl-wn-dots");
      this.release.slides.forEach((_s, i) => {
        const d = el("button", "tl-wn-dot");
        d.type = "button";
        d.setAttribute("aria-label", "Slide " + (i + 1));
        d.addEventListener("click", () => this.go(i));
        this.dots.append(d);
      });
      this.back = el("button", "tl-wn-btn", "Back");
      this.back.type = "button";
      this.back.addEventListener("click", () => this.go(this.index - 1));
      this.next = el("button", "tl-wn-btn primary", "Next");
      this.next.type = "button";
      this.next.addEventListener("click", () => (this.index < this.release.slides.length - 1 ? this.go(this.index + 1) : this.finish()));
      const buttons = el("div", "tl-wn-buttons");
      buttons.append(this.back, this.next);
      foot.append(this.dots, buttons);
      const head = el("div", "tl-wn-head");
      const heading = el("div", "tl-wn-heading");
      // sparkles drawn in CSS (a car browser may have no colour emoji font for a ✨)
      const sparkles = el("span", "tl-wn-sparkles");
      sparkles.setAttribute("aria-hidden", "true");
      sparkles.append(el("i"), el("i"), el("i"));
      heading.append(sparkles, el("span", null, this.release.title));
      head.append(heading, close);
      card.append(head, this.stage, foot);
      root.append(card);
      root.addEventListener("click", (e) => {
        if (e.target === root) this.finish();
      });
      this.bindSwipe(this.stage);
      this.onKey = (e) => {
        if (e.key === "Escape") this.finish();
        else if (e.key === "ArrowRight") this.go(this.index + 1);
        else if (e.key === "ArrowLeft") this.go(this.index - 1);
      };
      doc.addEventListener("keydown", this.onKey);
      doc.body.append(root);
      this.root = root;
      this.go(this.index);
      this.timer = global.setTimeout(() => this.watchWhileOpen(), WATCH_MS);
    }

    /** the car starts moving with the slides open: they step aside, and come back once parked */
    async watchWhileOpen() {
      this.timer = null;
      if (!this.root) return;
      if (await this.moving()) {
        this.remove();
        this.timer = global.setTimeout(() => this.waitUntilParked(), WAIT_MS);
        return;
      }
      this.timer = global.setTimeout(() => this.watchWhileOpen(), WATCH_MS);
    }

    bindSwipe(area) {
      let x0 = null;
      let y0 = 0;
      area.addEventListener("pointerdown", (e) => {
        x0 = e.clientX;
        y0 = e.clientY;
      });
      area.addEventListener("pointerup", (e) => {
        if (x0 === null) return;
        const dx = e.clientX - x0;
        const dy = e.clientY - y0;
        x0 = null;
        if (Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy)) this.go(this.index + (dx < 0 ? 1 : -1));
      });
      area.addEventListener("pointercancel", () => {
        x0 = null;
      });
    }

    /** every slide sits in the same place (one grid cell), only the current one visible: the card keeps
        the size of the largest */
    go(i) {
      const slides = [...this.stage.children];
      if (i < 0 || i >= slides.length) return;
      this.index = i;
      slides.forEach((s, k) => {
        s.classList.toggle("current", k === i);
        s.setAttribute("aria-hidden", String(k !== i));
      });
      [...this.dots.children].forEach((d, k) => d.setAttribute("aria-current", k === i ? "true" : "false"));
      this.back.hidden = i === 0;
      this.next.textContent = i === slides.length - 1 ? "Done" : "Next";
    }

    slide(s) {
      const slide = el("div", "tl-wn-slide" + (s.img ? "" : " text-only"));
      if (s.img) {
        const frame = el("div", "tl-wn-shot" + (s.portrait ? " portrait" : ""));
        const img = el("img");
        img.src = s.img;
        img.alt = "";
        img.draggable = false;
        frame.append(img);
        slide.append(frame);
      }
      const body = el("div", "tl-wn-body");
      body.append(el("div", "tl-wn-title", s.title));
      if (s.text) body.append(el("p", "tl-wn-text", s.text));
      if (s.list) {
        const ul = el("ul", "tl-wn-list");
        for (const [ic, line, detail] of s.list) {
          const li = el("li");
          const words = el("span", "tl-wn-item");
          words.append(el("strong", null, line));
          if (detail) words.append(el("small", null, detail));
          li.append(el("span", "material-symbols-rounded", ic), words);
          ul.append(li);
        }
        body.append(ul);
      }
      if (s.where) body.append(el("div", "tl-wn-where", s.where));
      slide.append(body);
      return slide;
    }

    remove() {
      if (!this.root) return;
      doc.removeEventListener("keydown", this.onKey);
      this.root.remove();
      this.root = null;
    }

    finish() {
      remember(this.release.version);
      if (this.timer) global.clearTimeout(this.timer);
      this.timer = null;
      this.remove();
      this.stopWatchingSpeed();
    }
  }

  const whatsNew = new WhatsNew(RELEASE);
  global.TLWhatsNew = whatsNew;
  const begin = () => global.setTimeout(() => whatsNew.start(), 10000);
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", begin);
  else begin();
})(window);
