/*
 * S.A.N.T.O Remote — service worker.
 *
 * The rule here is simple and deliberate: ONLY the interface shell is cached.
 * Pairing keys, auth tokens, commands, uploads, downloads and history are
 * never cached — a stale token or a replayed command is worse than a slow load.
 *
 * A new shell version replaces the old cache on activate. The client listens
 * for `updatefound`, shows an "Apply update" notice, and posts SKIP_WAITING.
 */
const CACHE = 'santo-shell-v6';
const SHELL = [
  '/',
  '/login',
  '/core.js',
  '/manifest.webmanifest',
  '/icon-192.png',
  '/icon-512.png',
  '/icon-maskable-192.png',
  '/icon-maskable-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') self.skipWaiting();
});

function isApi(url) {
  const p = url.pathname;
  // /uploads/ links and /api replies carry secrets — never cache them.
  return p.startsWith('/api/') || p.startsWith('/uploads/')
      || p === '/login' || p === '/auto-login';
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET' || new URL(req.url).origin !== self.location.origin) return;

  // Never touch live data. A cached pairing key or command is a security bug.
  if (isApi(new URL(req.url))) return;

  const url = new URL(req.url);

  // Navigations: fresh page when online, cached shell when the PC is asleep.
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req).then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put('/', copy));
        }
        return res;
      }).catch(async () => (await caches.match('/')) || Response.error())
    );
    return;
  }

  // Static shell assets: cache first; a new build gets a new CACHE name.
  if (SHELL.includes(url.pathname)) {
    event.respondWith(
      caches.match(req).then((hit) => hit || fetch(req).then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(req, copy));
        }
        return res;
      }))
    );
    return;
  }

  // Anything else: try the network, fall back to the cache.
  event.respondWith(
    fetch(req).then((res) => {
      if (res.ok && !res.headers.get('Cache-Control')?.includes('no-store')) {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(req, copy));
      }
      return res;
    }).catch(async () => (await caches.match(req)) || Response.error())
  );
});
