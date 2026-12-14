import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";

import { ApiError, errorText } from "../api/client";
import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import { openWorkerDb, waitTx } from "./db";
import { RejectedPage } from "./rejected-page";
import { enqueue, rejectedItems } from "./queue";
import { QueueStatusBadge } from "./queue-status";
import { WorkerMeProvider } from "./worker-me";
import { setDeviceToken } from "./device-session";
import WorkerApp from "./worker-app";
import { rejectedReason, rejectedWhen } from "./rejected-format";

describe("RejectedPage", () => {
  beforeEach(async () => {
    localStorage.clear();
    sessionStorage.clear();
    const idb = new IDBFactory();
    globalThis.indexedDB = idb;
    window.indexedDB = idb;
    stubFetch({
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "s-1", scheme: "hourly" },
          tablet: null,
          today: "2026-11-05",
          timezone: "Europe/Moscow",
          sections: [{ id: "s-1", name: "Сварка", position: 1 }],
        },
      },
      "GET /worker/orders/o-1": { status: 200, body: { number: "00-001" } },
    });
    const db = await openWorkerDb();
    const tx = db.transaction("rejected", "readwrite");
    tx.objectStore("rejected").put({
      id: "r-1", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries",
      body: { order_id: "o-1", section_id: "s-1", worker_id: "w-1", started_at: "2026-11-05T08:00:00.000Z", ended_at: "2026-11-05T09:00:00.000Z" },
      createdAt: 1, attempts: 0, nextAt: 1, status: 409, code: "time_entry_overlap", rejectedAt: 2,
    });
    tx.objectStore("rejected").put({
      id: "r-2", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries",
      body: { order_id: "o-1", section_id: "s-1", worker_id: "w-1", work_date: "2026-11-05", quantity: "1.5" },
      createdAt: 2, attempts: 0, nextAt: 2, status: 403, code: "section_forbidden", rejectedAt: 3,
    });
    await waitTx(tx);
    db.close();
    await enqueue({
      id: "q-1",
      channel: "worker",
      owner: "worker:w-1",
      path: "/worker/time-entries",
      body: { order_id: "o-1", section_id: "s-1", worker_id: "w-1" },
    }, 4);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("rejected screen lists reasons and dismisses", async () => {
    const badge = render(<MemoryRouter><QueueStatusBadge status={{ pending: 1, rejected: 2 }} rejectedTo="/w/rejected" /></MemoryRouter>);
    expect(screen.getByText("ждёт 1")).toBeTruthy();
    expect(screen.getByText("отклонены 2").closest("a")?.getAttribute("href")).toBe("/w/rejected");

    render(
      <MemoryRouter initialEntries={["/w/rejected"]}>
        <WorkerMeProvider kind="worker">
          <RejectedPage owner="worker:w-1" workerId="w-1" />
        </WorkerMeProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(errorText(new ApiError(409, "time_entry_overlap", null)))).toBeTruthy();
    expect(screen.getByText(errorText(new ApiError(403, "section_forbidden", null)))).toBeTruthy();
    const buttons = await screen.findAllByRole("button", { name: "Понятно" });
    fireEvent.click(buttons[0]!);
    await waitFor(async () => expect(await rejectedItems("worker:w-1")).toHaveLength(1));
    expect(screen.queryByText(errorText(new ApiError(409, "time_entry_overlap", null)))).toBeNull();
    badge.rerender(<MemoryRouter><QueueStatusBadge status={{ pending: 1, rejected: 1 }} rejectedTo="/w/rejected" /></MemoryRouter>);
    expect(screen.getByText("ждёт 1")).toBeTruthy();
    expect(screen.getByText("отклонена 1")).toBeTruthy();
  });

  it("dismiss updates header count", async () => {
    setDeviceToken("worker", "worker-token");
    stubFetch({
      "GET /worker/me": { status: 200, body: { kind: "worker", worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "s-1", scheme: "hourly" }, tablet: null, today: "2026-11-05", timezone: "Europe/Moscow", sections: [{ id: "s-1", name: "Сварка", position: 1 }] } },
      "GET /worker/orders/o-1": { status: 200, body: { number: "00-001" } },
      "POST /worker/time-entries": { status: 503, body: { error: "unavailable" } },
    });
    render(<MemoryRouter initialEntries={["/w/rejected"]}><Routes><Route path="/w/*" element={<WorkerApp />} /></Routes></MemoryRouter>);
    await waitFor(() => expect(screen.getByText("отклонены 2")).toBeTruthy());
    fireEvent.click((await screen.findAllByRole("button", { name: "Понятно" }))[0]!);
    await waitFor(() => {
      expect(screen.getByText("отклонена 1")).toBeTruthy();
      expect(screen.queryByText("отклонены 2")).toBeNull();
    });
  });

  it("rejected time in shop zone and reason", async () => {
    setDeviceToken("worker", "worker-token-t23");
    const db = await openWorkerDb();
    const tx = db.transaction("rejected", "readwrite");
    tx.objectStore("rejected").put({ id: "r-t23-time", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries", body: { worker_id: "w-1", order_id: "o-1", section_id: "s-1", started_at: "2026-11-05T15:42:06.562Z", ended_at: "2026-11-05T15:43:05.445Z" }, createdAt: 10, attempts: 0, nextAt: 10, status: 422, code: "missing_amount", rejectedAt: 11 });
    tx.objectStore("rejected").put({ id: "r-t23-date", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries", body: { worker_id: "w-1", order_id: "o-1", section_id: "s-1", work_date: "2026-11-05", quantity: "12.500" }, createdAt: 12, attempts: 0, nextAt: 12, status: 403, code: "section_forbidden", rejectedAt: 13 });
    await waitTx(tx);
    db.close();
    render(<MemoryRouter initialEntries={["/w/rejected"]}><Routes><Route path="/w/*" element={<WorkerApp />} /></Routes></MemoryRouter>);
    expect(await screen.findByText("5 ноября, 18:42–18:43")).toBeTruthy();
    expect(screen.getByText(t("worker.rejected.no_paid_time"))).toBeTruthy();
    expect(screen.getByText("5 ноября · 12,5")).toBeTruthy();
    expect(screen.getAllByText(errorText(new ApiError(403, "section_forbidden", null)))).toHaveLength(2);
    expect(document.body.textContent).not.toContain("T15:");
    expect(document.body.textContent).not.toContain(".562Z");
    expect(rejectedWhen({ started_at: "2026-11-05T20:50:00Z", ended_at: "2026-11-05T21:10:00Z" }, "Europe/Moscow")).toBe("5 ноября, 23:50 – 6 ноября, 00:10");
    expect(rejectedWhen({ work_date: "2026-11-05", hours: "3" }, null)).toBe("5 ноября · 3 ч");
    expect(rejectedWhen({ work_date: "2026-11-05" }, null)).toBe("5 ноября");
    expect(rejectedWhen({ started_at: "2026-11-05T15:42:06.562Z", ended_at: "2026-11-05T15:43:05.445Z" }, null)).toBe(t("worker.rejected.time_unknown"));
    expect(rejectedReason({ status: 422, code: "missing_amount", body: { work_date: "2026-11-05" } })).toBe(errorText(new ApiError(422, "missing_amount", null)));
  });
});
