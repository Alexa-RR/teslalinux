// teslalinux: Waze's email login in the settings sheet. The app owns the screens, the
// verification and the session. The page keeps the current screen only while it is open.
// Credentials go straight from the input to appLogin, never through settings writes or retries.
(function (global) {
  "use strict";

  const UI = global.TAHtml.SettingsUI;
  const { h } = UI;
  const emailScreen = (s) => s === "USERNAME" || s === "ENTER_EMAIL";
  const pinScreen = (s) => s === "ENTER_PIN" || s === "ENTER_PIN_WITH_GUEST_LOGIN";
  const text = (s) => h("p", { class: "waze-app-message", dir: "auto" }, s);

  class AppLogin {
    static blocked(car) {
      return Boolean(car.restrictions?.active || car.restrictions?.noKeyboard);
    }

    constructor(car, leave, ask) {
      this.car = car;
      this.leave = leave;
      this.ask = ask;
      this.box = h("div", { class: "waze-login" });
      this.foot = h("div", { class: "sheet-foot login-foot" });
      this.hide = () => this.leave();
      global.addEventListener("pagehide", this.hide);
      this.listener = (m) => this.receive(m);
      car.loginListener = this.listener;
    }

    destroy() {
      global.removeEventListener("pagehide", this.hide);
      clearInterval(this.timer);
      clearTimeout(this.timeout);
      if (this.car.loginListener === this.listener) {
        this.car.loginListener = null;
        if (this.waiting || this.state?.active) this.car.send({ type: "appLogin", op: "cancel" });
      }
      this.clearField();
      this.state = null;
      this.box.replaceChildren();
      this.foot.remove();
    }

    start(flow) {
      this.send("start", { flow });
    }

    back() {
      if (!this.state?.active || emailScreen(this.state.screen) || this.waiting || this.state.loading) this.leave();
      else this.send("back");
    }

    send(op, fields) {
      if (this.car.loginListener !== this.listener || AppLogin.blocked(this.car) || this.waiting || this.state?.loading) return;
      if (op === "logout" || (op === "start" && fields.flow === "switch")) this.leaving = op;
      if (op === "resend") this.cooldown();
      this.waiting = true;
      this.draw();
      this.watchTimeout();
      this.car.send({ type: "appLogin", op, ...fields });
    }

    watchTimeout() {
      clearTimeout(this.timeout);
      this.timeout = setTimeout(() => {
        // A stalled request may already have reached the app. Never replay a code or an action.
        this.car.send({ type: "appLogin", op: "cancel" });
        this.waiting = false;
        this.state = { available: false, error: "Waze didn’t answer. Go back and try again." };
        this.draw();
      }, 20000);
    }

    receive(m) {
      const previous = this.state;
      // The app still reports the account for a moment after it was asked to log out.
      if (this.leaving && m.loggedIn && !m.error) return;
      const loggedOut = this.leaving === "logout" && !m.loggedIn;
      this.leaving = null;
      this.waiting = false;
      clearTimeout(this.timeout);
      this.state = m;
      if (m.loading) this.watchTimeout();
      if (emailScreen(m.screen)) {
        clearInterval(this.timer);
        this.until = 0;
      }
      // Some versions clear the screen name while checking a code. A wrong code must
      // not restart the timer for sending another one.
      if (pinScreen(m.screen) && !this.until) this.cooldown();
      if (m.available && !m.active && !m.loading && !m.phoneOnly) {
        if (loggedOut || m.loggedIn) this.car.requestSettingsTree();
        if (!m.loggedIn && !loggedOut && !m.error && !m.message) return this.leave();
      }
      if (m.screen !== previous?.screen) {
        this.clearField();
        if (this.box.parentElement) this.box.parentElement.scrollTop = 0;
      }
      this.draw();
    }

    cooldown() {
      clearInterval(this.timer);
      this.until = Date.now() + 30000;
      this.timer = setInterval(() => {
        this.updateResend();
        if (Date.now() >= this.until) clearInterval(this.timer);
      }, 1000);
    }

    updateResend() {
      if (!this.resend) return;
      const left = Math.ceil((this.until - Date.now()) / 1000);
      this.resend.disabled = left > 0 || this.waiting || this.state.loading;
      this.resend.textContent = left > 0 ? "Resend in " + left + " s" : this.resendTitle;
    }

    clearField() {
      if (this.input) this.input.value = "";
      this.input = null;
      this.resend = null;
    }

    submit(pin) {
      const input = this.input;
      if (!input || input.disabled || !input.reportValidity()) return;
      if (pin) {
        const code = input.value;
        input.value = "";
        this.send("code", { code });
      } else {
        this.send("email", { email: input.value.trim() });
      }
    }

    entry(m, pin, busy) {
      const length = pin && Number.isInteger(m.codeLength) && m.codeLength > 0 ? m.codeLength : 0;
      const title = pin ? (length ? length + "-digit code" : "Verification code") : "Email address";
      if (!this.input) {
        this.input = h("input", {
          class: "settings-field-input", type: pin ? "text" : "email", dir: "ltr", required: true,
          inputmode: pin ? "numeric" : "email", autocomplete: pin ? "one-time-code" : "off",
          "aria-describedby": pin ? null : "waze-login-note",
          autocapitalize: "off", autocorrect: "off", spellcheck: "false",
        });
        if (!pin) this.input.value = m.email || "";
        this.input.addEventListener("keydown", (e) => {
          if (e.key === "Enter" && !e.isComposing) this.submit(pin);
        });
        if (pin) this.input.addEventListener("input", () => {
          this.input.value = this.input.value.replace(/[^0-9]/g, "");
        });
      }
      if (pin) {
        this.input.pattern = length ? "[0-9]{" + length + "}" : "[0-9]+";
        if (length) this.input.maxLength = length;
        else this.input.removeAttribute("maxlength");
      }
      this.input.disabled = busy;
      this.box.append(h("label", { class: "field" }, h("span", null, title), this.input));
      if (!pin) {
        this.box.append(h("small", { id: "waze-login-note" },
          "This login screen is unofficial. If you prefer, you can log in using Waze’s Phone mode instead."));
      }
      if (pin) {
        this.resendTitle = m.actions?.find((x) => x.id === "resend")?.title || "Resend code";
        this.resend = UI.button(this.resendTitle, () => this.send("resend"), "btn--quiet");
        this.updateResend();
        this.box.append(h("div", { class: "login-links" }, UI.button("Change email", () => this.send("back"), "btn--quiet"), this.resend));
      }
      this.foot.append(UI.button(pin ? "Verify code" : "Send code", () => this.submit(pin), "btn--primary"));
    }

    // Waze logs out at once, so both ways out of the account ask first.
    async signOut(title, message, confirm, op, fields) {
      if (await this.ask({ title, message, confirm, cancel: "Stay logged in" })) this.send(op, fields);
    }

    draw() {
      const m = this.state || {};
      const busy = Boolean(this.waiting || m.loading);
      const pin = pinScreen(m.screen);
      const entry = m.available !== false && m.active && !m.phoneOnly && (pin || emailScreen(m.screen));
      const actions = m.available === false ? [] : m.actions || [];
      this.box.replaceChildren();
      this.foot.replaceChildren();
      if (m.title) this.box.append(h("h3", { dir: "auto" }, m.title));
      if (m.notice) this.box.append(h("p", { class: "login-notice", role: "status", dir: "auto" }, m.notice));
      if (m.message) this.box.append(text(m.message));
      if (m.error && !m.phoneOnly) this.box.append(h("div", { class: "field-err", role: "alert", dir: "auto" }, m.error));
      if (m.available === false) {
        this.clearField();
        if (!m.error && !m.message) this.box.append(text("Email login is unavailable in this version of Waze."));
      } else if (m.phoneOnly) {
        this.clearField();
        this.box.append(text("Waze shows its next step only on its phone screens. To finish logging in, switch to Phone in Settings > Waze > Waze interface, and log in there."));
        this.foot.append(UI.button("Back to settings", () => this.leave(), "btn--primary"));
      } else if (entry) {
        if (pin && m.email && !m.message?.includes(m.email)) this.box.append(text(m.email));
        this.entry(m, pin, busy);
      } else if (!busy && !m.active) {
        this.clearField();
        if (m.loggedIn) {
          this.box.append(h("h3", { dir: "auto" }, m.account?.name || "Logged in to Waze"));
          if (m.account?.email) this.box.append(text(m.account.email));
          const logout = actions.find((x) => x.id === "logout")?.title || "Log out";
          this.foot.append(
            UI.button("Switch account", () => this.signOut("Switch account?", "Waze logs you out of this account first.", "Switch account", "start", { flow: "switch" })),
            UI.button(logout, () => this.signOut(logout + "?", "You can log in again here with your email.", logout, "logout"), "btn--danger"));
        } else {
          if (!m.message && !m.error) this.box.append(text("Logged out of Waze."));
          this.foot.append(UI.button("Log in", () => this.start("login"), "btn--primary"));
        }
      }
      // The app names its own actions. Unknown screens never ask for a password or invent an
      // action on the app's behalf. The code's resend has its own button, and so has the log out:
      // the only one, which asks.
      for (const a of actions) {
        if ((pin && a.id === "resend") || a.id === "logout") continue;
        const b = UI.button(a.title, () => this.send("action", { id: a.id }), a.primary ? "btn--primary" : "");
        (entry ? this.box : this.foot).append(b);
      }
      if (busy) {
        for (const b of [...this.box.querySelectorAll("button"), ...this.foot.children]) b.disabled = true;
        this.foot.prepend(h("span", { class: "login-progress", role: "status" }, h("span", { class: "spin" }), "Waiting for Waze…"));
      } else if (m.active && !entry && !m.phoneOnly && !m.message && !m.error && !actions.length) {
        this.box.append(text("Waze can’t show this step in the car. Go back to continue."));
      }
      this.foot.hidden = !this.foot.childElementCount;
    }
  }

  global.TLCarAppLogin = AppLogin;
})(window);
