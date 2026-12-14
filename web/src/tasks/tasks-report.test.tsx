import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { DemoModeProvider } from "../app/demo-mode";
import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import type { TasksReport } from "./tasks-api";

function report(overrides: Partial<TasksReport> = {}): TasksReport {
  return {
    from: "2026-12-07",
    to: "2026-12-13",
    counts: { issued: 5, accepted: 3, cancelled: 1, blocked: 2 },
    workers: [
      {
        worker_id: "00000000-0000-4000-8000-000000000a01",
        worker_name: "Тестовый Иван",
        idle_hours: "1.50",
        worked_hours: "6.50",
        awaiting_hours: "0.75",
        norm_hours: "4.00",
        fact_hours: "5.00",
      },
    ],
    reasons: [
      { reason_id: "00000000-0000-4000-8000-000000000b01", name: "Нет деталей или материала", count: 1, share: "0.5000" },
      { reason_id: "00000000-0000-4000-8000-000000000b02", name: "Ошибка в чертеже", count: 1, share: "0.5000" },
    ],
    no_order: { hours: "2.00", wages: null },
    ...overrides,
  };
}

function renderReport(
  body: TasksReport,
  role: "owner" | "technologist" = "technologist",
  extra: StubRoutes = {},
) {
  setToken("user-token");
  const routes: StubRoutes = {
    "GET /auth/me": { status: 200, body: { ...authMe, role } },
    "GET /reports/morning": { status: 200, body: { on: "2026-12-09" } },
    "GET /reports/tasks": { status: 200, body },
    "GET /feedback": { status: 200, body: [] },
    "GET /workers": { status: 200, body: [{ id: "00000000-0000-4000-8000-000000000a01", full_name: "Другой Пётр", section_id: "00000000-0000-4000-8000-000000000c01", archived_at: null }] },
    "GET /sections": { status: 200, body: [{ id: "00000000-0000-4000-8000-000000000c01", name: "Сварка", shift_hours: "8.00" }] },
    ...extra,
  };
  const calls = stubFetch(routes);
  const urls: string[] = [];
  const originalFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      urls.push(String(input));
      return originalFetch(input, init);
    }),
  );
  render(
    <MemoryRouter initialEntries={["/tasks/report"]}>
      <AuthProvider>
        <DemoModeProvider>
          <AppRoutes />
        </DemoModeProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
  return { calls, urls };
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.removeItem("bulat.demo");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("period defaults to the current week and the three hour columns show", async () => {
  const { urls } = renderReport(report());
  expect(await screen.findByText("Тестовый Иван")).toBeTruthy();
  // 2026-12-09 is Wednesday: the week is 7..13 December
  expect(urls.some((u) => u.includes("/reports/tasks?from=2026-12-07&to=2026-12-13"))).toBe(true);
  const row = screen.getByText("Тестовый Иван").closest("tr")!;
  expect(within(row).getByText("6,5 ч")).toBeTruthy();
  expect(within(row).getByText("1,5 ч")).toBeTruthy();
  expect(within(row).getByText("0,75 ч")).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: t("tasks.report.worked") })).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: t("tasks.report.idle") })).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: t("tasks.report.awaiting") })).toBeTruthy();
});

test("reasons show their share in percent", async () => {
  renderReport(report());
  const item = (await screen.findByText("Ошибка в чертеже")).closest("li")!;
  expect(item.textContent).toMatch(/50\s%/);
});

test("null awaiting hours shows the hint with a link to the settings for the owner", async () => {
  renderReport(report({ workers: [{ ...report().workers[0]!, awaiting_hours: null }] }), "owner");
  const link = await screen.findByRole("link", { name: t("tasks.report.shift_start_link") });
  expect(link.getAttribute("href")).toBe("/settings");
  expect(screen.getByText(new RegExp(t("tasks.report.shift_start_hint")))).toBeTruthy();
});

test("the settings link is hidden from a non-owner, the hint stays", async () => {
  renderReport(report({ workers: [{ ...report().workers[0]!, awaiting_hours: null }] }));
  expect(await screen.findByText(new RegExp(t("tasks.report.shift_start_hint")))).toBeTruthy();
  expect(screen.queryByRole("link", { name: t("tasks.report.shift_start_link") })).toBeNull();
});

test("no hint when awaiting hours are known", async () => {
  renderReport(report());
  await screen.findByText("Тестовый Иван");
  expect(screen.queryByRole("link", { name: t("tasks.report.shift_start_link") })).toBeNull();
});

test("wages without an order show the formatted sum only when the field is not null", async () => {
  renderReport(report({ no_order: { hours: "2.00", wages: "1500.00" } }), "owner");
  const line = (await screen.findByText(new RegExp(t("tasks.report.no_order_wages")))).closest("p")!;
  expect(line.textContent).toMatch(/1[\s\u00a0\u202f]500/);
  expect(line.textContent).toContain("₽");
});

test("wages line is absent when the field is null", async () => {
  renderReport(report());
  await screen.findByText("Тестовый Иван");
  expect(screen.queryByText(new RegExp(t("tasks.report.no_order_wages")))).toBeNull();
  expect(screen.getByText(new RegExp(t("tasks.report.no_order_hours")))).toBeTruthy();
});

test("a block is one frame, not a card inside a card", async () => {
  renderReport(report());
  const item = await screen.findByText(t("tasks.report.issued", { count: "5" }));
  const heading = screen.getByRole("heading", { name: t("tasks.report.counts") });
  expect(item.closest("ul")!.parentElement).toBe(heading.parentElement);
});

test("a broken value in one block does not take the neighbours down", async () => {
  renderReport(report({ workers: [{ ...report().workers[0]!, worked_hours: "oops" }] }));
  expect(await screen.findByText("Ошибка в чертеже")).toBeTruthy();
  expect(screen.getByText(new RegExp(t("tasks.report.no_order_hours")))).toBeTruthy();
  expect(screen.getAllByRole("alert").length).toBe(1);
});

test("shop date failure is shown as an error", async () => {
  renderReport(report(), "technologist", { "GET /reports/morning": { status: 500, body: { error: "boom" } } });
  expect((await screen.findAllByRole("alert")).length).toBeGreaterThan(0);
});

test("from later than to shows the range hint instead of the empty text", async () => {
  renderReport(report());
  await screen.findByText("Тестовый Иван");
  fireEvent.change(screen.getByLabelText(t("tasks.report.from")), { target: { value: "2026-12-20" } });
  expect((await screen.findAllByText(t("tasks.report.range_invalid"))).length).toBeGreaterThan(0);
  expect(screen.queryByText(t("tasks.report.empty"))).toBeNull();
});

test("choosing a section and a worker changes the request", async () => {
  const { urls } = renderReport(report());
  await screen.findByText("Тестовый Иван");
  await screen.findByRole("option", { name: "Сварка" });
  fireEvent.change(screen.getByLabelText(t("tasks.section_filter")), {
    target: { value: "00000000-0000-4000-8000-000000000c01" },
  });
  await waitFor(() =>
    expect(urls.some((u) => u.includes("section_id=00000000-0000-4000-8000-000000000c01"))).toBe(true),
  );
  await screen.findByRole("option", { name: "Другой Пётр" });
  fireEvent.change(screen.getByLabelText(t("tasks.report.worker_filter")), {
    target: { value: "00000000-0000-4000-8000-000000000a01" },
  });
  await waitFor(() =>
    expect(urls.some((u) => u.includes("worker_id=00000000-0000-4000-8000-000000000a01"))).toBe(true),
  );
});
