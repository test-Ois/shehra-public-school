const CACHE_NAME = 'sps-v6';

// Intentionally small core shell so low-data mobile users never download the full gallery on install.
// Bump CACHE_NAME, CORE_SHELL ?v= params, and index.html ?v= params together on every CSS/JS change.
const CORE_SHELL = [
  './',
  './index.html',
  './offline.html',
  './css/styles.css?v=6',
  './js/main.js?v=6',
  './manifest.webmanifest',
  './public/images/branding/shehra-crest.svg',
  './public/images/branding/favicon-32.png',
  './public/images/branding/icon-192.png'
];

function isHomeNavigation(url) {
  const scopePath = new URL(self.registration.scope).pathname;
  return url.pathname === scopePath || url.pathname === `${scopePath}index.html`;
}

self.addEventListener('install', (event) => {
  // Reject install if precaching fails so the browser keeps the previous working SW and cache.
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(CORE_SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys
          .filter((key) => key !== CACHE_NAME)
          .map((key) => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  const accept = request.headers.get('accept') || '';
  const isHtml = request.mode === 'navigate' || accept.includes('text/html');

  if (isHtml) {
    const homeNav = isHomeNavigation(url);
    const cacheKey = homeNav ? './index.html' : request;

    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response && response.ok && response.type === 'basic') {
            const copy = response.clone();
            event.waitUntil(
              caches.open(CACHE_NAME)
                .then((cache) => cache.put(cacheKey, copy))
                .catch(() => {})
            );
          }
          return response;
        })
        .catch(() => {
          if (homeNav) {
            return caches.match('./index.html')
              .then((cached) => cached || caches.match('./offline.html'));
          }
          return caches.match(request)
            .then((cached) => cached || caches.match('./offline.html'));
        })
    );
    return;
  }

  // CSS and JS use stale-while-revalidate so updates propagate without breaking offline loads.
  const isStyleOrScript = url.pathname.endsWith('.css') || url.pathname.endsWith('.js');
  if (isStyleOrScript) {
    event.respondWith(
      caches.match(request).then((cached) => {
        const networkFetch = fetch(request)
          .then((response) => {
            if (response && response.ok && response.type === 'basic') {
              const copy = response.clone();
              event.waitUntil(
                caches.open(CACHE_NAME)
                  .then((cache) => cache.put(request, copy))
                  .catch(() => {})
              );
            }
            return response;
          })
          .catch(() => cached || Response.error());

        if (cached) {
          event.waitUntil(networkFetch);
          return cached;
        }
        return networkFetch;
      })
    );
    return;
  }

  // Static images and branding: cache-first with safe network fill.
  event.respondWith(
    caches.match(request).then((cached) => {
      if (cached) return cached;
      return fetch(request)
        .then((response) => {
          if (response && response.ok && response.type === 'basic') {
            const copy = response.clone();
            event.waitUntil(
              caches.open(CACHE_NAME)
                .then((cache) => cache.put(request, copy))
                .catch(() => {})
            );
          }
          return response;
        })
        .catch(() => Response.error());
    })
  );
});
