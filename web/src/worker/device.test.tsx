import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { AuthProvider } from "../auth/auth-context";
import { errorText, ApiError } from "../api/client";
import { setToken } from "../auth/session";
import { t, tp } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import { enqueue, pending, rejectedItems } from "./queue";
import { openWorkerDb, waitTx } from "./db";
import { getDeviceToken, setDeviceToken } from "./device-session";
import WorkerApp from "./worker-app";
import { startTimer, timerKey, timersOf } from "./timers";
import { TabletSetup } from "./tablet-setup";

const me = (kind: "worker" | "tablet") => ({
  kind,
  worker: { id: "w-1", full_name: "Иванов И.И.", personnel_no: "001", section_id: "s-1", scheme: "hourly" },
  tablet: kind === "tablet" ? { id: "tab-1", label: "Планшет 1", section_id: "s-1" } : null,
  today: "2026-11-05",
  timezone: "Europe/Moscow",
  sections: [{ id: "s-1", name: "Участок 1", position: 1 }],
});

describe("device loss", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    const idb = new IDBFactory();
    globalThis.indexedDB = idb;
    window.indexedDB = idb;
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("device lost screen after 401 keeps pending count", async () => {
    setDeviceToken("worker", "worker-token");
    stubFetch({ "GET /worker/me": { status: 401, body: { error: "auth_required" } } });
    const phone = render(<MemoryRouter initialEntries={["/w/"]}><WorkerApp /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText(t("worker.device_lost.phone"))).toBeTruthy());
    expect(screen.getByText(t("worker.device_lost.title"))).toBeTruthy();
    expect(getDeviceToken("worker")).toBeNull();
    phone.unmount();

    setDeviceToken("tablet", "tablet-token");
    await enqueue({ id: "q-1", channel: "tablet", owner: "tablet:tab-1", path: "/worker/time-entries", body: {} }, 1);
    await enqueue({ id: "q-2", channel: "tablet", owner: "tablet:tab-1", path: "/worker/time-entries", body: {} }, 2);
    const calls = stubFetch({
      "GET /worker/me": { status: 200, body: me("tablet") },
      "POST /worker/time-entries": { status: 401, body: { error: "auth_required" } },
    });
    render(<MemoryRouter initialEntries={["/w/"]}><WorkerApp /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText(t("worker.device_lost.tablet"))).toBeTruthy());
    await waitFor(() => expect(pending("tablet:tab-1")).resolves.toHaveLength(2));
    expect(screen.getByText(tp("worker.device_lost.pending", 2))).toBeTruthy();
    expect(await pending("tablet:tab-1")).toHaveLength(2);
  });

  it("device lost screen counts queue before me loads", async () => {
    setDeviceToken("worker", "worker-token");
    await enqueue({ id: "worker-q-1", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries", body: {} }, 1);
    await enqueue({ id: "worker-q-2", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries", body: {} }, 2);
    await enqueue({ id: "human-q", channel: "master", owner: "human:master1", path: "/time-entries", body: {} }, 3);
    const db = await openWorkerDb();
    const tx = db.transaction("rejected", "readwrite");
    tx.objectStore("rejected").put({ id: "worker-r-1", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries", body: {}, createdAt: 4, attempts: 0, nextAt: 4, status: 409, code: "conflict", rejectedAt: 5 });
    await waitTx(tx);
    db.close();
    stubFetch({ "GET /worker/me": { status: 401, body: { error: "auth_required" } } });
    const phone = render(<MemoryRouter initialEntries={["/w/"]}><WorkerApp /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText(tp("worker.device_lost.pending", 3))).toBeTruthy());
    expect(screen.getByText(t("worker.device_lost.phone"))).toBeTruthy();
    phone.unmount();

    globalThis.indexedDB = new IDBFactory();
    window.indexedDB = globalThis.indexedDB;
    setDeviceToken("tablet", "tablet-token");
    await enqueue({ id: "tablet-q-1", channel: "tablet", owner: "tablet:tab-1", path: "/worker/time-entries", body: {} }, 6);
    await enqueue({ id: "tablet-q-2", channel: "tablet", owner: "tablet:tab-1", path: "/worker/time-entries", body: {} }, 7);
    stubFetch({ "GET /worker/me": { status: 401, body: { error: "auth_required" } } });
    render(<MemoryRouter initialEntries={["/w/"]}><WorkerApp /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText(tp("worker.device_lost.pending", 2))).toBeTruthy());
    expect(screen.getByText(t("worker.device_lost.tablet"))).toBeTruthy();
  });

  it("me error is shown instead of checking forever", async () => {
    for (const kind of ["worker", "tablet"] as const) {
      cleanup();
      localStorage.clear();
      setDeviceToken(kind, `${kind}-token`);
      vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
      render(<MemoryRouter initialEntries={["/w/"]}><WorkerApp /></MemoryRouter>);
      await waitFor(() => expect(screen.getByText(t("worker.me_offline"))).toBeTruthy());
      expect(screen.getByRole("button", { name: t("worker.retry") })).toBeTruthy();

      vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
      let status = 500;
      stubFetch({
        "GET /worker/me": () => ({ status, body: status === 200 ? me(kind) : {} }),
        "GET /worker/orders": { status: 200, body: [] },
        "GET /worker/tablet/roster": { status: 200, body: [] },
      });
      fireEvent.click(screen.getByRole("button", { name: t("worker.retry") }));
      await waitFor(() => expect(screen.getByText(errorText(new ApiError(500, "http_500", null)))).toBeTruthy());

      status = 200;
      fireEvent.click(screen.getByRole("button", { name: t("worker.retry") }));
      await waitFor(() => expect(screen.getByText(t("worker.title"))).toBeTruthy());
    }
  });

  it("tablet re-registration moves queue and timers to the new tablet", async () => {
    setToken("master-token");
    const oldOwner = "tablet:old";
    const newOwner = "tablet:tab-new";
    await enqueue({ id: "q-old", channel: "tablet", owner: oldOwner, path: "/worker/time-entries", body: {} }, 1);
    const oldTimer = await startTimer({ owner: oldOwner, workerId: "w-1", orderId: "o1", sectionId: "s-1", channel: "tablet" }, 1);
    await startTimer({ owner: oldOwner, workerId: "w-2", orderId: "o2", sectionId: "s-1", channel: "tablet" }, 2);
    await startTimer({ owner: newOwner, workerId: "w-2", orderId: "o2", sectionId: "s-1", channel: "tablet" }, 3);
    const db = await openWorkerDb();
    const rejected = {
      id: "rejected-old", channel: "tablet" as const, owner: oldOwner, path: "/worker/time-entries" as const,
      body: {}, createdAt: 1, attempts: 0, nextAt: 1, status: 422, code: "invalid", rejectedAt: 4,
    };
    const tx = db.transaction("rejected", "readwrite");
    tx.objectStore("rejected").put(rejected);
    await waitTx(tx);
    db.close();

    stubFetch({
      "GET /auth/me": { status: 200, body: { kind: "human", login: "master-1", agent_name: null, role: "master", section_id: "s-1", worker_id: null } },
      "POST /tablets": { status: 201, body: { token: "new-token", tablet: { id: "tab-new", section_id: "s-1", label: "Новый" } } },
      "POST /auth/logout": { status: 200, body: {} },
    });
    render(<MemoryRouter><AuthProvider><TabletSetup /></AuthProvider></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: /зарегистрировать/i }));
    await waitFor(() => expect(getDeviceToken("tablet")).toBe("new-token"));

    expect((await pending(newOwner)).map((item) => item.id)).toContain("q-old");
    expect((await rejectedItems(newOwner)).map((item) => item.id)).toContain("rejected-old");
    expect((await timersOf(newOwner)).find((timer) => timer.orderId === "o1")?.key).toBe(timerKey(newOwner, "w-1", "o1", "s-1"));
    expect((await timersOf(oldOwner)).find((timer) => timer.orderId === "o2")?.key).toBe(timerKey(oldOwner, "w-2", "o2", "s-1"));
    expect((await timersOf(newOwner)).filter((timer) => timer.orderId === "o2")).toHaveLength(1);
    expect(oldTimer.owner).toBe(oldOwner);
  });
});
