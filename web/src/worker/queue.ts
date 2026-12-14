import { openWorkerDb, promisifyRequest, waitTx } from "./db";
import { cachedGet, deleteMeta } from "./offline-cache";
import { timerKey } from "./timers";

export async function rekeyOwners(fromPrefix: string, to: string): Promise<number> {
  const db = await openWorkerDb();
  let count = 0;
  try {
    const tx = db.transaction(["queue", "rejected", "timers"], "readwrite");
    const stores = ["queue", "rejected", "timers"] as const;
    await new Promise<void>((resolve, reject) => {
      let storeIndex = 0;
      const scan = () => {
        if (storeIndex >= stores.length) { resolve(); return; }
        const storeName = stores[storeIndex++]!;
        const request = tx.objectStore(storeName).openCursor();
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
          const cursor = request.result;
          if (!cursor) { scan(); return; }
          const value = cursor.value as { owner?: string; key?: string; workerId?: string; orderId?: string; sectionId?: string };
          if (value.owner?.startsWith(fromPrefix) && value.owner !== to) {
            if (storeName === "timers" && value.key && value.workerId && value.orderId && value.sectionId) {
              const nextKey = timerKey(to, value.workerId, value.orderId, value.sectionId);
              const target = tx.objectStore(storeName).get(nextKey);
              target.onerror = () => reject(target.error);
              target.onsuccess = () => {
                if (target.result !== undefined) {
                  cursor.continue();
                  return;
                }
                value.owner = to;
                value.key = nextKey;
                cursor.delete();
                tx.objectStore(storeName).put(value);
                count++;
                cursor.continue();
              };
              return;
            }
            value.owner = to;
            cursor.update(value);
            count++;
          }
          cursor.continue();
        };
      };
      scan();
    });
    await waitTx(tx);
    return count;
  } finally {
    db.close();
  }
}

export type Channel = "worker" | "tablet" | "master";

export interface QueueItem {
  id: string;
  channel: Channel;
  owner: string;
  // Feedback (plan 42): devices send to /worker/feedback, the master (a human) to /feedback. Its attachments (plan 44)
  // follow it as separate items on .../files with the body { id, feedback_id, name, mime, bytes: ArrayBuffer }.
  path:
    | "/worker/time-entries"
    | "/time-entries"
    | "/worker/feedback"
    | "/feedback"
    | `/worker/feedback/${string}/files`
    | `/feedback/${string}/files`
    | `/worker/tasks/${string}/start`
    | `/worker/tasks/${string}/submit`
    | `/worker/tasks/${string}/block`;
  body: Record<string, unknown>;
  createdAt: number;
  attempts: number;
  nextAt: number;
}

export interface RejectedItem extends QueueItem {
  status: number;
  code: string;
  rejectedAt: number;
}

export type Sender = (item: QueueItem) => Promise<{ status: number; code: string | null }>;

export const BACKOFF_MS = [30000, 60000, 120000, 300000];
export const QUEUE_EVENT = "bulat-queue";

const activeFlushes = new Set<string>();

const FILE_PATH = /^\/(?:worker\/)?feedback\/[^/]+\/files$/;

// An attachment of a feedback (plan 44): it goes as multipart, not as JSON.
export function isFileItem(item: Pick<QueueItem, "path">): boolean {
  return FILE_PATH.test(item.path);
}

const TASK_PATH = /^\/worker\/tasks\/([^/]+)\/(start|submit|block)$/;

// A task action (plan 53) goes to /worker/tasks/<id>/<action>; the server answers with the task, so the id the sender
// waits for is the task id from the path, not an id inside the body.
export function taskAction(path: string): { taskId: string; action: "start" | "submit" | "block" } | null {
  const match = TASK_PATH.exec(path);
  return match ? { taskId: match[1]!, action: match[2] as "start" | "submit" | "block" } : null;
}

type NewItem = Pick<QueueItem, "id" | "channel" | "owner" | "path" | "body">;

// Several items in one transaction, in the given order: createdAt = now + i, so a feedback queued with its files
// stays ahead of them (flush goes by the createdAt index, and a head in backoff holds the rest). An id already in the
// queue is skipped, so a repeat adds nothing.
export async function enqueueAll(items: NewItem[], now: number): Promise<void> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("queue", "readwrite");
    const store = tx.objectStore("queue");
    for (const [i, item] of items.entries()) {
      const existing = await promisifyRequest(store.get(item.id));
      if (existing) continue;
      const createdAt = now + i;
      store.put({
        id: item.id,
        channel: item.channel,
        owner: item.owner,
        path: item.path,
        body: item.body,
        createdAt,
        attempts: 0,
        nextAt: createdAt,
      });
    }
    await waitTx(tx);
  } finally {
    db.close();
  }
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(new Event(QUEUE_EVENT));
  }
}

export async function enqueue(item: NewItem, now: number): Promise<void> {
  await enqueueAll([item], now);
}

export async function pending(owner?: string): Promise<QueueItem[]> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("queue", "readonly");
    const store = tx.objectStore("queue");
    const index = store.index("createdAt");
    const all: QueueItem[] = await promisifyRequest(index.getAll());
    if (owner !== undefined) {
      return all.filter((item) => item.owner === owner);
    }
    return all;
  } finally {
    db.close();
  }
}

export async function resetBackoff(owner: string, channel: Channel, now: number): Promise<number> {
  const db = await openWorkerDb();
  let count = 0;
  try {
    const tx = db.transaction("queue", "readwrite");
    const request = tx.objectStore("queue").openCursor();
    await new Promise<void>((resolve, reject) => {
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        const cursor = request.result;
        if (!cursor) { resolve(); return; }
        const item = cursor.value as QueueItem;
        if (item.owner === owner && item.channel === channel && item.nextAt > now) {
          cursor.update({ ...item, nextAt: now });
          count++;
        }
        cursor.continue();
      };
    });
    await waitTx(tx);
    return count;
  } finally {
    db.close();
  }
}

export async function rejectedItems(owner?: string): Promise<RejectedItem[]> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("rejected", "readonly");
    const store = tx.objectStore("rejected");
    const all: RejectedItem[] = await promisifyRequest(store.getAll());
    if (owner !== undefined) {
      return all.filter((item) => item.owner === owner);
    }
    return all;
  } finally {
    db.close();
  }
}

export async function dismissRejected(id: string): Promise<void> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("rejected", "readwrite");
    tx.objectStore("rejected").delete(id);
    await waitTx(tx);
  } finally {
    db.close();
  }
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(new Event(QUEUE_EVENT));
  }
}

export async function flush({
  owner,
  channel,
  send,
  now,
}: {
  owner: string;
  channel?: Channel;
  send: Sender;
  now: number;
}): Promise<{
  sent: number;
  rejected: number;
  stopped: "done" | "unauthorized" | "backoff" | "busy";
}> {
  const lockKey = owner;
  if (activeFlushes.has(lockKey)) {
    return { sent: 0, rejected: 0, stopped: "busy" };
  }
  activeFlushes.add(lockKey);
  let rejected = 0;

  try {
    const allPending = await pending(owner);
    const items = channel !== undefined
      ? allPending.filter((item) => item.channel === channel)
      : allPending;

    if (items.length === 0) {
      return { sent: 0, rejected: 0, stopped: "done" };
    }

    // Head of queue in backoff holds the others
    const head = items[0];
    if (head && head.nextAt > now) {
      return { sent: 0, rejected: 0, stopped: "backoff" };
    }

    let sent = 0;

    for (const item of items) {
      if (item.nextAt > now) {
        return { sent, rejected, stopped: "backoff" };
      }

      const res = await send(item);

      if (res.status === 200 || res.status === 201) {
        const db = await openWorkerDb();
        try {
          const tx = db.transaction("queue", "readwrite");
          tx.objectStore("queue").delete(item.id);
          await waitTx(tx);
        } finally {
          db.close();
        }
        sent++;
      } else if (res.status === 401) {
        // 401 stops and keeps items; attempts unchanged
        return { sent, rejected, stopped: "unauthorized" };
      } else if (res.status === 0 || res.status === 429 || (res.status >= 500 && res.status < 600)) {
        // Network error, 429, or server error -> backoff
        const newAttempts = item.attempts + 1;
        const backoffIndex = Math.min(newAttempts - 1, BACKOFF_MS.length - 1);
        const backoffMs = BACKOFF_MS[backoffIndex] ?? 300000;
        const nextAt = now + backoffMs;

        const db = await openWorkerDb();
        try {
          const tx = db.transaction("queue", "readwrite");
          const updated: QueueItem = {
            ...item,
            attempts: newAttempts,
            nextAt,
          };
          tx.objectStore("queue").put(updated);
          await waitTx(tx);
        } finally {
          db.close();
        }
        return { sent, rejected, stopped: "backoff" };
      } else {
        // 403, 404, 409, 422 and other 4xx -> rejected and do not block
        const db = await openWorkerDb();
        try {
          const tx = db.transaction(["queue", "rejected"], "readwrite");
          try {
            tx.objectStore("queue").delete(item.id);
            const rejItem: RejectedItem = {
              ...item,
              status: res.status,
              code: res.code ?? "unknown",
              rejectedAt: now,
            };
            tx.objectStore("rejected").put(rejItem);
            await waitTx(tx);
          } catch (err) {
            try {
              tx.abort();
            } catch {
              // ignore
            }
            throw err;
          }
        } finally {
          db.close();
        }
        rejected++;
        // A rejected task action rolls back the status in the cache by itself, whatever screen is open: the list is
        // read again from the server; when that fails the cached list is dropped (no list, no false status).
        if (taskAction(item.path) !== null && item.channel !== "master") {
          const tablet = item.channel === "tablet";
          const worker = tablet ? item.body.worker_id : item.owner.split(":")[1];
          if (typeof worker === "string") {
            try {
              await cachedGet(item.channel, tablet ? `/worker/tasks?worker_id=${worker}` : "/worker/tasks", `tasks:${worker}`);
            } catch {
              try {
                await deleteMeta(`tasks:${worker}`);
              } catch (err) {
                console.error("worker_task_cache_rollback_failed", err);
              }
            }
          }
        }
      }
    }

    return { sent, rejected, stopped: "done" };
  } finally {
    activeFlushes.delete(lockKey);
    if (rejected > 0 && typeof window !== "undefined") {
      // Screens showing server state (the task list) read again, on every way out of the flush.
      setTimeout(() => window.dispatchEvent(new Event(QUEUE_EVENT)), 0);
    }
  }
}
