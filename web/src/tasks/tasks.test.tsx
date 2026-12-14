import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { DemoModeProvider } from "../app/demo-mode";
import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import sections from "../test/fixtures/sections.json";
import workers from "../test/fixtures/workers.json";
import type { Task, TasksReply } from "./tasks-api";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

const ACTIVE_WORKERS = workers.filter((w) => w.archived_at === null);
const WORKER_A = ACTIVE_WORKERS[0]!;
const WORKER_B = ACTIVE_WORKERS[1]!;
const SECTION_A = sections.find((s) => s.id === WORKER_A.section_id)!;
const SECTION_B = sections.find((s) => s.id === WORKER_B.section_id)!;

const ORDER_ACTIVE = {
  id: "00000000-0000-4000-8000-000000009001",
  number: "0412",
  title: "Рама цеха",
  status: "active",
};
const ORDER_DRAFT = {
  id: "00000000-0000-4000-8000-000000009002",
  number: "0413",
  title: "Черновик заказа",
  status: "draft",
};

function makeTask(overrides: Partial<Task>): Task {
  return {
    id: "00000000-0000-4000-8000-000000007001",
    worker_id: WORKER_A.id,
    section_id: WORKER_A.section_id,
    order_id: ORDER_ACTIVE.id,
    task_date: "2026-12-09",
    position: 1,
    text: "Собрать раму по листу 3",
    norm_hours: "2.00",
    status: "draft",
    issued_by: null,
    issued_at: null,
    started_at: null,
    submitted_at: null,
    accepted_by: null,
    accepted_at: null,
    blocked_reason_id: null,
    blocked_note: null,
    blocked_at: null,
    return_note: null,
    carried_from: null,
    created_at: "2026-12-08T10:00:00Z",
    worker_name: WORKER_A.full_name,
    order_number: ORDER_ACTIVE.number,
    section_name: SECTION_A.name,
    blocked_reason_name: null,
    hours: "0.00",
    ...overrides,
  };
}

function defaultReply(): TasksReply {
  return {
    date: "2026-12-09",
    tasks: [
      makeTask({
        id: "00000000-0000-4000-8000-000000007001",
        position: 1,
        text: "Собрать раму по листу 3",
        norm_hours: "2.00",
        status: "draft",
      }),
      makeTask({
        id: "00000000-0000-4000-8000-000000007002",
        position: 2,
        order_id: null,
        order_number: null,
        text: "Убрать участок",
        norm_hours: "1.50",
        status: "draft",
      }),
      makeTask({
        id: "00000000-0000-4000-8000-000000007003",
        worker_id: WORKER_B.id,
        worker_name: WORKER_B.full_name,
        section_id: WORKER_B.section_id,
        section_name: SECTION_B.name,
        position: 1,
        text: "Прихватить косынки",
        norm_hours: "3.00",
        status: "issued",
      }),
    ],
    tails: [
      makeTask({
        id: "00000000-0000-4000-8000-000000007010",
        worker_id: WORKER_B.id,
        worker_name: WORKER_B.full_name,
        section_id: WORKER_B.section_id,
        section_name: SECTION_B.name,
        task_date: "2026-12-08",
        text: "Зачистить швы",
        status: "blocked",
        blocked_reason_id: "00000000-0000-4000-8000-000000008001",
        blocked_reason_name: "Нет деталей или материала",
      }),
      makeTask({
        id: "00000000-0000-4000-8000-000000007011",
        worker_id: WORKER_A.id,
        worker_name: WORKER_A.full_name,
        section_id: WORKER_A.section_id,
        section_name: SECTION_A.name,
        task_date: "2026-12-08",
        text: "Начатая вчера сварка",
        status: "started",
        started_at: "2026-12-08T08:00:00Z",
      }),
    ],
    awaiting: [
      makeTask({
        id: "00000000-0000-4000-8000-000000007020",
        task_date: "2026-12-08",
        text: "Сваренная балка",
        status: "submitted",
        submitted_at: "2026-12-08T15:00:00Z",
        hours: "2.50",
      }),
    ],
  };
}

let workersGate: Promise<void> | null = null;

function renderTasks(routes: StubRoutes = {}, role: "owner" | "staff" | "technologist" = "technologist") {
  setToken("user-token");
  const urls: string[] = [];
  const baseRoutes: StubRoutes = {
    "GET /auth/me": { status: 200, body: { ...authMe, role } },
    "GET /reports/morning": { status: 200, body: { on: "2026-12-08" } },
    "GET /workers": { status: 200, body: workers },
    "GET /sections": { status: 200, body: sections },
    "GET /orders": { status: 200, body: [ORDER_ACTIVE, ORDER_DRAFT] },
    "GET /tasks": { status: 200, body: defaultReply() },
    "GET /feedback": { status: 200, body: [] },
    ...routes,
  };
  const calls = stubFetch(baseRoutes);
  const originalFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      urls.push(String(input));
      if (workersGate !== null && String(input).includes("/workers")) await workersGate;
      return originalFetch(input, init);
    }),
  );
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/tasks"]}>
      <AuthProvider>
        <DemoModeProvider>
          <AppRoutes />
        </DemoModeProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
  return { calls, urls, user };
}

function bodies(calls: StubCall[], key: string): unknown[] {
  return calls.filter((call) => call.key === key).map((call) => JSON.parse(String(call.init?.body)));
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.removeItem("bulat.demo");
});

afterEach(() => {
  workersGate = null;
  vi.unstubAllGlobals();
});

test.each(["owner", "staff", "technologist"] as const)("nav link visible for %s", async (role) => {
  renderTasks({}, role);
  const nav = await screen.findByRole("navigation", { name: t("nav.label") });
  expect(within(nav).getByRole("link", { name: t("nav.tasks") })).toBeTruthy();
});

test("defaults to tomorrow by shop date and groups tasks by worker with norm sum", async () => {
  const { urls } = renderTasks();
  expect(await screen.findByText("Собрать раму по листу 3")).toBeTruthy();
  expect(urls.some((u) => u.includes("/tasks?date=2026-12-09"))).toBe(true);
  const dateInput = screen.getByLabelText(t("tasks.date")) as HTMLInputElement;
  expect(dateInput.value).toBe("2026-12-09");
  // Worker A has 2.00 + 1.50 = 3,5 ч in one group card
  expect(screen.getByText(/3,5 ч/)).toBeTruthy();
  const groupCard = screen.getByText("Собрать раму по листу 3").closest("ul")!.parentElement!;
  expect(within(groupCard).getByText("Убрать участок")).toBeTruthy();
  expect(within(groupCard).getByText(new RegExp(WORKER_A.full_name))).toBeTruthy();
  expect(within(groupCard).getByText(/3,5 ч/)).toBeTruthy();
  expect(screen.getAllByText(new RegExp(WORKER_B.full_name)).length).toBeGreaterThan(0);
});

test("+ Задание sends POST /tasks with client id, worker's section by default, and order_id null for без заказа", async () => {
  const created = makeTask({
    id: "00000000-0000-4000-8000-000000007099",
    worker_id: WORKER_B.id,
    section_id: WORKER_B.section_id,
    order_id: null,
    order_number: null,
    text: "Уборка цеха",
    norm_hours: "1.50",
  });
  const { calls, user } = renderTasks({
    "POST /tasks": { status: 201, body: created },
  });
  await screen.findByText("Собрать раму по листу 3");
  await user.click(screen.getByRole("button", { name: t("tasks.add") }));
  const dialog = await screen.findByRole("dialog");

  await user.selectOptions(within(dialog).getByLabelText(t("tasks.form.worker")), WORKER_B.id);
  const sectionSelect = within(dialog).getByLabelText(t("tasks.form.section")) as HTMLSelectElement;
  expect(sectionSelect.value).toBe(WORKER_B.section_id);

  const orderSelect = within(dialog).getByLabelText(t("tasks.form.order")) as HTMLSelectElement;
  expect(orderSelect.value).toBe("");
  // Draft order must not appear in the order selector
  expect(within(orderSelect).queryByText(/0413/)).toBeNull();
  expect(within(orderSelect).getByText(/0412/)).toBeTruthy();

  await user.type(within(dialog).getByLabelText(t("tasks.form.text")), "Уборка цеха");
  await user.type(within(dialog).getByLabelText(t("tasks.form.norm_hours")), "1.5");
  await user.click(within(dialog).getByRole("button", { name: t("tasks.form.create") }));

  await waitFor(() => expect(bodies(calls, "POST /tasks")).toHaveLength(1));
  const payload = bodies(calls, "POST /tasks")[0] as Record<string, unknown>;
  expect(payload.id).toMatch(UUID_RE);
  expect(payload).toMatchObject({
    worker_id: WORKER_B.id,
    section_id: WORKER_B.section_id,
    order_id: null,
    task_date: "2026-12-09",
    text: "Уборка цеха",
    norm_hours: "1.5",
  });
});

test("Выдать все черновики sends all draft ids in one POST /tasks/issue request", async () => {
  const { calls, user } = renderTasks({
    "POST /tasks/issue": { status: 200, body: [] },
  });
  await screen.findByText("Собрать раму по листу 3");
  await user.click(screen.getByRole("button", { name: t("tasks.issue_all") }));
  await waitFor(() => expect(bodies(calls, "POST /tasks/issue")).toHaveLength(1));
  expect(bodies(calls, "POST /tasks/issue")[0]).toEqual({
    ids: ["00000000-0000-4000-8000-000000007001", "00000000-0000-4000-8000-000000007002"],
  });
});

test("tails: Перенести with an empty date shows an error and sends nothing", async () => {
  const carryBlocked = "POST /tasks/00000000-0000-4000-8000-000000007010/carry";
  const { calls, user } = renderTasks({ [carryBlocked]: { status: 201, body: makeTask({}) } });
  await screen.findByText("Зачистить швы");
  const blockedItem = screen.getByText("Зачистить швы").closest("li")!;
  await user.click(within(blockedItem).getByRole("button", { name: t("tasks.tails.carry") }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.change(within(dialog).getByLabelText(t("tasks.tails.carry_date")), { target: { value: "" } });
  await user.click(within(dialog).getByRole("button", { name: t("tasks.tails.carry_confirm") }));
  expect(within(dialog).getByText(t("tasks.tails.carry_date_required"))).toBeTruthy();
  expect(bodies(calls, carryBlocked)).toHaveLength(0);
});

test("tails: Перенести sends carry with new id and selected date; started tail requires ended_at; Снять sends cancel", async () => {
  const carryBlocked = "POST /tasks/00000000-0000-4000-8000-000000007010/carry";
  const carryStarted = "POST /tasks/00000000-0000-4000-8000-000000007011/carry";
  const cancelBlocked = "POST /tasks/00000000-0000-4000-8000-000000007010/cancel";
  const { calls, user } = renderTasks({
    [carryBlocked]: { status: 201, body: makeTask({ id: "00000000-0000-4000-8000-000000007090" }) },
    [carryStarted]: { status: 201, body: makeTask({ id: "00000000-0000-4000-8000-000000007091" }) },
    [cancelBlocked]: { status: 200, body: makeTask({ status: "cancelled" }) },
  });
  await screen.findByText("Зачистить швы");

  // 1. Carry blocked tail
  const blockedItem = screen.getByText("Зачистить швы").closest("li")!;
  await user.click(within(blockedItem).getByRole("button", { name: t("tasks.tails.carry") }));
  let dialog = await screen.findByRole("dialog");
  fireEvent.change(within(dialog).getByLabelText(t("tasks.tails.carry_date")), { target: { value: "2026-12-10" } });
  await user.click(within(dialog).getByRole("button", { name: t("tasks.tails.carry_confirm") }));
  await waitFor(() => expect(bodies(calls, carryBlocked)).toHaveLength(1));
  const carryPayload = bodies(calls, carryBlocked)[0] as Record<string, unknown>;
  expect(carryPayload.id).toMatch(UUID_RE);
  expect(carryPayload.task_date).toBe("2026-12-10");

  // 2. Carry started tail requires ended_at
  const startedItem = screen.getByText("Начатая вчера сварка").closest("li")!;
  await user.click(within(startedItem).getByRole("button", { name: t("tasks.tails.carry") }));
  dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("button", { name: t("tasks.tails.carry_confirm") }));
  expect(within(dialog).getByText(t("tasks.tails.ended_at_required"))).toBeTruthy();
  expect(bodies(calls, carryStarted)).toHaveLength(0);

  fireEvent.change(within(dialog).getByLabelText(t("tasks.tails.ended_at")), { target: { value: "2026-12-08T17:00" } });
  await user.click(within(dialog).getByRole("button", { name: t("tasks.tails.carry_confirm") }));
  await waitFor(() => expect(bodies(calls, carryStarted)).toHaveLength(1));
  const startedPayload = bodies(calls, carryStarted)[0] as Record<string, unknown>;
  expect(startedPayload.id).toMatch(UUID_RE);
  expect(startedPayload.entry_id).toMatch(UUID_RE);
  expect(typeof startedPayload.ended_at).toBe("string");

  // 3. Cancel blocked tail
  await user.click(within(blockedItem).getByRole("button", { name: t("tasks.tails.cancel") }));
  await waitFor(() => expect(calls.filter((c) => c.key === cancelBlocked)).toHaveLength(1));
});

test("awaiting block: Принять accepts; Вернуть requires note and sends return", async () => {
  const acceptKey = "POST /tasks/00000000-0000-4000-8000-000000007020/accept";
  const returnKey = "POST /tasks/00000000-0000-4000-8000-000000007020/return";
  const { calls, user } = renderTasks({
    [acceptKey]: { status: 200, body: makeTask({ status: "accepted" }) },
    [returnKey]: { status: 200, body: makeTask({ status: "returned", return_note: "Проварить угол" }) },
  });
  await screen.findByText("Сваренная балка");
  const item = screen.getByText("Сваренная балка").closest("li")!;

  await user.click(within(item).getByRole("button", { name: t("tasks.awaiting.accept") }));
  await waitFor(() => expect(calls.filter((c) => c.key === acceptKey)).toHaveLength(1));

  await user.click(within(item).getByRole("button", { name: t("tasks.awaiting.return") }));
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("button", { name: t("tasks.awaiting.return_confirm") }));
  expect(within(dialog).getByText(t("tasks.awaiting.return_note_required"))).toBeTruthy();
  expect(bodies(calls, returnKey)).toHaveLength(0);

  await user.type(within(dialog).getByLabelText(t("tasks.awaiting.return_note")), "Проварить угол");
  await user.click(within(dialog).getByRole("button", { name: t("tasks.awaiting.return_confirm") }));
  await waitFor(() => expect(bodies(calls, returnKey)).toEqual([{ note: "Проварить угол" }]));
});

test("server error is shown via errorText and typed input is preserved", async () => {
  const { user } = renderTasks({
    "POST /tasks": { status: 409, body: { error: "task_conflict" } },
  });
  await screen.findByText("Собрать раму по листу 3");
  await user.click(screen.getByRole("button", { name: t("tasks.add") }));
  const dialog = await screen.findByRole("dialog");
  const textInput = within(dialog).getByLabelText(t("tasks.form.text")) as HTMLTextAreaElement;
  await user.type(textInput, "Важное задание");
  await user.click(within(dialog).getByRole("button", { name: t("tasks.form.create") }));

  expect(await within(dialog).findByText(t("errors.task_conflict"))).toBeTruthy();
  expect(textInput.value).toBe("Важное задание");
});

// ---- fixes of the task 5 review ----

const SHOP = {
  timezone: "Europe/Moscow",
  shift_start: "08:00",
  unpaid_breaks: [["12:00", "13:00"]],
};

test("issue-all takes ids only from the answer of the current day and waits for it", async () => {
  let release: (() => void) | null = null;
  const nextDay = [makeTask({ id: "00000000-0000-4000-8000-000000007777", task_date: "2026-12-10", status: "draft" })];
  const { calls, user } = renderTasks({
    "POST /tasks/issue": { status: 200, body: [] },
  });
  await screen.findByText("Собрать раму по листу 3");
  const base = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes("date=2026-12-10")) {
        await new Promise<void>((resolve) => { release = resolve; });
        return Response.json({ date: "2026-12-10", tasks: nextDay, tails: [], awaiting: [] });
      }
      return base(input, init);
    }),
  );
  fireEvent.change(screen.getByLabelText(t("tasks.date")), { target: { value: "2026-12-10" } });
  const issue = screen.getByRole("button", { name: t("tasks.issue_all") }) as HTMLButtonElement;
  await waitFor(() => expect(release).not.toBeNull());
  expect(issue.disabled).toBe(true);
  await user.click(issue);
  expect(bodies(calls, "POST /tasks/issue")).toHaveLength(0);
  release!();
  await waitFor(() => expect(issue.disabled).toBe(false));
  await user.click(issue);
  await waitFor(() => expect(bodies(calls, "POST /tasks/issue")).toEqual([{ ids: ["00000000-0000-4000-8000-000000007777"] }]));
});

test("started tail: closing time defaults to the window end and is read in the shop zone, not the browser's", async () => {
  const previousTz = process.env.TZ;
  process.env.TZ = "America/New_York";
  try {
    const carryStarted = "POST /tasks/00000000-0000-4000-8000-000000007011/carry";
    const { calls, user } = renderTasks({
      "GET /shop": { status: 200, body: SHOP },
      [carryStarted]: { status: 201, body: makeTask({ id: "00000000-0000-4000-8000-000000007091" }) },
    });
    await screen.findByText("Начатая вчера сварка");
    await waitFor(() => expect(calls.some((c) => c.key === "GET /shop")).toBe(true));
    const startedItem = screen.getByText("Начатая вчера сварка").closest("li")!;
    await user.click(within(startedItem).getByRole("button", { name: t("tasks.tails.carry") }));
    const dialog = await screen.findByRole("dialog");
    const field = within(dialog).getByLabelText(t("tasks.tails.ended_at")) as HTMLInputElement;
    // 08:00 + 8 h + 1 h lunch inside the window = 17:00 on the day the task started (Moscow 2026-12-08)
    expect(field.value).toBe("2026-12-08T17:00");
    await user.click(within(dialog).getByRole("button", { name: t("tasks.tails.carry_confirm") }));
    await waitFor(() => expect(bodies(calls, carryStarted)).toHaveLength(1));
    expect((bodies(calls, carryStarted)[0] as { ended_at: string }).ended_at).toBe("2026-12-08T14:00:00.000Z");
  } finally {
    if (previousTz === undefined) delete process.env.TZ;
    else process.env.TZ = previousTz;
  }
});

test("typed form text survives the late answer of /workers", async () => {
  let deliver: () => void = () => undefined;
  workersGate = new Promise<void>((resolve) => { deliver = resolve; });
  const { user } = renderTasks();
  await screen.findByText("Собрать раму по листу 3");
  await user.click(screen.getByRole("button", { name: t("tasks.add") }));
  const dialog = await screen.findByRole("dialog");
  const text = within(dialog).getByLabelText(t("tasks.form.text")) as HTMLTextAreaElement;
  await user.type(text, "Не потерять");
  deliver();
  const worker = within(dialog).getByLabelText(t("tasks.form.worker")) as HTMLSelectElement;
  await waitFor(() => expect(worker.options.length).toBeGreaterThan(1));
  expect(text.value).toBe("Не потерять");
});

test("a started task of the selected day can be taken off through the closing dialog", async () => {
  const cancelKey = "POST /tasks/00000000-0000-4000-8000-000000007030/cancel";
  const reply = defaultReply();
  reply.tasks.push(makeTask({
    id: "00000000-0000-4000-8000-000000007030",
    text: "Начатая сегодня",
    status: "started",
    started_at: "2026-12-09T05:00:00Z",
    position: 3,
  }));
  const { calls, user } = renderTasks({
    "GET /tasks": { status: 200, body: reply },
    "GET /shop": { status: 200, body: SHOP },
    [cancelKey]: { status: 200, body: makeTask({ status: "cancelled" }) },
  });
  const item = (await screen.findByText("Начатая сегодня")).closest("li")!;
  await user.click(within(item).getByRole("button", { name: t("tasks.cancel") }));
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("button", { name: t("tasks.tails.cancel_confirm") }));
  await waitFor(() => expect(bodies(calls, cancelKey)).toHaveLength(1));
  const body = bodies(calls, cancelKey)[0] as { ended_at: string; entry_id: string };
  expect(body.ended_at).toBe("2026-12-09T14:00:00.000Z");
  expect(body.entry_id).toMatch(UUID_RE);
});

test("a submitted task in the acceptance queue can be taken off", async () => {
  const cancelKey = "POST /tasks/00000000-0000-4000-8000-000000007020/cancel";
  const { calls, user } = renderTasks({ [cancelKey]: { status: 200, body: makeTask({ status: "cancelled" }) } });
  const item = (await screen.findByText("Сваренная балка")).closest("li")!;
  await user.click(within(item).getByRole("button", { name: t("tasks.cancel") }));
  await waitFor(() => expect(calls.filter((c) => c.key === cancelKey)).toHaveLength(1));
});

test("all-sections summary groups by worker and section", async () => {
  const reply = defaultReply();
  reply.tasks = [
    makeTask({ id: "00000000-0000-4000-8000-000000007041", text: "Первый участок", norm_hours: "1.00" }),
    makeTask({
      id: "00000000-0000-4000-8000-000000007042",
      text: "Второй участок",
      norm_hours: "2.00",
      section_id: SECTION_B.id,
      section_name: SECTION_B.name,
    }),
  ];
  renderTasks({ "GET /tasks": { status: 200, body: reply } });
  const first = (await screen.findByText("Первый участок")).closest("ul")!.parentElement!;
  const second = screen.getByText("Второй участок").closest("ul")!.parentElement!;
  expect(first).not.toBe(second);
  expect(within(first).getByText(SECTION_A.name)).toBeTruthy();
  expect(within(second).getByText(SECTION_B.name)).toBeTruthy();
});
