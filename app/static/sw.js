// Keeps the page available at the pool without a network.
// Network first; the saved copy is used if nothing arrives within 4 seconds.
const CACHE = "apnea-deck-1", PATHS = ["/", "/icon.svg", "/manifest.webmanifest"];
self.addEventListener("install", e => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then(c => c.addAll(PATHS))); });
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url), path = url.pathname;
  if (e.request.method !== "GET" || url.origin !== location.origin || !PATHS.includes(path)) return;
  const network = fetch(e.request).then(r => {
    // A login page or an error must not replace the saved copy
    if (r.ok && !r.redirected) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(path, copy)); }
    return r;
  });
  const saved = () => caches.match(path);
  e.respondWith(Promise.race([network, new Promise(r => setTimeout(r, 4000))])
    .then(r => r || saved().then(c => c || network), () => saved().then(c => c || Response.error())));
});
