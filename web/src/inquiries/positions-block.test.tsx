import { getDefaultNormalizer, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import operations from "../test/fixtures/inquiry-operations.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import { fork, minutes, tonnes } from "./format";
import { PositionsBlock } from "./positions-block";
import type { InquiryCard, Origin, QuoteLine } from "./types";

const tonnageCard = tonnage as InquiryCard;
const operationsCard = operations as InquiryCard;
const exactText = { normalizer: getDefaultNormalizer({ collapseWhitespace: false }) };

function renderPositions(card: InquiryCard) {
  render(<PositionsBlock card={card} canEdit={false} onChanged={vi.fn()} />);
}

test("element facts omit unavailable piece counts", () => {
  const card = structuredClone(tonnageCard);
  card.position_facts![0]!.pieces = null;
  card.position_facts![0]!.pieces_per_t = null;
  renderPositions(card);
  const section = screen.getByRole("heading", { name: `1. ${tonnage.positions[0]!.title}` }).closest("section")!;
  expect(within(section).getByText(/Марок:/)).toBeTruthy();
  expect(within(section).queryByText(/Деталей:/)).toBeNull();
  expect(within(section).queryByText(/Деталей на тонну:/)).toBeNull();
});

function expectOrigin(row: HTMLElement, origin: Origin) {
  const badge = within(row).getByText(t(`inquiry.origin.${origin}`)).parentElement!;
  expect(badge.dataset.origin).toBe(origin);
  const icon = badge.querySelector("svg");
  expect(icon).not.toBeNull();
  expect(icon?.classList.contains(`lucide-${{
    reference: "book-open", program: "cpu", expert: "brain-circuit", manual: "pencil",
  }[origin]}`)).toBe(true);
}

function expectLine(row: HTMLElement, line: QuoteLine) {
  expectOrigin(row, line.origin);
  expect(within(row).getByRole("cell", { name: fork(line.amount_min, line.amount_max) })).not.toBeNull();
}

test("tonnage positions use their own amounts, class tariffs, mass and class facts", () => {
  renderPositions(tonnageCard);

  for (const [index, input] of tonnage.positions.entries()) {
    const position = tonnageCard.quote.positions[index]!;
    const table = screen.getByRole("table", { name: `${position.index}. ${input.title}` });
    const line = position.lines[0]!;
    const total = within(table).getByRole("row", { name: /Итог позиции/ });
    expect(within(total).getByRole("cell", { name: fork(position.total_min, position.total_max) })).not.toBeNull();
    expect(within(total).queryByText(/до коэффициентов/)).toBeNull();
    expectLine(within(table).getByRole("row", { name: /По тоннажу/ }), line);
    expect(screen.getByText(`${tonnes(tonnage.position_facts[index]!.mass_t)} т`)).not.toBeNull();
  }

  const { class_name, alt_class_name, product_type, marks } = tonnage.positions[0]!;
  const tariffs = tonnageCard.references.tariffs[product_type]!;
  expect(screen.getAllByText(`${class_name} — ${fork(tariffs[class_name]!, tariffs[class_name]!)}/т`, exactText)[0]).not.toBeNull();
  expect(screen.getByText(`Второй класс: ${alt_class_name} — ${fork(tariffs[alt_class_name!]!, tariffs[alt_class_name!]!)}/т`, exactText)).not.toBeNull();
  expect(screen.getByText(`По маркам: ${marks.join(", ")}`)).not.toBeNull();
  const facts = tonnage.position_facts[0]!;
  const heading = screen.getByRole("heading", { name: `1. ${tonnage.positions[0]!.title}` });
  const position = within(heading.closest("section")!);
  expect(position.getByText("Признаки для выбора класса")).not.toBeNull();
  expect(position.getByText(`Марок: ${facts.marks}`)).not.toBeNull();
  expect(position.getByText(`Деталей: ${facts.pieces}`)).not.toBeNull();
  expect(position.getByText(`Деталей на тонну: ${facts.pieces_per_t.replace(".", ",")}`)).not.toBeNull();
  expect(position.getByText(`Масса марки: ${tonnes(facts.mark_mass_min_t)} … ${tonnes(facts.mark_mass_max_t)} т`)).not.toBeNull();

  const extra = screen.getByRole("table", { name: "Работа и прочие строки заявки" });
  const splice = within(extra).getByRole("row", { name: /Стыки.*под коэффициентами/ });
  expectLine(splice, tonnageCard.quote.work[0]!);
  for (const [index, line] of tonnageCard.quote.other.entries()) {
    const note = tonnage.other_lines[index]!.note;
    expectLine(within(extra).getByText(note).closest("tr")!, line);
  }
});

test("operations show six priced rows, four origins across the tables, and three tirages", () => {
  renderPositions(operationsCard);

  const input = operations.positions[0]!;
  const cut = input.lines[0]!;
  const bend = input.lines[1]!;
  const refs = operationsCard.references.operations;
  const position = operationsCard.quote.positions[0]!;
  const table = screen.getByRole("table", { name: `1. ${input.title}` });
  const total = within(table).getByRole("row", { name: /Итог позиции/ });
  expect(within(total).getByRole("cell", { name: fork(position.total_min, position.total_max) })).not.toBeNull();
  expect(within(total).queryByText(/до коэффициентов/)).toBeNull();
  const labels = [
    `Время по программе · по загрузкам · ${minutes(cut.program_minutes)} мин на партию`,
    `Загрузки · ${cut.loads} × ${minutes(refs[cut.operation_id]!.default_minutes)} мин на загрузку`,
    `Время по программе · по штукам · ${minutes(bend.program_minutes)} мин на штуку`,
    `Норма на деталь · по штукам · ${minutes(refs[bend.operation_id]!.default_minutes)} мин на штуку`,
    `Наладка · ${minutes(bend.setup_minutes)} мин на партию, разово`,
    "Оснастка · разово на партию",
  ];
  expect(within(table).getAllByRole("row")).toHaveLength(8);
  for (const [index, label] of labels.entries()) {
    expectLine(within(table).getByText(label).closest("tr")!, position.lines[index]!);
  }
  expectLine(screen.getByText(operations.other_lines[0]!.note).closest("tr")!, operationsCard.quote.other[0]!);

  const comparison = screen.getByRole("table", { name: "Тиражи для сравнения" });
  expect(within(comparison).getAllByRole("row")).toHaveLength(4);
  const calculated = within(comparison).getByRole("row", { name: new RegExp(`${input.quantity} шт. — в расчёте`) });
  expect(within(calculated).getByText(`${input.quantity} шт. — в расчёте`).tagName).toBe("STRONG");
  expect(within(calculated).getByText(fork(position.total_min, position.total_max), exactText)).not.toBeNull();
  for (const { quantity, batch, per_piece } of position.comparisons) {
    const row = within(comparison).getByRole("row", { name: new RegExp(`${quantity} шт. — оценка`) });
    expect(within(row).getByText(fork(batch, batch), exactText)).not.toBeNull();
    expect(within(row).getByText(fork(per_piece, per_piece), exactText)).not.toBeNull();
  }
});

test.each([undefined, null])("tonnage renders without facts (%s)", (facts) => {
  const { position_facts: _, ...legacy } = tonnageCard;
  renderPositions(facts === undefined ? legacy : { ...legacy, position_facts: facts });

  expect(screen.getByRole("heading", { name: `1. ${tonnage.positions[0]!.title}` })).not.toBeNull();
  expect(screen.queryByText("Признаки для выбора класса")).toBeNull();
  expect(screen.getByRole("row", { name: /Стыки/ })).not.toBeNull();
});

test("an operation without a rate hides every run price", () => {
  const card = structuredClone(operationsCard);
  const quote = card.quote.positions[0]!;
  quote.lines[0]!.missing = "no_rate";
  quote.lines[0]!.amount_min = quote.lines[0]!.amount_max = "0.00";
  quote.total_min = quote.total_max = "0.00";
  card.quote.complete = false;
  renderPositions(card);

  const table = screen.getByRole("table", { name: t("inquiry.card.runs") });
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows).toHaveLength(3);
  for (const row of rows) {
    const warning = within(row).getByText(t("inquiry.card.position_incomplete"));
    expect(warning.parentElement?.querySelector(".lucide-triangle-alert")).not.toBeNull();
    expect(row.textContent).not.toMatch(/0,00|₽/);
  }
  expect(screen.getByText(t("inquiry.missing.no_rate"))).not.toBeNull();
});

test("manual mass has its own origin and a missing tariff is shown in place of the line amount", () => {
  const card = structuredClone(tonnageCard);
  const position = card.positions[0]!;
  if (position.method !== "tonnage") throw new Error("expected_tonnage_fixture");
  card.positions[0] = { ...position, mass_t: "0.625", mass_source: "manual", marks: [] };
  delete card.position_facts;
  const priced = card.quote.positions[0]!;
  const line = priced.lines[0]!;
  Object.assign(line, { missing: "no_tariff", amount_min: "0.00", amount_max: "0.00" });
  priced.total_min = priced.total_max = "0.00";
  card.quote.complete = false;
  renderPositions(card);

  const heading = screen.getByRole("heading", { name: `1. ${position.title}` });
  const section = heading.closest("section")!;
  expect(within(section).getByText("0,625 т")).not.toBeNull();
  expectOrigin(section, "manual");
  const row = within(section).getByText(t("inquiry.missing.no_tariff")).closest("tr")!;
  expect(within(row).queryByText(fork(line.amount_min, line.amount_max), exactText)).toBeNull();
  const total = within(section).getByRole("row", { name: /Итог позиции/ });
  expect(within(total).queryByText(/0,00/)).toBeNull();
  expect(within(total).getByText("неполный").parentElement?.querySelector(".lucide-triangle-alert")).not.toBeNull();
});
