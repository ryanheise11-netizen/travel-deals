/* MSP Deals offline cache.
   - deals.json: network first (always try for the newest prices), last copy when offline.
   - the page itself (html/css/js/icons): served from cache instantly, refreshed in the background.
   Bump VERSION when the list of shell files changes. */
const VERSION = "msp-deals-v3";
const SHELL = ["./", "index.html", "styles.css", "app.js", "manifest.webmanifest", "icon-180.png", "icon-192.png", "icon-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return; // fonts, map tiles, photos: let the browser handle them

  const dataFile = url.pathname.match(/\/data\/(deals|cruises)\.json$/);
  if (dataFile) {
    const key = `data/${dataFile[1]}.json`;
    e.respondWith(
      fetch(req).then((res) => {
        if (res.ok) { const copy = res.clone(); caches.open(VERSION).then((c) => c.put(key, copy)); }
        return res;
      }).catch(() => caches.match(key))
    );
    return;
  }

  // Stale-while-revalidate for the page shell
  e.respondWith(
    caches.open(VERSION).then((c) => c.match(req, { ignoreSearch: req.mode === "navigate" }).then((hit) => {
      const net = fetch(req).then((res) => { if (res.ok) c.put(req, res.clone()); return res; }).catch(() => hit);
      return hit || net;
    }))
  );
});
