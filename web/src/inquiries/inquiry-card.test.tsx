import { act, getDefaultNormalizer, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps } from "react";
import { Link, MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { clearToken, setToken } from "../auth/session";
import { t } from "../i18n/t";
import { formatDateWithYear } from "../lib/format";
import { kg } from "../materials/format";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import operations from "../test/fixtures/inquiry-operations.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import morning from "../test/fixtures/morning.json";
import offers from "../test/fixtures/offers.json";
import tariffs from "../test/fixtures/tariffs.json";
import { fork, tonnes } from "./format";
import type { InquiryCard } from "./types";

const exactText = { normalizer: getDefaultNormalizer({ collapseWhitespace: false }) };

// Expose manual reload while also rendering the real tab and its action controls.
vi.mock("./offer-tab", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./offer-tab")>();
  return {
    ...actual,
    OfferTab: (props: ComponentProps<typeof actual.OfferTab>) => <>
      <button type="button" onClick={props.onReload}>Reload offers</button>
      <actual.OfferTab {...props} />
    </>,
  };
});

function LocationProbe() {
  const location = useLocation();
  return <output aria-label="URL">{location.pathname}{location.search}</output>;
}

function renderCard(
  fixture: typeof tonnage | typeof operations = tonnage, reply?: StubRoutes[string], role = "staff", extra: StubRoutes = {},
  search = "", nextPath?: string,
) {
  setToken("demo-token");
  const path = `/inquiries/${fixture.inquiry.id}`;
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role } },
    "GET /reports/morning": { status: 200, body: morning },
    [`GET ${path}`]: reply ?? { status: 200, body: fixture },
    [`GET ${path}/offers`]: { status: 200, body: [] },
    ...extra,
  });
  render(<MemoryRouter initialEntries={[`${path}${search}`]}><AuthProvider><AppRoutes /><LocationProbe />
    {nextPath !== undefined && <Link to={nextPath}>Next inquiry</Link>}
  </AuthProvider></MemoryRouter>);
  return { calls, path };
}

afterEach(() => {
  clearToken();
  vi.unstubAllGlobals();
});

test.each([
  { role: "owner", lastEditor: authMe.login, visible: true },
  { role: "staff", lastEditor: "other", visible: false },
  { role: "technologist", lastEditor: "tech1", visible: false },
  { role: "technologist", lastEditor: "other", visible: true },
])("offer_stale confirmation advice: $role / editor $lastEditor => $visible", async ({ role, lastEditor, visible }) => {
  const user = userEvent.setup();
  const card = {
    ...tonnage,
    status: "review",
    inquiry: { ...tonnage.inquiry, status: "review", outcome: null, last_edited_by: `human:${lastEditor}` },
    review: { ...tonnage.review, last_edited_by: `human:${lastEditor}` },
  };
  const draft = { ...offers.versions[1]!, status: "draft", issued_at: null };
  const path = `/inquiries/${tonnage.inquiry.id}`;
  const issue = `POST /offers/${draft.id}/issue`;
  const { calls } = renderCard(tonnage, { status: 200, body: card }, role, {
    "GET /auth/me": { status: 200, body: { ...authMe, role, login: role === "technologist" ? "tech1" : authMe.login } },
    [`GET ${path}/offers`]: { status: 200, body: [draft] },
    [issue]: { status: 409, body: { error: "offer_stale" } },
  }, "?tab=offer");

  const issueButton = await screen.findByRole("button", { name: t("offer.action.issue") });
  expect(screen.queryByText(t("offer.form.reconfirm"))).toBeNull();
  await user.click(issueButton);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: t("offer.action.issue") }));

  expect((await screen.findByRole("alert")).textContent).toBe(t("errors.offer_stale"));
  expect(calls.filter(({ key }) => key === issue)).toHaveLength(1);
  if (visible) expect(screen.getByText(t("offer.form.reconfirm"))).not.toBeNull();
  else expect(screen.queryByText(t("offer.form.reconfirm"))).toBeNull();
});

test("precalculation is the default and switching to offers updates the URL without a second read", async () => {
  const user = userEvent.setup();
  const path = `/inquiries/${tonnage.inquiry.id}`;
  const { calls } = renderCard(tonnage, undefined, "staff", { [`GET ${path}/offers`]: { status: 200, body: offers.versions } }, "?source=demo");
  expect((await screen.findByRole("tab", { name: "Предрасчёт" })).getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("heading", { name: "Позиции" })).not.toBeNull();
  expect(screen.getByRole("heading", { name: "Металл" })).not.toBeNull();
  expect(screen.getByRole("heading", { name: "Цена" })).not.toBeNull();
  expect(screen.getByText("Выпущено").parentElement!.querySelector("svg")).not.toBeNull();
  await user.click(await screen.findByRole("tab", { name: "КП (3)" }));
  expect(screen.getByRole("region", { name: "Выбранное КП" })).not.toBeNull();
  expect(screen.queryByRole("heading", { name: "Позиции" })).toBeNull();
  expect(screen.getByLabelText("URL").textContent).toBe(`${path}?source=demo&tab=offer`);
  await user.click(screen.getByRole("tab", { name: "Предрасчёт" }));
  expect(screen.getByLabelText("URL").textContent).toBe(`${path}?source=demo`);
  expect(screen.getByRole("heading", { name: "Позиции" })).not.toBeNull();
  expect(calls.filter(({ key }) => key === `GET ${path}/offers`)).toHaveLength(1);
});

test("a direct offer link opens offers and arrow keys change tabs and URL", async () => {
  const user = userEvent.setup();
  const path = `/inquiries/${tonnage.inquiry.id}`;
  renderCard(tonnage, undefined, "staff", { [`GET ${path}/offers`]: { status: 200, body: offers.versions } }, "?tab=offer");
  const tab = await screen.findByRole("tab", { name: "КП (3)" });
  expect(tab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v3" })).not.toBeNull();
  tab.focus();
  await user.keyboard("{ArrowLeft}");
  const precalculation = screen.getByRole("tab", { name: "Предрасчёт" });
  expect(precalculation.getAttribute("aria-selected")).toBe("true");
  expect(document.activeElement).toBe(precalculation);
  expect(screen.getByLabelText("URL").textContent).toBe(path);
  await user.keyboard("{ArrowRight}");
  expect(tab.getAttribute("aria-selected")).toBe("true");
  expect(document.activeElement).toBe(tab);
  expect(screen.getByLabelText("URL").textContent).toBe(`${path}?tab=offer`);
});

test("the heading prefers the issued v1 over the draft v2 and a replaced v9", async () => {
  const path = `/inquiries/${tonnage.inquiry.id}`;
  const body = [
    { ...offers.versions[0], version: 9, status: "replaced" },
    { ...offers.versions[2], version: 2, status: "draft" },
    { ...offers.versions[1], version: 1, status: "issued" },
  ];
  renderCard(tonnage, undefined, "staff", { [`GET ${path}/offers`]: { status: 200, body } });
  expect((await screen.findByText("Выпущено")).parentElement!.querySelector("svg")).not.toBeNull();
  expect(screen.queryByText("Заменено")).toBeNull();
  expect(screen.queryByText("Черновик")).toBeNull();
  expect(screen.getByRole("tab", { name: "КП (3)" })).not.toBeNull();
});

test("the selected version survives onReload through the route while loading and after the response", async () => {
  const user = userEvent.setup();
  const path = `/inquiries/${tonnage.inquiry.id}`;
  renderCard(tonnage, undefined, "staff", { [`GET ${path}/offers`]: { status: 200, body: offers.versions } }, "?tab=offer");
  await screen.findByRole("heading", { name: "ДЕМО-КП-27 · v3" });
  await user.click(screen.getByRole("button", { name: /ДЕМО-КП-27 · v2/ }));
  const rows = screen.getByRole("list", { name: "Версии КП" });
  let resolveReload!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => { resolveReload = resolve; });
  const beforeReload = vi.mocked(fetch).mock.calls.length;
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((input, init) =>
    String(input) === `/api/v1${path}/offers` ? pending : original(input, init));
  await user.click(screen.getByRole("button", { name: "Reload offers" }));
  expect(fetch).toHaveBeenCalledTimes(beforeReload + 1);
  expect(vi.mocked(fetch).mock.calls.slice(beforeReload).map(([url]) => String(url)).sort()).toEqual([
    `/api/v1${path}/offers`,
  ]);
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v2" })).not.toBeNull();
  expect(screen.getByRole("list", { name: "Версии КП" })).toBe(rows);
  expect(screen.getByRole("button", { name: /ДЕМО-КП-27 · v2/ }).getAttribute("aria-pressed")).toBe("true");
  await act(async () => {
    resolveReload(new Response(JSON.stringify(offers.versions.map((offer) => ({ ...offer, note: "Updated after reload" }))), {
      status: 200, headers: { "Content-Type": "application/json" },
    }));
  });
  expect(await screen.findByText("Updated after reload")).not.toBeNull();
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v2" })).not.toBeNull();
  expect(screen.getByRole("list", { name: "Версии КП" })).toBe(rows);
  expect(screen.getByRole("button", { name: /ДЕМО-КП-27 · v2/ }).getAttribute("aria-pressed")).toBe("true");
});

test.each([
  ["issue", "draft", "issued", "Выпустить"],
  ["accept", "issued", "accepted", "Принято"],
] as const)("%s refreshes versions and only accept reloads the inquiry", async (action, before, after, label) => {
  const user = userEvent.setup();
  const path = `/inquiries/${tonnage.inquiry.id}`;
  const selectedId = "demo-offer-v2";
  const versions = offers.versions.map((offer) => offer.id === selectedId ? { ...offer, status: before, missing: [] } : offer);
  const changed = versions.map((offer) => offer.id === selectedId ? {
    ...offer, status: after, note: "Условия после действия", order_id: action === "accept" ? "demo-order-action" : null,
  } : offer);
  let cardReads = 0;
  let offerReads = 0;
  const { calls } = renderCard(tonnage, () => ({ status: 200, body: ++cardReads === 1 ? tonnage : {
    ...tonnage, inquiry: { ...tonnage.inquiry, title: "Заявка после действия" },
  } }), "staff", {
    [`GET ${path}/offers`]: () => ({ status: 200, body: ++offerReads === 1 ? versions : changed }),
    [`POST /offers/${selectedId}/${action}`]: { status: 200, body: action === "accept" ? {
      offer: changed.find(({ id }) => id === selectedId), order_id: "demo-order-action",
    } : changed.find(({ id }) => id === selectedId) },
  }, "?tab=offer");
  await screen.findByRole("heading", { name: "ДЕМО-КП-27 · v3" });
  await user.click(screen.getByRole("button", { name: /ДЕМО-КП-27 · v2/ }));
  const rows = screen.getByRole("list", { name: "Версии КП" });
  const detail = screen.getByRole("region", { name: "Выбранное КП" });
  const original = vi.mocked(fetch).getMockImplementation()!;
  let releaseCard!: () => void;
  let releaseOffers!: () => void;
  const pendingCard = new Promise<void>((resolve) => { releaseCard = resolve; });
  const pendingOffers = new Promise<void>((resolve) => { releaseOffers = resolve; });
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const reply = original(input, init);
    if (String(input) === `/api/v1${path}`) await pendingCard;
    if (String(input) === `/api/v1${path}/offers`) await pendingOffers;
    return reply;
  });
  try {
    await user.click(within(detail).getByRole("button", { name: label }));
    const dialog = within(screen.getByRole("dialog"));
    if (action === "accept") await user.type(dialog.getByRole("textbox", { name: "Номер заказа" }), "ДЕМО-27");
    await user.click(dialog.getByRole("button", { name: label }));
    await waitFor(() => {
      expect(calls.filter(({ key }) => key === `GET ${path}`)).toHaveLength(action === "accept" ? 2 : 1);
      expect(calls.filter(({ key }) => key === `GET ${path}/offers`)).toHaveLength(2);
    });
    expect(calls.filter(({ key }) => key.startsWith("POST"))).toHaveLength(1);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("list", { name: "Версии КП" })).toBe(rows);
    expect(screen.getByRole("region", { name: "Выбранное КП" })).toBe(detail);
    expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v2" })).not.toBeNull();
    if (action === "accept") expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href"))
      .toBe("/orders/demo-order-action");
    // The card can finish before the versions; neither response may reset selection or feedback.
    await act(async () => { releaseCard(); });
    if (action === "accept") expect(await screen.findByRole("heading", { name: /Заявка после действия/ })).not.toBeNull();
    expect(screen.getByRole("region", { name: "Выбранное КП" })).toBe(detail);
    await act(async () => { releaseOffers(); });
    expect(await within(detail).findByText("Условия после действия")).not.toBeNull();
    expect(screen.getByRole("list", { name: "Версии КП" })).toBe(rows);
    expect(screen.getByRole("button", { name: /ДЕМО-КП-27 · v2/ }).getAttribute("aria-pressed")).toBe("true");
    if (action === "accept") {
      expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe("/orders/demo-order-action");
      expect(within(detail).getAllByRole("button").map(button => button.textContent)).toEqual([
        "Скачать клиентский PDF", "Скачать внутренний PDF", "Скачать xlsx",
      ]);
    } else expect(within(detail).getByRole("button", { name: "Скачать клиентский PDF" })).not.toBeNull();
  } finally {
    await act(async () => { releaseCard(); releaseOffers(); });
  }
});

test("an empty offer list has count zero and no offer badge in the heading", async () => {
  renderCard(tonnage);
  const tab = await screen.findByRole("tab", { name: "КП (0)" });
  expect(screen.queryByText("Выпущено")).toBeNull();
  await userEvent.setup().click(tab);
  expect(await screen.findByText("КП ещё нет")).not.toBeNull();
});

test.each(["reload", "accept"] as const)("a failed offers reread after %s preserves selection and the order link until retry succeeds", async (action) => {
  const user = userEvent.setup();
  const path = `/inquiries/${tonnage.inquiry.id}`;
  const selectedId = "demo-offer-v2";
  const orderId = "demo-order-resilience";
  const versions = offers.versions.map((offer) => offer.id === selectedId ? {
    ...offer, status: action === "accept" ? "issued" : "accepted", missing: [],
    order_id: action === "accept" ? null : orderId,
  } : offer);
  const refreshed = versions.map((offer) => offer.id === selectedId ? {
    ...offer, status: "accepted", order_id: orderId, note: "Условия после повтора",
  } : offer);
  let reads = 0;
  const { calls } = renderCard(tonnage, undefined, "staff", {
    [`GET ${path}/offers`]: () => {
      reads += 1;
      return reads === 2 ? { status: 500, body: { error: "unexpected_error" } }
        : { status: 200, body: reads === 1 ? versions : refreshed };
    },
    [`POST /offers/${selectedId}/accept`]: { status: 200, body: {
      offer: refreshed.find(({ id }) => id === selectedId), order_id: orderId,
    } },
    "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } },
  }, "?tab=offer");
  await user.click(await screen.findByRole("button", { name: /ДЕМО-КП-27 · v2/ }));
  const detail = screen.getByRole("region", { name: "Выбранное КП" });
  const rows = screen.getByRole("list", { name: "Версии КП" });
  if (action === "accept") {
    await user.click(within(detail).getByRole("button", { name: "Принято" }));
    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByRole("textbox", { name: "Номер заказа" }), "ДЕМО-33");
    await user.click(dialog.getByRole("button", { name: "Принято" }));
  } else {
    expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe(`/orders/${orderId}`);
    await user.click(screen.getByRole("button", { name: "Reload offers" }));
  }

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(t("errors.unexpected_error"));
  const retry = within(alert).getByRole("button", { name: "Повторить" });
  expect(screen.getByRole("region", { name: "Выбранное КП" })).toBe(detail);
  expect(screen.getByRole("list", { name: "Версии КП" })).toBe(rows);
  expect(alert.compareDocumentPosition(detail) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v2" })).not.toBeNull();
  expect(screen.getByRole("button", { name: /ДЕМО-КП-27 · v2/ }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe(`/orders/${orderId}`);
  expect(calls.filter(({ key }) => key === `GET ${path}/offers`)).toHaveLength(2);
  expect(calls.filter(({ key }) => key.startsWith("POST"))).toHaveLength(action === "accept" ? 1 : 0);

  await user.click(retry);
  expect(await within(detail).findByText("Условия после повтора")).not.toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByRole("region", { name: "Выбранное КП" })).toBe(detail);
  expect(screen.getByRole("list", { name: "Версии КП" })).toBe(rows);
  expect(screen.getByRole("button", { name: /ДЕМО-КП-27 · v2/ }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe(`/orders/${orderId}`);
  expect(calls.filter(({ key }) => key === `GET ${path}/offers`)).toHaveLength(3);
});

test("an offers error on another inquiry never shows versions from the previous inquiry", async () => {
  const user = userEvent.setup();
  const path = `/inquiries/${tonnage.inquiry.id}`;
  const nextId = "demo-inquiry-next";
  const nextPath = `/inquiries/${nextId}`;
  const nextCard = { ...tonnage, inquiry: { ...tonnage.inquiry, id: nextId, title: "Другая демо-заявка" } };
  const accepted = { ...offers.versions[1]!, status: "accepted", order_id: "demo-order-previous" };
  const { calls } = renderCard(tonnage, undefined, "staff", {
    [`GET ${path}/offers`]: { status: 200, body: [accepted] },
    [`GET ${nextPath}`]: { status: 200, body: nextCard },
    [`GET ${nextPath}/offers`]: { status: 500, body: { error: "unexpected_error" } },
    "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } },
  }, "?tab=offer", `${nextPath}?tab=offer`);
  expect(await screen.findByRole("link", { name: "Открыть заказ" })).not.toBeNull();
  await user.click(screen.getByRole("link", { name: "Next inquiry" }));

  expect(await screen.findByRole("heading", { name: `${nextCard.inquiry.number} ${nextCard.inquiry.title}` })).not.toBeNull();
  expect(await screen.findByRole("alert")).not.toBeNull();
  expect(screen.queryByRole("region", { name: "Выбранное КП" })).toBeNull();
  expect(screen.queryByRole("list", { name: "Версии КП" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Открыть заказ" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "ДЕМО-КП-27 · v3" })).toBeNull();
  expect(calls.filter(({ key }) => key === `GET ${nextPath}/offers`)).toHaveLength(1);
});

test("a failed offers read can be retried without hiding the inquiry", async () => {
  const user = userEvent.setup();
  const path = `/inquiries/${tonnage.inquiry.id}`;
  let reads = 0;
  renderCard(tonnage, undefined, "staff", {
    [`GET ${path}/offers`]: () => ++reads === 1 ? { status: 500, body: { error: "unexpected_error" } } : { status: 200, body: offers.versions },
    "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } },
  }, "?tab=offer");
  expect(await screen.findByRole("alert")).not.toBeNull();
  expect(screen.getByRole("heading", { name: `${tonnage.inquiry.number} ${tonnage.inquiry.title}` })).not.toBeNull();
  expect(screen.queryByText("КП ещё нет")).toBeNull();
  expect(screen.queryByRole("region", { name: "Выбранное КП" })).toBeNull();
  expect(screen.queryByRole("list", { name: "Версии КП" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Reload offers" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Повторить" }));
  expect(await screen.findByRole("heading", { name: "ДЕМО-КП-27 · v3" })).not.toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(reads).toBe(2);
});

test("the routed card shows the heading, dates, metal alternatives, and exact need", async () => {
  const { inquiry, metal } = tonnage;
  const user = userEvent.setup();
  const { calls, path } = renderCard(tonnage, undefined, "technologist");

  expect(await screen.findByRole("heading", { name: `${inquiry.number} ${inquiry.title}` })).not.toBeNull();
  expect(screen.getByText(inquiry.client_name)).not.toBeNull();
  expect(screen.getByText(formatDateWithYear(inquiry.inquiry_date))).not.toBeNull();
  expect(screen.getByText(formatDateWithYear(inquiry.reply_due))).not.toBeNull();
  expect(screen.getByText(t("inquiry.status.review"))).not.toBeNull();
  expect(screen.getByRole("heading", { name: "Позиции" })).not.toBeNull();
  expect(screen.getByRole("heading", { name: "Цена" })).not.toBeNull();
  expect(screen.getByText("Раскрой актуален").parentElement!.querySelector("svg")).not.toBeNull();
  expect(screen.getByText("Металл заказчика")).not.toBeNull();
  const price = screen.getByText("Металл в цене", { selector: "dt" });
  expect(price.nextElementSibling?.textContent).toBe(`${fork("0", "0")}, металл даёт заказчик`);

  for (const variant of metal.plan.variants) {
    const row = screen.getByRole("row", { name: new RegExp(t(`materials.variant.${variant.key as "splice" | "no_splice"}`)) });
    expect(within(row).getByRole("cell", { name: String(variant.bars) })).not.toBeNull();
    expect(within(row).getByRole("cell", { name: String(variant.splices) })).not.toBeNull();
    expect(within(row).queryByText("выбран") !== null).toBe(variant.key === metal.variant);
  }

  const summary = screen.getByText("Потребность", { selector: "summary" });
  const details = summary.closest("details")!;
  expect(details.open).toBe(false);
  await user.click(summary);
  expect(details.open).toBe(true);
  const need = within(details).getByRole("table", { name: "Потребность" });
  const [row] = metal.need;
  expect(within(need).getByText(row!.profile)).not.toBeNull();
  expect(within(need).getByText(row!.standard)).not.toBeNull();
  expect(within(need).getByText(row!.steel)).not.toBeNull();
  expect(within(need).getByText(t("materials.stock_item", { count: row!.bars_by_stock["12000"], length: 12 }))).not.toBeNull();
  expect(within(need).getByText(kg(row!.purchased_kg))).not.toBeNull();
  const totals = within(need).getAllByRole("row", { name: /Итого, т/ });
  expect(totals).toHaveLength(1);
  expect(within(totals[0]!).getByRole("cell", { name: tonnes(metal.need_total_t) })).not.toBeNull();
  expect(calls.filter((call) => call.key === `GET ${path}`)).toHaveLength(1);
  const metalBlock = screen.getByRole("heading", { name: "Металл" }).parentElement!;
  expect(within(metalBlock).queryByRole("button", { name: "Изменить" })).toBeNull();
  expect(within(metalBlock).getByRole("button", { name: t("materials.recompute") })).not.toBeNull();
  expect(within(metalBlock).getByRole("button", { name: t("materials.import.open") })).not.toBeNull();
});

test("an editable inquiry without a plan offers the initial calculation", async () => {
  const body = { ...tonnage, metal: { ...tonnage.metal, plan: null } };
  renderCard(tonnage, { status: 200, body });

  expect(await screen.findByRole("button", { name: t("inquiry.card.metal.compute") })).not.toBeNull();
  expect(screen.getByRole("button", { name: t("materials.import.open") })).not.toBeNull();
});

test.each(["1.234", null, undefined])("the need table follows the server total (%s)", async (total) => {
  const { need_total_t: _total, ...metal } = { ...tonnage.metal, need_total_t: total };
  const body = { ...tonnage, metal: total === undefined ? metal : { ...metal, need_total_t: total } };
  renderCard(tonnage, { status: 200, body });

  await userEvent.setup().click(await screen.findByText("Потребность", { selector: "summary" }));
  const need = within(screen.getByRole("table", { name: "Потребность" }));
  const totals = need.queryAllByRole("row", { name: /Итого, т/ });
  expect(totals).toHaveLength(total == null ? 0 : 1);
  if (total != null) {
    expect(within(totals[0]!).getByRole("cell", { name: tonnes(total) })).not.toBeNull();
  }
});

test.each(["shop", "customer"] as const)("missing metal shows its reason without a price in %s mode", async (mode) => {
  const body = structuredClone(tonnage as InquiryCard);
  body.inquiry.metal_mode = mode;
  body.metal = { ...body.metal, mode, plan: null, need: [], need_total_t: null };
  body.quote.complete = false;
  body.quote.metal_total = "0.00";
  body.quote.metal[0]!.missing = "metal_not_computed";
  renderCard(tonnage, { status: 200, body });

  const price = await screen.findByText(t("inquiry.card.metal.price"), { selector: "dt" });
  const value = price.nextElementSibling;
  expect(value?.textContent).toBe(t("inquiry.missing.metal_not_computed"));
  expect(screen.getByText(t(`inquiry.card.metal.mode.${mode}`))).not.toBeNull();
  expect(screen.queryByText(/металл даёт заказчик/)).toBeNull();
  const row = screen.getByRole("row", { name: /Раскрой нужно рассчитать заново/ });
  expect(within(row).queryByText(/0,00/)).toBeNull();
});

test("stale plan and unassigned marks are visible", async () => {
  const body = structuredClone(tonnage);
  body.metal.plan.stale = true;
  body.metal.need = [];
  const mark = { mark: "ОП3", mass_t: "0.128" };
  renderCard(tonnage, { status: 200, body: { ...body, unassigned_marks: [mark] } });

  expect((await screen.findByText("Раскрой устарел")).parentElement!.querySelector("svg")).not.toBeNull();
  expect(screen.getByText("Марки вне позиций")).not.toBeNull();
  expect(screen.getByText(mark.mark)).not.toBeNull();
  expect(screen.getByText(`${tonnes(mark.mass_t)} т`)).not.toBeNull();
});

test("an empty card-level unassigned list does not display marks from the metal copy", async () => {
  const mark = { mark: "Legacy-mark", mass_t: "0.128" };
  const body = { ...tonnage, metal: { ...tonnage.metal, unassigned_marks: [mark] } };
  renderCard(tonnage, { status: 200, body });

  await screen.findByRole("heading", { name: "Металл" });
  expect(screen.queryByText("Марки вне позиций")).toBeNull();
  expect(screen.queryByText(mark.mark)).toBeNull();
});

test("parts without a plan show the not-calculated status", async () => {
  renderCard(tonnage, { status: 200, body: { ...tonnage, metal: { ...tonnage.metal, plan: null, need: [] } } });

  expect((await screen.findByText("Раскрой не рассчитан")).parentElement!.querySelector("svg")).not.toBeNull();
  expect(screen.queryByText("Ведомость не загружена")).toBeNull();
});

test("operations without parts still show their manual metal row", async () => {
  renderCard(operations);

  expect(await screen.findByText("Металл цеха")).not.toBeNull();
  // Сумма металла заявки задаётся только для позиций по тоннажу.
  expect(screen.queryByText("Ведомости деталей нет — металл вводится вручную")).toBeNull();
  const row = screen.getByRole("row", { name: /Металл позиции/ });
  expect(within(row).getByText(t("inquiry.origin.manual")).parentElement!.querySelector("svg")).not.toBeNull();
  expect(within(row).getByText(fork(operations.quote.metal_total, operations.quote.metal_total), exactText)).not.toBeNull();
});

test("customer metal is still named when operations add their own metal cost", async () => {
  const body = structuredClone(operations as InquiryCard);
  body.inquiry.metal_mode = "customer";
  body.metal = { ...body.metal, mode: "customer" };
  renderCard(operations, { status: 200, body });

  const price = await screen.findByText("Металл в цене", { selector: "dt" });
  const value = price.nextElementSibling?.textContent;
  const total = fork(body.quote.metal_total, body.quote.metal_total);
  expect(value).toContain(`${fork("0", "0")}, металл даёт заказчик`);
  expect(value).toContain(`${total}, металл позиций`);
});

test("a failed read shows ErrorLine and retry fetches the card again", async () => {
  let attempt = 0;
  const { calls, path } = renderCard(tonnage, () => ++attempt === 1
    ? { status: 500, body: { error: "unexpected_error" } }
    : { status: 200, body: tonnage });

  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("errors.unexpected_error"))).not.toBeNull();
  await userEvent.setup().click(within(alert).getByRole("button", { name: t("block.retry") }));
  expect(await screen.findByRole("heading", { name: `${tonnage.inquiry.number} ${tonnage.inquiry.title}` })).not.toBeNull();
  expect(calls.filter((call) => call.key === `GET ${path}`)).toHaveLength(2);
});

test("404 names the missing inquiry", async () => {
  renderCard(tonnage, { status: 404, body: { error: "not_found" } });

  expect(within(await screen.findByRole("alert")).getByText("Заявка не найдена.")).not.toBeNull();
});

test("the master receives a role refusal before the inquiry is read", async () => {
  const { calls, path } = renderCard(tonnage, undefined, "master");

  expect(await screen.findByText(t("auth.master_stub"))).not.toBeNull();
  expect(screen.getByRole("link", { name: t("auth.master_open") }).getAttribute("href")).toBe("/w/master");
  expect(screen.queryByRole("link", { name: t("nav.inquiries") })).toBeNull();
  expect(calls.some((call) => call.key === `GET ${path}`)).toBe(false);
});

const cardPath = `/inquiries/${tonnage.inquiry.id}`;

test("saving manual metal rereads the quotation and uses the new revision when clearing it", async () => {
  const user = userEvent.setup();
  const initial = structuredClone(tonnage as InquiryCard);
  initial.status = initial.inquiry.status = "draft";
  initial.inquiry.metal_mode = "shop";
  initial.metal = { ...initial.metal, mode: "shop", parts: 0, plan: null, need: [], need_total_t: null };
  initial.positions = initial.positions.map((position) => position.method === "tonnage"
    ? { ...position, mass_source: "manual", mass_t: "1.000", marks: [] } : position);
  initial.quote.complete = false;
  initial.quote.metal = [{
    label: "metal_manual", origin: "manual", base_min: "0.00", base_max: "0.00",
    amount_min: "0.00", amount_max: "0.00", factored: false, missing: "no_manual_metal",
  }];
  const priced = structuredClone(initial);
  priced.inquiry.revision += 1;
  priced.metal.manual_amount = "1000.50";
  priced.quote.complete = true;
  priced.quote.metal_total = "1000.50";
  priced.quote.total_min = priced.quote.total_max = "44000.00";
  priced.quote.metal[0] = {
    ...initial.quote.metal[0]!, base_min: "1000.50", base_max: "1000.50",
    amount_min: "1000.50", amount_max: "1000.50", missing: null,
  };
  const cleared = structuredClone(initial);
  cleared.inquiry.revision = priced.inquiry.revision + 1;
  const replies = [initial, priced, cleared];
  const route = `PUT ${cardPath}/metal`;
  const { calls } = renderCard(tonnage, () => ({ status: 200, body: replies.shift() }), "staff", {
    [route]: { status: 204 },
  });
  const input = "Металл суммой, ₽";
  await user.type(await screen.findByRole("textbox", { name: input }), "1000,50");
  await user.click(screen.getByRole("button", { name: "Сохранить сумму" }));

  const aside = within((await screen.findByRole("heading", { name: "Цена" })).closest("aside")!);
  expect(await aside.findByText(fork("44000.00", "44000.00"), { ...exactText, selector: "strong" })).not.toBeNull();
  const field = screen.getByRole<HTMLInputElement>("textbox", { name: input });
  expect(field.value).toBe("1000.50");
  await user.clear(field);
  await user.click(screen.getByRole("button", { name: "Сохранить сумму" }));

  expect(await within(await screen.findByRole("complementary")).findByText("Сумма металла не задана")).not.toBeNull();
  const writes = calls.filter(({ key }) => key === route).map(({ init }) => JSON.parse(String(init?.body)));
  expect(writes).toEqual([
    { mode: "shop", variant: "splice", revision: initial.inquiry.revision, manual_amount: "1000.50" },
    { mode: "shop", variant: "splice", revision: priced.inquiry.revision, manual_amount: null },
  ]);
  expect(calls.filter(({ key }) => key === `GET ${cardPath}`)).toHaveLength(3);
});

function renderEditable(put: StubRoutes[string], next: InquiryCard = tonnage as InquiryCard, initial = tonnage as InquiryCard) {
  let reads = 0;
  return renderCard(tonnage, () => ({ status: 200, body: ++reads === 1 ? initial : next }), "staff", {
    [`PUT ${cardPath}`]: put,
    "GET /settings/tariffs": { status: 200, body: tariffs },
  });
}

test("a tonnage editor without card marks opens with an empty list and does not request parts", async () => {
  const { marks: _marks, ...body } = tonnage;
  const { calls } = renderCard(tonnage, { status: 200, body }, "staff", {
    "GET /settings/tariffs": { status: 200, body: tariffs },
  });
  const user = userEvent.setup();
  const position = await screen.findByRole("heading", { name: `1. ${tonnage.positions[0]!.title}` });
  await user.click(within(position.closest("section")!).getByRole("button", { name: t("order.edit") }));

  expect(calls.map(({ key }) => key)).not.toContain(`GET ${cardPath}/parts`);
  const dialog = within(screen.getByRole("dialog"));
  expect(await dialog.findByText(t("inquiry.card.metal.no_parts"))).not.toBeNull();
  expect(dialog.queryByRole("checkbox")).toBeNull();
});

async function editFirstPosition(user: ReturnType<typeof userEvent.setup>) {
  const position = await screen.findByRole("heading", { name: `1. ${tonnage.positions[0]!.title}` });
  await user.click(within(position.closest("section")!).getByRole("button", { name: t("order.edit") }));
  const dialog = screen.getByRole("dialog");
  await within(dialog).findByLabelText(t("inquiry.edit.class_name"));
  return dialog;
}

test("saving a position once sends the full state and refreshes the price in the right column", async () => {
  const user = userEvent.setup();
  const refreshed = structuredClone(tonnage as InquiryCard);
  refreshed.positions[0]!.title = "Revised demo";
  refreshed.quote.total_min = "9876.54";
  refreshed.quote.total_max = "9876.54";
  const { calls } = renderEditable({ status: 200, body: tonnage.inquiry }, refreshed);
  const reply = globalThis.fetch;
  let release: () => void = () => {};
  const pending = new Promise<void>((resolve) => { release = resolve; });
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const response = await reply(input, init);
    if (init?.method === "PUT") await pending;
    return response;
  });
  const dialog = await editFirstPosition(user);
  expect(calls.some(({ key }) => key === `GET ${cardPath}/parts`)).toBe(false);
  const [first, second] = tonnage.positions[0]!.marks;
  for (const [mark, mass_t] of [[first, "0.428"], [second, "0.174"]] as const) {
    const mass = t("inquiry.card.tonnes", { mass: tonnes(mass_t) });
    const checkbox = within(dialog).getByRole<HTMLInputElement>("checkbox", { name: `${mark} ${mass}` });
    expect(checkbox.checked).toBe(true);
    expect(checkbox.disabled).toBe(false);
  }
  const occupied = tonnage.positions[1]!.marks[0]!;
  const mass = t("inquiry.card.tonnes", { mass: tonnes("0.246") });
  const occupiedMark = within(dialog).getByRole<HTMLInputElement>("checkbox", {
    name: `${occupied} ${mass} ${t("inquiry.edit.mark_occupied")}`,
  });
  expect(occupiedMark.disabled).toBe(true);
  const title = within(dialog).getByLabelText(t("inquiry.header.title"));
  await user.clear(title);
  await user.type(title, "Revised demo");
  try {
    await user.dblClick(within(dialog).getByRole("button", { name: t("editor.save") }));
    expect(calls.filter(({ key }) => key === `PUT ${cardPath}`)).toHaveLength(1);
    expect(calls.filter(({ key }) => key === `GET ${cardPath}`)).toHaveLength(1);
  } finally {
    release();
  }

  expect(await screen.findByRole("heading", { name: "1. Revised demo" })).not.toBeNull();
  const aside = within((await screen.findByRole("heading", { name: t("inquiry.card.price.title") })).closest("aside")!);
  expect(await aside.findByText(fork("9876.54", "9876.54"), { ...exactText, selector: "strong" })).not.toBeNull();
  expect(aside.getByText(fork("9876.54", "9876.54"), { ...exactText, selector: "dd" })).not.toBeNull();
  const { revision, number, inquiry_date, title: headerTitle, client_name, counterparty_id, legal_entity_id,
    reply_due, note, load_factor, urgency_factor } = tonnage.inquiry;
  const requests = calls.filter(({ key }) => key === `PUT ${cardPath}`);
  expect(requests).toHaveLength(1);
  expect(JSON.parse(String(requests[0]?.init?.body))).toEqual({
    revision, number, inquiry_date, title: headerTitle, client_name, counterparty_id, legal_entity_id, reply_due, note,
    load_factor, urgency_factor, other_lines: tonnage.other_lines,
    positions: [{ ...tonnage.positions[0], title: "Revised demo" }, ...tonnage.positions.slice(1)],
  });
  expect(calls.filter(({ key }) => key === `GET ${cardPath}`)).toHaveLength(2);
});

test("a revision conflict reloads only on request and discards the dialog edit", async () => {
  const user = userEvent.setup();
  const initial = structuredClone(tonnage as InquiryCard);
  initial.inquiry.status = initial.status = "draft";
  const refreshed = structuredClone(initial);
  const revision = tonnage.inquiry.revision;
  refreshed.inquiry.revision = revision + 1;
  refreshed.positions[0]!.title = "Версия из другого окна";
  const { calls } = renderEditable({
    status: 409, body: { error: "inquiry_stale", detail: { revision: refreshed.inquiry.revision } },
  }, refreshed, initial);
  const submitLabel = t("inquiry.action.submit");
  expect((await screen.findByRole("button", { name: submitLabel })).matches(":disabled")).toBe(false);
  const dialog = await editFirstPosition(user);
  const title = within(dialog).getByLabelText(t("inquiry.header.title"));
  await user.clear(title);
  await user.type(title, "Правка этого окна");
  await user.click(within(dialog).getByRole("button", { name: t("editor.save") }));

  const notice = await screen.findByText("Заявку изменили в другом окне. Правка не сохранена.");
  expect(notice.closest('[role="alert"]')).not.toBeNull();
  expect(screen.getByRole("button", { name: submitLabel }).matches(":disabled")).toBe(true);
  expect(calls.filter(({ key }) => key === `GET ${cardPath}`)).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Обновить карточку" }));

  expect(await screen.findByRole("heading", { name: "1. Версия из другого окна" })).not.toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByText(notice.textContent!)).toBeNull();
  expect(screen.getByRole("button", { name: submitLabel }).matches(":disabled")).toBe(false);
  expect(calls.filter(({ key }) => key === `GET ${cardPath}`)).toHaveLength(2);
  const writes = calls.filter(({ key }) => key === `PUT ${cardPath}`);
  expect(writes).toHaveLength(1);
  expect(JSON.parse(String(writes[0]?.init?.body))).toMatchObject({
    revision, positions: [{ ...tonnage.positions[0], title: "Правка этого окна" }, tonnage.positions[1]],
  });
});

test("a metal revision conflict blocks review through a failed reread until the card is refreshed", async () => {
  const user = userEvent.setup();
  const initial = structuredClone(tonnage as InquiryCard);
  initial.inquiry.status = initial.status = "draft";
  const refreshed = structuredClone(initial);
  refreshed.inquiry.revision += 1;
  refreshed.inquiry.title = "Refreshed demo";
  const route = `PUT ${cardPath}/metal`;
  let reads = 0;
  const { calls } = renderCard(tonnage, () => {
    reads += 1;
    if (reads === 2) return { status: 500, body: { error: "unexpected_error" } };
    return { status: 200, body: reads === 1 ? initial : refreshed };
  }, "staff", {
    [route]: { status: 409, body: { error: "inquiry_stale", detail: { revision: refreshed.inquiry.revision } } },
  });
  const submitLabel = t("inquiry.action.submit");
  expect((await screen.findByRole("button", { name: submitLabel })).matches(":disabled")).toBe(false);
  await user.click(screen.getByRole("button", { name: t("inquiry.card.metal.mode.shop") }));

  const notice = await screen.findByText("Заявку изменили в другом окне. Правка не сохранена.");
  expect(notice.closest('[role="alert"]')).not.toBeNull();
  expect(screen.getByRole("button", { name: submitLabel }).matches(":disabled")).toBe(true);
  expect(reads).toBe(1);
  await user.click(screen.getByRole("button", { name: "Обновить карточку" }));

  expect(await screen.findByText(t("errors.unexpected_error"))).not.toBeNull();
  expect(screen.getByText(t("inquiry.stale.text"))).not.toBeNull();
  const blockedSubmit = screen.getByRole("button", { name: submitLabel });
  expect(blockedSubmit.matches(":disabled")).toBe(true);
  await user.click(blockedSubmit);
  expect(calls.some(({ key }) => key === `POST ${cardPath}/submit`)).toBe(false);
  await user.click(screen.getByRole("button", { name: t("inquiry.stale.reload") }));

  expect(await screen.findByRole("heading", { name: `${initial.inquiry.number} ${refreshed.inquiry.title}` })).not.toBeNull();
  expect(screen.queryByText(t("inquiry.stale.text"))).toBeNull();
  expect(screen.getByRole("button", { name: submitLabel }).matches(":disabled")).toBe(false);
  expect(calls.filter(({ key }) => key === route || key === `GET ${cardPath}`).map(({ key }) => key)).toEqual([
    `GET ${cardPath}`, route, `GET ${cardPath}`, `GET ${cardPath}`,
  ]);
});

test.each(["invalid", "future_reason"])("server reason %s is shown at the open position field", async (reason) => {
  const user = userEvent.setup();
  const { calls } = renderEditable({
    status: 422, body: { error: "inquiry_invalid", detail: { position: 1, line: null, field: "class_name", reason } },
  });
  const dialog = await editFirstPosition(user);
  await user.click(within(dialog).getByRole("button", { name: t("editor.save") }));
  const words = reason === "invalid" ? t("inquiry.reason.invalid") : t("inquiry.reason.unknown", { reason });
  const message = await within(dialog).findByText(words);
  const field = within(dialog).getByLabelText(t("inquiry.edit.class_name"));
  expect(field.getAttribute("aria-invalid")).toBe("true");
  expect(field.getAttribute("aria-describedby")).toBe(message.parentElement?.id);
  expect(document.activeElement).toBe(field);
  expect(calls.filter(({ key }) => key === `GET ${cardPath}`)).toHaveLength(1);
});

test.each([
  ["confirmed", null],
  ["review", "client_declined"],
] as const)("status %s with outcome %s hides editing actions", async (status, outcome) => {
  renderCard(tonnage, { status: 200, body: { ...tonnage, status, inquiry: { ...tonnage.inquiry, status, outcome } } });
  await screen.findByRole("heading", { name: t("inquiry.card.positions") });
  for (const key of ["order.edit", "inquiry.edit.add_position", "inquiry.edit.delete_position", "inquiry.edit.add_other", "inquiry.edit.delete_other"] as const) {
    expect(screen.queryByRole("button", { name: t(key) })).toBeNull();
  }
  const metal = within(screen.getByRole("heading", { name: t("inquiry.card.metal.title") }).parentElement!);
  expect(metal.getAllByRole("button")).toEqual([
    metal.getByRole("button", { name: t("inquiry.card.metal.download") }),
  ]);
});

test.each(["inquiry_closed", "inquiry_not_draft"] as const)("a stale edit reports %s and rereads the card", async (code) => {
  const user = userEvent.setup();
  const closed = structuredClone(tonnage as InquiryCard);
  closed.inquiry.outcome = code === "inquiry_closed" ? "client_declined" : null;
  closed.inquiry.status = closed.status = "confirmed";
  const { calls } = renderEditable({ status: 409, body: { error: code } }, closed);
  const dialog = await editFirstPosition(user);
  await user.click(within(dialog).getByRole("button", { name: t("editor.save") }));
  expect(await screen.findByText(t(`errors.${code}`))).not.toBeNull();
  expect(await screen.findByRole("heading", { name: t("inquiry.card.positions") })).not.toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("button", { name: t("order.edit") })).toBeNull();
  expect(calls.filter(({ key }) => key === `GET ${cardPath}`)).toHaveLength(2);
});

test("deleting a position waits for confirmation and saves the remaining positions in order", async () => {
  const user = userEvent.setup();
  const refreshed = { ...tonnage as InquiryCard, positions: (tonnage as InquiryCard).positions.slice(1) };
  const { calls } = renderEditable({ status: 200, body: tonnage.inquiry }, refreshed);
  const heading = await screen.findByRole("heading", { name: `1. ${tonnage.positions[0]!.title}` });
  const remove = within(heading.closest("section")!).getByRole("button", { name: t("inquiry.edit.delete_position") });
  await user.click(remove);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: t("inquiry.edit.cancel") }));
  expect(calls.filter(({ key }) => key === `PUT ${cardPath}`)).toHaveLength(0);

  await user.click(remove);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: t("inquiry.edit.delete_position") }));
  expect(await screen.findByRole("heading", { name: `1. ${tonnage.positions[1]!.title}` })).not.toBeNull();
  const writes = calls.filter(({ key }) => key === `PUT ${cardPath}`);
  expect(writes).toHaveLength(1);
  expect(JSON.parse(String(writes[0]?.init?.body))).toMatchObject({
    positions: tonnage.positions.slice(1), other_lines: tonnage.other_lines,
  });
});

test("adding an extra line keeps existing entries and sends the amount as a string", async () => {
  const user = userEvent.setup();
  const newLine = { kind: "subcontract" as const, amount: "25.50", note: "Demo delivery" };
  const refreshed = { ...tonnage as InquiryCard, other_lines: [...(tonnage as InquiryCard).other_lines, newLine] };
  const { calls } = renderEditable({ status: 200, body: tonnage.inquiry }, refreshed);
  await user.click(await screen.findByRole("button", { name: t("inquiry.edit.add_other") }));
  const dialog = within(screen.getByRole("dialog"));
  await user.selectOptions(dialog.getByLabelText(t("inquiry.edit.kind")), "subcontract");
  await user.type(dialog.getByLabelText(t("inquiry.card.amount")), "25,50");
  await user.type(dialog.getByLabelText(t("inquiry.edit.other_note")), "Demo delivery");
  await user.click(dialog.getByRole("button", { name: t("editor.save") }));
  expect(await screen.findByText("Demo delivery")).not.toBeNull();
  const writes = calls.filter(({ key }) => key === `PUT ${cardPath}`);
  expect(writes).toHaveLength(1);
  expect(JSON.parse(String(writes[0]?.init?.body))).toMatchObject({
    positions: tonnage.positions, other_lines: [...tonnage.other_lines, newLine],
  });
});

test("a closed inquiry has no New Version button", async () => {
  const fixture = { ...tonnage, inquiry: { ...tonnage.inquiry, outcome: "client_declined" } };
  const path = `/inquiries/${tonnage.inquiry.id}`;
  renderCard(tonnage, { status: 200, body: fixture }, "staff", {
    [`GET ${path}/offers`]: { status: 200, body: offers.versions },
  }, "?tab=offer");
  await screen.findByRole("region", { name: "Выбранное КП" });
  expect(screen.queryByRole("button", { name: "Новая версия" })).toBeNull();
});
