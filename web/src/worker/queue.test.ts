import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DB_NAME, openWorkerDb } from "./db";
import { enqueue, flush, pending, rejectedItems } from "./queue";

describe("queue", () => {
  beforeEach(() => {
    globalThis.indexedDB = new IDBFactory();
  });

  it("fifo and delete on 201 and 200", async () => {
    const sentIds: string[] = [];
    await enqueue(
      { id: "id-1", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 1 } },
      1000,
    );
    await enqueue(
      { id: "id-2", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 2 } },
      2000,
    );
    await enqueue(
      { id: "id-3", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 3 } },
      3000,
    );

    const statuses = [201, 200, 201];
    let callIdx = 0;
    const result = await flush({
      owner: "worker:A",
      channel: "worker",
      now: 4000,
      send: async (item) => {
        sentIds.push(item.id);
        const status = statuses[callIdx++] ?? 200;
        return { status, code: null };
      },
    });

    expect(result).toEqual({ sent: 3, rejected: 0, stopped: "done" });
    expect(sentIds).toEqual(["id-1", "id-2", "id-3"]);
    expect(await pending("worker:A")).toEqual([]);
  });

  it("401 stops and keeps items", async () => {
    await enqueue(
      { id: "id-1", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 1 } },
      1000,
    );
    await enqueue(
      { id: "id-2", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 2 } },
      2000,
    );
    await enqueue(
      { id: "id-3", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 3 } },
      3000,
    );

    const result = await flush({
      owner: "worker:A",
      channel: "worker",
      now: 4000,
      send: async () => ({ status: 401, code: "unauthorized" }),
    });

    expect(result.stopped).toBe("unauthorized");
    expect(result.sent).toBe(0);
    const items = await pending("worker:A");
    expect(items.length).toBe(3);
    expect(items[0]?.attempts).toBe(0);
    expect(items[1]?.attempts).toBe(0);
    expect(items[2]?.attempts).toBe(0);
  });

  it("409 and 422 go to rejected and do not block", async () => {
    await enqueue(
      { id: "id-1", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 1 } },
      1000,
    );
    await enqueue(
      { id: "id-2", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 2 } },
      2000,
    );
    await enqueue(
      { id: "id-3", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 3 } },
      3000,
    );
    await enqueue(
      { id: "id-4", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 4 } },
      4000,
    );
    await enqueue(
      { id: "id-5", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 5 } },
      5000,
    );
    await enqueue(
      { id: "id-6", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 6 } },
      6000,
    );

    const responses: Record<string, { status: number; code: string | null }> = {
      "id-1": { status: 201, code: null },
      "id-2": { status: 403, code: "role_forbidden" },
      "id-3": { status: 404, code: "not_found" },
      "id-4": { status: 409, code: "time_entry_overlap" },
      "id-5": { status: 422, code: "entry_in_future" },
      "id-6": { status: 200, code: null },
    };

    const sentIds: string[] = [];
    const result = await flush({
      owner: "worker:A",
      channel: "worker",
      now: 7000,
      send: async (item) => {
        sentIds.push(item.id);
        const resp = responses[item.id];
        if (!resp) throw new Error(`Unexpected item: ${item.id}`);
        return resp;
      },
    });

    expect(result).toEqual({ sent: 2, rejected: 4, stopped: "done" });
    expect(sentIds).toEqual(["id-1", "id-2", "id-3", "id-4", "id-5", "id-6"]);
    expect(await pending("worker:A")).toEqual([]);
    const rejected = await rejectedItems("worker:A");
    expect(rejected.length).toBe(4);
    const rejectedById = new Map(rejected.map((r) => [r.id, r]));
    expect(rejectedById.get("id-2")?.status).toBe(403);
    expect(rejectedById.get("id-2")?.code).toBe("role_forbidden");
    expect(rejectedById.get("id-3")?.status).toBe(404);
    expect(rejectedById.get("id-3")?.code).toBe("not_found");
    expect(rejectedById.get("id-4")?.status).toBe(409);
    expect(rejectedById.get("id-4")?.code).toBe("time_entry_overlap");
    expect(rejectedById.get("id-5")?.status).toBe(422);
    expect(rejectedById.get("id-5")?.code).toBe("entry_in_future");
  });

  it("network error backs off 30 60 120 300", async () => {
    await enqueue(
      { id: "id-1", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 1 } },
      1000,
    );

    // 1st network error
    let now = 1000;
    let res = await flush({
      owner: "worker:A",
      channel: "worker",
      now,
      send: async () => ({ status: 0, code: null }),
    });
    expect(res.stopped).toBe("backoff");
    let item = (await pending("worker:A"))[0]!;
    expect(item.attempts).toBe(1);
    expect(item.nextAt - now).toBe(30000);

    // Before nextAt, flush sends nothing
    const sendMock = vi.fn().mockResolvedValue({ status: 200, code: null });
    res = await flush({
      owner: "worker:A",
      channel: "worker",
      now: now + 10000,
      send: sendMock,
    });
    expect(sendMock).not.toHaveBeenCalled();
    expect(res.stopped).toBe("backoff");

    // 2nd network error (at nextAt)
    now = item.nextAt;
    res = await flush({
      owner: "worker:A",
      channel: "worker",
      now,
      send: async () => ({ status: 0, code: null }),
    });
    expect(res.stopped).toBe("backoff");
    item = (await pending("worker:A"))[0]!;
    expect(item.attempts).toBe(2);
    expect(item.nextAt - now).toBe(60000);

    // 3rd network error
    now = item.nextAt;
    res = await flush({
      owner: "worker:A",
      channel: "worker",
      now,
      send: async () => ({ status: 0, code: null }),
    });
    expect(res.stopped).toBe("backoff");
    item = (await pending("worker:A"))[0]!;
    expect(item.attempts).toBe(3);
    expect(item.nextAt - now).toBe(120000);

    // 4th network error
    now = item.nextAt;
    res = await flush({
      owner: "worker:A",
      channel: "worker",
      now,
      send: async () => ({ status: 0, code: null }),
    });
    expect(res.stopped).toBe("backoff");
    item = (await pending("worker:A"))[0]!;
    expect(item.attempts).toBe(4);
    expect(item.nextAt - now).toBe(300000);

    // 5th network error - again 300000
    now = item.nextAt;
    res = await flush({
      owner: "worker:A",
      channel: "worker",
      now,
      send: async () => ({ status: 0, code: null }),
    });
    expect(res.stopped).toBe("backoff");
    item = (await pending("worker:A"))[0]!;
    expect(item.attempts).toBe(5);
    expect(item.nextAt - now).toBe(300000);
  });

  it("flush sends only own owner items", async () => {
    await enqueue(
      { id: "id-a", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 1 } },
      1000,
    );
    await enqueue(
      { id: "id-b", channel: "worker", owner: "worker:B", path: "/worker/time-entries", body: { n: 2 } },
      2000,
    );

    const sentIds: string[] = [];
    const result = await flush({
      owner: "worker:B",
      now: 3000,
      send: async (item) => {
        sentIds.push(item.id);
        return { status: 200, code: null };
      },
    });

    expect(result).toEqual({ sent: 1, rejected: 0, stopped: "done" });
    expect(sentIds).toEqual(["id-b"]);
    expect(await pending("worker:B")).toEqual([]);
    const pendingA = await pending("worker:A");
    expect(pendingA.length).toBe(1);
    expect(pendingA[0]?.id).toBe("id-a");
  });

  it("enqueue same id is noop", async () => {
    await enqueue(
      { id: "id-1", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { v: 1 } },
      1000,
    );
    await enqueue(
      { id: "id-1", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { v: 2 } },
      2000,
    );

    const items = await pending("worker:A");
    expect(items.length).toBe(1);
    expect(items[0]?.body).toEqual({ v: 1 });
  });

  it("concurrent flush returns busy", async () => {
    await enqueue(
      { id: "id-1", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 1 } },
      1000,
    );

    let finishFirstSend: () => void;
    const sendWait = new Promise<void>((resolve) => {
      finishFirstSend = resolve;
    });

    let sendCalls = 0;
    const send1 = async () => {
      sendCalls++;
      await sendWait;
      return { status: 200, code: null };
    };

    const p1 = flush({ owner: "worker:A", channel: "worker", send: send1, now: 2000 });
    const res2 = await flush({
      owner: "worker:A",
      channel: "worker",
      send: async () => {
        sendCalls++;
        return { status: 200, code: null };
      },
      now: 2000,
    });

    expect(res2.stopped).toBe("busy");
    finishFirstSend!();
    const res1 = await p1;
    expect(res1.stopped).toBe("done");
    expect(sendCalls).toBe(1);
  });

  it("queue survives reopen", async () => {
    await enqueue(
      { id: "id-1", channel: "worker", owner: "worker:A", path: "/worker/time-entries", body: { n: 1 } },
      1000,
    );

    const db1 = await openWorkerDb();
    db1.close();

    const db2 = await openWorkerDb();
    const items = await pending("worker:A");
    expect(items.length).toBe(1);
    expect(items[0]?.id).toBe("id-1");
    db2.close();

    await flush({
      owner: "worker:A",
      channel: "worker",
      now: 2000,
      send: async () => ({ status: 200, code: null }),
    });

    const pendingAfter = await pending("worker:A");
    expect(pendingAfter).toEqual([]);

    const rejectedAfter = await rejectedItems("worker:A");
    expect(rejectedAfter).toEqual([]);

    await new Promise<void>((resolve, reject) => {
      const req = indexedDB.deleteDatabase(DB_NAME);
      req.onsuccess = () => resolve();
      req.onerror = () => reject(req.error);
      req.onblocked = () => reject(new Error("deleteDatabase blocked"));
    });
  });
});
