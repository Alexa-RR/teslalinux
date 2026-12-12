// teslalinux: Settings on a phone (phone.html; README.teslalinux.md, "Settings on your phone"). A phone
// that joins the device's hotspot opens https://DEVICE_HOST/phone.html (Settings > Connections > Your
// phone on the car's screen shows it as a QR code). The page is the car page's settings controller in
// its phone mode and nothing else: no display stream, touch, position, sound, speech, keyboard or car
// interface, so opening it never resizes the car's picture or sends the phone's position to Waze.
// While the device does not answer (the phone left the hotspot, the device is off), a banner says so,
// and the page reloads once the device answers again, like the car's page.
(function (global) {
  "use strict";

  const TAHtml = global.TAHtml;
  const doc = global.document;
  const ONLINE_CHECK_MS = 30000;
  const OFFLINE_CHECK_MS = 5000;

  doc.addEventListener("DOMContentLoaded", () => {
    void bootstrap();
  });

  async function bootstrap() {
    const flavor = TAHtml.createFlavor();
    const apiClient = new TAHtml.ApiClient(flavor.apiBaseUrl);
    const page = doc.getElementById("page-settings");
    const app = doc.getElementById("settings-app");

    const settings = new TAHtml.SettingsController({
      apiClient,
      displayController: null,
      gpsController: null,
      audioController: null,
      flavor,
      phone: true,
      sidebar: doc.getElementById("settings-sidebar"),
      content: doc.getElementById("settings-content"),
      onClose: null,
    });
    await settings.initialize();
    page.hidden = false;
    // the overview first; at phone width the list of sections is the first screen, the overview one tap away
    const opened = settings.setActiveSection("overview");
    if (global.matchMedia && global.matchMedia("(max-width: 600px)").matches) {
      app.dataset.view = "list";
      const title = doc.getElementById("settings-title");
      if (title) title.textContent = "Settings";
    }
    await opened;

    watchConnection(apiClient);
  }

  /** the banner while the device does not answer; a reload when it answers again (its state may have moved on) */
  function watchConnection(apiClient) {
    const banner = doc.getElementById("connectivity-banner");
    let offline = false;
    let timer = null;
    const check = async () => {
      timer = null;
      let ok = true;
      try {
        await apiClient.fetchHealthCheck();
      } catch (_e) {
        ok = false;
      }
      if (ok && offline) {
        global.location.reload();
        return;
      }
      offline = !ok;
      if (banner) banner.hidden = ok;
      timer = global.setTimeout(check, offline ? OFFLINE_CHECK_MS : ONLINE_CHECK_MS);
    };
    timer = global.setTimeout(check, ONLINE_CHECK_MS);
    // a phone wakes the page after a while away: check at once
    doc.addEventListener("visibilitychange", () => {
      if (doc.hidden || !timer) return;
      global.clearTimeout(timer);
      void check();
    });
  }
})(window);
