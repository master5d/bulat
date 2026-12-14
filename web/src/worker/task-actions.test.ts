import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { beforeEach, describe, expect, it } from "vitest";

import type { Task } from "../tasks/tasks-api";
import { getDeviceSid, setDeviceToken } from "./device-session";
import { openWorkerDb, promisifyRequest, waitTx } from "./db";
import { rejectedReason } from "./rejected-format";
import { pending } from "./queue";
import { blockTask, overlayPending, startTask, submitTask, tasksCacheKey } from "./task-actions";

const TASK = {
  id: "t-1", worker_id: "w-1", section_id: "s-1", order_id: null, task_date: "2026-12-09", position: 1, text: "Собрать раму",
  norm_hours: "2.0", status: "issued", started_at: null, submitted_at: null, return_note: null, blocked_reason_id: null,
  blocked_note: null, blocked_at: null, blocked_reason_name: null, order_number: null, worker_name: "А", section_name: "С", hours: "0",
} as unknown as Task;

const ctx = { channel: "worker", owner: "worker:w-1", workerId: "w-1" } as const;
const NOW = Date.parse("2026-12-09T08:00:00Z");

async function seedCache(tasks: Task[]) {
  const db = await openWorkerDb();
  const tx = db.transaction("meta", "readwrite");
  tx.objectStore("meta").put({ key: tasksCacheKey("w-1"), value: tasks, sid: getDeviceSid("worker") });
  await waitTx(tx);
  db.close();
}

async function cached(): Promise<Task[]> {
  const db = await openWorkerDb();
  const row = await promisifyRequest<{ value: Task[] }>(db.transaction("meta").objectStore("meta").get(tasksCacheKey("w-1")));
  db.close();
  return row.value;
}

describe("task actions", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    globalThis.indexedDB = new IDBFactory();
    setDeviceToken("worker", "tok");
  });

  it("start queues the action with the device time and changes the cache", async () => {
    await seedCache([TASK]);
    await startTask(TASK, ctx, NOW);
    const [item] = await pending("worker:w-1");
    expect(item!.path).toBe("/worker/tasks/t-1/start");
    expect(item!.body.at).toBe("2026-12-09T08:00:00.000Z");
    expect((await cached())[0]!.status).toBe("started");
  });

  it("submit carries a new entry_id, the end and the quantity", async () => {
    await seedCache([{ ...TASK, status: "started", started_at: "2026-12-09T07:00:00Z" }]);
    await submitTask(TASK, ctx, { endedAt: NOW, quantity: "3" }, NOW);
    const [item] = await pending("worker:w-1");
    expect(item!.path).toBe("/worker/tasks/t-1/submit");
    expect(typeof item!.body.entry_id).toBe("string");
    expect(item!.body.quantity).toBe("3");
    expect(item!.body.ended_at).toBe("2026-12-09T08:00:00.000Z");
    expect((await cached())[0]!.status).toBe("submitted");
  });

  it("block of a started task closes the segment with an entry id", async () => {
    await seedCache([{ ...TASK, status: "started" }]);
    await blockTask({ ...TASK, status: "started" }, ctx, { reasonId: "r-1", note: " нет листа ", reasonName: "нет материала" }, NOW);
    const [item] = await pending("worker:w-1");
    expect(item!.path).toBe("/worker/tasks/t-1/block");
    expect(item!.body).toMatchObject({ reason_id: "r-1", note: "нет листа" });
    expect(typeof item!.body.entry_id).toBe("string");
    const [row] = await cached();
    expect(row!.status).toBe("blocked");
    expect(row!.blocked_reason_name).toBe("нет материала");
  });

  it("a tablet names the worker", async () => {
    await startTask(TASK, { channel: "tablet", owner: "tablet:1", workerId: "w-1" }, NOW);
    const [item] = await pending("tablet:1");
    expect(item!.body.worker_id).toBe("w-1");
  });

  it("overlay applies queued actions to a server list", async () => {
    await startTask(TASK, ctx, NOW);
    const result = overlayPending([TASK], await pending("worker:w-1"));
    expect(result[0]!.status).toBe("started");
  });

  it("a rejected task action has its own text", () => {
    const item = { status: 409, code: "task_transition_invalid", body: {}, path: "/worker/tasks/t-1/start" };
    expect(rejectedReason(item)).toContain("недоступно");
    expect(rejectedReason({ ...item, code: "weird" })).toContain("не принял");
  });

  it("overlay keeps the reason name of a queued block over a fresh server list", async () => {
    await blockTask(TASK, ctx, { reasonId: "r-1", note: "", reasonName: "нет материала" }, NOW);
    const reasons = [{ id: "r-1", code: "x", name: "нет материала", position: 1, active: true, requires_note: false }];
    const result = overlayPending([TASK], await pending("worker:w-1"), reasons);
    expect(result[0]!.blocked_reason_name).toBe("нет материала");
  });
});
