import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { formatDate, formatRub, parseKopecks } from "../lib/format";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import counterparties from "../test/fixtures/counterparties.json";
import cuttingPlan from "../test/fixtures/cutting-plan.json";
import economics from "../test/fixtures/economics.json";
import feed from "../test/fixtures/feed.json";
import inquiry from "../test/fixtures/inquiry-tonnage.json";
import order from "../test/fixtures/order.json";
import orderMaterial from "../test/fixtures/order-material.json";
import reportsOrders from "../test/fixtures/reports-orders.json";
import sections from "../test/fixtures/sections.json";

const ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /reports/orders": { status: 200, body: reportsOrders },
  [`GET /orders/${order.id}`]: { status: 200, body: order },
  [`GET /orders/${order.id}/cutting-plan`]: { status: 200, body: cuttingPlan },
  [`GET /orders/${order.id}/material`]: { status: 200, body: orderMaterial },
  [`GET /orders/${order.id}/economics`]: { status: 200, body: economics },
  [`GET /orders/${order.id}/feed`]: { status: 200, body: feed },
  "GET /sections": { status: 200, body: sections },
  "GET /counterparties": { status: 200, body: counterparties },
};

function renderAt(path: string, routes: StubRoutes = ROUTES) {
  setToken("owner-token");
  const calls = stubFetch(routes);
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

// Text queries normalize the DOM text (NBSP becomes a space) but not the string they are given.
function rubText(value: string): string {
  return formatRub(parseKopecks(value), { kopecks: true }).replace(/\s+/g, " ");
}

async function shownNumbers(): Promise<string[]> {
  const table = await screen.findByRole("table");
  const rows = within(table).getAllByRole("row").slice(1);
  return rows.map((row) => within(row).getByRole("link").textContent ?? "");
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("list filter by status", async () => {
  renderAt("/orders");
  const active = reportsOrders.filter((row) => row.status === "active").map((row) => row.number);
  expect(await shownNumbers()).toEqual(active);
  await userEvent.setup().click(screen.getByRole("tab", { name: t("orders.tab.closed") }));
  const closed = reportsOrders.filter((row) => row.status === "closed").map((row) => row.number);
  expect(closed.length).toBeGreaterThan(0);
  expect(await shownNumbers()).toEqual(closed);
  const requests = vi
    .mocked(fetch)
    .mock.calls.map(([input]) => String(input))
    .filter((url) => url.includes("/reports/orders"));
  expect(requests).toHaveLength(1);
  expect(requests[0]).toMatch(/^\/api\/v1\/reports\/orders/);
  expect(requests[0]).not.toContain("status");
});

test("going negative filter from query", async () => {
  renderAt("/orders?filter=going_negative");
  const negative = reportsOrders.filter((row) => row.going_negative).map((row) => row.number);
  expect(negative.length).toBeGreaterThan(0);
  expect(await shownNumbers()).toEqual(negative);
});

test("shows due date, responsible and order type in the order list", async () => {
  renderAt("/orders");
  const row = (await screen.findByRole("link", { name: order.number })).closest("tr")!;
  expect(screen.getByRole("columnheader", { name: "Срок" })).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: "Ответственный" })).toBeTruthy();
  expect(within(row).getByText(formatDate(order.ready_by))).toBeTruthy();
  expect(within(row).getByText(order.responsible_name)).toBeTruthy();
  const title = within(row).getByText(order.title);
  expect(title.nextElementSibling?.textContent).toBe(order.order_type_name);
});

test("sorts by date with number ties and missing dates last, and restores server order", async () => {
  const base = reportsOrders[0]!;
  const makeRow = (number: string, ready_by: string | null) => ({ ...base, id: number, number, ready_by });
  const rows = [
    makeRow("00-0004", null),
    makeRow("00-0003", "2026-12-08"),
    makeRow("00-0002", "2026-12-08"),
    makeRow("00-0001", "2026-12-07"),
  ];
  const calls = renderAt("/orders", { ...ROUTES, "GET /reports/orders": { status: 200, body: rows } });
  const user = userEvent.setup();
  expect(await shownNumbers()).toEqual(["00-0004", "00-0003", "00-0002", "00-0001"]);
  const sort = screen.getByRole("combobox", { name: "Порядок заказов" });
  await user.selectOptions(sort, "По сроку");
  expect(await shownNumbers()).toEqual(["00-0001", "00-0002", "00-0003", "00-0004"]);
  await user.selectOptions(sort, "По номеру");
  expect(await shownNumbers()).toEqual(["00-0004", "00-0003", "00-0002", "00-0001"]);
  expect(calls.filter((call) => call.key === "GET /reports/orders")).toHaveLength(1);
});

test("row opens card", async () => {
  const calls = renderAt("/orders");
  const first = reportsOrders[0] as (typeof reportsOrders)[number];
  await userEvent.setup().click(await screen.findByRole("link", { name: first.number }));
  expect(await screen.findByRole("heading", { name: `${first.number} ${first.title}` })).toBeTruthy();
  expect(calls.some((call) => call.key === `GET /orders/${first.id}`)).toBe(true);
});

test("economics error row shows text", async () => {
  renderAt("/orders");
  const broken = reportsOrders.find((row) => row.economics_error === "no_effective_rate");
  expect(broken).toBeDefined();
  const link = await screen.findByRole("link", { name: broken?.number });
  const row = link.closest("tr") as HTMLElement;
  expect(within(row).getByText(t("errors.no_effective_rate"))).toBeTruthy();
  expect(within(row).queryByText("0 ₽")).toBeNull();
  expect(within(row).queryByText(rubText("0"))).toBeNull();
});

test("card tabs", async () => {
  renderAt(`/orders/${order.id}`);
  const tablist = await screen.findByRole("tablist", { name: t("order.tabs_label") });
  const tabs = within(tablist).getAllByRole("tab");
  expect(tabs.map((tab) => tab.textContent)).toEqual([
    t("order.tab.economics"),
    t("order.tab.sections"),
    t("order.tab.materials"),
    t("order.tab.ledger"),
    t("order.tab.feed"),
    t("order.tab.invoices"),
  ]);
  const selected = tabs.filter((tab) => tab.getAttribute("aria-selected") === "true");
  expect(selected.map((tab) => tab.textContent)).toEqual([t("order.tab.economics")]);
  expect(await screen.findByRole("region", { name: t("economics.title") })).toBeTruthy();
});

test("technologist can edit an open order", async () => {
  renderAt(`/orders/${order.id}`, {
    ...ROUTES,
    "GET /auth/me": { status: 200, body: { ...authMe, login: "tech1", role: "technologist" } },
  });
  const edit = await screen.findByRole("link", { name: "Изменить" });
  expect(edit.getAttribute("href")).toBe(`/orders/${order.id}/edit`);
});

test("?tab=materials opens materials tab", async () => {
  renderAt(`/orders/${order.id}?tab=materials`);
  const tablist = await screen.findByRole("tablist", { name: t("order.tabs_label") });
  const tabs = within(tablist).getAllByRole("tab");
  const selected = tabs.filter((tab) => tab.getAttribute("aria-selected") === "true");
  expect(selected.map((tab) => tab.textContent)).toEqual([t("order.tab.materials")]);
  expect(await screen.findByRole("region", { name: t("materials.title") })).toBeTruthy();
});

test("?tab=ledger opens ledger tab", async () => {
  renderAt(`/orders/${order.id}?tab=ledger`);
  const tablist = await screen.findByRole("tablist", { name: t("order.tabs_label") });
  const tabs = within(tablist).getAllByRole("tab");
  const selected = tabs.filter((tab) => tab.getAttribute("aria-selected") === "true");
  expect(selected.map((tab) => tab.textContent)).toEqual([t("order.tab.ledger")]);
  expect(await screen.findByRole("region", { name: t("ledger.title") })).toBeTruthy();
});

test("card header shows client or its error", async () => {
  // The client name comes from /counterparties; when that fails the field says why instead of staying blank.
  const clientField = async () => (await screen.findByText(t("order.client"))).parentElement as HTMLElement;
  renderAt(`/orders/${order.id}`);
  expect(await within(await clientField()).findByText(reportsOrders[0]?.client ?? "")).toBeTruthy();
  vi.unstubAllGlobals();
  cleanup();
  renderAt(`/orders/${order.id}`, { ...ROUTES, "GET /counterparties": { status: 500, body: { error: "bulat_error" } } });
  expect(await within(await clientField()).findByText(t("errors.bulat_error"))).toBeTruthy();
});

test.each(["customer", "shop", null] as const)("order summary links its source inquiry (metal: %s)", async (mode) => {
  const inquiryId = mode === null ? null : inquiry.inquiry.id;
  renderAt(`/orders/${order.id}`, {
    ...ROUTES,
    [`GET /orders/${order.id}`]: { status: 200, body: { ...order, inquiry_id: inquiryId, inquiry_metal_mode: mode } },
  });
  await screen.findByText(t("order.client"));
  const link = screen.queryByRole("link", { name: "из заявки" });
  if (inquiryId === null) expect(link).toBeNull();
  else expect(link?.getAttribute("href")).toBe(`/inquiries/${inquiryId}`);
  expect(screen.queryByText("металл заказчика") !== null).toBe(mode === "customer");
});
