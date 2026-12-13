// Monidio Media — Online-only PWA Service Worker (PRD NF-2 / §12).
// Satisfies browser PWA installability without caching authenticated API or HTML responses.
self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (
    url.origin !== self.location.origin ||
    url.pathname.startsWith('/api/') ||
    url.pathname.startsWith('/healthz') ||
    url.pathname.startsWith('/cdn-cgi/')
  ) {
    return;
  }
  event.respondWith(fetch(req));
});
