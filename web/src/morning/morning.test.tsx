import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t, tp } from "../i18n/t";
import { formatRub, parseKopecks } from "../lib/format";
import { money } from "../orders/economics-block";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import moneyProfit from "../test/fixtures/money-profit.json";
import morning from "../test/fixtures/morning.json";
import reportsOrders from "../test/fixtures/reports-orders.json";
import sections from "../test/fixtures/sections.json";
import sectionsLoad from "../test/fixtures/sections-load.json";
import { STEP_KEYS, setupReply } from "../test/setup-reply";

const ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /reports/morning": { status: 200, body: morning },
  "GET /money/profit": { status: 200, body: moneyProfit },
  "GET /sections": { status: 200, body: sections },
  "GET /sections/load": { status: 200, body: sectionsLoad },
  "GET /reports/orders": { status: 200, body: reportsOrders },
  "GET /setup": { status: 200, body: setupReply([...STEP_KEYS]) },
};

type OrderRow = (typeof reportsOrders)[number];

function renderMorning(overrides: StubRoutes = {}) {
  setToken("owner-token");
  stubFetch({ ...ROUTES, ...overrides });
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function rub(value: string): string {
  return formatRub(parseKopecks(value), { kopecks: false });
}

// Text queries normalize the DOM text (NBSP becomes a space) but not the string they are given.
function plain(text: string): string {
  return text.replace(/\s+/g, " ");
}

function rubText(value: string): string {
  return plain(rub(value));
}

// The order numbers linked from a block, in the order of the screen.
function orderLinks(block: HTMLElement): string[] {
  return within(block)
    .queryAllByRole("link")
    .filter((link) => link.getAttribute("href")?.startsWith("/orders/"))
    .map((link) => link.textContent ?? "");
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

// A fresh install has no shop: every morning read answers 404 not_found. One line with the way to the shop form
// stands in for the blocks, not a retry button per block.
const NO_SHOP: StubRoutes = {
  "GET /reports/morning": { status: 404, body: { error: "not_found" } },
  "GET /money/profit": { status: 404, body: { error: "not_found" } },
  "GET /reports/orders": { status: 404, body: { error: "not_found" } },
  "GET /sections/load": { status: 404, body: { error: "not_found" } },
  "GET /setup": { status: 200, body: setupReply([]) },
};

test("no shop yet: one line with the way to the shop settings", async () => {
  renderMorning(NO_SHOP);
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("morning.no_shop"))).toBeTruthy();
  const link = within(alert).getByRole("link", { name: t("morning.to_shop_settings") });
  expect(link.getAttribute("href")).toBe("/settings?tab=shop");
  expect(screen.queryByRole("region", { name: t("profit.title") })).toBeNull();
  expect(screen.queryAllByRole("button", { name: t("block.retry") })).toHaveLength(0);
});

test("no shop yet: the owner sees the checklist at 0 of 7 next to the no-shop line", async () => {
  renderMorning(NO_SHOP);
  expect((await screen.findByRole("alert")).textContent).toContain(t("morning.no_shop"));
  expect(await screen.findByText(t("setup.progress", { done: 0, total: 7 }))).toBeTruthy();
  expect(screen.getAllByRole("alert")).toHaveLength(1);
});

test("no shop yet, and /setup itself fails: still exactly one alert", async () => {
  renderMorning({ ...NO_SHOP, "GET /setup": { status: 500, body: { error: "server_error" } } });
  expect((await screen.findByRole("alert")).textContent).toContain(t("morning.no_shop"));
  await screen.findByText(t("setup.error"));
  expect(screen.getAllByRole("alert")).toHaveLength(1);
});

test("a finished checklist leaves the morning screen as it was", async () => {
  renderMorning();
  await screen.findByRole("region", { name: t("profit.title") });
  expect(screen.queryByRole("region", { name: t("setup.title") })).toBeNull();
});

test("no shop yet: a role without settings is told who sets the shop", async () => {
  renderMorning({ ...NO_SHOP, "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } } });
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("morning.no_shop_ask_owner"))).toBeTruthy();
  expect(within(alert).queryByRole("link")).toBeNull();
});

test("morning reads again when the window gets focus back", async () => {
  setToken("owner-token");
  const calls = stubFetch(ROUTES);
  render(
    <MemoryRouter initialEntries={["/"]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  await screen.findByRole("region", { name: t("profit.title") });
  const reads = (key: string) => calls.filter((call) => call.key === key).length;
  const before = { morning: reads("GET /reports/morning"), profit: reads("GET /money/profit"), orders: reads("GET /reports/orders") };
  window.dispatchEvent(new Event("focus"));
  await waitFor(() => expect(reads("GET /reports/morning")).toBeGreaterThan(before.morning));
  await waitFor(() => expect(reads("GET /money/profit")).toBeGreaterThan(before.profit));
  await waitFor(() => expect(reads("GET /reports/orders")).toBeGreaterThan(before.orders));
  // The blocks stay on screen during the silent read.
  expect(screen.getByRole("region", { name: t("profit.title") })).toBeTruthy();
});

test("profit shows method and period", async () => {
  renderMorning();
  const block = await screen.findByRole("region", { name: t("profit.title") });
  expect(await within(block).findByText(rubText(morning.profit.operating_profit))).toBeTruthy();
  expect(within(block).getByText(t("profit.method.operating_profit_v1"))).toBeTruthy();
  expect(within(block).getByText("1 ноября–30 ноября")).toBeTruthy();
});

test("profit no_model shown in words", async () => {
  const noBase = { ...morning, profit: { ...morning.profit, base_per_month: null, base_status: "none" } };
  renderMorning({ "GET /reports/morning": { status: 200, body: noBase } });
  const block = await screen.findByRole("region", { name: t("profit.title") });
  expect(await within(block).findByText(t("profit.base_none"))).toBeTruthy();
  // The month profit itself ends in "0 ₽"; no element may say a bare zero instead of the words.
  expect(within(block).queryByText(rubText("0"))).toBeNull();
});

test("tiles from morning", async () => {
  renderMorning();
  const block = await screen.findByRole("region", { name: t("tiles.title") });
  const tiles = await within(block).findAllByRole("listitem");
  expect(tiles).toHaveLength(5);
  const values = tiles.map((tile) => tile.textContent ?? "");
  expect(values[0]).toContain(String(morning.tiles.in_work));
  expect(values[1]).toContain(String(morning.tiles.going_negative));
  expect(values[2]).toContain(String(morning.tiles.pending_decisions));
  expect(values[3]).toContain(rub(morning.tiles.owed));
  expect(values[4]).toContain(rub(morning.tiles.owed_overdue));
  const negative = within(tiles[1] as HTMLElement).getByRole("link");
  expect(negative.getAttribute("href")).toBe("/orders?filter=going_negative");
});

test("unallocated links to money", async () => {
  renderMorning();
  const link = await screen.findByRole("link", { name: tp("morning.unallocated", 12) });
  expect(link.getAttribute("href")).toBe("/money?tab=operations&status=unallocated");
});

test("no_effective_rate links to settings", async () => {
  renderMorning({ "GET /reports/morning": { status: 422, body: { error: "no_effective_rate" } } });
  const block = await screen.findByRole("region", { name: t("profit.title") });
  expect(await within(block).findByText(t("errors.no_effective_rate"))).toBeTruthy();
  const link = within(block).getByRole("link", { name: t("morning.to_settings") });
  expect(link.getAttribute("href")).toBe("/settings?tab=sections");
});

test("blocks fail independently", async () => {
  renderMorning({ "GET /sections/load": { status: 500, body: { error: "bulat_error" } } });
  const load = await screen.findByRole("region", { name: t("load.title") });
  expect(await within(load).findByText(t("errors.bulat_error"))).toBeTruthy();
  const profit = screen.getByRole("region", { name: t("profit.title") });
  expect(await within(profit).findByText(rubText(morning.profit.operating_profit))).toBeTruthy();
  const tiles = screen.getByRole("region", { name: t("tiles.title") });
  expect(within(tiles).getAllByRole("listitem")).toHaveLength(5);
});

test("orders block shows active orders", async () => {
  renderMorning();
  const block = await screen.findByRole("region", { name: t("morning.orders.title") });
  // Variant B: the orders stand over the load of the sections in the right column.
  const load = screen.getByRole("region", { name: t("load.title") });
  expect(block.compareDocumentPosition(load) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  // Only active orders, in the server order: a draft or a closed order stays off the morning.
  const active = reportsOrders.filter((row) => row.status === "active");
  await within(block).findByRole("table");
  expect(orderLinks(block)).toEqual(active.map((row) => row.number));
  const first = active[0] as OrderRow;
  expect(within(block).getByRole("link", { name: first.number }).getAttribute("href")).toBe(`/orders/${first.id}`);
  expect(within(block).getByText(first.title)).toBeTruthy();
  // The margin is the two server sums in money, the estimate first: no percent is computed on the client.
  const margin = t("morning.orders.margin_value", {
    estimate: money(first.margin_estimate as string),
    forecast: money(first.margin_forecast as string),
  });
  expect(within(block).getByText(plain(margin))).toBeTruthy();
  // reports-orders.json: in 00-0412 blanking is done and overspent, assembly is in progress within the estimate.
  type Section = OrderRow["sections"][number];
  const [assembly, blanking] = first.sections as [Section, Section];
  expect([blanking.state, blanking.overspent]).toEqual(["done", true]);
  expect([assembly.state, assembly.overspent]).toEqual(["in_progress", false]);
  const overspent = within(block).getByText(
    t("morning.orders.section", { name: blanking.name, state: t("economics.state.done") }),
  );
  expect(within(overspent.closest("li") as HTMLElement).getByText(t("gantt.legend_overspend"))).toBeTruthy();
  const inEstimate = within(block).getByText(
    t("morning.orders.section", { name: assembly.name, state: t("economics.state.in_progress") }),
  );
  expect(within(inEstimate.closest("li") as HTMLElement).queryByText(t("gantt.legend_overspend"))).toBeNull();
  // An order without economics says why in words instead of the sums; the state of its sections is unknown.
  const broken = active.find((row) => row.economics_error !== null) as OrderRow;
  const [unknown] = broken.sections as [Section];
  expect(broken.economics_error).toBe("no_effective_rate");
  expect(within(block).getByText(t("errors.no_effective_rate"))).toBeTruthy();
  const unknownState = t("morning.orders.section", { name: unknown.name, state: t("morning.orders.state_unknown") });
  expect(within(block).getByText(unknownState)).toBeTruthy();
  // Three active orders fit: no link to the whole list.
  expect(within(block).queryByRole("link", { name: t("morning.orders.all") })).toBeNull();

  // A failed /reports/orders stays in its block: the load block beside it draws its rows.
  vi.unstubAllGlobals();
  cleanup();
  renderMorning({ "GET /reports/orders": { status: 500, body: { error: "bulat_error" } } });
  const failed = await screen.findByRole("region", { name: t("morning.orders.title") });
  expect(await within(failed).findByText(t("errors.bulat_error"))).toBeTruthy();
  const standing = screen.getByRole("region", { name: t("load.title") });
  expect(await within(standing).findAllByTestId(/^load-row-/)).toHaveLength(sections.length);

  // More than five active orders: the first five in the server order and a link to the whole list.
  vi.unstubAllGlobals();
  cleanup();
  const many = Array.from({ length: 6 }, (_, index) => ({
    ...first,
    id: `00000000-0000-4000-8000-00000000091${index}`,
    number: `00-09${index}0`,
  }));
  renderMorning({ "GET /reports/orders": { status: 200, body: many } });
  const full = await screen.findByRole("region", { name: t("morning.orders.title") });
  const all = await within(full).findByRole("link", { name: t("morning.orders.all") });
  expect(all.getAttribute("href")).toBe("/orders");
  expect(orderLinks(full)).toEqual(many.slice(0, 5).map((row) => row.number));

  // Drafts and closed orders only: the block says in words that nothing is in work, without a table.
  vi.unstubAllGlobals();
  cleanup();
  const idle = reportsOrders.filter((row) => row.status !== "active");
  expect(idle.length).toBeGreaterThan(0);
  renderMorning({ "GET /reports/orders": { status: 200, body: idle } });
  const none = await screen.findByRole("region", { name: t("morning.orders.title") });
  expect(await within(none).findByText(t("morning.orders.empty"))).toBeTruthy();
  expect(within(none).queryByRole("table")).toBeNull();
});

test("morning requests priority and explains each zone in words on the right order", async () => {
  const cases = [
    ["red", "Красная зона", "Срок просрочен"],
    ["yellow", "Жёлтая зона", "По маршруту осталось 6 ч из 8 ч"],
    ["green", "Зелёная зона", "По маршруту осталось 1 ч из 8 ч"],
    ["none", "Без оценки", "Срок не задан"],
  ] as const;
  const orders = cases.map(([zone, , reason], index) => ({
    ...reportsOrders[0],
    status: "active",
    id: String(index),
    number: `00-0${index}`,
    priority: { zone, reason, section: index === 1 ? "Сборка" : null },
  }));
  renderMorning({ "GET /reports/orders": { status: 200, body: orders } });
  const block = await screen.findByRole("region", { name: t("morning.orders.title") });
  await within(block).findByRole("table");
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("/reports/orders?with_priority=true"))).toBe(true);
  for (const [index, [, label, reason]] of cases.entries()) {
    const link = within(block).getByRole("link", { name: `00-0${index}` });
    const row = within(link.closest("tr") as HTMLElement);
    expect(row.getByText(label)).toBeTruthy();
    expect(row.getByText(reason)).toBeTruthy();
    if (index === 1) expect(row.getByText("Календарь участка «Сборка»")).toBeTruthy();
  }
});

test("heatmap retry rereads after a broken value", async () => {
  // React reports the error its boundary caught on the console; the test reads the screen.
  const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
  // "abc" is no share: loadBucket throws while the map is drawn. The second answer of the load is the fixture again.
  type LoadDays = (typeof sectionsLoad)[keyof typeof sectionsLoad];
  const [id, days] = Object.entries(sectionsLoad)[0] as [string, LoadDays];
  const broken = { ...sectionsLoad, [id]: days.map((day, index) => (index === 0 ? { ...day, load: "abc" } : day)) };
  const asked = { sections: 0, load: 0 };
  renderMorning({
    "GET /sections": () => {
      asked.sections += 1;
      return { status: 200, body: sections };
    },
    "GET /sections/load": () => {
      asked.load += 1;
      return { status: 200, body: asked.load === 1 ? broken : sectionsLoad };
    },
  });
  const load = await screen.findByRole("region", { name: t("load.title") });
  const alert = await within(load).findByRole("alert");
  expect(alert.textContent).toContain(t("errors.invalid_response"));
  // The neighbour blocks stand: the month profit and the active orders are drawn.
  const profit = screen.getByRole("region", { name: t("profit.title") });
  expect(await within(profit).findByText(rubText(morning.profit.operating_profit))).toBeTruthy();
  const orders = screen.getByRole("region", { name: t("morning.orders.title") });
  expect(await within(orders).findByRole("table")).toBeTruthy();
  // No read failed, the drawing did: retry asks the sections and the load again.
  const before = { ...asked };
  await userEvent.setup().click(within(alert).getByRole("button", { name: t("block.retry") }));
  await waitFor(() => expect([asked.sections > before.sections, asked.load > before.load]).toEqual([true, true]));
  // The good answer is drawn by a fresh body: the rows of the map come back and the error line goes.
  expect(await within(load).findAllByTestId(/^load-row-/)).toHaveLength(sections.length);
  expect(within(load).queryByRole("alert")).toBeNull();
  quiet.mockRestore();
});
