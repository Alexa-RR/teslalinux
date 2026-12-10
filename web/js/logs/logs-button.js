// teslalinux: Send logs, a button among the page's own map buttons (#home-controls, both
// interfaces). It shows when the release can send logs (GET /api/logsSend: a Sentry DSN in its
// MANIFEST, services/api/sentrylogs.py). A tap opens a panel that says what the logs hold; Send saves
// a new snapshot and sends it to the developer's Sentry project (POST /api/logsSend), and the panel
// shows the code the developer finds it by. Nothing is sent without the Send tap.
(function (global) {
  "use strict";

  const doc = global.document;
  const CHECK_EVERY_MS = 5 * 60 * 1000;

  async function call(method, route, payload) {
    try {
      const r = await fetch("/api/" + route, {
        method,
        cache: "no-store",
        credentials: "same-origin",
        headers: payload ? { "Content-Type": "application/json" } : undefined,
        body: payload ? JSON.stringify(payload) : undefined,
      });
      let body = null;
      try {
        body = await r.json();
      } catch (_e) {
        body = null;
      }
      return { status: r.status, body };
    } catch (_e) {
      return { status: 0, body: null };
    }
  }

  function el(tag, cls, text) {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function icon(name) {
    const s = el("span", "material-symbols-rounded", name);
    s.setAttribute("aria-hidden", "true");
    return s;
  }

  /** 7F3A2C91 -> "7F3A 2C91" */
  const grouped = (code) => String(code).replace(/(.{4})(?=.)/g, "$1 ");

  class LogsButton {
    constructor() {
      this.button = null;
      this.panel = null;
      this.sending = false;
    }

    initialize() {
      this.button = doc.getElementById("home-logs-button");
      if (!this.button) return;
      this.button.addEventListener("click", () => this.openPanel());
      this.panel = el("div", "logs-panel");
      this.panel.hidden = true;
      this.panel.setAttribute("role", "dialog");
      this.panel.setAttribute("aria-label", "Send logs to the developer");
      doc.body.append(this.panel);
      doc.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && !this.sending) this.closePanel();
      });
      this.check();
      global.setInterval(() => this.check(), CHECK_EVERY_MS);
    }

    async check() {
      const r = await call("GET", "logsSend");
      this.button.hidden = !(r.status === 200 && r.body && r.body.available);
    }

    _look() {
      const b = doc.body.classList;
      return (b.contains("carapp-page-graphite") ? " graphite" : "") + (b.contains("carapp-page-night") ? " night" : "");
    }

    _draw(kind, head, iconName, parts, actions) {
      const p = this.panel;
      p.className = "logs-panel" + (kind ? " is-" + kind : "") + this._look();
      const h = el("div", "logs-head");
      h.append(iconName === "spin" ? el("span", "logs-spin") : icon(iconName), el("span", null, head));
      const row = el("div", "logs-actions");
      for (const [label, primary, fn] of actions) {
        const b = el("button", "logs-btn" + (primary ? " primary" : ""), label);
        b.type = "button";
        b.addEventListener("click", fn);
        row.append(b);
      }
      p.replaceChildren(h, ...parts, ...(actions.length ? [row] : []));
      p.hidden = false;
    }

    openPanel() {
      if (this.sending) return;
      this._draw(null, "Send logs to the developer", "bug_report", [
        el("p", "logs-text", "Sends what this device recorded: Waze's own log, the device's log since it started, and the car link's state. They include where the car drove (positions and routes) and the car's VIN."),
        el("p", "logs-text", "They go to the developer only, to find out what went wrong. You get a code to tell them."),
      ], [
        ["Cancel", false, () => this.closePanel()],
        ["Send", true, () => this.send()],
      ]);
    }

    closePanel() {
      if (this.panel) this.panel.hidden = true;
    }

    async send() {
      this.sending = true;
      this._draw(null, "Sending the logs…", "spin", [el("p", "logs-text", "Saving them and sending over the internet. This can take up to a minute.")], []);
      const r = await call("POST", "logsSend", {});
      this.sending = false;
      if (r.status === 200 && r.body && r.body.ok && r.body.code) {
        const code = el("div", "logs-code", grouped(r.body.code));
        this._draw("ok", "Logs sent", "check_circle", [
          el("p", "logs-text", "Tell the developer this code, with what happened and when:"),
          code,
        ], [["Done", true, () => this.closePanel()]]);
        return;
      }
      const why = (r.body && r.body.message) || (r.status === 0 ? "The device did not answer." : "Error " + r.status + ".");
      this._draw("err", "The logs were not sent", "error_outline", [el("p", "logs-text", why)], [
        ["Close", false, () => this.closePanel()],
        ["Try again", true, () => this.send()],
      ]);
    }
  }

  const logs = new LogsButton();
  global.TLLogsButton = logs;
  doc.addEventListener("DOMContentLoaded", () => {
    if (global.TLScreenEmulation && global.TLScreenEmulation.leaving) return;
    logs.initialize();
  });
})(window);
