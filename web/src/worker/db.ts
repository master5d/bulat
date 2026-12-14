export const DB_NAME = "bulat-worker";
export const DB_VERSION = 1;

/**
 * Promisifies an IDBRequest.
 */
export function promisifyRequest<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

/**
 * Waits for an IDBTransaction to complete or fail.
 */
export function waitTx(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new DOMException("Transaction error", "AbortError"));
    tx.onabort = () => reject(tx.error ?? new DOMException("Transaction aborted", "AbortError"));
  });
}

/**
 * Opens the IndexedDB database for worker queue, timers, and roster storage.
 */
export function openWorkerDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains("queue")) {
        const queueStore = db.createObjectStore("queue", { keyPath: "id" });
        queueStore.createIndex("createdAt", "createdAt", { unique: false });
      }
      if (!db.objectStoreNames.contains("timers")) {
        db.createObjectStore("timers", { keyPath: "key" });
      }
      if (!db.objectStoreNames.contains("rejected")) {
        db.createObjectStore("rejected", { keyPath: "id" });
      }
      if (!db.objectStoreNames.contains("roster")) {
        db.createObjectStore("roster", { keyPath: "worker_id" });
      }
      if (!db.objectStoreNames.contains("meta")) {
        db.createObjectStore("meta", { keyPath: "key" });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}
