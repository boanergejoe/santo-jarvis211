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
const CACHE = 'santo-shell-v12';
const SHELL = [
  '/',
  '/login',
  '/core.js',
  '/avatar-mesh.js',
  '/avatar.js',
  '/manifest.webmanifest',
  '/icon-192.png',
  '/icon-512.png',
  '/icon-180.png',
  '/santo.svg',
  '/icon-maskable-192.png',
  '/icon-maskable-512.png',
  '/hologram/jarvis_core_cyan.png',
  '/hologram/jarvis_core_gold.png',
  '/hologram/jarvis_male_hologram.png',
  '/hologram/jarvis_male_hologram_purple.png',
  '/hologram/jarvis_male_hologram_gold.png'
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

function isLive(url) {
  const p = url.pathname;
  // APIs and uploads carry secrets or side effects. /login is a STATIC page —
  // its POST endpoint is a different method and is never intercepted here.
  return p.startsWith('/api/') || p.startsWith('/uploads/')
      || p === '/auto-login';
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || isLive(url)) return;

  // Navigations: fresh page when online, cached shell when the PC is asleep.
  // Query strings (share targets) never become cache keys; they fall back to
  // the clean '/login' or '/' shell.
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req).then((res) => {
        if (res.ok && !url.search && SHELL.includes(url.pathname)) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(url.pathname, copy));
        }
        return res;
      }).catch(async () =>
        (await caches.match(url.pathname)) || (await caches.match('/'))
        || Response.error())
    );
    return;
  }

  // Static shell assets: cache first; a new build gets a new CACHE name.
  if (SHELL.includes(url.pathname) && !url.search) {
    event.respondWith(
      caches.match(url.pathname).then((hit) => hit || fetch(req).then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(url.pathname, copy));
        }
        return res;
      }))
    );
    return;
  }

  // Anything else is live data (or an unknown URL). Fetch it, but never keep
  // it: an offline shell must not become a cache of tokens or commands.
  event.respondWith(fetch(req));
});
