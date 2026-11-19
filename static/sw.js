/* Daedalus app-shell service worker. Static assets are cached; HTML and API stay network-first. */
const CACHE = "daedalus-shell-v11";
const PRECACHE = [
  "/",
  "/static/astrovect-logo-128.png",
  "/static/astrovect-logo-128.webp",
  "/static/favicon-32.png",
  "/static/pwa-192.png",
  "/static/pwa-512.png",
  "/static/present.js",
  "/static/chat-list.js",
  "/static/fonts/instrument-sans-400.woff2",
  "/static/fonts/ibm-plex-mono-400.woff2",
  "/static/fonts/nova-square-400.woff2",
  "/manifest.webmanifest"
];

self.addEventListener("install", function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) { return cache.addAll(PRECACHE); }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener("fetch", function (event) {
  const req = event.request;
  if (req.method !== "GET") return;
  let url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;
  const path = url.pathname;
  if (path === "/sw.js") return;
  if (path.indexOf("/static/") === 0 || path === "/manifest.webmanifest" || path === "/favicon.ico") {
    event.respondWith(
      caches.match(req).then(function (hit) {
        if (hit) return hit;
        return fetch(req).then(function (res) {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then(function (cache) { cache.put(req, copy); });
          }
          return res;
        });
      })
    );
    return;
  }
  if (req.mode === "navigate" || path === "/") {
    event.respondWith(fetch(req).catch(function () { return caches.match("/"); }));
  }
});
