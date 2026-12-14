import { ApiError } from "../api/client";
import { openWorkerDb, promisifyRequest, waitTx } from "./db";
import { getDeviceSid, type DeviceKind } from "./device-session";
import { workerFetch } from "./worker-client";

interface MetaRecord<T> {
  key: string;
  value: T;
  sid: string | null;
}

async function getMeta<T>(kind: DeviceKind, key: string): Promise<T | undefined> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("meta", "readonly");
    const store = tx.objectStore("meta");
    const record = await promisifyRequest<MetaRecord<T> | undefined>(store.get(key));
    return record && record.sid === getDeviceSid(kind) ? record.value : undefined;
  } finally {
    db.close();
  }
}

async function putMeta<T>(kind: DeviceKind, key: string, value: T): Promise<void> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("meta", "readwrite");
    tx.objectStore("meta").put({ key, value, sid: getDeviceSid(kind) });
    await waitTx(tx);
  } finally {
    db.close();
  }
}

export async function deleteMeta(key: string): Promise<void> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("meta", "readwrite");
    tx.objectStore("meta").delete(key);
    await waitTx(tx);
  } finally {
    db.close();
  }
}

/**
 * Performs a cached GET request for worker endpoints.
 * When offline, server error (>= 500), or non-JSON response occurs, serves cached value from IndexedDB meta store if available.
 * On 401 or 404, clears the cached entry from meta store.
 */
export async function cachedGet<T>(
  kind: DeviceKind,
  path: string,
  key: string,
): Promise<{ data: T; cached: boolean }> {
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    const cached = await getMeta<T>(kind, key);
    if (cached !== undefined) {
      return { data: cached, cached: true };
    }
    throw new ApiError(0, "network_error", null);
  }

  try {
    const data = await workerFetch<T>(kind, path);
    await putMeta(kind, key, data);
    return { data, cached: false };
  } catch (err: unknown) {
    if (err instanceof ApiError) {
      if (err.status === 401 || err.status === 404) {
        await deleteMeta(key);
        throw err;
      }
      if (err.status === 0 || err.status >= 500) {
        const cached = await getMeta<T>(kind, key);
        if (cached !== undefined) {
          return { data: cached, cached: true };
        }
        if (err.status >= 500) {
          throw err;
        }
        throw new ApiError(0, "network_error", null);
      }
      throw err;
    }
    const cached = await getMeta<T>(kind, key);
    if (cached !== undefined) {
      return { data: cached, cached: true };
    }
    throw new ApiError(0, "network_error", null);
  }
}

// Changes a cached value in place (the task list after an action queued on the device); nothing cached, nothing done.
export async function updateCached<T>(kind: DeviceKind, key: string, change: (value: T) => T): Promise<void> {
  const current = await getMeta<T>(kind, key);
  if (current !== undefined) await putMeta(kind, key, change(current));
}

export async function readCached<T>(kind: DeviceKind, key: string): Promise<T | undefined> {
  return getMeta<T>(kind, key);
}
