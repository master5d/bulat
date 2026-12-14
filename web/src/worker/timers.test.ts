import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DB_NAME } from "./db";
import { pending } from "./queue";
import {
  elapsedMs,
  finishTimer,
  FORGOTTEN_MS,
  isForgotten,
  pauseTimer,
  startTimer,
  timersOf,
  type Timer,
} from "./timers";

describe("timers", () => {
  beforeEach(() => {
    globalThis.indexedDB = new IDBFactory();
  });

  it("pause enqueues closed segment atomically", async () => {
    const timer = await startTimer(
      { owner: "worker:1", workerId: "w1", orderId: "o1", sectionId: "s1", channel: "worker" },
      1000,
    );

    const origPut = IDBObjectStore.prototype.put;
    const origAdd = IDBObjectStore.prototype.add;
    const putSpy = vi.spyOn(IDBObjectStore.prototype, "put").mockImplementation(function (
      this: IDBObjectStore,
      ...args: any[]
    ) {
      if (this.name === "queue") {
        throw new DOMException("injected", "DataError");
      }
      return origPut.apply(this, args as any);
    });
    const addSpy = vi.spyOn(IDBObjectStore.prototype, "add").mockImplementation(function (
      this: IDBObjectStore,
      ...args: any[]
    ) {
      if (this.name === "queue") {
        throw new DOMException("injected", "DataError");
      }
      return origAdd.apply(this, args as any);
    });

    await expect(pauseTimer(timer.key, 2000)).rejects.toThrow("injected");

    putSpy.mockRestore();
    addSpy.mockRestore();

    const currentTimers = await timersOf("worker:1");
    expect(currentTimers[0]?.segments[currentTimers[0].segments.length - 1]?.end).toBeNull();
    expect(await pending("worker:1")).toEqual([]);

    const paused = await pauseTimer(timer.key, 2000);
    expect(paused.segments).toEqual([{ start: 1000, end: 2000 }]);

    const items = await pending("worker:1");
    expect(items.length).toBe(1);
    expect(items[0]?.channel).toBe("worker");
    expect(items[0]?.path).toBe("/worker/time-entries");
    expect(items[0]?.body).toEqual({
      id: expect.any(String),
      order_id: "o1",
      section_id: "s1",
      worker_id: "w1",
      started_at: new Date(1000).toISOString(),
      ended_at: new Date(2000).toISOString(),
    });

    await finishTimer(timer.key, 3000);

    await new Promise<void>((resolve, reject) => {
      const req = indexedDB.deleteDatabase(DB_NAME);
      req.onsuccess = () => resolve();
      req.onerror = () => reject(req.error);
      req.onblocked = () => reject(new Error("deleteDatabase blocked"));
    });
  });

  it("second running timer for same worker refused", async () => {
    await startTimer(
      { owner: "tablet:1", workerId: "w1", orderId: "o1", sectionId: "s1", channel: "tablet" },
      1000,
    );
    await expect(
      startTimer(
        { owner: "tablet:1", workerId: "w1", orderId: "o2", sectionId: "s1", channel: "tablet" },
        2000,
      ),
    ).rejects.toThrow("timer_running_elsewhere");

    const t2 = await startTimer(
      { owner: "tablet:1", workerId: "w2", orderId: "o2", sectionId: "s1", channel: "tablet" },
      2000,
    );
    expect(t2.workerId).toBe("w2");
  });

  it("finish piece enqueues interval and quantity", async () => {
    const tStart = Date.parse("2026-11-04T20:50:00Z");
    const tEnd = Date.parse("2026-11-04T21:20:00Z");

    const timer = await startTimer(
      { owner: "worker:1", workerId: "w1", orderId: "o1", sectionId: "s1", channel: "worker" },
      tStart,
    );

    await expect(
      finishTimer(timer.key, tStart + 1000, { quantity: "1,5", timezone: "Europe/Moscow" }),
    ).rejects.toThrow("invalid_quantity");

    await expect(
      finishTimer(timer.key, tStart + 1000, { quantity: "1.5" }),
    ).rejects.toThrow("missing_timezone");
    expect(await pending("worker:1")).toEqual([]);

    const origPut = IDBObjectStore.prototype.put;
    const putSpy = vi.spyOn(IDBObjectStore.prototype, "put").mockImplementation(function (
      this: IDBObjectStore,
      value: any,
      ...rest: any[]
    ) {
      if (this.name === "queue" && value?.body?.quantity !== undefined) {
        throw new DOMException("injected", "DataError");
      }
      return origPut.apply(this, [value, ...rest] as any);
    });

    await expect(
      finishTimer(timer.key, tStart + 1000, { quantity: "2", timezone: "Europe/Moscow" }),
    ).rejects.toThrow("injected");

    putSpy.mockRestore();

    const currentTimers = await timersOf("worker:1");
    expect(currentTimers.length).toBe(1);
    expect(currentTimers[0]?.segments[currentTimers[0].segments.length - 1]?.end).toBeNull();
    expect(await pending("worker:1")).toEqual([]);

    await finishTimer(timer.key, tEnd, { quantity: "1.5", timezone: "Europe/Moscow" });

    const timers = await timersOf("worker:1");
    expect(timers.length).toBe(0);

    const items = await pending("worker:1");
    expect(items.length).toBe(2);
    expect(items[0]?.body).toEqual({
      id: expect.any(String),
      order_id: "o1",
      section_id: "s1",
      worker_id: "w1",
      started_at: new Date(tStart).toISOString(),
      ended_at: new Date(tEnd).toISOString(),
    });
    expect(items[1]?.body).toEqual({
      id: expect.any(String),
      order_id: "o1",
      section_id: "s1",
      worker_id: "w1",
      work_date: "2026-11-04",
      quantity: "1.5",
    });
  });

  it("forgotten timer requires end time", async () => {
    const start = 1_000_000;
    const timer = await startTimer(
      { owner: "worker:1", workerId: "w1", orderId: "o1", sectionId: "s1", channel: "worker" },
      start,
    );
    expect(isForgotten(timer, start + FORGOTTEN_MS)).toBe(false);
    expect(isForgotten(timer, start + FORGOTTEN_MS + 1)).toBe(true);

    const now = start + 13 * 3_600_000;
    expect(isForgotten(timer, now)).toBe(true);

    await expect(finishTimer(timer.key, now)).rejects.toThrow("invalid_end");

    await expect(finishTimer(timer.key, now, { end: start - 1000 })).rejects.toThrow("invalid_end");

    const validEnd = start + 8 * 3_600_000;
    await finishTimer(timer.key, now, { end: validEnd });

    const items = await pending("worker:1");
    expect(items.length).toBe(1);
    expect(items[0]?.body["started_at"]).toBe(new Date(start).toISOString());
    expect(items[0]?.body["ended_at"]).toBe(new Date(validEnd).toISOString());
  });

  it("elapsed sums segments", () => {
    const timer: Timer = {
      key: "k",
      channel: "worker",
      owner: "worker:1",
      workerId: "w1",
      orderId: "o1",
      sectionId: "s1",
      segments: [
        { start: 0, end: 3_600_000 },
        { start: 3_600_000, end: 5_400_000 },
        { start: 5_400_000, end: null },
      ],
    };
    const now = 5_400_000 + 600_000;
    expect(elapsedMs(timer, now)).toBe(6_000_000);
  });
});
