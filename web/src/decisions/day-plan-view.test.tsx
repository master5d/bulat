import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import { DayPlanView } from "./day-plan-view";
import { DecisionsPage } from "./decisions-page";

const W1 = "00000000-0000-4000-8000-0000000000e1";
const S1 = "00000000-0000-4000-8000-0000000000f1";
const S2 = "00000000-0000-4000-8000-0000000000f2";
const O1 = "00000000-0000-4000-8000-0000000000d1";
const item = (over: object) => ({
  worker_id: W1,
  section_id: S1,
  order_id: O1,
  text: "Резать профиль",
  norm_hours: "2.50",
  rationale: "срок",
  text_source: "model",
  ...over,
});
const payload = {
  date: "2026-12-09",
  items: [item({}), item({ section_id: S2, order_id: null, text: "Собрать узел", norm_hours: "1.25", text_source: "template" })],
};
const routes = {
  "GET /workers": { status: 200, body: [{ id: W1, full_name: "Иван Петров", section_id: S1, archived_at: null }] },
  "GET /sections": {
    status: 200,
    body: [
      { id: S1, name: "Резка", shift_hours: "8.00" },
      { id: S2, name: "Сборка", shift_hours: "8.00" },
    ],
  },
  "GET /orders": { status: 200, body: [{ id: O1, number: "00-1", title: "Балка", status: "active" }] },
};

beforeEach(() => sessionStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("renders rows with names, hours, template mark and total", async () => {
  stubFetch(routes);
  render(<DayPlanView payload={payload as never} />);
  await waitFor(() => expect(screen.getAllByText("Иван Петров")).toHaveLength(2));
  expect(screen.getByText(/00-1 Балка/)).toBeTruthy();
  expect(screen.getAllByText(t("decisions.dayplan.template"))).toHaveLength(1);
  expect(screen.getByText(t("decisions.dayplan.total", { hours: "3,75 ч" }))).toBeTruthy();
});

test("unknown worker does not crash", async () => {
  stubFetch(routes);
  render(<DayPlanView payload={{ date: "2026-12-09", items: [item({ worker_id: "x" })] } as never} />);
  await waitFor(() => expect(screen.getByText(t("decisions.dayplan.unknown_worker"))).toBeTruthy());
});

test("page mounts the view only for task.plan_day", async () => {
  const base = {
    proposed_by: "agent:dispatcher",
    reason: "r",
    source_doc: null,
    created_at: "2026-12-08T06:00:00+00:00",
    expires_at: "2026-12-15T06:00:00+00:00",
    decided_by: null,
    decided_at: null,
    note: null,
    error: null,
    status: "approved",
  };
  stubFetch({
    ...routes,
    "GET /actions": { status: 200, body: [] },
    "GET /decisions": {
      status: 200,
      body: [
        { ...base, id: "a1", action: "task.plan_day", payload },
        { ...base, id: "a2", action: "invoice.create", payload },
      ],
    },
  });
  render(
    <MemoryRouter>
      <DecisionsPage />
    </MemoryRouter>,
  );
  await waitFor(() => expect(screen.getAllByRole("table")).toHaveLength(1));
});
