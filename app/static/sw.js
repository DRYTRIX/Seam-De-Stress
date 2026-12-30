/* Seam(De)Stress staff PWA — caches static shell assets only. */
const CACHE_NAME = "sds-shell-v4";
const PRECACHE = [
  "/static/css/app.css",
  "/static/css/fonts.css",
  "/static/js/app.js",
  "/static/vendor/bootstrap/bootstrap.min.css",
  "/static/vendor/bootstrap/bootstrap.bundle.min.js",
  "/static/vendor/bootstrap-icons/bootstrap-icons.min.css",
  "/static/vendor/htmx/htmx.min.js",
  "/static/images/logo-icon.svg",
  "/static/images/logo-mark-light.svg",
  "/static/images/pwa/icon-192.png",
  "/static/fonts/hanken-grotesk/hanken-grotesk-latin-400-normal.woff2",
  "/static/fonts/hanken-grotesk/hanken-grotesk-latin-500-normal.woff2",
  "/static/fonts/hanken-grotesk/hanken-grotesk-latin-600-normal.woff2",
  "/static/fonts/hanken-grotesk/hanken-grotesk-latin-700-normal.woff2",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  const isDocument =
    request.mode === "navigate" ||
    (request.headers.get("accept") || "").includes("text/html");

  if (isDocument) {
    // Always prefer the network for authenticated HTML pages.
    event.respondWith(
      fetch(request).catch(() =>
        new Response(
          "<!DOCTYPE html><title>Offline</title><p>Seam(De)Stress needs a network connection.</p>",
          { headers: { "Content-Type": "text/html; charset=utf-8" } }
        )
      )
    );
    return;
  }

  if (!url.pathname.startsWith("/static/")) return;

  event.respondWith(
    caches.match(request).then((cached) => {
      const fetched = fetch(request)
        .then((response) => {
          if (response.ok) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
          }
          return response;
        })
        .catch(() => cached);
      return cached || fetched;
    })
  );
});
