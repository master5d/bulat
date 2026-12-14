import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { stubFetch } from "../test/fetch-stub";
import { setDeviceToken } from "./device-session";
import { enqueue } from "./queue";
import { WorkerMeProvider } from "./worker-me";
import { HoursPage } from "./hours-page";
import summaryFixture from "../test/fixtures/worker-summary.json";

describe("HoursPage", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    globalThis.indexedDB = new IDBFactory();
    setDeviceToken("worker", "test-token");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("hours page shows pending and pay with status words", async () => {
    stubFetch({
      "GET /worker/summary": {
        status: 200,
        body: summaryFixture,
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "piece" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [],
        },
      },
    });

    render(
      <MemoryRouter>
        <WorkerMeProvider>
          <HoursPage channel="worker" owner="worker:w-1" workerId="w-1" />
        </WorkerMeProvider>
      </MemoryRouter>,
    );

    // "4 ч" approved, "2 ч" pending, "1 800,00 ₽" piece pay
    expect((await screen.findAllByText("4 ч")).length).toBeGreaterThan(0);
    expect((await screen.findAllByText("2 ч")).length).toBeGreaterThan(0);
    expect((await screen.findAllByText(/1\s?800,00\s?₽/)).length).toBeGreaterThan(0);

    // Status words and icons: "утверждена" and "ждёт"
    const approvedLabels = await screen.findAllByText("утверждена");
    expect(approvedLabels.length).toBeGreaterThan(0);
    expect(approvedLabels[0]!.parentElement?.querySelector('svg[aria-hidden="true"]')).toBeTruthy();

    const pendingLabel = await screen.findByText("ждёт");
    expect(pendingLabel.parentElement?.querySelector('svg[aria-hidden="true"]')).toBeTruthy();
  });

  it("hours page hides pay when null", async () => {
    setDeviceToken("tablet", "tablet-token");
    const tabletSummary = {
      ...summaryFixture,
      scheme: "piece",
      day: { ...summaryFixture.day, piece_pay: null, piece_pay_pending: null },
      month: { ...summaryFixture.month, piece_pay: null, piece_pay_pending: null },
    };

    stubFetch({
      "GET /worker/summary": {
        status: 200,
        body: tabletSummary,
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "tablet",
          worker: null,
          tablet: { id: "tab-1", label: "Планшет", section_id: "sec-1" },
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [],
        },
      },
    });

    render(
      <MemoryRouter>
        <WorkerMeProvider>
          <HoursPage channel="tablet" owner="tablet:tab-1" workerId="w-1" />
        </WorkerMeProvider>
      </MemoryRouter>,
    );

    // No money shown
    expect((await screen.findAllByText("4 ч")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/₽/)).toBeNull();

    // Pay by pin hint shown
    expect(screen.getByText(/пин|pin/i)).toBeTruthy();
  });

  it("queued marks shown in hours list", async () => {
    stubFetch({
      "GET /worker/summary": {
        status: 200,
        body: summaryFixture,
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "piece" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [],
        },
      },
    });

    // Enqueue an unsent mark
    await enqueue(
      {
        id: "q-1",
        channel: "worker",
        owner: "worker:w-1",
        path: "/worker/time-entries",
        body: {
          id: "q-1",
          order_id: "ord-1",
          section_id: "sec-1",
          worker_id: "w-1",
          started_at: "2026-11-23T15:00:00Z",
          ended_at: "2026-11-23T16:00:00Z",
        },
      },
      Date.now(),
    );

    render(
      <MemoryRouter>
        <WorkerMeProvider>
          <HoursPage channel="worker" owner="worker:w-1" workerId="w-1" />
        </WorkerMeProvider>
      </MemoryRouter>,
    );

    // "в очереди" must appear in the list
    expect(await screen.findByText("в очереди")).toBeTruthy();
  });

  it("queued task actions are not shown as marks in the queue", async () => {
    stubFetch({
      "GET /worker/summary": { status: 200, body: summaryFixture },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "hourly" },
          tablet: null, today: "2026-11-23", timezone: "Europe/Moscow", sections: [],
        },
      },
    });
    await enqueue({ id: "a-1", channel: "worker", owner: "worker:w-1", path: "/worker/tasks/t-1/start", body: { at: "2026-11-23T15:00:00Z" } }, Date.now());
    await enqueue({ id: "a-2", channel: "worker", owner: "worker:w-1", path: "/worker/tasks/t-1/block", body: { at: "2026-11-23T16:00:00Z", reason_id: "r-1" } }, Date.now());
    render(
      <MemoryRouter>
        <WorkerMeProvider>
          <HoursPage channel="worker" owner="worker:w-1" workerId="w-1" />
        </WorkerMeProvider>
      </MemoryRouter>,
    );
    expect((await screen.findAllByText("4 ч")).length).toBeGreaterThan(0);
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText("в очереди")).toBeNull();
  });
});
