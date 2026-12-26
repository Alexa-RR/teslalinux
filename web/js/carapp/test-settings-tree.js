// teslalinux: test.html?view=settingstree. The real page's search, group and car channel with
// a stand-in host. Navigation > Avoid ferries refuses a change, Avoid toll roads never answers.
// A voice or a car icon takes two seconds to download; the last one of each list fails.
async function testSettingsTree(params, data, log) {
  "use strict";
  const live = params.get("tree") === "live";
  const sample = live ? await loadSettingsCapture() : await (await fetch("test-settings-tree.json")).json();
  const car = window.TLCarApp;
  const night = params.get("night") === "1";
  const driving = params.get("driving") === "1";
  const page = document.getElementById("page-settings");
  const { h, icon } = TAHtml.SettingsUI;
  document.body.classList.add("settings", "shot");
  page.classList.toggle("in-car", params.get("layout") === "car");
  const content = document.getElementById("settings-content");
  const pane = content.parentNode;
  pane.id = "settings-pane";
  const rail = h("nav", { class: "rail" });
  page.replaceChildren(h("div", { class: "st-app", id: "settings-app", "data-view": "section" },
    h("header", { class: "bar" }, h("button", { class: "bar-back" }, icon("chevron_left"), "Map"),
      h("h1", { class: "bar-title", id: "settings-title" }, "Waze"),
      h("div", { class: "bar-end" }, h("label", { class: "search", id: "settings-search" }, icon("search"),
        h("input", { type: "search", id: "settings-search-input", placeholder: "Search settings", "aria-label": "Search settings" }),
        h("button", { class: "search-clear", id: "settings-search-clear", type: "button", "aria-label": "Clear" }, icon("close"))))),
    rail, pane));
  car.mode = "car";
  car.lookStyle = params.get("look") === "graphite" ? "graphite" : "rounded";
  car.hostNight = night;
  car.dayNight = night ? "night" : "day";
  car.applyLook();
  car.onMessage({ type: "restrictions", active: driving, noKeyboard: driving, maxItems: 6 });
  for (const [id, png] of Object.entries(sample.icons)) car.onMessage({ type: "icon", id: Number(id), png });

  let rev = live ? sample.rev - 1 : 0;
  let open = false;
  const listsAt = Date.now() + 5000;
  let treeTimer;
  const nodes = new Map();
  const visit = (n) => {
    nodes.set(n.path, n);
    (n.children || []).forEach(visit);
  };
  if (!live) addGenerated(sample);
  visit(sample.root);
  const publish = () => {
    if (!open) return;
    const root = structuredClone(sample.root);
    if (!live) {
      const map = root.children.find((x) => x.id === "map_display");
      if (!map.children.find((x) => x.id === "speedometer").checked)
        map.children = map.children.filter((x) => x.id !== "speed_limit");
    }
    // the voices and the cars come from the app's server: not there yet, or never
    const lists = params.get("lists");
    if (lists === "error" || (lists === "loading" && Date.now() < listsAt)) {
      const all = [root];
      for (const n of all) {
        all.push(...(n.children || []));
        if (!["waze_voice", "cars"].includes(n.id)) continue;
        n.options = n.options.filter((x) => x.selected);
        if (lists === "loading") n.loading = true;
        else if (n.id === "cars" && !rev) n.error = "We couldn’t load the cars. Try again later.";
      }
      if (lists === "loading") setTimeout(publish, listsAt - Date.now() + 50);
    }
    car.onMessage({ type: "settingsTree", available: true, night, rev: ++rev, root });
  };
  // The stand-in accepts any valid email and the sample code 012345. No login message
  // reaches the test log. The account and the delivery hint are fixed fixture data.
  let loggedIn = false;
  let loginTimer;
  const login = (m) => {
    clearTimeout(loginTimer);
    const state = (screen, fields) => car.onMessage({ type: "appLogin", available: true, active: Boolean(screen),
      screen, loggedIn, loading: false, actions: [], ...fields });
    const account = () => {
      state("", loggedIn ? { account: { name: "Test driver", email: "driver@example.invalid" },
        actions: [{ id: "logout", title: "Log out" }] } : {});
      if (!live) nodes.get("settings_main.account.login").title = loggedIn ? "Waze account" : "Log in to Waze";
      publish();
    };
    const email = (error) => state("USERNAME", { error });
    const pin = (error, notice) => state(params.get("guest") === "1" ? "ENTER_PIN_WITH_GUEST_LOGIN" : "ENTER_PIN",
      { codeLength: 6, email: "driver@example.invalid", title: "Check your inbox", error, notice,
        message: "Enter the code we sent to driver@example.invalid", actions: [{ id: "resend", title: "Resend code" }] });
    const later = (fn) => {
      state("", { active: true, loading: true, message: "Checking with Waze…" });
      loginTimer = setTimeout(fn, Number(params.get("delay")) || 300);
    };
    switch (m.op) {
      case "start":
        if (params.get("login") === "unsupported") state("", { available: false });
        else if (params.get("login") === "phone") state("PrivacyConsent", { active: false, phoneOnly: true, error: "Something went wrong" });
        else if (loggedIn && m.flow === "switch") {
          state("LOGGING_OUT", { loading: true, message: "Just a moment…" });
          loginTimer = setTimeout(() => { loggedIn = false; publish(); email(); }, 900);
        }
        else if (loggedIn && m.flow !== "switch") account();
        else email();
        break;
      case "cancel":
        break;
      case "back":
        email();
        break;
      case "email":
        if (!/^\S+@\S+\.\S+$/.test(m.email)) email("Enter a valid email");
        else if (params.get("login") === "error") later(() => state("EMAIL_ERROR", {
          error: "We couldn’t send a code. Check the address and try again.", actions: [{ id: "edit", title: "Change email" }] }));
        else if (params.get("login") === "confirm") later(() => state("CONFIRM_ACCOUNT", {
          message: "Is this the account you want to use?", actions: [{ id: "confirm", title: "Continue", primary: true }] }));
        else later(() => pin());
        break;
      case "resend":
        later(() => pin(null, "We sent you another code"));
        break;
      case "code":
        if (m.code !== "012345") later(() => pin("That code is incorrect. Try again."));
        else later(() => { loggedIn = true; account(); });
        break;
      case "logout":
        account(); // still logged in for a moment, as in Waze
        loginTimer = setTimeout(() => { loggedIn = false; account(); }, 700);
        break;
      case "action":
        if (m.id === "edit") return email();
        if (m.id === "confirm") return pin();
        account();
        break;
    }
  };
  car.send = (m) => {
    if (m.type === "appLogin") {
      (car.testLoginOps ||= []).push(m.op + (m.flow ? ":" + m.flow : "") + (m.id ? ":" + m.id : "")); // never the address or the code
      return login(m);
    }
    log(m);
    if (m.type === "settingsTree") {
      clearTimeout(treeTimer);
      open = m.op === "open";
      if (!open || params.get("tree") === "silent") return;
      if (params.get("tree") === "unsupported") {
        treeTimer = setTimeout(() => car.onMessage({ type: "settingsTree", available: false, reason: "unsupported" }), 20);
      } else if (params.get("tree") === "pending" && !rev) {
        treeTimer = setTimeout(() => {
          car.onMessage({ type: "settingsTree", available: true, pending: true });
          treeTimer = setTimeout(publish, 4000);
        }, 500);
      } else treeTimer = setTimeout(publish, 20);
    }
    if (m.type !== "settingsChange") return;
    const n = nodes.get(m.path);
    if (!live && n.id === "tolls") return;
    setTimeout(() => {
      if (!live && n.id === "ferries") {
        car.onMessage({ type: "settingsResult", seq: m.seq, ok: false, error: "Waze didn’t apply this change." });
        return;
      }
      if (m.option != null && ["waze_voice", "cars"].includes(n.id)) {
        // chosen, then downloaded: the old one stays selected meanwhile
        n.loading = true;
        car.onMessage({ type: "settingsResult", seq: m.seq, ok: true });
        publish();
        setTimeout(() => {
          delete n.loading;
          if (m.option === n.options.at(-1).id) n.error = n.id === "cars" ? "We couldn’t save your car. Try again." : undefined;
          else {
            for (const x of n.options) x.selected = x.id === m.option;
            n.value = n.options.find((x) => x.selected).title;
          }
          publish();
          delete n.error;
        }, 2000);
        return;
      }
      if (m.action === "remove") {
        const list = nodes.get(m.path.split(".").slice(0, -1).join("."));
        list.children = list.children.filter((x) => x !== n);
        if (!list.children.length) list.children.push({ type: "FREE_TEXT", id: "empty", path: list.path + ".empty", title: "No recent locations", enabled: true });
        delete n.checked;
      }
      for (const key of ["value", "text", "checked"]) if (key in m) n[key] = m[key];
      if (m.option != null) {
        for (const x of n.options) x.selected = x.id === m.option;
        if (n.type === "SELECTOR") n.value = n.options.find((x) => x.selected).title;
      }
      const result = { type: "settingsResult", seq: m.seq, ok: true };
      // Exercise both legal orderings.
      if (m.seq % 2) car.onMessage(result);
      publish();
      if (!(m.seq % 2)) car.onMessage(result);
    }, Number(params.get("delay")) || 300);
  };
  car.openAppSettings = (listener) => {
    car.appSettings = { listener };
    listener({ state: "open", template: data.templates.settings, depth: 1 });
  };
  car.closeAppSettings = () => { car.appSettings = null; };

  const ctrl = new TAHtml.SettingsController({ content, sidebar: rail, apiClient: {
    fetchAppInterface: async () => ({ interface: "car" }), fetchKeyboard: async () => null, fetchLocale: async () => null,
    // two of the device's codes (services/gates/tlqr.py); qr=none for a device that cannot make one
    fetchQr: async (text) => ({ qr: params.get("qr") === "none" ? null : sample.qr?.[text] || Object.values(sample.qr || {})[0] || null }),
  } });
  ctrl._refreshCacheSoon = () => {};
  ctrl.sections = ctrl.sections.filter((s) => s.id === "waze");
  ctrl.sections[0].render = async (token) => (await ctrl._wazeSection(token)).slice(-1);
  ctrl.index = ctrl.index.filter((x) => x[0] === "waze.appsettings");
  await ctrl.initialize();
  await ctrl.setActiveSection("waze");
  document.body.dataset.ready = "1";
}

// The long lists of the sample: every toll pass, the voices, the car icons. A device sends as many.
function addGenerated(sample) {
  const all = [sample.root];
  for (const n of all) all.push(...(n.children || []));
  const node = (id) => all.find((n) => n.id === id);
  const passes = node("all_passes");
  const own = { title: "Remove pass?", message: "Waze stops using this pass in your routes.", confirm: "Remove", cancel: "Cancel" };
  for (let i = 1; i <= 1000; i++) {
    const id = "pass" + i;
    passes.children.push({ type: "TOGGLE", id, path: passes.path + "." + id, enabled: true, checked: i === 3, title: "Sample pass " + i,
      subtitle: "Region " + (i % 50 + 1), confirmOff: i === 3 ? own : undefined });
  }
  const voices = node("waze_voice");
  for (const lang of ["English (US)", "English (UK)", "Español (España)", "Français", "Deutsch", "עברית", "العربية", "日本語"])
    for (let i = 1; i <= 30; i++) voices.options.push({ id: lang + i, enabled: true, selected: false, title: lang + " - Voice " + i,
      subtitle: i % 3 ? "Including street names" : undefined });
  const cars = node("cars");
  for (let i = 1; i <= 24; i++) cars.options.push({ id: "car" + i, enabled: true, selected: false, title: "Sample car " + i, icon: i % 6 + 1 });
}

// Captures can include account details and the app's artwork. Keep them outside the
// repository: serve the pair next to test.html or select both files in the browser.
async function loadSettingsCapture() {
  const names = ["settings-tree.json", "settings-icons.json"];
  const parse = async (sources) => {
    const [tree, icons] = await Promise.all(sources.map(async (source) => JSON.parse(await source.text())));
    if (!tree.root || !icons || tree.type !== "settingsTree") throw new Error("Invalid capture");
    return { ...tree, icons };
  };
  try {
    return await parse(await Promise.all(names.map((name) => fetch(name, { cache: "no-store" }))));
  } catch (_) {
    const { h } = TAHtml.SettingsUI;
    const input = h("input", { type: "file", accept: ".json", multiple: true });
    const note = h("span", { role: "status" });
    const picker = h("label", null, "Select settings-tree.json and settings-icons.json ", input, note);
    document.getElementById("bar").append(picker);
    document.body.classList.remove("shot");
    return new Promise((resolve) => {
      input.onchange = async () => {
        try {
          const data = await parse(names.map((name) => Array.from(input.files).find((file) => file.name === name)));
          picker.remove();
          resolve(data);
        } catch (_) {
          note.textContent = " Select both files from the same capture.";
        }
      };
    });
  }
}
