import { getDefaultNormalizer, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import operations from "../test/fixtures/inquiry-operations.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import { factor, fork, share } from "./format";
import { PricePanel } from "./price-panel";
import type { InquiryCard } from "./types";

const card = tonnage as InquiryCard;
const exactText = { normalizer: getDefaultNormalizer({ collapseWhitespace: false }) };
const provenanceSegment = '[aria-hidden="true"] > span[data-origin]';
const metalWarning = "без металла по тоннажу";
const totalWarning = "цена без металла позиций по тоннажу";

function renderPrice(data: InquiryCard = card) {
  render(<MemoryRouter><PricePanel card={data} canEdit={false} onChanged={vi.fn()} /></MemoryRouter>);
}

function valueOf(label: string) {
  const term = screen.getByText(label, { selector: "dt" });
  const value = term.nextElementSibling;
  expect(value?.tagName).toBe("DD");
  return value as HTMLElement;
}

test("price panel displays the exact range, factors, server totals, and max provenance", () => {
  renderPrice();

  const { quote, inquiry } = card;
  const total = fork(quote.total_min, quote.total_max);
  expect(screen.getByText("без НДС").parentElement?.textContent).toContain(total);
  expect(valueOf("Загрузка и сезонность").textContent).toBe(factor(inquiry.load_factor));
  expect(valueOf("Срочность").textContent).toBe(factor(inquiry.urgency_factor));
  expect(valueOf("Работа до коэффициентов").textContent).toBe(fork(quote.work_base_min, quote.work_base_max));
  expect(valueOf("Работа после коэффициентов").textContent).toBe(fork(quote.work_min, quote.work_max));
  expect(valueOf("Металл").textContent).toBe(fork(quote.metal_total, quote.metal_total));
  expect(valueOf("Цена без НДС").textContent).toBe(total);
  const other = within(valueOf("Прочие строки"));
  for (const line of quote.other) expect(other.getByText(fork(line.amount_min, line.amount_max), exactText)).not.toBeNull();

  expect(screen.getByRole("heading", { name: /Откуда цифра.*по верхней границе/ })).not.toBeNull();
  expect(document.querySelector(provenanceSegment)).not.toBeNull();
  const legend = screen.getByText(t("inquiry.origin.reference")).closest("li")!;
  expect(legend.textContent).toContain(`${share(quote.provenance_max.reference, quote.provenance_max)}\u00a0%`);
  expect(screen.queryByText(t("inquiry.origin.program"))).toBeNull();
});

test.each(["1000.50", "0.00", null])("shows the manual metal line for %s", (amount) => {
  const body = structuredClone(card);
  body.inquiry.metal_mode = "shop";
  body.metal = { ...body.metal, mode: "shop", parts: 0, plan: null, need: [], need_total_t: null, manual_amount: amount };
  body.positions = body.positions.map((position) => position.method === "tonnage"
    ? { ...position, mass_source: "manual", mass_t: "1.000", marks: [] } : position);
  const lineAmount = amount ?? "0.00";
  body.quote.metal = [{
    label: "metal_manual", origin: "manual", base_min: lineAmount, base_max: lineAmount,
    amount_min: lineAmount, amount_max: lineAmount, factored: false, missing: amount === null ? "no_manual_metal" : null,
  }];
  body.quote.complete = amount !== null;
  body.quote.metal_total = lineAmount;
  renderPrice(body);

  const manual = valueOf("Металл суммой");
  expect(within(manual.previousElementSibling as HTMLElement).getByText("вручную")).not.toBeNull();
  expect(screen.queryByText(metalWarning)).toBeNull();
  expect(screen.queryByText(totalWarning)).toBeNull();
  if (amount === null) {
    expect(manual.textContent).toBe("Сумма металла не задана");
    expect(valueOf("Металл").textContent).toBe("—");
    expect(valueOf("Цена без НДС").textContent).toBe("—");
    expect(screen.getByText(t("inquiry.list.incomplete"))).not.toBeNull();
    expect(screen.queryByText("без НДС", { selector: "span" })).toBeNull();
  } else {
    expect(manual.textContent).toBe(fork(amount, amount));
    expect(valueOf("Металл").textContent).toBe(fork(lineAmount, lineAmount));
    expect(screen.getByText("без НДС").parentElement?.textContent).toContain(fork(body.quote.total_min, body.quote.total_max));
  }
});

test.each(["operations", "customer"])("does not qualify the price for %s without parts", (scenario) => {
  const body = scenario === "operations" ? operations as InquiryCard : {
    ...card,
    metal: { ...card.metal, parts: 0, plan: null, need: [], need_total_t: null },
    quote: { ...card.quote, metal: [] },
  };
  renderPrice(body);

  expect(valueOf("Металл").textContent).toBe(fork(body.quote.metal_total, body.quote.metal_total));
  expect(screen.queryByText(metalWarning)).toBeNull();
  expect(screen.queryByText(totalWarning)).toBeNull();
});

test.each(["position", "work", "metal"] as const)("an incomplete %s hides the affected subtotals and price range", (source) => {
  const body = structuredClone(card);
  const { quote } = body;
  quote.complete = false;
  if (source === "position") quote.positions[0]!.lines[0]!.missing = "no_tariff";
  if (source === "work") quote.work[0]!.missing = "no_tariff";
  if (source === "metal") quote.metal[0]!.missing = "metal_not_computed";
  renderPrice(body);

  const badge = screen.getByText(t("inquiry.list.incomplete")).parentElement!;
  expect(badge.querySelector(".lucide-triangle-alert")).not.toBeNull();
  expect(screen.queryByRole("heading", { name: /Откуда цифра/ })).toBeNull();
  expect(document.querySelector(provenanceSegment)).toBeNull();
  expect(screen.queryByText(t("inquiry.origin.reference"))).toBeNull();
  expect(screen.queryByText(fork(quote.total_min, quote.total_max), exactText)).toBeNull();
  expect(valueOf("Цена без НДС").textContent).toBe("—");
  expect(valueOf("Работа до коэффициентов").textContent).toBe(source === "metal"
    ? fork(quote.work_base_min, quote.work_base_max) : "—");
  expect(valueOf("Работа после коэффициентов").textContent).toBe(source === "metal"
    ? fork(quote.work_min, quote.work_max) : "—");
  expect(valueOf("Металл").textContent).toBe(source === "metal" ? "—" : fork(quote.metal_total, quote.metal_total));
  const other = within(valueOf("Прочие строки"));
  for (const line of quote.other) expect(other.getByText(fork(line.amount_min, line.amount_max), exactText)).not.toBeNull();
});

test("the return note is printed in full with the submission actor and time", () => {
  const note = "Проверьте массу каждой марки.\nУточните, входит ли крепёж в заявку, и приложите расчёт по второй позиции.";
  renderPrice({ ...card, status: "draft", review: { ...card.review, review_note: note } });

  const submitted = valueOf("Отправил на проверку");
  expect(submitted.textContent).toContain("test");
  expect(submitted.querySelector("time")?.dateTime).toBe(tonnage.review.submitted_at);
  expect(submitted.querySelector("time")?.textContent).toMatch(/24.*2026.*15:34/);
  expect(valueOf("Замечание при возврате").textContent).toBe(note);
});

test("confirmation shows its actor and time, changed references, and the resulting order link", () => {
  const orderId = "00000000-0000-4000-8000-000000001500";
  const confirmedAt = "2026-11-26T12:30:00+00:00";
  renderPrice({
    ...card,
    status: "confirmed",
    review: { ...card.review, confirmed_by: "human:demo-technologist", confirmed_at: confirmedAt },
    references_changed: true,
    inquiry: { ...card.inquiry, status: "confirmed", outcome: "order", order_id: orderId },
  });

  const confirmed = valueOf("Подтвердил");
  expect(confirmed.textContent).toContain("demo-technologist");
  expect(confirmed.querySelector("time")?.dateTime).toBe(confirmedAt);
  expect(confirmed.querySelector("time")?.textContent).toMatch(/26.*2026.*12:30/);
  expect(screen.getByText("справочник изменился после подтверждения")).not.toBeNull();
  expect(within(valueOf("Исход")).getByText(t("inquiry.status.order"))).not.toBeNull();
  expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe(`/orders/${orderId}`);
  expect(screen.queryByRole("textbox")).toBeNull();
});

test("a declined inquiry shows the outcome and reason", () => {
  const reason = "Клиент перенёс изготовление на следующий сезон.";
  renderPrice({ ...card, inquiry: { ...card.inquiry, outcome: "client_declined", outcome_reason: reason } });

  const outcome = within(valueOf("Исход"));
  expect(outcome.getByText(t("inquiry.status.client_declined"))).not.toBeNull();
  expect(outcome.getByText(reason)).not.toBeNull();
  expect(outcome.queryByRole("link")).toBeNull();
});
