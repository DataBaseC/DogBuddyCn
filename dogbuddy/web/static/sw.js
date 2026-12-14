/* DogBuddyCn Harness — service worker (offline app shell; API always network).
   Served from /sw.js with Service-Worker-Allowed: / so it controls the root scope.
   Server-side API responses are never cached; only static shell assets. */
const VERSION = 'dogbuddy-v0.32.0';
const SHELL = [
  '/',
  '/assets/css/base.css',
  '/assets/css/views.css',
  '/assets/css/harness.css',
  '/assets/js/index.bundle.js',
  '/assets/manifest.webmanifest',
  '/assets/icons/icon-192.png',
  '/assets/icons/icon-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(VERSION);
    await Promise.all(SHELL.map(async (url) => {
      try { await cache.add(new Request(url, { cache: 'reload' })); } catch (e) { /* best effort */ }
    }));
    self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // API / SSE / auth / downloads: always live network.
  if (url.pathname.startsWith('/api/') || url.pathname === '/sw.js') return;

  // Navigations: network first, fall back to cached shell.
  if (req.mode === 'navigate') {
    event.respondWith((async () => {
      try {
        const fresh = await fetch(req);
        const cache = await caches.open(VERSION);
        cache.put('/', fresh.clone()).catch(() => {});
        return fresh;
      } catch (e) {
        const cache = await caches.open(VERSION);
        const cached = await cache.match('/');
        return cached || Response.error();
      }
    })());
    return;
  }

  // Static assets: cache-first, refresh in background.
  if (url.pathname.startsWith('/assets/')) {
    event.respondWith((async () => {
      const cache = await caches.open(VERSION);
      const cached = await cache.match(req, { ignoreSearch: true });
      if (cached) return cached;
      try {
        const fresh = await fetch(req);
        if (fresh && fresh.ok) cache.put(req, fresh.clone()).catch(() => {});
        return fresh;
      } catch (e) {
        return cached || Response.error();
      }
    })());
  }
});
