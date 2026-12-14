/**
 * Чистые функции service worker (W7).
 * Шаблон только вешает их на события self; плагин вставляет файл в шаблон, срезая export.
 */

/**
 * @param {URL} url
 * @param {string} method
 * @param {string} mode
 * @param {string} origin
 * @returns {"shell" | "asset" | "pass"}
 */
export function routeFor(url, method, mode, origin) {
  if (url.origin !== origin) return "pass";
  if (method !== "GET") return "pass";
  if (url.pathname === "/api" || url.pathname.startsWith("/api/")) return "pass";
  if (mode === "navigate") {
    if (url.pathname === "/w" || url.pathname.startsWith("/w/")) return "shell";
    return "pass";
  }
  if (url.pathname.startsWith("/assets/")) return "asset";
  return "pass";
}

/**
 * @param {CacheStorage} caches
 * @param {string} version
 * @param {string[]} urls
 * @returns {Promise<void>}
 */
export async function installVersion(caches, version, urls) {
  const cache = await caches.open("bulat-w-" + version);
  await cache.addAll(urls);
}

/**
 * @param {CacheStorage} caches
 * @param {string} version
 * @param {() => Promise<void>} claim
 * @returns {Promise<void>}
 */
export async function activateVersion(caches, version, claim) {
  const myCache = "bulat-w-" + version;
  const keys = await caches.keys();
  for (const key of keys) {
    if (key.startsWith("bulat-w-") && key !== myCache) {
      await caches.delete(key);
    }
  }
  await claim();
}

/**
 * @param {unknown} data
 * @param {() => Promise<void>} skipWaiting
 * @returns {void}
 */
export function onSwMessage(data, skipWaiting) {
  if (typeof data === "object" && data !== null && /** @type {{type?: unknown}} */ (data).type === "skip-waiting") {
    void skipWaiting();
  }
}
