// Minimal service worker: caches the app shell so the PWA installs and opens fast.
// API calls and photos always go to the network (fresh data).
const CACHE = "dulap-v10";
const SHELL = [
  "/static/css/app.css",
  "/static/js/common.js",
  "/static/js/today.js",
  "/static/js/trip.js",
  "/static/js/outfit-card.js",
  "/static/js/wardrobe.js",
  "/static/js/add.js",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || !url.pathname.startsWith("/static/")) return;
  // network first, fall back to cache (so updates show up right after a deploy)
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return res;
      })
      .catch(() => caches.match(e.request)),
  );
});
