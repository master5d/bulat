import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { hasKey, t } from "../i18n/t";
import { formatDate, formatRub, parseKopecks } from "../lib/format";
import { dealCard, dealsReply } from "../test/deals-reply";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import dealsFixture from "../test/fixtures/deals.json";
import { DEAL_STAGES, type DealCard, type DealStage } from "./types";

const ORDER_A = dealCard({
  id: "00000000-0000-4000-8000-000000006101",
  number: "ДЕМО-101",
  title: "Фермы покрытия",
  counterparty_name: "ООО Демо-Альфа",
  amount: "1000000.00",
  stage: "work",
  ready_by: "2026-12-20",
  responsible_name: "Анна Диспетчер",
  responsible_user_id: "00000000-0000-4000-8000-000000007101",
  order_type_name: "Лазерная резка",
  order_type_id: "00000000-0000-4000-8000-000000008101",
  paid_share: "0.3750",
});

const ORDER_OVERPAID = dealCard({
  id: "00000000-0000-4000-8000-000000006102",
  number: "ДЕМО-102",
  title: "Колонны цеха",
  counterparty_name: "ООО Демо-Бета",
  amount: "250000.00",
  stage: "done",
  ready_by: "2026-12-25",
  responsible_name: "Борис Технолог",
  responsible_user_id: "00000000-0000-4000-8000-000000007102",
  order_type_name: "Механическая обработка",
  order_type_id: "00000000-0000-4000-8000-000000008102",
  paid_share: "1.2500",
});

const INQUIRY_OPEN = dealCard({
  kind: "inquiry",
  id: "00000000-0000-4000-8000-000000006103",
  number: "ЗАЯВ-201",
  title: "Навес входной группы",
  counterparty_name: "ИП Демо-Гамма",
  amount: "180000.00",
  stage: "approval",
  ready_by: null,
  responsible_name: null,
  responsible_user_id: null,
  order_type_name: null,
  order_type_id: null,
  paid_share: null,
});

const SAMPLE_DEALS: DealCard[] = [INQUIRY_OPEN, ORDER_A, ORDER_OVERPAID];

const BASE_ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /deals": { status: 200, body: dealsReply(SAMPLE_DEALS) },
  "GET /feedback": { status: 200, body: [] },
};

function renderAt(path: string, routes: StubRoutes = BASE_ROUTES) {
  setToken("office-token");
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

function rubText(value: string): string {
  return formatRub(parseKopecks(value), { kopecks: true }).replace(/\s+/g, " ");
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("all eight deals.stage.* keys exist in dictionary", () => {
  expect(DEAL_STAGES).toHaveLength(8);
  for (const stage of DEAL_STAGES) {
    expect(hasKey(`deals.stage.${stage}`)).toBe(true);
    expect(t(`deals.stage.${stage}`).length).toBeGreaterThan(0);
  }
});

test("board renders eight columns in response stages order with counts and horizontal scroll container", async () => {
  const customStages: DealStage[] = [
    "declined",
    "closed",
    "done",
    "work",
    "prep",
    "approval",
    "calc",
    "new",
  ];
  expect(customStages).not.toEqual([...DEAL_STAGES]);

  renderAt("/deals", {
    ...BASE_ROUTES,
    "GET /deals": { status: 200, body: dealsReply(SAMPLE_DEALS, customStages) },
  });
  const board = await screen.findByTestId("deals-board");
  expect(board.className).toContain("overflow-x-auto");

  const columns = within(board).getAllByRole("region");
  expect(columns).toHaveLength(8);
  expect(columns.map((col) => col.getAttribute("data-stage"))).toEqual(customStages);

  for (const col of columns) {
    expect(col.className).toMatch(/min-w-/);
  }

  const expectedCounts: Record<string, string> = {
    new: "0",
    calc: "0",
    approval: "1",
    prep: "0",
    work: "1",
    done: "1",
    closed: "0",
    declined: "0",
  };
  for (const stage of customStages) {
    const col = columns.find((item) => item.getAttribute("data-stage") === stage)!;
    expect(within(col).getByText(t(`deals.stage.${stage}`))).toBeTruthy();
    expect(within(col).getByTestId(`stage-count-${stage}`).textContent).toBe(expectedCounts[stage]);
  }
});

test("cards display fields, net amount label, paid_share rules, semantic number token, and link to order or inquiry", async () => {
  renderAt("/deals");
  const board = await screen.findByTestId("deals-board");

  const orderLink = within(board).getByRole("link", { name: new RegExp(ORDER_A.number) });
  expect(orderLink.getAttribute("href")).toBe(`/orders/${ORDER_A.id}`);
  const orderNumber = within(orderLink).getByText(ORDER_A.number);
  expect(orderNumber.className.split(/\s+/)).toContain("text-text-primary");
  expect(orderNumber.className.split(/\s+/)).not.toContain("text-primary");
  expect(within(orderLink).getByText(ORDER_A.title)).toBeTruthy();
  expect(within(orderLink).getByText(ORDER_A.counterparty_name!)).toBeTruthy();
  expect(within(orderLink).getByText(`${rubText(ORDER_A.amount!)} без НДС`)).toBeTruthy();
  expect(within(orderLink).getByText("38 %")).toBeTruthy();
  expect(within(orderLink).getByText(formatDate(ORDER_A.ready_by!))).toBeTruthy();
  expect(within(orderLink).getByText(ORDER_A.responsible_name!)).toBeTruthy();
  expect(within(orderLink).getByText(ORDER_A.order_type_name!)).toBeTruthy();

  const overpaidLink = within(board).getByRole("link", { name: new RegExp(ORDER_OVERPAID.number) });
  expect(overpaidLink.getAttribute("href")).toBe(`/orders/${ORDER_OVERPAID.id}`);
  expect(within(overpaidLink).getByText("100 %")).toBeTruthy();
  expect(within(overpaidLink).queryByText(/125/)).toBeNull();

  const inquiryLink = within(board).getByRole("link", { name: new RegExp(INQUIRY_OPEN.number) });
  expect(inquiryLink.getAttribute("href")).toBe(`/inquiries/${INQUIRY_OPEN.id}`);
  expect(within(inquiryLink).getByText(INQUIRY_OPEN.title)).toBeTruthy();
  expect(within(inquiryLink).getByText(`${rubText(INQUIRY_OPEN.amount!)} без НДС`)).toBeTruthy();
  const paidLabel = within(inquiryLink).getByText(t("deals.field.paid"));
  expect(paidLabel.nextElementSibling?.textContent).toBe("—");
});

test("view switcher toggles between board and list table with StatusBadge", async () => {
  const calls = renderAt("/deals");
  const user = userEvent.setup();
  await screen.findByTestId("deals-board");

  await user.click(screen.getByRole("tab", { name: t("deals.view.list") }));
  expect(screen.queryByTestId("deals-board")).toBeNull();

  const table = await screen.findByRole("table", { name: t("nav.deals") });
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows).toHaveLength(SAMPLE_DEALS.length);

  const orderLink = within(table).getByRole("link", { name: ORDER_A.number });
  expect(orderLink.getAttribute("href")).toBe(`/orders/${ORDER_A.id}`);
  expect(orderLink.className.split(/\s+/)).toContain("text-text-primary");
  expect(orderLink.className.split(/\s+/)).not.toContain("text-primary");
  const orderRow = orderLink.closest("tr")!;
  expect(within(orderRow).getByText(t("deals.stage.work"))).toBeTruthy();
  expect(within(orderRow).getByText("38 %")).toBeTruthy();

  const inquiryLink = within(table).getByRole("link", { name: INQUIRY_OPEN.number });
  expect(inquiryLink.getAttribute("href")).toBe(`/inquiries/${INQUIRY_OPEN.id}`);
  const inquiryRow = inquiryLink.closest("tr")!;
  expect(within(inquiryRow).getByText(t("deals.stage.approval"))).toBeTruthy();

  await user.click(screen.getByRole("tab", { name: t("deals.view.board") }));
  expect(await screen.findByTestId("deals-board")).toBeTruthy();
  expect(calls.filter((call) => call.key === "GET /deals")).toHaveLength(1);
});

test("filters by type, responsible, and search narrow both views with options from response", async () => {
  renderAt("/deals");
  const user = userEvent.setup();
  await screen.findByTestId("deals-board");

  const typeSelect = screen.getByRole("combobox", { name: t("deals.filter.type") });
  const typeOptions = within(typeSelect)
    .getAllByRole("option")
    .map((opt) => opt.textContent);
  expect(typeOptions).toEqual([t("deals.filter.type_all"), "Лазерная резка", "Механическая обработка"]);

  const respSelect = screen.getByRole("combobox", { name: t("deals.filter.responsible") });
  const respOptions = within(respSelect)
    .getAllByRole("option")
    .map((opt) => opt.textContent);
  expect(respOptions).toEqual([t("deals.filter.responsible_all"), "Анна Диспетчер", "Борис Технолог"]);

  // Filter by type -> only ORDER_A remains in both board and list
  await user.selectOptions(typeSelect, ORDER_A.order_type_id!);
  expect(screen.getByRole("link", { name: new RegExp(ORDER_A.number) })).toBeTruthy();
  expect(screen.queryByRole("link", { name: new RegExp(ORDER_OVERPAID.number) })).toBeNull();
  expect(screen.queryByRole("link", { name: new RegExp(INQUIRY_OPEN.number) })).toBeNull();

  await user.click(screen.getByRole("tab", { name: t("deals.view.list") }));
  const tableAfterType = await screen.findByRole("table", { name: t("nav.deals") });
  expect(within(tableAfterType).getAllByRole("row").slice(1)).toHaveLength(1);
  expect(within(tableAfterType).getByRole("link", { name: ORDER_A.number })).toBeTruthy();

  // Clear type, filter by responsible -> only ORDER_OVERPAID
  await user.selectOptions(typeSelect, "");
  await user.selectOptions(respSelect, ORDER_OVERPAID.responsible_user_id!);
  expect(within(screen.getByRole("table", { name: t("nav.deals") })).getAllByRole("row").slice(1)).toHaveLength(1);
  expect(screen.getByRole("link", { name: ORDER_OVERPAID.number })).toBeTruthy();

  // Clear responsible, filter by search query (case-insensitive counterparty match)
  await user.selectOptions(respSelect, "");
  const searchInput = screen.getByRole("searchbox", { name: t("deals.filter.search") });
  await user.type(searchInput, "гамма");
  expect(within(screen.getByRole("table", { name: t("nav.deals") })).getAllByRole("row").slice(1)).toHaveLength(1);
  expect(screen.getByRole("link", { name: INQUIRY_OPEN.number })).toBeTruthy();

  // Switch back to board -> search filter still applies
  await user.click(screen.getByRole("tab", { name: t("deals.view.board") }));
  const board = await screen.findByTestId("deals-board");
  expect(within(board).getByRole("link", { name: new RegExp(INQUIRY_OPEN.number) })).toBeTruthy();
  expect(within(board).queryByRole("link", { name: new RegExp(ORDER_A.number) })).toBeNull();
});

test("filter selects and container constrain width for narrow viewports", async () => {
  renderAt("/deals");
  await screen.findByTestId("deals-board");

  const typeSelect = screen.getByRole("combobox", { name: t("deals.filter.type") });
  const respSelect = screen.getByRole("combobox", { name: t("deals.filter.responsible") });
  const filterBar = typeSelect.parentElement!;

  expect(filterBar.className).toContain("min-w-0");
  expect(filterBar.className).toContain("flex-wrap");
  for (const select of [typeSelect, respSelect]) {
    expect(select.className).toContain("max-w-full");
    expect(select.className).toContain("min-w-0");
  }
});

test("stale type and responsible IDs in saved URL reset to All and do not hide deals", async () => {
  renderAt(
    "/deals?type=00000000-0000-4000-8000-000000009991&responsible=00000000-0000-4000-8000-000000009992",
  );
  const board = await screen.findByTestId("deals-board");

  const typeSelect = screen.getByRole("combobox", { name: t("deals.filter.type") }) as HTMLSelectElement;
  const respSelect = screen.getByRole("combobox", { name: t("deals.filter.responsible") }) as HTMLSelectElement;
  expect(typeSelect.value).toBe("");
  expect(respSelect.value).toBe("");
  expect(within(board).getByRole("link", { name: new RegExp(ORDER_A.number) })).toBeTruthy();
  expect(within(board).getByRole("link", { name: new RegExp(ORDER_OVERPAID.number) })).toBeTruthy();
  expect(within(board).getByRole("link", { name: new RegExp(INQUIRY_OPEN.number) })).toBeTruthy();
});

test("selected filter resets to All when its option disappears after refresh", async () => {
  let round = 0;
  renderAt("/deals", {
    ...BASE_ROUTES,
    "GET /deals": () => {
      round += 1;
      return {
        status: 200,
        body: dealsReply(round === 1 ? SAMPLE_DEALS : [INQUIRY_OPEN, ORDER_OVERPAID]),
      };
    },
  });
  const user = userEvent.setup();
  await screen.findByTestId("deals-board");

  const typeSelect = screen.getByRole("combobox", { name: t("deals.filter.type") }) as HTMLSelectElement;
  const respSelect = screen.getByRole("combobox", { name: t("deals.filter.responsible") }) as HTMLSelectElement;
  await user.selectOptions(typeSelect, ORDER_A.order_type_id!);
  await user.selectOptions(respSelect, ORDER_A.responsible_user_id!);
  expect(screen.getByRole("link", { name: new RegExp(ORDER_A.number) })).toBeTruthy();
  expect(screen.queryByRole("link", { name: new RegExp(ORDER_OVERPAID.number) })).toBeNull();

  // Silent refresh drops ORDER_A along with its type and responsible options
  window.dispatchEvent(new Event("focus"));
  expect(await screen.findByRole("link", { name: new RegExp(ORDER_OVERPAID.number) })).toBeTruthy();
  expect(screen.getByRole("link", { name: new RegExp(INQUIRY_OPEN.number) })).toBeTruthy();
  expect(typeSelect.value).toBe("");
  expect(respSelect.value).toBe("");
});

test("empty deals shows empty state in words", async () => {
  renderAt("/deals", {
    ...BASE_ROUTES,
    "GET /deals": { status: 200, body: dealsReply([]) },
  });
  expect(await screen.findByText(t("deals.empty"))).toBeTruthy();
  expect(screen.queryByTestId("deals-board")).toBeNull();
});

test("read error shows error line with retry and keeps shell intact", async () => {
  let attempt = 0;
  renderAt("/deals", {
    ...BASE_ROUTES,
    "GET /deals": () => {
      attempt += 1;
      if (attempt === 1) return { status: 500, body: { error: "bulat_error" } };
      return { status: 200, body: dealsFixture };
    },
  });
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("errors.bulat_error"))).toBeTruthy();
  expect(screen.getByRole("heading", { name: t("nav.deals") })).toBeTruthy();

  await userEvent.setup().click(within(alert).getByRole("button", { name: t("block.retry") }));
  expect(await screen.findByTestId("deals-board")).toBeTruthy();
  expect(screen.getByRole("link", { name: /WORKED-1/ })).toBeTruthy();
});

test.each(["owner", "staff", "technologist"] as const)(
  "navigation item is visible after Morning for %s",
  async (role) => {
    renderAt("/deals", {
      ...BASE_ROUTES,
      "GET /auth/me": { status: 200, body: { ...authMe, role } },
    });
    const nav = await screen.findByRole("navigation", { name: t("nav.label") });
    const links = within(nav).getAllByRole("link");
    const morningLink = within(nav).getByRole("link", { name: t("nav.morning") });
    const dealsLink = within(nav).getByRole("link", { name: t("nav.deals") });
    expect(dealsLink.getAttribute("href")).toBe("/deals");
    expect(links[links.indexOf(morningLink) + 1]).toBe(dealsLink);
  },
);

test("search preserves leading and trailing spaces to match server filtering", async () => {
  const ord1 = dealCard({
    id: "00000000-0000-4000-8000-000000006111",
    number: "ORD-1",
    title: "Монолит",
    counterparty_name: "Клиент",
    amount: "100000.00",
    stage: "prep",
  });
  const dealsWithOrd1 = [ord1, ...SAMPLE_DEALS];
  const routes: StubRoutes = {
    ...BASE_ROUTES,
    "GET /deals": { status: 200, body: dealsReply(dealsWithOrd1) },
  };

  renderAt("/deals", routes);
  const user = userEvent.setup();
  await screen.findByTestId("deals-board");

  const searchInput = screen.getByRole("searchbox", { name: t("deals.filter.search") });
  await user.type(searchInput, " ord-1 ");
  expect(await screen.findByText(t("deals.empty_filtered"))).toBeTruthy();
  expect(screen.queryByRole("link", { name: /ORD-1/ })).toBeNull();

  await user.clear(searchInput);
  await user.type(searchInput, "ord-1");
  expect(await screen.findByRole("link", { name: /ORD-1/ })).toBeTruthy();

  await user.clear(searchInput);
  await user.type(searchInput, " ");
  expect(screen.queryByRole("link", { name: /ORD-1/ })).toBeNull();
  expect(screen.getByRole("link", { name: new RegExp(ORDER_A.number) })).toBeTruthy();
});

test("board card places amount on full row above paid share so long amounts do not collide", async () => {
  const hugeOrder = dealCard({
    ...ORDER_A,
    amount: "999999999999.99",
    paid_share: "0.4000",
  });
  renderAt("/deals", {
    ...BASE_ROUTES,
    "GET /deals": { status: 200, body: dealsReply([hugeOrder]) },
  });

  const board = await screen.findByTestId("deals-board");
  const card = within(board).getByRole("link", { name: new RegExp(hugeOrder.number) });
  const amountLabel = within(card).getByText(t("deals.field.amount"));
  const paidLabel = within(card).getByText(t("deals.field.paid"));
  const amountRow = amountLabel.parentElement!;
  const paidRow = paidLabel.parentElement!;

  expect(amountRow.className.split(/\s+/)).toContain("col-span-2");
  expect(paidRow.className.split(/\s+/)).toContain("col-span-2");
  expect(amountRow.compareDocumentPosition(paidRow) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(card).getByText(`${rubText(hugeOrder.amount!)} без НДС`)).toBeTruthy();
  expect(within(card).getByText("40 %")).toBeTruthy();
});
