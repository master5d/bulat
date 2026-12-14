import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import counterparties from "../test/fixtures/counterparties.json";
import inquiries from "../test/fixtures/inquiries.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import legalEntities from "../test/fixtures/legal-entities.json";
import morning from "../test/fixtures/morning.json";
import type { InquiryCard, InquiryHeader } from "./types";

const [first, second] = [inquiries[0]!, inquiries[1]!];
const SHOP_DATE = "2026-11-27";
const YESTERDAY = "2026-11-26";
const DRAFT_REVIEW = {
  last_edited_by: `human:${authMe.login}`,
  submitted_by: null,
  submitted_at: null,
  review_note: null,
  confirmed_by: null,
  confirmed_at: null,
};
const CREATE: InquiryHeader = {
  ...tonnage.inquiry,
  ...DRAFT_REVIEW,
  id: "00000000-0000-4000-8000-000000001510",
  revision: 1,
  number: "00-1510",
  title: "Demo frames",
  client_name: "Demo customer",
  inquiry_date: "2026-11-25",
  reply_due: null,
  note: null,
  status: "draft",
  metal_mode: "shop",
  metal_variant: "no_splice",
};
const CARD_PATH = `/inquiries/${CREATE.id}`;
const ZERO = "0.00";
const EMPTY_PROVENANCE = { reference: ZERO, program: ZERO, expert: ZERO, manual: ZERO };
const DRAFT_CARD: InquiryCard = {
  inquiry: CREATE,
  status: "draft",
  review: DRAFT_REVIEW,
  references_changed: false,
  positions: [],
  position_facts: [],
  other_lines: [],
  quote: {
    positions: [],
    work: [],
    metal: [],
    metal_total: ZERO,
    other: [],
    work_base_min: ZERO,
    work_base_max: ZERO,
    work_min: ZERO,
    work_max: ZERO,
    total_min: ZERO,
    total_max: ZERO,
    provenance_min: EMPTY_PROVENANCE,
    provenance_max: EMPTY_PROVENANCE,
    complete: true,
  },
  fingerprint: "0".repeat(64),
  references: { tariffs: {}, operations: {} },
  metal: {
    mode: CREATE.metal_mode,
    variant: CREATE.metal_variant,
    markup: tonnage.metal.markup,
    flat_allowance: tonnage.metal.flat_allowance,
    parts: 0,
    plan: null,
    need: [],
    unassigned_marks: [],
  },
  unassigned_marks: [],
};

function CurrentPath() {
  return <output aria-label="url">{useLocation().pathname}</output>;
}

function renderPage(routes: StubRoutes = {}, created = CREATE) {
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /reports/morning": { status: 200, body: { ...morning, on: SHOP_DATE } },
    "GET /inquiries": { status: 200, body: inquiries },
    "GET /settings/offer-readiness": { status: 200, body: { ready: true, items: [] } },
    "GET /counterparties": { status: 200, body: counterparties },
    "GET /legal-entities": { status: 200, body: legalEntities },
    [`GET /inquiries/${first.id}`]: { status: 200, body: tonnage },
    [`GET ${CARD_PATH}`]: { status: 200, body: { ...DRAFT_CARD, inquiry: created } },
    ...routes,
  });
  render(
    <MemoryRouter initialEntries={["/inquiries"]}>
      <AuthProvider>
        <AppRoutes />
        <CurrentPath />
      </AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

function tab(filter: "working" | "review" | "closed" | "all", count: number) {
  return screen.getByRole("tab", { name: t("inquiry.list.count", { label: t(`inquiry.list.tab.${filter}`), count }) });
}

function row(number: string) {
  return within(screen.getByRole("table")).getByRole("row", { name: (name) => name.includes(number) });
}

function expectBadge(container: HTMLElement, label: string, tone?: string) {
  const badge = within(container).getByText(label).parentElement;
  const icon = badge?.querySelector('svg[aria-hidden="true"]');
  expect(icon).toBeTruthy();
  if (tone !== undefined) expect(icon?.classList.contains(`text-status-${tone}`)).toBe(true);
}

async function openCreateDialog(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: t("inquiry.list.new") }));
  return within(await screen.findByRole("dialog", { name: t("inquiry.list.new") }));
}

async function openCreate(user: ReturnType<typeof userEvent.setup>) {
  const dialog = await openCreateDialog(user);
  await dialog.findByRole("option", { name: counterparties[0]!.name });
  await dialog.findByRole("option", { name: legalEntities[0]!.name });
  return dialog;
}

async function fillRequired(dialog: ReturnType<typeof within>, user: ReturnType<typeof userEvent.setup>, number: string) {
  if (number !== "") await user.type(dialog.getByLabelText(t("inquiry.header.number")), number);
  await user.type(dialog.getByLabelText(t("inquiry.header.title")), CREATE.title);
  await user.type(dialog.getByLabelText(t("inquiry.header.client_name")), CREATE.client_name);
  fireEvent.change(dialog.getByLabelText(t("inquiry.header.inquiry_date")), { target: { value: CREATE.inquiry_date } });
}

function posts(calls: StubCall[]) {
  return calls.filter(({ key }) => key === "POST /inquiries");
}

beforeEach(() => sessionStorage.clear());
afterEach(() => vi.unstubAllGlobals());

test("the inquiries table has a minimum width inside its own horizontal scroll wrapper", async () => {
  renderPage();
  const table = await screen.findByRole("table", { name: t("nav.inquiries") });
  expect(table.classList.contains("min-w-[40rem]")).toBe(true);
  expect(table.parentElement?.className).toBe("overflow-x-auto data-[scroll-more=true]:[mask-image:linear-gradient(to_right,black_calc(100%-1.5rem),transparent)] print:[mask-image:none]");
  expect(table.parentElement?.getAttribute("data-scroll-more")).toBe("false");
  expect(within(table).getAllByRole("columnheader")).toHaveLength(6);
  for (const inquiry of [first, second]) {
    const entry = row(inquiry.number);
    expect(within(entry).getByText(inquiry.title).textContent).toBe(inquiry.title);
    expect(within(entry).getByText(inquiry.client_name).textContent).toBe(inquiry.client_name);
  }
});

test("lists the fixture prices and statuses, with shop-relative deadlines and warning badges", async () => {
  renderPage({
    "GET /inquiries": { status: 200, body: [{ ...first, reply_due: YESTERDAY, references_changed: true }, second] },
  });
  const table = await screen.findByRole("table", { name: t("nav.inquiries") });
  expect(within(table).getAllByRole("row")).toHaveLength(3);
  expect(tab("working", 2).getAttribute("aria-selected")).toBe("true");
  expect(tab("closed", 0)).toBeTruthy();
  expect(tab("all", 2)).toBeTruthy();

  const rangeRow = row(first.number);
  const singleRow = row(second.number);
  const firstLink = within(rangeRow).getByRole("link", { name: first.number });
  expect(firstLink.getAttribute("href")).toBe(`/inquiries/${first.id}`);
  expect(within(rangeRow).getByText(first.title)).toBeTruthy();
  expect(within(rangeRow).getByText(first.client_name)).toBeTruthy();
  expect(within(table).getByRole("columnheader", { name: t("inquiry.list.price_net") })).toBeTruthy();
  expect(within(rangeRow).getByText(t("inquiry.fork", { min: "43 807,85 ₽", max: "51 615,04 ₽" }))).toBeTruthy();
  expect(within(singleRow).getByText("19 694,50 ₽")).toBeTruthy();
  expectBadge(rangeRow, t("inquiry.status.review"));
  expectBadge(singleRow, t("inquiry.status.draft"));
  expect(within(rangeRow).getByText(/26.*2026/)).toBeTruthy();
  expectBadge(rangeRow, t("inquiry.list.overdue"), "critical");
  expect(within(singleRow).queryByText(t("inquiry.list.overdue"))).toBeNull();
  expectBadge(rangeRow, t("inquiry.list.references_changed"), "warning");

  const user = userEvent.setup();
  await user.click(tab("review", 1));
  expect(within(table).getAllByRole("row")).toHaveLength(2);
  expect(within(table).queryByRole("link", { name: second.number })).toBeNull();
  await user.click(within(table).getByRole("link", { name: first.number }));
  expect(await screen.findByRole("heading", { name: `${first.number} ${first.title}` })).toBeTruthy();
  expect(screen.getByRole("status", { name: "url" })).toHaveProperty("textContent", `/inquiries/${first.id}`);
  expect(screen.getByRole("link", { name: t("nav.inquiries") }).getAttribute("aria-current")).toBe("page");
});

test("replaces both zero and nonzero incomplete prices with a warning", async () => {
  renderPage({
    "GET /inquiries": {
      status: 200,
      body: [
        { ...first, complete: false },
        { ...second, complete: false, total_min: ZERO, total_max: ZERO },
      ],
    },
  });
  await screen.findByRole("table", { name: t("nav.inquiries") });
  const zeroRow = row(second.number);
  const partialRow = row(first.number);
  expect(within(zeroRow).queryByText(/0,00/)).toBeNull();
  for (const entry of [zeroRow, partialRow]) {
    const price = within(entry).getAllByRole("cell").at(-1)!;
    expectBadge(price, t("inquiry.list.incomplete"), "warning");
    expect(price.textContent).toBe(t("inquiry.list.incomplete"));
  }
});

test("shows a completed inquiry under its outcome without an overdue warning", async () => {
  renderPage({
    "GET /inquiries": {
      status: 200,
      body: [{ ...first, reply_due: YESTERDAY, outcome: "client_declined" }, second],
    },
  });
  await screen.findByRole("link", { name: second.number });
  expect(screen.queryByRole("link", { name: first.number })).toBeNull();
  expect(tab("working", 1)).toBeTruthy();
  expect(tab("review", 0)).toBeTruthy();
  await userEvent.setup().click(tab("closed", 1));
  const done = row(first.number);
  expectBadge(done, t("inquiry.status.client_declined"));
  expect(within(done).getByText(/26.*2026/)).toBeTruthy();
  expect(within(done).queryByText(t("inquiry.list.overdue"))).toBeNull();
  expect(screen.queryByRole("link", { name: second.number })).toBeNull();
  await userEvent.setup().click(tab("all", 2));
  expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(3);
});

test("shows an empty state with an action to start the first inquiry", async () => {
  renderPage({ "GET /inquiries": { status: 200, body: [] } });
  expect(await screen.findByText(t("inquiry.list.empty"))).toBeTruthy();
  await openCreate(userEvent.setup());
});

test("reports a blank number on its field without making a write", async () => {
  const calls = renderPage();
  const user = userEvent.setup();
  const dialog = await openCreate(user);
  await fillRequired(dialog, user, "");
  await user.click(dialog.getByRole("button", { name: t("inquiry.header.create") }));

  const number = dialog.getByLabelText(t("inquiry.header.number"));
  expect(number.getAttribute("aria-invalid")).toBe("true");
  expect(document.getElementById(number.getAttribute("aria-describedby") ?? "")?.textContent).toBe(t("field.missing"));
  expect(document.activeElement).toBe(number);
  expect(posts(calls)).toHaveLength(0);
});

test("posts the entered header with explicit nulls and opens the created inquiry", async () => {
  const calls = renderPage({ "POST /inquiries": { status: 201, body: CREATE } });
  const user = userEvent.setup();
  const dialog = await openCreate(user);
  expect(dialog.getByLabelText(t("inquiry.header.inquiry_date"))).toHaveProperty("value", SHOP_DATE);
  expect(dialog.getByLabelText(t("inquiry.header.counterparty_id"))).toHaveProperty("value", "");
  expect(dialog.getByLabelText(t("inquiry.header.legal_entity_id"))).toHaveProperty("value", "");
  await fillRequired(dialog, user, CREATE.number);
  await user.click(dialog.getByRole("button", { name: t("inquiry.header.create") }));

  expect(await screen.findByRole("heading", { name: `${CREATE.number} ${CREATE.title}` })).toBeTruthy();
  expect(screen.getByRole("status", { name: "url" }).textContent).toBe(CARD_PATH);
  expect(posts(calls).map(({ init }) => JSON.parse(String(init?.body)))).toEqual([{
    number: CREATE.number,
    inquiry_date: CREATE.inquiry_date,
    client_name: CREATE.client_name,
    title: CREATE.title,
    counterparty_id: null,
    legal_entity_id: null,
    reply_due: null,
    note: null,
  }]);
});

test.each([
  { path: "/counterparties", unavailable: "counterparty_id", available: "legal_entity_id", option: legalEntities[0]! },
  { path: "/legal-entities", unavailable: "legal_entity_id", available: "counterparty_id", option: counterparties[0]! },
] as const)("creates a draft when $path returns 500", async ({ path, unavailable, available, option }) => {
  const created = { ...CREATE, [available]: option.id };
  const calls = renderPage({
    [`GET ${path}`]: { status: 500, body: { error: "unexpected_error" } },
    "POST /inquiries": { status: 201, body: created },
  }, created);
  const user = userEvent.setup();
  const dialog = await openCreateDialog(user);
  const alert = await dialog.findByRole("alert");
  expect(within(alert).getByText(t("errors.unexpected_error"))).toBeTruthy();
  expect(within(alert).getByRole("button", { name: t("block.retry") })).toBeTruthy();
  const unavailableSelect = dialog.getByLabelText(t(`inquiry.header.${unavailable}`));
  expect(unavailableSelect).toHaveProperty("disabled", true);
  const availableSelect = dialog.getByLabelText(t(`inquiry.header.${available}`));
  await within(availableSelect).findByRole("option", { name: option.name });
  expect(availableSelect).toHaveProperty("disabled", false);
  await user.selectOptions(availableSelect, option.id);
  await fillRequired(dialog, user, CREATE.number);
  await user.click(dialog.getByRole("button", { name: t("inquiry.header.create") }));

  expect(await screen.findByRole("heading", { name: `${CREATE.number} ${CREATE.title}` })).toBeTruthy();
  expect(posts(calls).map(({ init }) => JSON.parse(String(init?.body)))).toEqual([{
    number: CREATE.number,
    inquiry_date: CREATE.inquiry_date,
    client_name: CREATE.client_name,
    title: CREATE.title,
    [unavailable]: null,
    [available]: option.id,
    reply_due: null,
    note: null,
  }]);
});

test("retries only the failed directory and allows creation while the retry is pending", async () => {
  const calls = renderPage({
    "GET /counterparties": { status: 500, body: { error: "unexpected_error" } },
    "POST /inquiries": { status: 201, body: CREATE },
  });
  const user = userEvent.setup();
  const dialog = await openCreateDialog(user);
  const alert = await dialog.findByRole("alert");
  const fetchFixture = globalThis.fetch;
  let finishRetry!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => { finishRetry = resolve; });
  const retry = vi.fn(() => pending);
  vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => (
    String(input) === "/api/v1/counterparties" ? retry() : fetchFixture(input, init)
  ));

  try {
    await fillRequired(dialog, user, CREATE.number);
    await user.click(within(alert).getByRole("button", { name: t("block.retry") }));
    expect(retry).toHaveBeenCalledTimes(1);
    expect(calls.filter(({ key }) => key === "GET /legal-entities")).toHaveLength(1);
    const counterparty = dialog.getByLabelText(t("inquiry.header.counterparty_id"));
    expect(counterparty).toHaveProperty("disabled", true);
    const hintId = counterparty.getAttribute("aria-describedby") ?? "";
    expect(document.getElementById(hintId)?.textContent).toBe(t("inquiry.header.directory_loading"));
    expect(dialog.getByLabelText(t("inquiry.header.legal_entity_id"))).toHaveProperty("disabled", false);
    await user.click(dialog.getByRole("button", { name: t("inquiry.header.create") }));

    expect(await screen.findByRole("heading", { name: `${CREATE.number} ${CREATE.title}` })).toBeTruthy();
    expect(posts(calls).map(({ init }) => JSON.parse(String(init?.body)))).toEqual([{
      number: CREATE.number,
      inquiry_date: CREATE.inquiry_date,
      client_name: CREATE.client_name,
      title: CREATE.title,
      counterparty_id: null,
      legal_entity_id: null,
      reply_due: null,
      note: null,
    }]);
  } finally {
    await act(async () => { finishRetry(new Response(JSON.stringify(counterparties))); });
  }
});

test("retains every entered value and supports retry after a duplicate number", async () => {
  const counterparty = counterparties[0]!;
  const entity = legalEntities[0]!;
  const created = {
    ...CREATE,
    counterparty_id: counterparty.id,
    legal_entity_id: entity.id,
    reply_due: YESTERDAY,
    note: "Demo note",
  };
  let attempt = 0;
  const calls = renderPage({
    "POST /inquiries": () => attempt++ === 0
      ? { status: 409, body: { error: "duplicate_inquiry_number" } }
      : { status: 201, body: created },
  }, created);
  const user = userEvent.setup();
  const dialog = await openCreate(user);
  await fillRequired(dialog, user, first.number);
  await user.selectOptions(dialog.getByLabelText(t("inquiry.header.counterparty_id")), counterparty.id);
  await user.selectOptions(dialog.getByLabelText(t("inquiry.header.legal_entity_id")), entity.id);
  fireEvent.change(dialog.getByLabelText(t("inquiry.header.reply_due")), { target: { value: YESTERDAY } });
  await user.type(dialog.getByLabelText(t("inquiry.header.note")), "Demo note");
  await user.click(dialog.getByRole("button", { name: t("inquiry.header.create") }));

  expect(await dialog.findByText(t("errors.duplicate_inquiry_number"))).toBeTruthy();
  const expected = {
    number: first.number,
    inquiry_date: CREATE.inquiry_date,
    client_name: CREATE.client_name,
    title: CREATE.title,
    counterparty_id: counterparty.id,
    legal_entity_id: entity.id,
    reply_due: YESTERDAY,
    note: "Demo note",
  };
  for (const [field, value] of Object.entries(expected)) {
    expect(dialog.getByLabelText(t(`inquiry.header.${field as keyof typeof expected}`))).toHaveProperty("value", value);
  }
  const number = dialog.getByLabelText(t("inquiry.header.number"));
  await user.clear(number);
  await user.type(number, CREATE.number);
  await user.click(dialog.getByRole("button", { name: t("inquiry.header.create") }));
  expect(await screen.findByRole("heading", { name: `${CREATE.number} ${CREATE.title}` })).toBeTruthy();
  expect(posts(calls).map(({ init }) => JSON.parse(String(init?.body)))).toEqual([
    expected,
    { ...expected, number: CREATE.number },
  ]);
});

test("deduplicates double clicks and synchronous submissions while the write is in flight", async () => {
  const calls = renderPage();
  const fetchFixture = globalThis.fetch;
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => { finish = resolve; });
  const create = vi.fn(() => pending);
  vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => {
    return init?.method === "POST" && String(input) === "/api/v1/inquiries" ? create() : fetchFixture(input, init);
  });
  const user = userEvent.setup();
  const dialog = await openCreate(user);
  await fillRequired(dialog, user, CREATE.number);
  const submit = dialog.getByRole<HTMLButtonElement>("button", { name: t("inquiry.header.create") });
  const form = submit.form!;
  act(() => {
    submit.click();
    submit.click();
    fireEvent.submit(form);
  });
  expect(create).toHaveBeenCalledTimes(1);
  expect(submit.disabled).toBe(true);
  expect(posts(calls)).toHaveLength(0);
  finish(new Response(JSON.stringify(CREATE), { status: 201 }));
  await waitFor(() => expect(screen.getByRole("status", { name: "url" }).textContent).toBe(CARD_PATH));
});

test("a master sees the refusal without navigation or a read of inquiries", async () => {
  const calls = renderPage({ "GET /auth/me": { status: 200, body: { ...authMe, role: "master" } } });
  expect(await screen.findByText(t("auth.master_stub"))).toBeTruthy();
  expect(screen.queryByRole("link", { name: t("nav.inquiries") })).toBeNull();
  expect(calls.map(({ key }) => key)).not.toContain("GET /inquiries");
});

test("a technologist sees inquiries in the cockpit after orders", async () => {
  renderPage({ "GET /auth/me": { status: 200, body: { ...authMe, role: "technologist" } } });
  expect(await screen.findByRole("table", { name: t("nav.inquiries") })).toBeTruthy();
  const nav = within(screen.getByRole("navigation", { name: t("nav.label") }));
  const links = nav.getAllByRole("link");
  expect(links[links.indexOf(nav.getByRole("link", { name: t("nav.orders") })) + 1]).toBe(
    nav.getByRole("link", { name: t("nav.inquiries") }),
  );
});


test("readiness failure leaves the inquiry list and offers retry", async () => {
  const calls = renderPage({ "GET /settings/offer-readiness": { status: 500, body: { error: "unexpected_error" } } });
  expect(await screen.findByRole("table", { name: t("nav.inquiries") })).toBeTruthy();
  const alert = await screen.findByRole("alert");
  await userEvent.setup().click(within(alert).getByRole("button", { name: t("block.retry") }));
  await waitFor(() => expect(calls.filter(call => call.key === "GET /settings/offer-readiness")).toHaveLength(2));
});

test("non-office does not request readiness", async () => {
  const calls = renderPage({ "GET /auth/me": { status: 200, body: { ...authMe, role: "master" } } });
  await screen.findByText("Кабина мастера — в приложении рабочего");
  expect(calls.filter(call => call.key === "GET /settings/offer-readiness")).toHaveLength(0);
  expect(screen.queryByText("Готово к расчёту и КП")).toBeNull();
});

test("office sees the localized readiness report on the inquiry list", async () => {
  renderPage({ "GET /settings/offer-readiness": { status: 200, body: { ready: false, items: [
    { code: "tariffs_empty", scope: "shop", entity_id: null, entity_name: null, missing: [], where: "/settings", what: "Текст сервера" },
  ] } } });
  const report = await screen.findByRole("region", { name: "Отчёт готовности" });
  expect(within(report).getByText("Задать тарифы за тонну")).not.toBeNull();
  expect(within(report).queryByText("Текст сервера")).toBeNull();
});
