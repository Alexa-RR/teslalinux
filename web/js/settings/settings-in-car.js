// Optional in-car layout for Settings. The map appearance and the device's display
// configuration are independent of this browser preference.
(function (global) {
  "use strict";

  const TAHtml = global.TAHtml;
  const UI = TAHtml.SettingsUI;
  const { h, icon } = UI;
  const STYLE = "teslalinux.settingsAppearance";
  const THEME = "teslalinux.settingsDayNight";
  const DAY_NIGHT = [
    { value: "day", label: "Day", icon: "wb_sunny" },
    { value: "night", label: "Night", icon: "nights_stay" },
    { value: "auto", label: "Auto" },
  ];

  function read(key) {
    try {
      return global.localStorage.getItem(key);
    } catch (_) {
      return null;
    }
  }

  function remember(key, value) {
    try {
      global.localStorage.setItem(key, value);
    } catch (_) {
      UI.toast("Applied for this page only. Browser storage is unavailable.");
    }
  }

  function button(symbol, label, onclick, detail) {
    return h("button", { type: "button", class: "car-key", onclick }, icon(symbol), label,
      detail ? h("small", null, detail) : null);
  }

  // Buttons show the confirmed state. A rejected write leaves it unchanged.
  async function save(control, action) {
    control.disabled = true;
    UI.busy(1);
    try {
      await action();
      return true;
    } catch (err) {
      UI.toast(err.userMessage || "Not saved. Check the connection to the device.");
      return false;
    } finally {
      UI.busy(-1);
      control.disabled = false;
    }
  }

  class SettingsAppearance {
    constructor(ctrl) {
      this.ctrl = ctrl;
      this.inCar = read(STYLE) === "in-car";
      this.lastVolume = { car: 100, pi: 80 };
      const theme = read(THEME);
      this.theme = DAY_NIGHT.some((x) => x.value === theme) ? theme : "auto";
      this.controls = { id: "controls", title: "Controls", icon: "toggle_on", render: (token) => this.render(token) };
      ctrl.index.push(["display.appearance", "appearance", "Settings appearance", "layout style theme standard in-car tesla"]);
      // the page's own day and night, where the car interface's does not set it (Appearance > Panels)
      ctrl.index.push(["display.daynight", "appearance", "Display mode", "day night automatic", () => this.inCar && !this.carLook()]);
      this.systemNight = global.matchMedia("(prefers-color-scheme: dark)");
      this.systemNight.addEventListener?.("change", () => {
        if (this.inCar && this.theme === "auto") ctrl._applyTheme();
      });
      if (this.inCar) {
        ctrl.sections.unshift(this.controls);
        ctrl.activeSectionId = "controls";
      }
      ctrl.page.classList.toggle("in-car", this.inCar);
      this.tools = h("div", { class: "car-tools" });
      ctrl.page.querySelector(".bar-end").append(this.tools);
    }

    get car() {
      const car = global.TLCarApp;
      return !this.ctrl.phone && car && car.mode === "car" ? car : null;
    }

    get settingsTheme() {
      if (!this.inCar) return null;
      return this.theme === "auto" ? (this.systemNight.matches ? "night" : "day") : this.theme;
    }

    navigation() {
      const sections = this.ctrl.sections;
      if (!this.inCar) return sections;
      // The same order as Standard. The bell in the header opens the full Overview, with all warnings.
      return sections.filter((s) => s.id !== "overview");
    }

    /** the car interface's look is on this page (its day and night then sets this page's too) */
    carLook() {
      const car = global.TLCarApp;
      return Boolean(!this.ctrl.phone && car && car.getLook && this.ctrl._ifaceNow() === "car");
    }

    updateHeader() {
      if (!this.inCar) {
        this.tools.replaceChildren();
        return;
      }
      const ctrl = this.ctrl;
      const status = ctrl.cache.status;
      const internet = status && status.internet;
      const uplink = status && status.uplink;
      const release = ctrl.cache.release;
      const pending = ctrl._railDot("updates") || (release && release.supported && (release.available || release.pending));
      const tool = (id, symbol, label, text, cls) => h("button", {
        type: "button", class: cls, "data-section": id, "aria-label": label, title: label,
        "aria-current": ctrl.activeSectionId === id ? "page" : null,
        onclick: () => ctrl.setActiveSection(id),
      }, icon(symbol), text);
      let network = tool("connections", "wifi", "Connections");
      if (internet && internet.reachable === false) {
        network = tool("connections", "wifi_off", "No internet", null, "needs-attention");
      } else if (uplink && uplink.kind === "lte") {
        const modem = ctrl._modem(status);
        network = tool("connections", "signal_cellular_alt", "Mobile data", "LTE", "car-lte");
        if (modem && typeof modem.bars === "number") network.firstChild.replaceWith(UI.signalBars(modem.bars));
      }
      this.tools.replaceChildren(
        tool("device", "memory", "This device", "Teslalinux", "car-name"),
        tool("updates", "file_download", "Updates", null, pending ? "needs-attention" : null),
        tool("overview", "notifications", "Overview", null, ctrl._attention().length ? "has-alerts" : null),
        tool("tesla", "bluetooth", "Tesla link"),
        network,
      );
    }

    /** Settings appearance; with DAYNIGHT, this page's own day and night under it in the In-car layout */
    displayGroup(dayNight) {
      const ctrl = this.ctrl;
      const choice = UI.segmented([
        { value: "standard", label: "Standard" },
        { value: "in-car", label: "In-car" },
      ], this.inCar ? "in-car" : "standard", (value) => {
        this.inCar = value === "in-car";
        remember(STYLE, value);
        ctrl.page.classList.toggle("in-car", this.inCar);
        if (this.inCar) ctrl.sections.unshift(this.controls);
        else ctrl.sections = ctrl.sections.filter((s) => s !== this.controls);
        ctrl._applyTheme();
        ctrl._renderSidebar();
        updateRows();
        // Keep the selection in reach even when changing the layout reflows the pane.
        ctrl.pane.scrollTop = 0;
        return true;
      }, { label: "Settings appearance" });
      const picker = UI.row({
        id: "display.appearance", title: "Settings appearance", stack: true, control: choice,
        more: "Only this browser changes. The map and the picture sent by the device stay the same.",
      });
      const group = UI.group("Settings page", [picker]);
      const updateRows = () => {
        while (picker.nextElementSibling) picker.nextElementSibling.remove();
        if (this.inCar && dayNight) picker.after(UI.row({ id: "display.daynight", title: "Display mode", stack: true, control: this.dayNight() }));
      };
      updateRows();
      return group;
    }

    dayNight() {
      const car = this.car;
      return UI.segmented(DAY_NIGHT, car ? car.getLook().dayNight : this.theme, async (value) => {
        if (car) await car.setLook({ dayNight: value });
        else {
          this.theme = value;
          remember(THEME, value);
        }
        this.ctrl._applyTheme();
      }, { label: "Display mode" });
    }

    // On an unpaired device, take the driver to setup instead of implying a live link.
    linkButton(link, key, symbol, label) {
      const setup = !link || !link.running || !link.car || !link.car.vin || !link.settings;
      if (setup) return button(symbol, label, () => this.ctrl.setActiveSection("tesla"), "Set up");
      const gps = key === "carGps";
      const b = button(symbol, label, () => save(b, async () => {
        const value = !link.settings[key];
        const res = await this.ctrl.apiClient.setCarLink({ [key]: value });
        if (!res.ok) throw UI.userError(res.message || "Not saved");
        link.settings[key] = value;
        paint();
      }));
      const state = h("small");
      if (!gps) b.append(state);
      function paint() {
        b.setAttribute("aria-pressed", String(Boolean(link.settings[key])));
        state.textContent = link.settings[key] ? "On" : "Off";
      }
      paint();
      return b;
    }

    speedButton() {
      const car = this.car;
      const look = car && car.getLook();
      if (!look || (look.speedometerSupport && look.speedometerSupport.supported === false)) {
        return button("navigation", "Interface", () => this.ctrl.setActiveSection("waze", "waze.interface"), this.ctrl._railValue("waze"));
      }
      const options = [{ value: "both", label: "Speed & limit" }, { value: "limit", label: "Limit only" }, { value: "off", label: "Off" }];
      const current = () => options.find((o) => o.value === car.getLook().speedometer) || options[0];
      const b = button("speed", "Speedometer", async () => {
        const value = await UI.pickFrom({ title: "Speedometer", value: current().value, options });
        if (value) await save(b, async () => {
          await car.setLook({ speedometer: value });
          b.lastChild.textContent = current().label;
        });
      }, current().label);
      return b;
    }

    /** a volume for every place Waze's sound plays: one with its mute key, or both side by side */
    volume(audio, config) {
      const conf = config || {};
      if (audio.output === "both") {
        return h("div", { class: "car-both" }, this.level("car", audio, conf, false), this.level("pi", audio, conf, false));
      }
      return this.level(audio.output === "car" ? "car" : "pi", audio, conf, true);
    }

    level(key, audio, conf, withKey) {
      const ctrl = this.ctrl;
      // The two outputs have separate gains. Never silently change both.
      const car = key === "car";
      const label = car ? "Car" : "Speaker";
      const toInt = TAHtml.utils.toInt;
      // The car's browser sound switched off shows as muted at its saved volume: raising the slider
      // or tapping the key turns it on again, as the Sound section's car volume does.
      let browserOn = ctrl._browserSoundOn(conf);
      const saved = car ? toInt(conf["persist.tesla-android.browser_audio.volume"], 100) : audio.volume;
      if (saved > 0) this.lastVolume[key] = saved;
      let level = car && !browserOn ? 0 : saved;
      const mute = withKey ? h("button", { type: "button", class: "car-key", onclick: () => change(level ? 0 : this.lastVolume[key]) }) : null;
      const slider = UI.slider({
        min: 0, max: car ? 150 : 100, step: car ? 10 : 5, value: level, unit: "%",
        label: label + " volume", iconLow: withKey ? "volume_down" : car ? "directions_car" : "speaker", onChange: change,
      });
      const input = slider.input;
      const paint = () => {
        if (level > 0) this.lastVolume[key] = level;
        input.value = level;
        input.dispatchEvent(new Event("input"));
        if (!mute) return;
        mute.textContent = label + (level ? " sound" : " muted");
        mute.setAttribute("aria-pressed", String(level > 0));
        mute.setAttribute("aria-label", label + " sound");
      };
      async function change(value) {
        input.disabled = true;
        await save(mute || input, async () => {
          if (car) {
            if (!browserOn && value > 0) {
              await ctrl.apiClient.setBrowserAudioState(1);
              conf["persist.tesla-android.browser_audio.is_enabled"] = 1;
              browserOn = true;
            }
            await ctrl.apiClient.setBrowserAudioVolume(value);
            conf["persist.tesla-android.browser_audio.volume"] = value;
            await ctrl._handleSystemConfigurationChanged();
            ctrl.cache.config = ctrl.systemConfigCache;
            if (ctrl.phone) UI.toast("Applies when the car page reopens.");
          } else {
            await ctrl.apiClient.setAudioOutput({ volume: value });
            audio.volume = value;
          }
          level = value;
        });
        input.disabled = false;
        paint();
      }
      paint();
      return withKey ? h("div", { class: "car-split" }, slider, mute) : slider;
    }

    async render(token) {
      const ctrl = this.ctrl;
      let [{ audio, config }, link] = await Promise.all([ctrl._refreshCache(), ctrl.apiClient.fetchCarLink().catch(() => null)]);
      if (token !== ctrl._renderToken) return [];
      const go = (id) => () => ctrl.setActiveSection(id);
      const stack = (a, b) => h("div", { class: "car-stack" }, a, b);
      const restart = button("restart_alt", "Restart Waze", async () => {
        const sheet = UI.openSheet({
          title: "Restart Waze?",
          body: "The map and directions will be unavailable for about a minute.",
          actions: [
            UI.button("Cancel", () => sheet.finish(false)),
            UI.button("Restart", () => sheet.finish(true), "btn--primary"),
          ],
        });
        if (!(await sheet)) return;
        if (await save(restart, () => ctrl.apiClient.restartApp())) ctrl._watchApp();
      });
      const test = button("graphic_eq", audio ? "Test sound" : "Sound", audio ? null : go("sound"));
      if (audio) ctrl._bindSoundTest(test, { pending: UI.toast, err: UI.toast, info: UI.toast, ok: UI.toast }, audio, config);
      const level = h("div", { class: "car-volume" });
      let output;
      if (audio) {
        level.append(this.volume(audio, config));
        output = UI.segmented(ctrl._soundOptions().map(({ value, label, icon }) => ({ value, label, icon })), audio.output, async (value) => {
          level.inert = true;
          const ok = await save(output, () => ctrl._setSoundOutput(value));
          level.inert = false;
          if (ok) {
            audio.output = value;
            // the car's browser sound may have been turned on with Car or Both
            config = ctrl.systemConfigCache || config;
            level.replaceChildren(this.volume(audio, config));
          }
          return ok;
        }, { label: "Waze audio" });
      }
      return h("div", { class: "car-controls" },
        h("div", { class: "car-split" }, this.dayNight(), this.linkButton(link, "carGps", "gps_fixed", "GPS")),
        h("div", { class: "car-joined" }, this.linkButton(link, "follow", "alt_route", "Follow route"),
          this.speedButton(), button("garage", "Show gates", go("gates"), ctrl._railValue("gates"))),
        output || button("speaker", "Sound settings", go("sound")),
        h("div", { class: "car-stacks" },
          stack(button("navigation", "Waze", go("waze")), button("palette", "Appearance", go("appearance"))),
          stack(button("wifi", "Wi-Fi", go("connections")), button("bluetooth", "Tesla link", go("tesla"))),
          stack(test, restart)),
        level,
      );
    }
  }

  TAHtml.SettingsAppearance = SettingsAppearance;
})(window);
