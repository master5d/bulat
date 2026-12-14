import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { ShopDateProvider } from "../app/shop-date";
import { AuthProvider, type Role } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import assignable from "../test/fixtures/assignable-users.json";
import authMe from "../test/fixtures/auth-me.json";
import counterparties from "../test/fixtures/counterparties.json";
import economics from "../test/fixtures/economics.json";
import orderTypes from "../test/fixtures/order-types.json";
import order from "../test/fixtures/order.json";
import { OrderCard } from "./order-card";

const path = `/orders/${order.id}`;
const patch = `PATCH ${path}/meta`;

function renderCard(data = order, role: Role = "staff", routes: StubRoutes = {}, today = "2026-11-24") {
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role } },
    "GET /reports/morning": { status: 200, body: { on: today } },
    "GET /counterparties": { status: 200, body: counterparties },
    "GET /order-types": { status: 200, body: orderTypes },
    "GET /users/assignable": { status: 200, body: assignable },
    [`GET ${path}`]: { status: 200, body: data },
    [`GET ${path}/economics`]: { status: 200, body: economics },
    ...routes,
  });
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <ShopDateProvider>
          <Routes><Route path="/orders/:orderId" element={<OrderCard />} /></Routes>
        </ShopDateProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
  return { user: userEvent.setup(), calls };
}

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

test("shows the current metadata and patches only changed fields, including a cleared value", async () => {
  const { user, calls } = renderCard(order, "staff", {
    [patch]: { status: 200, body: { ...order, ready_by: "2026-12-04", responsible_user_id: null, responsible_name: null } },
  });
  const ready = await screen.findByLabelText<HTMLInputElement>("Срок готовности");
  const responsible = screen.getByLabelText<HTMLSelectElement>("Ответственный");
  const type = screen.getByLabelText<HTMLSelectElement>("Тип заказа");
  const save = screen.getByRole<HTMLButtonElement>("button", { name: "Сохранить" });
  expect(ready.value).toBe(order.ready_by);
  expect(responsible.selectedOptions[0]?.textContent).toBe(order.responsible_name);
  expect(type.selectedOptions[0]?.textContent).toBe(order.order_type_name);
  expect(save.disabled).toBe(true);
  fireEvent.change(ready, { target: { value: "2026-12-04" } });
  fireEvent.change(ready, { target: { value: order.ready_by } });
  expect(save.disabled).toBe(true);
  fireEvent.change(ready, { target: { value: "2026-12-04" } });
  await waitFor(() => expect(responsible.disabled).toBe(false));
  await user.selectOptions(responsible, "");
  await user.click(save);
  await waitFor(() => expect(save.disabled).toBe(true));
  expect(calls.filter((call) => call.key === patch).map((call) => JSON.parse(String(call.init?.body)))).toEqual([
    { ready_by: "2026-12-04", responsible_user_id: null },
  ]);
  expect(screen.queryByText("Срок прошёл")).toBeNull();
});

test("keeps the assigned archived type but hides other archived types", async () => {
  const archived = orderTypes.map((item) => ({ ...item, archived: true }));
  renderCard(order, "owner", {
    "GET /order-types": { status: 200, body: archived },
  });
  const type = await screen.findByLabelText<HTMLSelectElement>("Тип заказа");
  expect(await within(type).findByRole("option", { name: `${order.order_type_name} (архив)` })).toBeTruthy();
  expect(type.value).toBe(order.order_type_id);
  expect(type.options).toHaveLength(2);
});

test("shows plain values and skips assignment lookups outside the office roles", async () => {
  const { calls } = renderCard(order, "master");
  expect(await screen.findByText(formatDate(order.ready_by))).toBeTruthy();
  expect(screen.getByText(order.responsible_name)).toBeTruthy();
  expect(screen.getByText(order.order_type_name)).toBeTruthy();
  expect(screen.queryByLabelText("Срок готовности")).toBeNull();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.queryByRole("button", { name: "Сохранить" })).toBeNull();
  expect(calls.filter((call) => ["GET /order-types", "GET /users/assignable"].includes(call.key))).toEqual([]);
});

test.each([
  ["active", "2026-11-24", true],
  ["active", order.ready_by, false],
  ["closed", "2026-11-24", false],
] as const)("overdue status for %s on shop date %s", async (status, today, overdue) => {
  renderCard({ ...order, status }, "technologist", {}, today);
  await screen.findByLabelText("Срок готовности");
  if (overdue) {
    expect((await screen.findByText("Срок прошёл")).parentElement?.querySelector("svg")).not.toBeNull();
  } else {
    expect(screen.queryByText("Срок прошёл")).toBeNull();
  }
});

test("shows one save error with a retry of the same patch", async () => {
  let failures = 0;
  const { user, calls } = renderCard(order, "owner", {
    [patch]: () => failures++ === 0
      ? { status: 422, body: { error: "invalid_responsible" } }
      : { status: 200, body: { ...order, ready_by: null } },
  });
  fireEvent.change(await screen.findByLabelText("Срок готовности"), { target: { value: "" } });
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(t("errors.invalid_responsible"));
  expect(screen.getAllByText(t("errors.invalid_responsible"))).toHaveLength(1);
  await user.click(within(alert).getByRole("button", { name: "Повторить" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(calls.filter((call) => call.key === patch).map((call) => JSON.parse(String(call.init?.body)))).toEqual([
    { ready_by: null }, { ready_by: null },
  ]);
});
