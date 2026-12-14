import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useParams } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { stubFetch, type StubReply, type StubRoutes } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import counterparties from "../test/fixtures/counterparties.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import entities from "../test/fixtures/legal-entities.json";
import order from "../test/fixtures/order.json";
import { InquiryCardPage } from "./inquiry-card";
import type { InquiryCard } from "./types";

const source = tonnage as InquiryCard;
const card: InquiryCard = {
  ...source, status: "confirmed", inquiry: {
    ...source.inquiry, status: "confirmed", counterparty_id: counterparties[0]!.id, legal_entity_id: entities[0]!.id,
  },
};
const path = `/inquiries/${card.inquiry.id}`;
const orderPath = `POST ${path}/order`;
const lower = card.quote.total_min;
const upper = card.quote.total_max;
const NUMBER = "DEMO-15-8";

function OrderRoute() {
  return <h1>{useParams().orderId}</h1>;
}

async function setup(reply: StubRoutes[string], confirmed: InquiryCard = card,
    refreshReply: StubReply = { status: 200, body: confirmed }) {
  setToken("demo-token");
  let reads = 0;
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    [`GET ${path}`]: () => reads++ === 0 ? { status: 200, body: confirmed } : refreshReply,
    "GET /counterparties": { status: 200, body: counterparties },
    "GET /legal-entities": { status: 200, body: entities },
    [orderPath]: reply,
  });
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><Routes>
    <Route path="/inquiries/:inquiryId" element={<InquiryCardPage />} />
    <Route path="/orders/:orderId" element={<OrderRoute />} />
  </Routes></AuthProvider></MemoryRouter>);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Создать заказ" }));
  const dialog = within(await screen.findByRole("dialog"));
  const number = await dialog.findByLabelText<HTMLInputElement>("Номер заказа");
  const price = dialog.getByLabelText<HTMLInputElement>("Цена без НДС, ₽");
  const vat = dialog.getByLabelText<HTMLInputElement>("Ставка НДС");
  const entity = dialog.getByLabelText<HTMLSelectElement>("Юрлицо цеха");
  const client = dialog.getByLabelText<HTMLSelectElement>("Контрагент");
  const create = dialog.getByRole<HTMLButtonElement>("button", { name: "Создать заказ" });
  const posts = () => calls.filter(({ key }) => key === orderPath).map(({ init }) => JSON.parse(String(init?.body)));
  return { user, dialog, number, price, vat, entity, client, create, calls, posts };
}

afterEach(() => {
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

test("rejects a price outside the confirmed range and names both bounds at the field", async () => {
  const { user, dialog, number, price, vat, entity, client, create, posts } = await setup({ status: 201, body: order });
  expect(entity.value).toBe(card.inquiry.legal_entity_id);
  expect(client.value).toBe(card.inquiry.counterparty_id);
  expect(price.value).toBe("");
  expect(dialog.getByText(/43 807,85.*51 615,04/)).toBeTruthy();
  await user.type(number, NUMBER);
  await user.type(vat, "20");
  await user.type(price, "43 807,84");
  await user.click(create);
  expect(price.getAttribute("aria-invalid")).toBe("true");
  const error = document.getElementById(`${price.id}-error`);
  expect(error?.textContent?.replace(/\s+/g, " ")).toMatch(/43 807,85.*51 615,04/);
  expect(posts()).toEqual([]);
});

test.each([lower, upper])("accepts boundary %s, creates once and navigates to the order", async (amount) => {
  const { user, number, price, vat, create, posts } = await setup({ status: 201, body: order });
  await user.type(number, NUMBER);
  await user.type(vat, "20");
  await user.type(price, amount);
  await user.dblClick(create);
  expect(await screen.findByRole("heading", { name: order.id })).toBeTruthy();
  expect(posts()).toEqual([{
    number: NUMBER, legal_entity_id: card.inquiry.legal_entity_id, counterparty_id: card.inquiry.counterparty_id,
    vat_rate: "0.2", price_net: amount,
  }]);
});

test("a fixed quote prefills price and USN uses the zero rate", async () => {
  const single = { ...card, quote: { ...card.quote, total_max: lower } };
  const { user, number, price, vat, entity, create, posts } = await setup({ status: 201, body: order }, single);
  expect(price.value).toBe(lower);
  await user.type(vat, "20");
  await user.selectOptions(entity, entities[1]!.id);
  expect(vat.value).toBe("0");
  expect(vat.readOnly).toBe(true);
  await user.type(number, NUMBER);
  await user.click(create);
  expect(await screen.findByRole("heading", { name: order.id })).toBeTruthy();
  expect(posts()).toEqual([expect.objectContaining({ vat_rate: "0", price_net: lower })]);
});

test("number, counterparty and legal entity are required before creating the order", async () => {
  const noLinks = { ...card, inquiry: { ...card.inquiry, counterparty_id: null, legal_entity_id: null } };
  const { user, number, entity, client, create, posts } = await setup({ status: 201, body: order }, noLinks);
  await user.click(create);
  for (const field of [number, client, entity]) expect(field.getAttribute("aria-invalid")).toBe("true");
  expect(posts()).toEqual([]);
});

test.each([
  [422, { error: "price_outside_quote", detail: { min: "45000.01", max: "50000.02" } }, "price", /45 000,01.*50 000,02/],
  [422, { error: "invalid_vat_rate" }, "vat", /Неверная ставка НДС/],
  [409, { error: "conflict" }, "number", /Заказ с таким номером уже существует/],
] as const)("order error %s %j preserves the open form and its values", async (status, body, field, words) => {
  const { user, number, price, vat, entity, client, create, posts } = await setup({ status, body });
  await user.type(number, NUMBER);
  await user.selectOptions(client, counterparties[1]!.id);
  await user.type(vat, "20");
  await user.type(price, "43 807,85");
  await user.dblClick(create);
  const errorId = `${{ price, vat, number }[field].id}-error`;
  await waitFor(() => expect(document.getElementById(errorId)?.textContent?.replace(/\s+/g, " ")).toMatch(words));
  expect(screen.getByRole("dialog")).toBeTruthy();
  expect([number.value, price.value, vat.value, entity.value, client.value])
    .toEqual([NUMBER, "43 807,85", "20", entities[0]!.id, counterparties[1]!.id]);
  expect(posts()).toHaveLength(1);
});

test.each([200, 503])("a rejected price updates the open form's bounds when the reread returns %s", async (refreshStatus) => {
  const min = "60000.01";
  const max = "65000.02";
  const refreshed = { ...card, quote: { ...card.quote, total_min: min, total_max: max } };
  let attempts = 0;
  const { user, number, price, vat, entity, client, create, calls, posts } = await setup(() => {
    if (attempts++ === 0) return { status: 422, body: { error: "price_outside_quote", detail: { min, max } } };
    return { status: 201, body: order };
  }, card, refreshStatus === 200 ? { status: 200, body: refreshed } : { status: 503, body: { error: "unexpected_error" } });

  const fetchImpl = vi.mocked(fetch).getMockImplementation()!;
  let finishRefresh!: () => void;
  const refresh = new Promise<void>((resolve) => { finishRefresh = resolve; });
  const refreshStarted = vi.fn();
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input).endsWith(path)) {
      refreshStarted();
      await refresh;
    }
    return fetchImpl(input, init);
  });

  await user.type(number, NUMBER);
  await user.selectOptions(client, counterparties[1]!.id);
  await user.type(vat, "20");
  await user.type(price, lower);
  await user.click(create);
  try {
    await waitFor(() => expect(price.getAttribute("aria-invalid")).toBe("true"));
    const words = /60 000,01.*65 000,02/;
    expect(document.getElementById(`${price.id}-error`)?.textContent?.replace(/\s+/g, " ")).toMatch(words);
    expect(document.getElementById(`${price.id}-hint`)?.textContent?.replace(/\s+/g, " ")).toMatch(words);
    expect(refreshStarted).toHaveBeenCalledTimes(1);
    expect(create.disabled).toBe(false);
    expect([number.value, price.value, vat.value, entity.value, client.value])
      .toEqual([NUMBER, lower, "20", entities[0]!.id, counterparties[1]!.id]);
    await user.click(create);
    expect(posts()).toEqual([expect.objectContaining({ price_net: lower })]);
  } finally {
    await act(async () => { finishRefresh(); });
  }

  expect(calls.filter(({ key }) => key === `GET ${path}`)).toHaveLength(2);
  expect(screen.getByRole("dialog").contains(price)).toBe(true);
  const cardBounds = refreshStatus === 200 ? /60 000,01.*65 000,02/ : /43 807,85.*51 615,04/;
  expect(document.querySelector("aside")?.textContent?.replace(/\s+/g, " ")).toMatch(cardBounds);
  await user.clear(price);
  await user.type(price, min);
  await user.click(create);
  expect(await screen.findByRole("heading", { name: order.id })).toBeTruthy();
  expect(posts()).toEqual([lower, min].map((price_net) => ({
    number: NUMBER, counterparty_id: counterparties[1]!.id, legal_entity_id: entities[0]!.id, vat_rate: "0.2", price_net,
  })));
});

test("the order dialog scrolls within the window height like the inquiry editor", async () => {
  await setup({ status: 201, body: order });
  const classes = Array.from(screen.getByRole("dialog").classList);
  expect(classes).toEqual(expect.arrayContaining(["max-h-[90dvh]", "overflow-y-auto"]));
});

test("a VAT percent with more than two places stays at the field without a send", async () => {
  const { user, number, price, vat, create, posts } = await setup({ status: 201, body: order });
  await user.type(number, NUMBER);
  await user.type(vat, "20,125");
  await user.type(price, lower);
  await user.click(create);
  expect(vat.getAttribute("aria-invalid")).toBe("true");
  expect(vat.value).toBe("20,125");
  expect(posts()).toEqual([]);
});
