import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import { stubFetch } from "../test/fetch-stub";
import {
  clearDeviceToken,
  getDeviceToken,
  setDeviceToken,
  TABLET_KEY,
  WORKER_KEY,
} from "./device-session";
import type { QueueItem } from "./queue";
import {
  makeSender,
  setDeviceUnauthorizedHandler,
  workerFetch,
} from "./worker-client";

describe("device-session", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    setDeviceUnauthorizedHandler(() => {});
  });

  it("device tokens live in localStorage only", () => {
    sessionStorage.setItem("bulat.session", "h");
    setDeviceToken("worker", "w");

    expect(Object.keys(localStorage).sort()).toEqual(["bulat.worker", "bulat.worker.sid"]);
    expect(getDeviceToken("worker")).toBe("w");
    expect(sessionStorage.getItem("bulat.session")).toBe("h");
    expect(Object.keys(sessionStorage)).toEqual(["bulat.session"]);

    setDeviceToken("tablet", "t");
    expect(getDeviceToken("tablet")).toBe("t");
    expect(Object.keys(sessionStorage)).toEqual(["bulat.session"]);

    clearDeviceToken("worker");
    expect(getDeviceToken("worker")).toBeNull();
    expect(getDeviceToken("tablet")).toBe("t");
    expect(Object.keys(sessionStorage)).toEqual(["bulat.session"]);
  });

  it("worker 401 clears worker token only", async () => {
    sessionStorage.setItem("bulat.session", "h");
    setDeviceToken("tablet", "t");
    setDeviceToken("worker", "w");

    const handler = vi.fn();
    setDeviceUnauthorizedHandler(handler);

    stubFetch({
      "GET /worker/me": { status: 401, body: { error: "auth_required" } },
    });

    const error = await workerFetch("worker", "/worker/me").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(401);

    expect(getDeviceToken("worker")).toBeNull();
    expect(getDeviceToken("tablet")).toBe("t");
    expect(sessionStorage.getItem("bulat.session")).toBe("h");
    expect(handler).toHaveBeenCalledTimes(1);
    expect(handler).toHaveBeenCalledWith("worker");
  });

  it("sender confirms delivery by entry id", async () => {
    const sender = makeSender("worker");
    const item: QueueItem = {
      id: "entry-1",
      channel: "worker",
      owner: "worker:w-1",
      path: "/worker/time-entries",
      body: { id: "entry-1", order_id: "ord-1", section_id: "sec-1" },
      createdAt: 1000,
      attempts: 0,
      nextAt: 1000,
    };

    // 1. 201 with matching id -> {status: 201, code: null}
    stubFetch({
      "POST /worker/time-entries": { status: 201, body: { id: "entry-1" } },
    });
    const res1 = await sender(item);
    expect(res1).toEqual({ status: 201, code: null });

    // 2. 200 with HTML text body -> {status: 0, code: null}
    stubFetch({
      "POST /worker/time-entries": { status: 200, text: "<html><body>Proxy OK</body></html>" },
    });
    const res2 = await sender(item);
    expect(res2).toEqual({ status: 0, code: null });

    // 3. 201 with foreign id -> {status: 0, code: null}
    stubFetch({
      "POST /worker/time-entries": { status: 201, body: { id: "other-id" } },
    });
    const res3 = await sender(item);
    expect(res3).toEqual({ status: 0, code: null });

    // 4. 409 {error: "time_entry_overlap"} -> {status: 409, code: "time_entry_overlap"}
    stubFetch({
      "POST /worker/time-entries": { status: 409, body: { error: "time_entry_overlap" } },
    });
    const res4 = await sender(item);
    expect(res4).toEqual({ status: 409, code: "time_entry_overlap" });

    // 5. fetch failure -> {status: 0, code: null}
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new Error("Network connection lost")),
    );
    const res5 = await sender(item);
    expect(res5).toEqual({ status: 0, code: null });
  });
});
