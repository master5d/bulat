// @vitest-environment node
import { expect, test } from "vitest";

import rawFixture from "../test/fixtures/cutting-plan.json";
import { barRows, groupOf, kg, meters, percent, rub, stockText, variantOf } from "./format";
import type { Bar, CuttingState, GroupPlan, PlanData, SummaryRow } from "./types";

const NBSP = String.fromCharCode(0xa0);
const fixture: CuttingState = rawFixture as CuttingState;

function requirePlan(state: CuttingState): PlanData {
  if (state.plan === null) throw new Error("fixture has no plan");
  return state.plan.data;
}

test("kg formats mass with one decimal place and non-breaking thousands separator", () => {
  expect(kg("26123.52")).toBe(`26${NBSP}123,5`);
  expect(kg("0")).toBe("0,0");
  expect(kg("736.57")).toBe("736,6");
});

test("meters formats millimeters into meters with one decimal place", () => {
  expect(meters(359300)).toBe("359,3");
  expect(meters(35600)).toBe("35,6");
  expect(meters(0)).toBe("0,0");
  expect(meters(1_234_500)).toBe(`1${NBSP}234,5`);
});

test("percent formats percentage string with one decimal place", () => {
  expect(percent("18.0")).toBe(`18,0${NBSP}%`);
  expect(percent("0.8")).toBe(`0,8${NBSP}%`);
  expect(percent("0")).toBe(`0,0${NBSP}%`);
});

test("rub formats money with kopecks and returns null for null", () => {
  const formatted = rub("2319985.19");
  expect(formatted).toBe(`2${NBSP}319${NBSP}985,19${NBSP}₽`);
  expect(formatted?.endsWith(`985,19${NBSP}₽`)).toBe(true);
  expect(rub(null)).toBeNull();
});

test("barRows merges identical bars in first-appearance order and keeps different piece orders apart", () => {
  const a: Bar = {
    stock_mm: 12000,
    remnant_mm: 400,
    pieces: [
      { position: 1, length_mm: 6000, part: 0 },
      { position: 2, length_mm: 5600, part: 0 },
    ],
  };
  const b: Bar = {
    stock_mm: 12000,
    remnant_mm: 4547,
    pieces: [{ position: 3, length_mm: 7450, part: 0 }],
  };
  const reversedA: Bar = {
    stock_mm: 12000,
    remnant_mm: 400,
    pieces: [
      { position: 2, length_mm: 5600, part: 0 },
      { position: 1, length_mm: 6000, part: 0 },
    ],
  };

  expect(barRows([a, a, b, a])).toEqual([
    { count: 3, bar: a },
    { count: 1, bar: b },
  ]);
  expect(barRows([a, reversedA])).toEqual([
    { count: 1, bar: a },
    { count: 1, bar: reversedA },
  ]);
});

test("stockText formats fixture group and multiple stock lengths", () => {
  const data = requirePlan(fixture);
  const noSplice = variantOf(data, "no_splice");
  const firstGroup = noSplice.groups[0] as GroupPlan;
  expect(stockText(firstGroup)).toBe("4 × 12 м");
  expect(stockText({ ...firstGroup, bars_by_stock: { "12000": 30 } })).toBe("30 × 12 м");
  expect(stockText({ ...firstGroup, bars_by_stock: { "6000": 1, "12000": 14 } })).toBe("1 × 6 м, 14 × 12 м");
  expect(stockText({ ...firstGroup, bars_by_stock: { "11700": 2, "12000": 5 } })).toBe("2 × 11,7 м, 5 × 12 м");
});

test("variantOf and groupOf resolve rolled groups and return null for plate row", () => {
  const data = requirePlan(fixture);
  const noSplice = variantOf(data, "no_splice");
  const splice = variantOf(data, "splice");
  expect(noSplice.key).toBe("no_splice");
  expect(splice.key).toBe("splice");

  const rolledRow = fixture.summary[0] as SummaryRow;
  const plateRow = fixture.summary[2] as SummaryRow;
  expect(rolledRow.plate).toBe(false);
  expect(plateRow.plate).toBe(true);

  const rolledGroup = groupOf(noSplice, rolledRow);
  expect(rolledGroup).not.toBeNull();
  expect(rolledGroup?.group).toBe(rolledRow.group);
  expect(groupOf(noSplice, plateRow)).toBeNull();
});
