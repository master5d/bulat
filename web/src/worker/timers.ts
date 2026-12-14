import { openWorkerDb, promisifyRequest, waitTx } from "./db";
import { newId } from "./new-id";
import { QUEUE_EVENT, type QueueItem } from "./queue";
import { shopDay } from "./shop-day";

export interface TimerSegment {
  start: number;
  end: number | null;
}

export interface Timer {
  key: string;
  channel: "worker" | "tablet";
  owner: string;
  workerId: string;
  orderId: string;
  sectionId: string;
  segments: TimerSegment[];
}

export const FORGOTTEN_MS = 12 * 3_600_000;

const QUANTITY_REGEX = /^\d+(\.\d{1,3})?$/;

export function timerKey(
  owner: string,
  workerId: string,
  orderId: string,
  sectionId: string,
): string {
  return `${owner}:${workerId}:${orderId}:${sectionId}`;
}

export function elapsedMs(timer: Timer, now: number): number {
  let total = 0;
  for (const seg of timer.segments) {
    if (seg.end !== null) {
      total += Math.max(0, seg.end - seg.start);
    } else {
      total += Math.max(0, now - seg.start);
    }
  }
  return total;
}

export function isForgotten(timer: Timer, now: number): boolean {
  const last = timer.segments[timer.segments.length - 1];
  if (!last || last.end !== null) return false;
  return now - last.start > FORGOTTEN_MS;
}

export async function timersOf(owner: string, workerId?: string): Promise<Timer[]> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("timers", "readonly");
    const store = tx.objectStore("timers");
    const all: Timer[] = await promisifyRequest(store.getAll());
    return all.filter((t) => t.owner === owner && (workerId === undefined || t.workerId === workerId));
  } finally {
    db.close();
  }
}

export async function runningTimer(owner: string, workerId?: string): Promise<Timer | null> {
  const timers = await timersOf(owner, workerId);
  for (const t of timers) {
    const last = t.segments[t.segments.length - 1];
    if (last && last.end === null) {
      return t;
    }
  }
  return null;
}

export async function startTimer(
  opts: {
    owner: string;
    workerId: string;
    orderId: string;
    sectionId: string;
    channel: "worker" | "tablet";
  },
  now: number,
): Promise<Timer> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("timers", "readwrite");
    const store = tx.objectStore("timers");
    const all: Timer[] = await promisifyRequest(store.getAll());

    const running = all.find((t) => {
      const last = t.segments[t.segments.length - 1];
      return (
        t.owner === opts.owner &&
        t.workerId === opts.workerId &&
        last !== undefined &&
        last.end === null
      );
    });
    if (running) {
      throw new Error("timer_running_elsewhere");
    }

    const key = timerKey(opts.owner, opts.workerId, opts.orderId, opts.sectionId);
    const existing: Timer | undefined = await promisifyRequest(store.get(key));

    let timer: Timer;
    if (existing) {
      existing.channel = opts.channel;
      existing.segments.push({ start: now, end: null });
      timer = existing;
    } else {
      timer = {
        key,
        channel: opts.channel,
        owner: opts.owner,
        workerId: opts.workerId,
        orderId: opts.orderId,
        sectionId: opts.sectionId,
        segments: [{ start: now, end: null }],
      };
    }
    store.put(timer);
    await waitTx(tx);
    return timer;
  } finally {
    db.close();
  }
}

export async function pauseTimer(key: string, now: number, end?: number): Promise<Timer> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction(["timers", "queue"], "readwrite");
    const timersStore = tx.objectStore("timers");
    const queueStore = tx.objectStore("queue");

    const timer: Timer | undefined = await promisifyRequest(timersStore.get(key));
    if (!timer) {
      throw new Error("timer_not_found");
    }

    const lastSeg = timer.segments[timer.segments.length - 1];
    if (!lastSeg || lastSeg.end !== null) {
      return timer;
    }

    if (isForgotten(timer, now) && end === undefined) {
      throw new Error("invalid_end");
    }

    const closeEnd = end ?? now;
    if (closeEnd < lastSeg.start || closeEnd > now) {
      throw new Error("invalid_end");
    }

    lastSeg.end = closeEnd;

    const entryId = newId();
    const queueItem: QueueItem = {
      id: entryId,
      channel: timer.channel,
      owner: timer.owner,
      path: "/worker/time-entries",
      body: {
        id: entryId,
        order_id: timer.orderId,
        section_id: timer.sectionId,
        worker_id: timer.workerId,
        started_at: new Date(lastSeg.start).toISOString(),
        ended_at: new Date(closeEnd).toISOString(),
      },
      createdAt: now,
      attempts: 0,
      nextAt: now,
    };

    try {
      timersStore.put(timer);
      queueStore.put(queueItem);
      await waitTx(tx);
    } catch (err) {
      try {
        tx.abort();
      } catch {
        // ignore
      }
      throw err;
    }

    if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
      window.dispatchEvent(new Event(QUEUE_EVENT));
    }

    return timer;
  } finally {
    db.close();
  }
}

export async function resumeTimer(key: string, now: number): Promise<Timer> {
  const db = await openWorkerDb();
  try {
    const tx = db.transaction("timers", "readwrite");
    const store = tx.objectStore("timers");

    const timer: Timer | undefined = await promisifyRequest(store.get(key));
    if (!timer) {
      throw new Error("timer_not_found");
    }

    const all: Timer[] = await promisifyRequest(store.getAll());
    const running = all.find((t) => {
      const last = t.segments[t.segments.length - 1];
      return (
        t.owner === timer.owner &&
        t.workerId === timer.workerId &&
        last !== undefined &&
        last.end === null
      );
    });
    if (running) {
      throw new Error("timer_running_elsewhere");
    }

    const lastSeg = timer.segments[timer.segments.length - 1];
    if (!lastSeg || lastSeg.end !== null) {
      timer.segments.push({ start: now, end: null });
    }

    store.put(timer);
    await waitTx(tx);
    return timer;
  } finally {
    db.close();
  }
}

export async function finishTimer(
  key: string,
  now: number,
  opts?: { end?: number; quantity?: string; timezone?: string },
): Promise<void> {
  if (opts?.quantity !== undefined && opts?.quantity !== null) {
    if (!QUANTITY_REGEX.test(opts.quantity) || parseFloat(opts.quantity) <= 0) {
      throw new Error("invalid_quantity");
    }
    if (!opts.timezone) {
      throw new Error("missing_timezone");
    }
  }

  const db = await openWorkerDb();
  try {
    const tx = db.transaction(["timers", "queue"], "readwrite");
    const timersStore = tx.objectStore("timers");
    const queueStore = tx.objectStore("queue");

    const timer: Timer | undefined = await promisifyRequest(timersStore.get(key));
    if (!timer) {
      throw new Error("timer_not_found");
    }

    const lastSeg = timer.segments[timer.segments.length - 1];
    let hasInterval = false;
    let intervalStart = 0;
    let intervalEnd = 0;

    if (lastSeg && lastSeg.end === null) {
      if (isForgotten(timer, now) && (opts?.end === undefined || opts?.end === null)) {
        throw new Error("invalid_end");
      }

      const closeEnd = opts?.end ?? now;
      if (closeEnd < lastSeg.start || closeEnd > now) {
        throw new Error("invalid_end");
      }

      lastSeg.end = closeEnd;
      hasInterval = true;
      intervalStart = lastSeg.start;
      intervalEnd = closeEnd;
    }

    try {
      if (hasInterval) {
        const entryId = newId();
        const intervalItem: QueueItem = {
          id: entryId,
          channel: timer.channel,
          owner: timer.owner,
          path: "/worker/time-entries",
          body: {
            id: entryId,
            order_id: timer.orderId,
            section_id: timer.sectionId,
            worker_id: timer.workerId,
            started_at: new Date(intervalStart).toISOString(),
            ended_at: new Date(intervalEnd).toISOString(),
          },
          createdAt: now,
          attempts: 0,
          nextAt: now,
        };
        queueStore.put(intervalItem);
      }

      if (opts?.quantity !== undefined && opts?.quantity !== null) {
        if (!lastSeg) {
          throw new Error("timer_not_found");
        }
        const workDate = shopDay(opts.timezone!, lastSeg.start);
        const quantityId = newId();
        const quantityItem: QueueItem = {
          id: quantityId,
          channel: timer.channel,
          owner: timer.owner,
          path: "/worker/time-entries",
          body: {
            id: quantityId,
            order_id: timer.orderId,
            section_id: timer.sectionId,
            worker_id: timer.workerId,
            work_date: workDate,
            quantity: opts.quantity,
          },
          createdAt: hasInterval ? now + 1 : now,
          attempts: 0,
          nextAt: now,
        };
        queueStore.put(quantityItem);
      }

      timersStore.delete(key);
      await waitTx(tx);
    } catch (err) {
      try {
        tx.abort();
      } catch {
        // ignore
      }
      throw err;
    }

    if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
      window.dispatchEvent(new Event(QUEUE_EVENT));
    }
  } finally {
    db.close();
  }
}
