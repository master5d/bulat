import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { stubFetch } from "../test/fetch-stub";
import type { Task } from "../tasks/tasks-api";
import { setDeviceToken } from "./device-session";
import { dismissRejected, flush, pending, rejectedItems } from "./queue";
import { rejectedReason } from "./rejected-format";
import { startTimer, timersOf } from "./timers";
import { TasksBlock } from "./tasks-block";
import { makeSender } from "./worker-client";

const base = {
  worker_id: "w-1", section_id: "s-1", order_id: null, task_date: "2026-12-09", position: 1, norm_hours: "3.0",
  started_at: null, submitted_at: null, return_note: null, blocked_reason_id: null, blocked_note: null, blocked_at: null,
  blocked_reason_name: null, order_number: "0415", worker_name: "А", section_name: "С", hours: "0",
};
const issued = { ...base, id: "t-1", text: "Прихватить косынки", status: "issued" } as unknown as Task;
const REASONS = [
  { id: "r-1", code: "no_material", name: "нет материала", position: 1, active: true, requires_note: false },
  { id: "r-2", code: "other", name: "другое", position: 2, active: true, requires_note: true },
];

const localValue = (ms: number) => {
  const d = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

function show(scheme: string | null = "hourly") {
  return render(
    <MemoryRouter>
      <TasksBlock channel="worker" owner="worker:w-1" workerId="w-1" scheme={scheme} />
    </MemoryRouter>,
  );
}

describe("TasksBlock", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    globalThis.indexedDB = new IDBFactory();
    setDeviceToken("worker", "tok");
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("is hidden without tasks", async () => {
    stubFetch({ "GET /worker/tasks": { status: 200, body: [] } });
    show();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText("Мои задания на сегодня")).toBeNull();
  });

  it("Начал queues start and shows the running clock", async () => {
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [issued] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
    expect(await screen.findByLabelText("Идёт работа")).toBeTruthy();
    const [item] = await pending("worker:w-1");
    expect(item!.path).toBe("/worker/tasks/t-1/start");
  });

  it("Сдал of a piece worker asks the quantity and queues submit", async () => {
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [{ ...issued, status: "started", started_at: new Date(Date.now() - 600_000).toISOString() }] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show("piece");
    fireEvent.click(await screen.findByRole("button", { name: "Сдал" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(dialog.querySelector("input")!, { target: { value: "4" } });
    fireEvent.click(dialog.querySelector("button")!);
    await waitFor(async () => expect((await pending("worker:w-1")).length).toBe(1));
    const [item] = await pending("worker:w-1");
    expect(item!.path).toBe("/worker/tasks/t-1/submit");
    expect(item!.body.quantity).toBe("4");
    expect(await screen.findByText("сдано, ждёт приёмки")).toBeTruthy();
  });

  it("a segment longer than the forgotten-timer threshold asks the end time", async () => {
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [{ ...issued, status: "started", started_at: new Date(Date.now() - 20 * 3_600_000).toISOString() }] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Сдал" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.querySelector('input[type="datetime-local"]')).toBeTruthy();
    fireEvent.click(dialog.querySelectorAll("button")[0]!);
    expect(await screen.findByText(/Время конца раньше начала/)).toBeTruthy();
    expect(await pending("worker:w-1")).toHaveLength(0);
  });

  it("Не могу: a reason that requires a note needs the text", async () => {
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [issued] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Не могу" }));
    fireEvent.click(await screen.findByRole("button", { name: "другое" }));
    const dialog = screen.getByRole("dialog");
    const confirm = () => Array.from(dialog.querySelectorAll("button")).find((b) => b.textContent === "Не могу")!;
    fireEvent.click(confirm());
    expect(await screen.findByText("Для этой причины нужно пояснение.")).toBeTruthy();
    fireEvent.change(dialog.querySelector("textarea")!, { target: { value: "сломан кран" } });
    fireEvent.click(confirm());
    await waitFor(async () => expect((await pending("worker:w-1")).length).toBe(1));
    const [item] = await pending("worker:w-1");
    expect(item!.body).toMatchObject({ reason_id: "r-2", note: "сломан кран" });
  });

  it("a running timer on this device makes Начал offer Остановить и начать", async () => {
    await startTimer({ owner: "worker:w-1", workerId: "w-1", orderId: "o-1", sectionId: "s-1", channel: "worker" }, Date.now() - 1000);
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [issued] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
    expect(await pending("worker:w-1")).toHaveLength(0);
    fireEvent.click(await screen.findByRole("button", { name: "Остановить и начать" }));
    await waitFor(async () => expect((await pending("worker:w-1")).some((i) => i.path === "/worker/tasks/t-1/start")).toBe(true));
    const [timer] = await timersOf("worker:w-1");
    expect(timer!.segments.at(-1)!.end).not.toBeNull();
  });

  it("offline the list comes from the cache and the action waits in the queue", async () => {
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [issued] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    const first = show();
    await screen.findByText(/Прихватить косынки/);
    first.unmount();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    Object.defineProperty(navigator, "onLine", { value: false, configurable: true });
    try {
      show();
      fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
      await waitFor(async () => expect((await pending("worker:w-1")).length).toBe(1));
    } finally {
      Object.defineProperty(navigator, "onLine", { value: true, configurable: true });
    }
  });

  it("returned task shows the acceptor's text and Начал; submitted shows the wait", async () => {
    stubFetch({
      "GET /worker/tasks": {
        status: 200,
        body: [
          { ...issued, status: "returned", return_note: "дожать швы" },
          { ...issued, id: "t-2", text: "Другое", status: "submitted" },
        ],
      },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    expect(await screen.findByText("возвращено: дожать швы")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Начал" })).toBeTruthy();
    expect(screen.getByText("сдано, ждёт приёмки")).toBeTruthy();
  });

  it("a rejected action lands in the rejected list and the status rolls back", async () => {
    const calls = stubFetch({
      "GET /worker/tasks": { status: 200, body: [issued] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
      "POST /worker/tasks/t-1/start": { status: 409, body: { error: "task_transition_invalid" } },
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
    await screen.findByLabelText("Идёт работа");
    const result = await flush({ owner: "worker:w-1", channel: "worker", send: makeSender("worker"), now: Date.now() });
    expect(result.rejected).toBe(1);
    expect(calls.some((c) => c.key === "POST /worker/tasks/t-1/start")).toBe(true);
    const [rejected] = await rejectedItems("worker:w-1");
    expect(rejected!.status).toBe(409);
    await waitFor(() => expect(screen.queryByLabelText("Идёт работа")).toBeNull());
    expect(screen.getByRole("button", { name: "Начал" })).toBeTruthy();
    await dismissRejected(rejected!.id);
  });

  it("a started task hides Начал of the other tasks", async () => {
    stubFetch({
      "GET /worker/tasks": {
        status: 200,
        body: [{ ...issued, status: "started", started_at: new Date(Date.now() - 600_000).toISOString() }, { ...issued, id: "t-2", text: "Второе" }],
      },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    await screen.findByText(/Второе/);
    expect(screen.queryByRole("button", { name: "Начал" })).toBeNull();
  });

  it("a long segment: the chosen end time goes with Сдал", async () => {
    const endMs = Date.now() - 10 * 3_600_000;
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [{ ...issued, status: "started", started_at: new Date(Date.now() - 20 * 3_600_000).toISOString() }] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Сдал" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(dialog.querySelector('input[type="datetime-local"]')!, { target: { value: localValue(endMs) } });
    fireEvent.click(dialog.querySelectorAll("button")[0]!);
    await waitFor(async () => expect((await pending("worker:w-1")).length).toBe(1));
    const [submit] = await pending("worker:w-1");
    expect(Math.abs(Date.parse(String(submit!.body.ended_at)) - endMs)).toBeLessThan(60_000);
  });

  it("a long segment: the chosen end time goes with Не могу", async () => {
    const endMs = Date.now() - 10 * 3_600_000;
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [{ ...issued, status: "started", started_at: new Date(Date.now() - 20 * 3_600_000).toISOString() }] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Не могу" }));
    fireEvent.click(await screen.findByRole("button", { name: "нет материала" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(dialog.querySelector('input[type="datetime-local"]')!, { target: { value: localValue(endMs) } });
    fireEvent.click(Array.from(dialog.querySelectorAll("button")).find((b) => b.textContent === "Не могу")!);
    await waitFor(async () => expect((await pending("worker:w-1")).length).toBe(1));
    const [block] = await pending("worker:w-1");
    expect(Math.abs(Date.parse(String(block!.body.at)) - endMs)).toBeLessThan(60_000);
    expect(block!.body.entry_id).toBeTruthy();
  });

  it.each([403, 422])("a task action rejected with %i has a readable reason", (status) => {
    const code = status === 403 ? "section_forbidden" : "task_end_required";
    const text = rejectedReason({ status, code, body: {}, path: "/worker/tasks/t-1/submit" });
    expect(text).not.toContain(code);
    expect(rejectedReason({ status, code: "unknown_x", body: {}, path: "/worker/tasks/t-1/submit" })).toContain("Сервер не принял действие по заданию");
  });

  it("Начал and at once Сдал: the end is not before the start", async () => {
    stubFetch({
      "GET /worker/tasks": { status: 200, body: [issued] },
      "GET /worker/block-reasons": { status: 200, body: REASONS },
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Начал" }));
    await screen.findByLabelText("Идёт работа");
    // The screen tick is stale: the dialog must read the clock itself.
    const real = Date.now();
    vi.spyOn(Date, "now").mockReturnValue(real - 60_000);
    fireEvent.click(await screen.findByRole("button", { name: "Сдал" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(dialog.querySelectorAll("button")[0]!);
    await waitFor(async () => expect((await pending("worker:w-1")).length).toBe(2));
    const items = await pending("worker:w-1");
    const start = items.find((i) => i.path.endsWith("/start"))!;
    const submit = items.find((i) => i.path.endsWith("/submit"))!;
    expect(Date.parse(String(submit.body.ended_at))).toBeGreaterThanOrEqual(Date.parse(String(start.body.at)));
    vi.restoreAllMocks();
  });
});
