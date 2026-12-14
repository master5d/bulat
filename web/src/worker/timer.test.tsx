import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router";

import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import { setDeviceToken } from "./device-session";
import { pending } from "./queue";
import { startTimer, timersOf } from "./timers";
import { WorkerMeProvider } from "./worker-me";
import { TimerPage } from "./timer-page";
import { HomePage } from "./home-page";
import WorkerApp from "./worker-app";

describe("TimerPage", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    const idb = new IDBFactory();
    globalThis.indexedDB = idb;
    window.indexedDB = idb;
    setDeviceToken("worker", "test-token");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  function renderTimerPage(props: {
    orderId?: string;
    scheme?: string;
    workerId?: string;
    channel?: "worker" | "tablet";
    workerSectionId?: string | null;
  } = {}) {
    const orderId = props.orderId ?? "ord-1";
    return render(
      <MemoryRouter initialEntries={[`/w/o/${orderId}`]}>
        <WorkerMeProvider>
          <Routes>
            <Route
              path="/w/o/:orderId"
              element={
                <TimerPage
                  channel={props.channel ?? "worker"}
                  owner={`worker:${props.workerId ?? "w-1"}`}
                  workerId={props.workerId ?? "w-1"}
                  scheme={props.scheme ?? "hourly"}
                  workerSectionId={props.workerSectionId !== undefined ? props.workerSectionId : "sec-1"}
                />
              }
            />
          </Routes>
        </WorkerMeProvider>
      </MemoryRouter>,
    );
  }

  it("order mass formatted like cockpit", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    const order = {
      id: "ord-1", number: "F-1", title: "Ферма Ф-1", mass_t: "12.500", status: "active",
      sections: [{ section_id: "sec-1", name: "Заготовка", position: 1, unit: "т", planned_quantity: "5.000", completed: false }],
    };
    stubFetch({
      "GET /worker/orders": { status: 200, body: [order] },
      "GET /worker/orders/ord-1": { status: 200, body: order },
      "GET /worker/me": { status: 200, body: { kind: "worker", worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "hourly" }, tablet: null, today: "2026-11-23", timezone: "Europe/Moscow", sections: [{ id: "sec-1", name: "Заготовка", position: 1 }] } },
    });
    const home = render(<MemoryRouter initialEntries={["/w/"]}><HomePage channel="worker" owner="worker:w-1" workerId="w-1" /></MemoryRouter>);
    expect(await screen.findByText(t("worker.timer.mass", { mass: "12,5" }))).toBeTruthy();
    expect(screen.queryByText("12.500 т")).toBeNull();
    home.unmount();
    renderTimerPage({ orderId: "ord-1" });
    expect(await screen.findByText(t("worker.timer.mass", { mass: "12,5" }))).toBeTruthy();
    expect(screen.queryByText("12.500 т")).toBeNull();
  });

  it("start pause finish enqueues intervals", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    const t0 = new Date(2026, 10, 23, 8, 0, 0).getTime();
    vi.setSystemTime(t0);

    stubFetch({
      "GET /worker/orders/ord-1": {
        status: 200,
        body: {
          id: "ord-1",
          number: "F-1",
          title: "Ферма Ф-1",
          mass_t: "10.000",
          status: "active",
          sections: [
            {
              section_id: "sec-1",
              name: "Заготовка",
              position: 1,
              unit: "т",
              planned_quantity: "5.000",
              completed: false,
            },
            {
              section_id: "sec-2",
              name: "Сварка",
              position: 2,
              unit: "т",
              planned_quantity: "10.000",
              completed: false,
            },
          ],
        },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-2", scheme: "hourly" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [
            { id: "sec-1", name: "Заготовка", position: 1 },
            { id: "sec-2", name: "Сварка", position: 2 },
          ],
        },
      },
    });

    renderTimerPage({ orderId: "ord-1", scheme: "hourly", workerSectionId: "sec-2" });

    // Before "Начал", select value is sec-2 (second section, worker's section)
    const select = (await screen.findByRole("combobox")) as HTMLSelectElement;
    expect(select.value).toBe("sec-2");

    const startBtn = await screen.findByRole("button", { name: /начал/i }, { timeout: 5000 });
    fireEvent.click(startBtn);

    // After 1 hour, click Pause
    vi.setSystemTime(t0 + 3_600_000);

    const pauseBtn = await screen.findByRole("button", { name: /пауза/i }, { timeout: 5000 });
    fireEvent.click(pauseBtn);

    await vi.waitFor(async () => {
      const q = await pending("worker:w-1");
      expect(q).toHaveLength(1);
      const first = q[0]!;
      expect(first.body.section_id).toBe("sec-2");
      expect(first.body.started_at).toBe(new Date(t0).toISOString());
      expect(first.body.ended_at).toBe(new Date(t0 + 3_600_000).toISOString());
    }, { timeout: 5000 });

    // Click Resume
    vi.setSystemTime(t0 + 3_600_000);
    const resumeBtn = await screen.findByRole("button", { name: /продолжить/i }, { timeout: 5000 });
    fireEvent.click(resumeBtn);
    await vi.waitFor(async () => {
      const timers = await timersOf("worker:w-1");
      expect(timers[0]?.segments.at(-1)?.end).toBeNull();
    });
    await screen.findByRole("button", { name: /пауза/i }, { timeout: 5000 });

    // After 30 minutes, click Finish
    vi.setSystemTime(t0 + 5_400_000);

    const finishBtn = await screen.findByRole("button", { name: /закончил/i }, { timeout: 5000 });
    fireEvent.click(finishBtn);

    await vi.waitFor(async () => {
      const q = await pending("worker:w-1");
      expect(q).toHaveLength(2);
      const item1 = q[0]!;
      const item2 = q[1]!;
      expect(item2.body.section_id).toBe("sec-2");
      const diff1 = new Date(String(item1.body.ended_at)).getTime() - new Date(String(item1.body.started_at)).getTime();
      expect(diff1).toBe(3_600_000);
      const diff2 = new Date(String(item2.body.ended_at)).getTime() - new Date(String(item2.body.started_at)).getTime();
      expect(diff2).toBe(1_800_000);

      const timers = await timersOf("worker:w-1");
      expect(timers).toHaveLength(0);
    });
  });

  it("piece finish asks quantity and enqueues it", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    const t0 = new Date(2026, 10, 23, 8, 0, 0).getTime();
    vi.setSystemTime(t0);

    stubFetch({
      "GET /worker/orders/ord-1": {
        status: 200,
        body: {
          id: "ord-1",
          number: "F-1",
          title: "Ферма Ф-1",
          mass_t: "10.000",
          status: "active",
          sections: [
            {
              section_id: "sec-1",
              name: "Сварка",
              position: 1,
              unit: "т",
              planned_quantity: "10.000",
              completed: false,
            },
          ],
        },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "piece" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Сварка", position: 1 }],
        },
      },
    });

    renderTimerPage({ orderId: "ord-1", scheme: "piece" });

    const startBtn = await screen.findByRole("button", { name: /начал/i });
    fireEvent.click(startBtn);

    vi.setSystemTime(t0 + 3_600_000);

    const finishBtn = await screen.findByRole("button", { name: /закончил/i });
    fireEvent.click(finishBtn);

    // Quantity dialog should open with unit "т"
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeTruthy();
    expect(screen.getAllByText(/Количество \(т\)/).length).toBeGreaterThan(0);

    const qtyInput = screen.getByRole("textbox");

    // Invalid input: "1,2.3"
    fireEvent.change(qtyInput, { target: { value: "1,2.3" } });
    const confirmBtn = screen.getByRole("button", { name: /подтвердить|сохранить|готово|ок/i });
    fireEvent.click(confirmBtn);

    // Error is shown near the field, queue doesn't have quantity
    expect(screen.getByText(/число|ошибка/i)).toBeTruthy();
    let q = await pending("worker:w-1");
    expect(q.some((item) => item.body.quantity !== undefined)).toBe(false);

    // Valid comma input is normalized before enqueue.
    fireEvent.change(qtyInput, { target: { value: "1,5" } });
    fireEvent.click(confirmBtn);

    await vi.waitFor(async () => {
      q = await pending("worker:w-1");
      const qtyItem = q.find((item) => item.body.quantity === "1.5");
      expect(qtyItem).toBeDefined();
      expect(qtyItem?.body.work_date).toBe("2026-11-23");
    });
  });

  it("quantity entry takes the shop day of the last segment", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-04T22:10:00Z"));

    stubFetch({
      "GET /worker/orders/ord-1": {
        status: 200,
        body: {
          id: "ord-1",
          number: "F-1",
          title: "Ферма Ф-1",
          mass_t: "10.000",
          status: "active",
          sections: [
            {
              section_id: "sec-1",
              name: "Сварка",
              position: 1,
              unit: "т",
              planned_quantity: "10.000",
              completed: false,
            },
          ],
        },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "piece" },
          tablet: null,
          today: "2026-11-03",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Сварка", position: 1 }],
        },
      },
    });

    renderTimerPage({ orderId: "ord-1", scheme: "piece", channel: "worker" });

    const startBtn = await screen.findByRole("button", { name: /начал/i });
    fireEvent.click(startBtn);

    vi.setSystemTime(new Date("2026-11-04T22:40:00Z"));

    const finishBtn = await screen.findByRole("button", { name: /закончил/i });
    fireEvent.click(finishBtn);

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeTruthy();

    const qtyInput = screen.getByRole("textbox");
    fireEvent.change(qtyInput, { target: { value: "2" } });
    const confirmBtn = screen.getByRole("button", { name: /подтвердить|сохранить|готово|ок/i });
    fireEvent.click(confirmBtn);

    await vi.waitFor(async () => {
      const q = await pending("worker:w-1");
      const qtyItem = q.find((item) => item.body.quantity === "2");
      expect(qtyItem).toBeDefined();
      expect(qtyItem?.body.work_date).toBe("2026-11-05");
    });
  });

  it("second timer start disabled while one runs", async () => {
    const t0 = new Date(2026, 10, 23, 8, 0, 0).getTime();

    // Start timer on ord-1
    await startTimer(
      {
        channel: "worker",
        owner: "worker:w-1",
        workerId: "w-1",
        orderId: "ord-1",
        sectionId: "sec-1",
      },
      t0,
    );

    stubFetch({
      "GET /worker/orders/ord-2": {
        status: 200,
        body: {
          id: "ord-2",
          number: "F-2",
          title: "Колонна К-1",
          mass_t: "5.000",
          status: "active",
          sections: [
            {
              section_id: "sec-1",
              name: "Сварка",
              position: 1,
              unit: "т",
              planned_quantity: "5.000",
              completed: false,
            },
          ],
        },
      },
      "GET /worker/orders/ord-1": {
        status: 200,
        body: {
          id: "ord-1",
          number: "F-1",
          title: "Ферма Ф-1",
          mass_t: "10.000",
          status: "active",
          sections: [],
        },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "hourly" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Сварка", position: 1 }],
        },
      },
    });

    renderTimerPage({ orderId: "ord-2" });

    const startBtn = await screen.findByRole("button", { name: /начал/i });

    // Hint names order number F-1 with running timer
    expect(await screen.findByText(/F-1/)).toBeTruthy();
    expect((startBtn as HTMLButtonElement).disabled).toBe(true);
  });

  it("forgotten timer banner requires end time", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    const t0 = new Date(2026, 10, 23, 8, 0, 0).getTime();
    vi.setSystemTime(t0);

    stubFetch({
      "GET /worker/orders/ord-1": {
        status: 200,
        body: {
          id: "ord-1",
          number: "F-1",
          title: "Ферма Ф-1",
          mass_t: "10.000",
          status: "active",
          sections: [
            {
              section_id: "sec-1",
              name: "Сварка",
              position: 1,
              unit: "т",
              planned_quantity: "10.000",
              completed: false,
            },
          ],
        },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "hourly" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Сварка", position: 1 }],
        },
      },
    });

    renderTimerPage({ orderId: "ord-1" });

    const startBtn = await screen.findByRole("button", { name: /начал/i });
    fireEvent.click(startBtn);

    // Fast-forward 13 hours: 08:00 + 13h = 21:00
    vi.setSystemTime(t0 + 13 * 3_600_000);

    // Banner should appear
    const alert = await screen.findByRole("alert");
    expect(alert).toBeTruthy();

    const finishBtn = screen.getByRole("button", { name: /закончил/i });
    fireEvent.click(finishBtn);

    // Without end time, no mark is queued
    let q = await pending("worker:w-1");
    expect(q).toHaveLength(0);

    // Enter end time: 17:00 (which is 9 hours after start 08:00, within 13h)
    const endInput = screen.getByLabelText(/время конца|время окончания/i);
    fireEvent.change(endInput, { target: { value: "17:00" } });
    fireEvent.click(finishBtn);

    await vi.waitFor(async () => {
      q = await pending("worker:w-1");
      expect(q).toHaveLength(1);
      expect(new Date(String(q[0]!.body.ended_at)).getHours()).toBe(17);
    });
  });

  it("timer actions show errors", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    const t0 = new Date(2026, 10, 23, 8, 0, 0).getTime();
    vi.setSystemTime(t0);

    const order = {
      id: "ord-1",
      number: "F-1",
      title: "Ферма Ф-1",
      mass_t: "10.000",
      status: "active",
      sections: [{ section_id: "sec-1", name: "Сварка", position: 1, unit: "т", planned_quantity: "10.000", completed: false }],
    };
    stubFetch({
      "GET /worker/orders/ord-1": { status: 200, body: order },
      "GET /worker/orders/ord-2": { status: 200, body: { ...order, id: "ord-2", number: "F-2" } },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "hourly" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Сварка", position: 1 }],
        },
      },
    });

    renderTimerPage({ orderId: "ord-1" });

    const forgottenStart = await screen.findByRole("button", { name: /начал/i });
    fireEvent.click(forgottenStart);
    await vi.waitFor(async () => expect((await timersOf("worker:w-1")).length).toBe(1));
    vi.setSystemTime(t0 + 13 * 3_600_000);
    await vi.advanceTimersByTimeAsync(1000);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /пауза/i })).toBeNull();

    const finishBtn = screen.getByRole("button", { name: /закончил/i });
    const endInput = screen.getByLabelText(/время конца|время окончания/i);
    fireEvent.change(endInput, { target: { value: "22:00" } });
    fireEvent.click(finishBtn);
    expect((await screen.findByText(t("worker.timer.invalid_end"))).closest('[role="alert"]')).not.toBeNull();

    fireEvent.change(endInput, { target: { value: "17:00" } });
    fireEvent.click(finishBtn);
    await vi.waitFor(async () => expect(await timersOf("worker:w-1")).toHaveLength(0));

    cleanup();
    const normal = renderTimerPage({ orderId: "ord-2" });
    const startBtn = await screen.findByRole("button", { name: /начал/i });
    const open = vi.spyOn(globalThis.indexedDB, "open").mockImplementationOnce(() => {
      throw new Error("storage unavailable");
    });
    fireEvent.click(startBtn);
    expect((await screen.findByText(t("worker.timer.action_failed"))).closest('[role="alert"]')).not.toBeNull();
    open.mockRestore();
    normal.unmount();

  });

  it("timer survives reload", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    const t0 = new Date(2026, 10, 23, 8, 0, 0).getTime();
    vi.setSystemTime(t0);

    stubFetch({
      "GET /worker/orders/ord-1": {
        status: 200,
        body: {
          id: "ord-1",
          number: "F-1",
          title: "Ферма Ф-1",
          mass_t: "10.000",
          status: "active",
          sections: [
            {
              section_id: "sec-1",
              name: "Заготовка",
              position: 1,
              unit: "т",
              planned_quantity: "5.000",
              completed: false,
            },
            {
              section_id: "sec-2",
              name: "Сварка",
              position: 2,
              unit: "т",
              planned_quantity: "10.000",
              completed: false,
            },
          ],
        },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-1", scheme: "hourly" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [
            { id: "sec-1", name: "Заготовка", position: 1 },
            { id: "sec-2", name: "Сварка", position: 2 },
          ],
        },
      },
    });

    const { unmount } = renderTimerPage({ orderId: "ord-1", workerSectionId: "sec-1" });

    // Manually select section 2 (different from worker's section 1)
    const select = (await screen.findByRole("combobox")) as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "sec-2" } });
    expect(select.value).toBe("sec-2");

    const startBtn = await screen.findByRole("button", { name: /начал/i }, { timeout: 5000 });
    fireEvent.click(startBtn);

    await screen.findByRole("button", { name: /пауза/i }, { timeout: 5000 });

    vi.setSystemTime(t0 + 300_000); // 5 minutes

    unmount();

    // Re-mount (reload simulation)
    renderTimerPage({ orderId: "ord-1", workerSectionId: "sec-1" });

    // Should show section 2 selected (from running timer), disabled, and 5 minutes running
    await vi.waitFor(() => {
      const reloadedSelect = screen.getByRole("combobox") as HTMLSelectElement;
      expect(reloadedSelect.value).toBe("sec-2");
      expect(reloadedSelect.disabled).toBe(true);
      expect(screen.getByText(/0:05:00|5:00/)).toBeTruthy();
      expect(screen.getByRole("button", { name: /пауза/i })).toBeTruthy();
    }, { timeout: 5000 });
  });

  it("buttons are touch size", async () => {
    stubFetch({
      "GET /worker/orders/ord-1": {
        status: 200,
        body: {
          id: "ord-1",
          number: "F-1",
          title: "Ферма Ф-1",
          mass_t: "10.000",
          status: "active",
          sections: [
            {
              section_id: "sec-1",
              name: "Сварка",
              position: 1,
              unit: "т",
              planned_quantity: "10.000",
              completed: false,
            },
            {
              section_id: "sec-2",
              name: "Сборка",
              position: 2,
              unit: "т",
              planned_quantity: "10.000",
              completed: false,
            },
          ],
        },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "worker",
          worker: { id: "w-1", full_name: "Иван", personnel_no: "00-001", section_id: "sec-3", scheme: "hourly" },
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-3", name: "Покраска", position: 3 }],
        },
      },
    });

    renderTimerPage({ orderId: "ord-1", workerSectionId: "sec-3" });

    // With 2 sections and workerSectionId not among them: select is empty, prompt is visible, "Начал" is disabled
    const select = (await screen.findByRole("combobox")) as HTMLSelectElement;
    expect(select.value).toBe("");
    expect(screen.getByText(t("worker.timer.choose_section"))).toBeTruthy();

    const startBtn = screen.getByRole("button", { name: /начал/i }) as HTMLButtonElement;
    expect(startBtn.disabled).toBe(true);

    // After choosing section, "Начал" is enabled
    fireEvent.change(select, { target: { value: "sec-1" } });
    expect(select.value).toBe("sec-1");
    expect(startBtn.disabled).toBe(false);

    expect(startBtn.className).toContain("min-h-touch");

    fireEvent.click(startBtn);

    const pauseBtn = await screen.findByRole("button", { name: /пауза/i });
    const finishBtn = await screen.findByRole("button", { name: /закончил/i });
    expect(pauseBtn.className).toContain("min-h-touch");
    expect(finishBtn.className).toContain("min-h-touch");
  });

  it("kiosk session reaches timer and hours", async () => {
    localStorage.clear();
    setDeviceToken("tablet", "tab-token-123");
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);

    const orderData = {
      id: "ord-kiosk-1",
      number: "101",
      title: "Заказ 101",
      status: "active",
      mass_t: "5.000",
      sections: [
        { section_id: "sec-1", name: "Участок 1", position: 1, unit: "т", planned_quantity: "5.000", completed: false },
        { section_id: "sec-2", name: "Участок 2", position: 2, unit: "т", planned_quantity: "5.000", completed: false },
      ],
    };

    const summaryData = {
      on: "2026-11-23",
      scheme: "hourly",
      day: { hours: "0.00", hours_pending: "0.00", piece_pay: null, piece_pay_pending: null },
      month: { hours: "0.00", hours_pending: "0.00", piece_pay: null, piece_pay_pending: null },
      entries: [],
    };

    const calls = stubFetch({
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "tablet",
          worker: null,
          tablet: { id: "tab-1", label: "Планшет 1", section_id: "sec-2" },
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [
            { id: "sec-1", name: "Участок 1", position: 1 },
            { id: "sec-2", name: "Участок 2", position: 2 },
          ],
        },
      },
      "GET /worker/tablet/roster": {
        status: 200,
        body: [],
      },
      "POST /worker/tablet/pin": {
        status: 200,
        body: {
          worker: {
            id: "w-1",
            full_name: "Иван Иванов",
            personnel_no: "00-001",
            section_id: "sec-2",
            scheme: "piece",
          },
          summary: {
            on: "2026-11-23",
            scheme: "piece",
            day: { hours: "0.00", hours_pending: "0.00", piece_pay: "1500.00", piece_pay_pending: null },
            month: { hours: "0.00", hours_pending: "0.00", piece_pay: "1500.00", piece_pay_pending: null },
            entries: [],
          },
        },
      },
      "GET /worker/orders": {
        status: 200,
        body: [orderData],
      },
      "GET /worker/orders/ord-kiosk-1": {
        status: 200,
        body: orderData,
      },
      "GET /worker/summary": {
        status: 200,
        body: summaryData,
      },
    });

    let navigateFn!: (to: string) => void;
    function RouteTracker() {
      const nav = useNavigate();
      navigateFn = nav;
      return null;
    }

    render(
      <MemoryRouter initialEntries={["/w/"]}>
        <RouteTracker />
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>,
    );

    // 1. PIN login
    const personnelInput = await screen.findByLabelText(/табельный/i);
    const pinInput = screen.getByLabelText(/пин/i);
    fireEvent.change(personnelInput, { target: { value: "00-001" } });
    fireEvent.change(pinInput, { target: { value: "1234" } });

    const loginBtn = screen.getByRole("button", { name: /войти/i });
    fireEvent.click(loginBtn);

    // In header worker's full name, order list visible
    await vi.waitFor(() => {
      expect(screen.getByRole("heading", { name: "Иван Иванов" })).toBeTruthy();
      expect(screen.getByText(/Заказ 101/)).toBeTruthy();
    });

    expect(Object.keys(localStorage).sort()).toEqual(["bulat.tablet", "bulat.tablet.sid"]);
    expect(sessionStorage.length).toBe(0);

    // 2. Click order
    const orderLink = screen.getByRole("link", { name: /Заказ 101/ });
    fireEvent.click(orderLink);

    // No section select on tablet
    expect(screen.queryByRole("combobox")).toBeNull();

    // Click "Начал"
    const startBtn = await screen.findByRole("button", { name: /начал/i });
    fireEvent.click(startBtn);

    await vi.waitFor(async () => {
      const timers = await timersOf("tablet:tab-1", "w-1");
      expect(timers).toHaveLength(1);
      const t0 = timers[0]!;
      expect(t0.owner).toBe("tablet:tab-1");
      expect(t0.channel).toBe("tablet");
      expect(t0.workerId).toBe("w-1");
      expect(t0.sectionId).toBe("sec-2");
    });

    // 3. "Мои часы"
    const hoursLink = screen.getByRole("link", { name: new RegExp(t("worker.nav.hours"), "i") });
    fireEvent.click(hoursLink);

    await vi.waitFor(() => {
      const fetchCalls = vi.mocked(fetch).mock.calls;
      expect(fetchCalls.some(([input]) => String(input).includes("/worker/summary?worker_id=w-1"))).toBe(false);
      expect(screen.queryByText(t("worker.hours.pay_by_pin"))).toBeNull();
      expect(screen.getByText(/1 500/)).toBeTruthy();
    });

    // 4. "Выйти" -> PIN form
    const logoutBtn = screen.getByRole("button", { name: new RegExp(t("worker.logout"), "i") });
    fireEvent.click(logoutBtn);

    await vi.waitFor(() => {
      expect(screen.getByLabelText(/табельный/i)).toBeTruthy();
      expect(screen.getByLabelText(/пин/i)).toBeTruthy();
    });

    // Navigate to /w/hours -> redirected to /w/ (PIN form)
    navigateFn("/w/hours");
    await vi.waitFor(() => {
      expect(screen.getByLabelText(/табельный/i)).toBeTruthy();
      expect(screen.getByLabelText(/пин/i)).toBeTruthy();
    });

    // Throughout the entire test GET /worker/me was called exactly once
    const meCalls = calls.filter((c) => c.key === "GET /worker/me");
    expect(meCalls).toHaveLength(1);
  });
});
