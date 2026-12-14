import "fake-indexeddb/auto";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { DemoModeProvider } from "../app/demo-mode";
import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { t, tp } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import { clearDeviceToken, setDeviceToken } from "./device-session";
import { QueueStatusBadge } from "./queue-status";
import { registerWorkerSw } from "./sw-register";
import { WorkerShell } from "./worker-shell";
import { useFlush } from "./use-flush";

function FlushShell() {
  const status = useFlush("worker:w-1", "worker");
  return <WorkerShell title="Тест" status={status}><div>Содержимое</div></WorkerShell>;
}

describe("worker shell and queue status", () => {
  afterEach(() => {
    clearDeviceToken("tablet");
    clearDeviceToken("worker");
    localStorage.removeItem("bulat.demo");
    vi.unstubAllGlobals();
  });

  it.each([
    { device: null, demo: true },
    { device: null, demo: false },
    { device: "tablet", demo: true },
    { device: "tablet", demo: false },
    { device: "worker", demo: true },
    { device: "worker", demo: false },
    { device: "worker", demo: undefined },
  ] as const)("worker route with device=$device and demo=$demo", async ({ device, demo }) => {
    if (device) setDeviceToken(device, `test-${device}-token`);
    const calls = stubFetch({
      "GET /health": { status: 200, body: { status: "ok", version: "test", demo } },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: device,
          worker: device === "worker"
            ? { id: "w-1", full_name: "Тестовый Рабочий", section_id: "sec-1", scheme: "hourly" }
            : null,
          tablet: device === "tablet" ? { id: "tab-1", label: "Тестовый планшет", section_id: "sec-1" } : null,
          today: "2026-11-05",
          timezone: "Europe/Moscow",
          sections: [],
        },
      },
      "GET /worker/orders": { status: 200, body: [] },
      "GET /worker/tablet/roster": { status: 200, body: [] },
    });
    render(
      <MemoryRouter initialEntries={["/w/"]}>
        <AuthProvider>
          <DemoModeProvider>
            <AppRoutes />
          </DemoModeProvider>
        </AuthProvider>
      </MemoryRouter>,
    );
    if (device === "tablet") {
      await screen.findByLabelText(t("worker.pin"));
    } else if (device === "worker") {
      await screen.findByRole("link", { name: t("worker.nav.hours") });
    } else {
      await screen.findByText(t("worker.how_to_enter"));
    }
    await act(async () => {});
    expect(calls.filter(({ key }) => key === "GET /health")).toHaveLength(1);
    const bannerText = "ДЕМО — данные выдуманные";
    const banners = screen.queryAllByText(bannerText);
    expect(banners).toHaveLength(demo ? 1 : 0);
    if (demo) {
      const banner = screen.getByText(bannerText);
      expect(banner.compareDocumentPosition(screen.getByRole("main")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
  });

  it("header shows queue counts with icon and label", () => {
    // 1. Pending 2: "ждут 2"
    const { rerender } = render(<MemoryRouter><QueueStatusBadge status={{ pending: 2, rejected: 0 }} rejectedTo="/w/rejected" /></MemoryRouter>);
    const pendingText = tp("worker.queue.pending", 2);
    expect(screen.getByText(pendingText)).toBeTruthy();
    expect(screen.getByText(pendingText).parentElement?.querySelector("svg[aria-hidden='true']")).not.toBeNull();

    // 2. Rejected 1: "отклонена 1"
    rerender(<MemoryRouter><QueueStatusBadge status={{ pending: 0, rejected: 1 }} rejectedTo="/w/rejected" /></MemoryRouter>);
    const rejectedText = tp("worker.queue.rejected", 1);
    expect(screen.getByText(rejectedText)).toBeTruthy();
    expect(screen.getByText(rejectedText).parentElement?.querySelector("svg[aria-hidden='true']")).not.toBeNull();
    rerender(<MemoryRouter><QueueStatusBadge status={{ pending: 2, rejected: 1 }} rejectedTo="/w/rejected" /></MemoryRouter>);
    expect(screen.getByText(tp("worker.queue.rejected", 1)).getAttribute("href")).toBe("/w/rejected");
    expect(screen.getByText(tp("worker.queue.pending", 2))).toBeTruthy();

    // 3. Synced 0: "всё отправлено"
    rerender(<MemoryRouter><QueueStatusBadge status={{ pending: 0, rejected: 0 }} rejectedTo="/w/rejected" /></MemoryRouter>);
    const syncedText = t("worker.queue.synced");
    expect(screen.getByText(syncedText)).toBeTruthy();
    expect(screen.getByText(syncedText).parentElement?.querySelector("svg[aria-hidden='true']")).not.toBeNull();
  });

  it("worker home shows 'Мои задания на сегодня' before the orders", async () => {
    setDeviceToken("worker", "test-worker-token");
    stubFetch({
      "GET /health": { status: 200, body: { status: "ok", version: "test", demo: false } },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Тестовый Рабочий", section_id: "sec-1", scheme: "hourly" },
          tablet: null, today: "2026-11-05", timezone: "Europe/Moscow", sections: [],
        },
      },
      "GET /worker/orders": { status: 200, body: [] },
      "GET /worker/tasks": {
        status: 200,
        body: [{ id: "t-1", worker_id: "w-1", section_id: "sec-1", order_id: null, task_date: "2026-11-05", position: 1, text: "Убрать участок", norm_hours: null, status: "issued", started_at: null, return_note: null, blocked_reason_name: null, blocked_note: null, order_number: null, hours: "0" }],
      },
      "GET /worker/block-reasons": { status: 200, body: [] },
    });
    render(
      <MemoryRouter initialEntries={["/w/"]}>
        <AuthProvider><DemoModeProvider><AppRoutes /></DemoModeProvider></AuthProvider>
      </MemoryRouter>,
    );
    const tasks = await screen.findByText(t("worker.tasks.title"));
    const orders = await screen.findByText(t("worker.home.orders"));
    expect(tasks.compareDocumentPosition(orders) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText(/Убрать участок/)).toBeTruthy();
  });

  it("update button applies waiting worker", () => {
    const apply = vi.fn();

    // When onUpdate is provided, button is visible and clicking it calls apply once
    const { rerender } = render(
      <WorkerShell title="Тест" status={{ pending: 0, rejected: 0 }} onUpdate={apply}>
        <div>Содержимое</div>
      </WorkerShell>,
    );

    const updateBtn = screen.getByRole("button", { name: t("worker.update") });
    expect(updateBtn).toBeTruthy();
    fireEvent.click(updateBtn);
    expect(apply).toHaveBeenCalledTimes(1);

    // When onUpdate is null/undefined, button is not rendered
    rerender(
      <WorkerShell title="Тест" status={{ pending: 0, rejected: 0 }} onUpdate={null}>
        <div>Содержимое</div>
      </WorkerShell>,
    );
    expect(screen.queryByRole("button", { name: t("worker.update") })).toBeNull();

    // Verify registerWorkerSw hook integration with mock service worker
    const postMessage = vi.fn();
    const waitingWorker = { postMessage } as unknown as ServiceWorker;
    const mockReg = {
      waiting: waitingWorker,
      addEventListener: vi.fn(),
    };

    vi.stubGlobal("isSecureContext", true);
    vi.stubGlobal("navigator", {
      serviceWorker: {
        register: vi.fn().mockResolvedValue(mockReg),
        addEventListener: vi.fn(),
        controller: {},
      },
    });

    let capturedApply: (() => void) | null = null;
    registerWorkerSw((fn) => {
      capturedApply = fn;
    });

    // Let microtasks run
    return new Promise<void>((resolve) => {
      setTimeout(() => {
        expect(capturedApply).not.toBeNull();
        capturedApply!();
        expect(postMessage).toHaveBeenCalledWith({ type: "skip-waiting" });
        resolve();
      }, 0);
    });
  });

  it("flush status unknown on storage failure", async () => {
    const error = new Error("storage unavailable");
    const open = vi.spyOn(globalThis.indexedDB, "open").mockImplementation(() => {
      throw error;
    });
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});

    render(<FlushShell />);

    await waitFor(() => expect(consoleError).toHaveBeenCalledWith("worker_queue_status_failed", error));
    expect(screen.queryByText(t("worker.queue.synced"))).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    open.mockRestore();
    consoleError.mockRestore();
  });
});
