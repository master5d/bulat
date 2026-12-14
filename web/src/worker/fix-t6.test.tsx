import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { stubFetch } from "../test/fetch-stub";
import type { Task } from "../tasks/tasks-api";
import { openWorkerDb, waitTx } from "./db";
import { setDeviceToken } from "./device-session";
import { cachedGet, readCached } from "./offline-cache";
import { enqueue, flush, pending, QUEUE_EVENT } from "./queue";
import { RejectedPage } from "./rejected-page";
import { startTask, tasksCacheKey } from "./task-actions";
import { TasksBlock } from "./tasks-block";
import { TimerPage } from "./timer-page";
import { pauseTimer, startTimer, timersOf } from "./timers";
import { makeSender } from "./worker-client";
import { WorkerMeProvider } from "./worker-me";
import { HomePage } from "./home-page";

const base = {
  worker_id: "w-1", section_id: "sec-1", order_id: null, task_date: "2026-12-09", position: 1, norm_hours: null,
  started_at: null, submitted_at: null, return_note: null, blocked_reason_id: null, blocked_note: null, blocked_at: null,
  blocked_reason_name: null, order_number: null, worker_name: "А", section_name: "С", hours: "0",
};
const issued = { ...base, id: "t-1", text: "Прихватить", status: "issued" } as unknown as Task;
const startedAgo = (ms: number) => ({ ...issued, status: "started", started_at: new Date(Date.now() - ms).toISOString() });
const ORDER = {
  id: "ord-1", number: "F-1", title: "Ферма", mass_t: null, status: "active",
  sections: [{ section_id: "sec-1", name: "Заготовка", position: 1, unit: "т", planned_quantity: "5.000", completed: false }],
};
const localValue = (ms: number) => {
  const d = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const OWNER = "worker:w-1";
const key = { owner: OWNER, workerId: "w-1", orderId: "ord-1", sectionId: "sec-1", channel: "worker" as const };

function routes(tasks: unknown[], extra: Parameters<typeof stubFetch>[0] = {}) {
  return stubFetch({
    "GET /worker/orders": { status: 200, body: [ORDER] },
    "GET /worker/orders/ord-1": { status: 200, body: ORDER },
    "GET /worker/tasks": { status: 200, body: tasks },
    "GET /worker/block-reasons": { status: 200, body: [] },
    "GET /worker/me": { status: 200, body: { kind: "worker", worker: { id: "w-1", full_name: "И", personnel_no: "1", section_id: "sec-1", scheme: "hourly" }, tablet: null, today: "2026-12-09", timezone: "Europe/Moscow", sections: [{ id: "sec-1", name: "З", position: 1 }] } },
    ...extra,
  });
}

function showTimer(scheme = "hourly") {
  return render(
    <MemoryRouter initialEntries={["/w/o/ord-1"]}>
      <WorkerMeProvider>
        <Routes>
          <Route path="/w/o/:orderId" element={<TimerPage channel="worker" owner={OWNER} workerId="w-1" scheme={scheme} workerSectionId="sec-1" />} />
        </Routes>
      </WorkerMeProvider>
    </MemoryRouter>,
  );
}

describe("task 6 review fixes", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    const idb = new IDBFactory();
    globalThis.indexedDB = idb;
    window.indexedDB = idb;
    setDeviceToken("worker", "tok");
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("1: on a shared tablet a rejected action of another worker is not shown and not dismissed", async () => {
    stubFetch({ "GET /worker/me": { status: 200, body: { kind: "tablet", worker: null, tablet: { id: "tab-1", label: "П", section_id: "sec-1" }, today: "2026-12-09", timezone: "Europe/Moscow", sections: [] } } });
    const db = await openWorkerDb();
    const tx = db.transaction("rejected", "readwrite");
    for (const [id, worker] of [["r-a", "w-1"], ["r-b", "w-2"]] as const) {
      tx.objectStore("rejected").put({
        id, channel: "tablet", owner: "tablet:tab-1", path: "/worker/tasks/t-1/start",
        body: { worker_id: worker, at: "2026-12-09T08:00:00.000Z" }, createdAt: 1, attempts: 0, nextAt: 1, status: 409, code: "task_transition_invalid", rejectedAt: 2,
      });
    }
    await waitTx(tx);
    db.close();
    render(<MemoryRouter><WorkerMeProvider kind="tablet"><RejectedPage owner="tablet:tab-1" workerId="w-1" /></WorkerMeProvider></MemoryRouter>);
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Понятно" })).toHaveLength(1));
  });

  it("2: Продолжить on a paused timer with a started task offers Остановить и начать, then resumes", async () => {
    routes([startedAgo(600_000)]);
    await cachedGet("worker", "/worker/tasks", tasksCacheKey("w-1"));
    const t0 = Date.now() - 3_600_000;
    const timer = await startTimer(key, t0);
    await pauseTimer(timer.key, t0 + 600_000);
    showTimer();
    fireEvent.click(await screen.findByRole("button", { name: "Продолжить" }));
    fireEvent.click(await screen.findByRole("button", { name: "Остановить и начать" }));
    await waitFor(async () => expect((await pending(OWNER)).some((i) => i.path === "/worker/tasks/t-1/submit")).toBe(true));
    await waitFor(async () => expect((await timersOf(OWNER))[0]!.segments.at(-1)!.end).toBeNull());
  });

  it("3a: a piece worker names the quantity when a started task is stopped by the timer", async () => {
    routes([startedAgo(600_000)]);
    await cachedGet("worker", "/worker/tasks", tasksCacheKey("w-1"));
    showTimer("piece");
    fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
    fireEvent.click(await screen.findByRole("button", { name: "Остановить и начать" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(dialog.querySelector("input")!, { target: { value: "4" } });
    fireEvent.click(dialog.querySelector("button")!);
    await waitFor(async () => expect((await pending(OWNER)).some((i) => i.path === "/worker/tasks/t-1/submit" && i.body.quantity === "4")).toBe(true));
    expect(await screen.findByRole("button", { name: "Пауза" })).toBeTruthy();
  });

  it("3b: a forgotten task asks the end time when the timer stops it", async () => {
    routes([startedAgo(20 * 3_600_000)]);
    await cachedGet("worker", "/worker/tasks", tasksCacheKey("w-1"));
    showTimer();
    fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
    fireEvent.click(await screen.findByRole("button", { name: "Остановить и начать" }));
    const dialog = await screen.findByRole("dialog");
    const endMs = Date.now() - 10 * 3_600_000;
    fireEvent.change(dialog.querySelector('input[type="datetime-local"]')!, { target: { value: localValue(endMs) } });
    fireEvent.click(dialog.querySelectorAll("button")[0]!);
    await waitFor(async () => {
      const submit = (await pending(OWNER)).find((i) => i.path === "/worker/tasks/t-1/submit");
      expect(submit).toBeTruthy();
      expect(Math.abs(Date.parse(String(submit!.body.ended_at)) - endMs)).toBeLessThan(60_000);
    });
    expect(await screen.findByRole("button", { name: "Пауза" })).toBeTruthy();
  });

  it("3c: a forgotten timer is stopped with an end time when a task starts", async () => {
    routes([issued]);
    await startTimer(key, Date.now() - 20 * 3_600_000);
    render(<MemoryRouter><TasksBlock channel="worker" owner={OWNER} workerId="w-1" scheme="hourly" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
    fireEvent.click(await screen.findByRole("button", { name: "Остановить и начать" }));
    const dialog = await screen.findByRole("dialog");
    const endMs = Date.now() - 10 * 3_600_000;
    fireEvent.change(dialog.querySelector('input[type="datetime-local"]')!, { target: { value: localValue(endMs) } });
    fireEvent.click(dialog.querySelectorAll("button")[0]!);
    await waitFor(async () => expect((await pending(OWNER)).some((i) => i.path === "/worker/tasks/t-1/start")).toBe(true));
    const entry = (await pending(OWNER)).find((i) => i.path === "/worker/time-entries");
    expect(Math.abs(Date.parse(String(entry!.body.ended_at)) - endMs)).toBeLessThan(60_000);
    expect(screen.queryByText("Не удалось выполнить действие.")).toBeNull();
  });

  it("4: a rejection rolls the cached status back although TasksBlock is not mounted", async () => {
    routes([issued], { "POST /worker/tasks/t-1/start": { status: 409, body: { error: "task_transition_invalid" } } });
    await cachedGet("worker", "/worker/tasks", tasksCacheKey("w-1"));
    await startTask(issued, { channel: "worker", owner: OWNER, workerId: "w-1" }, Date.now());
    expect((await readCached<Task[]>("worker", tasksCacheKey("w-1")))![0]!.status).toBe("started");
    const result = await flush({ owner: OWNER, channel: "worker", send: makeSender("worker"), now: Date.now() });
    expect(result.rejected).toBe(1);
    expect((await readCached<Task[]>("worker", tasksCacheKey("w-1")))![0]!.status).toBe("issued");
  });

  it("4: QUEUE_EVENT is sent also when the flush stops on 401 after a rejection", async () => {
    stubFetch({
      "POST /worker/tasks/t-1/start": { status: 409, body: { error: "task_transition_invalid" } },
      "POST /worker/time-entries": { status: 401, body: { error: "unauthorized" } },
      "GET /worker/tasks": { status: 200, body: [issued] },
    });
    await enqueue({ id: "a", channel: "worker", owner: OWNER, path: "/worker/tasks/t-1/start", body: { at: "2026-12-09T08:00:00.000Z" } }, 1);
    await enqueue({ id: "b", channel: "worker", owner: OWNER, path: "/worker/time-entries", body: { id: "b" } }, 2);
    const seen = vi.fn();
    window.addEventListener(QUEUE_EVENT, seen);
    const result = await flush({ owner: OWNER, channel: "worker", send: makeSender("worker"), now: Date.now() });
    expect(result).toMatchObject({ rejected: 1, stopped: "unauthorized" });
    await waitFor(() => expect(seen).toHaveBeenCalled());
    window.removeEventListener(QUEUE_EVENT, seen);
  });

  it("5: on a tablet the tasks block comes first and the request names the worker", async () => {
    setDeviceToken("tablet", "tab-tok");
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      urls.push(url);
      const body = url.includes("/worker/tasks") ? [issued] : url.includes("/worker/orders") ? [ORDER] : [];
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
    render(<MemoryRouter><HomePage channel="tablet" owner="tablet:tab-1" workerId="w-1" /></MemoryRouter>);
    const tasks = await screen.findByText("Мои задания на сегодня");
    const orders = await screen.findByText("Активные заказы");
    expect(tasks.compareDocumentPosition(orders) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(urls.some((u) => u.includes("/worker/tasks?worker_id=w-1"))).toBe(true);
  });

  it("5: a started task makes the timer start offer Остановить и начать", async () => {
    routes([startedAgo(600_000)]);
    await cachedGet("worker", "/worker/tasks", tasksCacheKey("w-1"));
    showTimer();
    fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
    expect(await screen.findByRole("button", { name: "Остановить и начать" })).toBeTruthy();
    expect(await pending(OWNER)).toHaveLength(0);
  });
});
