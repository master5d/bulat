/**
 * Шаблон service worker приложения рабочего Булат (W7).
 * Содержимое sw-core.js, версия и precache подставляются плагином pwa-plugin.mjs при сборке.
 */

const VERSION = "__SW_VERSION__";
const PRECACHE = __PRECACHE__;

/* __SW_CORE__ */

self.addEventListener("install", (event) => {
  event.waitUntil(installVersion(self.caches, VERSION, ["/w/", ...PRECACHE]));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(activateVersion(self.caches, VERSION, () => self.clients.claim()));
});

self.addEventListener("message", (event) => {
  onSwMessage(event.data, () => self.skipWaiting());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  const route = routeFor(url, event.request.method, event.request.mode, self.location.origin);
  if (route === "pass") {
    return;
  }
  if (route === "shell") {
    event.respondWith(
      (async () => {
        try {
          const controller = new AbortController();
          const timer = setTimeout(() => controller.abort(), 4000);
          const res = await fetch(event.request, { signal: controller.signal });
          clearTimeout(timer);
          if (res.ok) return res;
        } catch (_) {
          // network error or timeout
        }
        const cache = await self.caches.open("bulat-w-" + VERSION);
        const cached = await cache.match("/w/");
        if (cached) return cached;
        return new Response("Нет связи", { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
      })(),
    );
    return;
  }
  if (route === "asset") {
    event.respondWith(
      (async () => {
        const cache = await self.caches.open("bulat-w-" + VERSION);
        const cached = await cache.match(event.request);
        if (cached) return cached;
        return fetch(event.request);
      })(),
    );
  }
});
