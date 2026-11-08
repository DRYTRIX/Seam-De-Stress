(function () {
  const banner = document.querySelector("[data-pwa-install]");
  if (!banner) return;

  const STORAGE_KEY = "sds-pwa-install-dismissed";
  if (localStorage.getItem(STORAGE_KEY) === "1") return;

  const isStandalone =
    window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;
  if (isStandalone) return;

  const androidPanel = banner.querySelector("[data-pwa-android]");
  const iosPanel = banner.querySelector("[data-pwa-ios]");
  const dismissBtn = banner.querySelector("[data-pwa-dismiss]");
  const installBtn = banner.querySelector("[data-pwa-install-btn]");

  const isIos =
    /iphone|ipad|ipod/i.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

  let deferredPrompt = null;

  const show = () => {
    banner.classList.remove("d-none");
  };

  dismissBtn?.addEventListener("click", () => {
    localStorage.setItem(STORAGE_KEY, "1");
    banner.classList.add("d-none");
  });

  installBtn?.addEventListener("click", async () => {
    if (!deferredPrompt) return;
    deferredPrompt.prompt();
    try {
      await deferredPrompt.userChoice;
    } catch {
      /* ignore */
    }
    deferredPrompt = null;
    localStorage.setItem(STORAGE_KEY, "1");
    banner.classList.add("d-none");
  });

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredPrompt = event;
    if (androidPanel) androidPanel.classList.remove("d-none");
    if (iosPanel) iosPanel.classList.add("d-none");
    show();
  });

  if (isIos) {
    if (iosPanel) iosPanel.classList.remove("d-none");
    if (androidPanel) androidPanel.classList.add("d-none");
    show();
  }
})();
