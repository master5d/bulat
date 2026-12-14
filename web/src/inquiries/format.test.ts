// @vitest-environment node
import { expect, test } from "vitest";

import { ru, type MessageKey } from "../i18n/ru";
import operationsFixture from "../test/fixtures/inquiry-operations.json";
import tonnageFixture from "../test/fixtures/inquiry-tonnage.json";
import { actorLogin, editable, factor, fork, minutes, share, statusOf, tonnes } from "./format";
import type { InquiryCard } from "./types";

const tonnageCard: InquiryCard = tonnageFixture as InquiryCard;
const operationsCard: InquiryCard = operationsFixture as InquiryCard;

test("fork shows both bounds with kopecks, or one amount for equal bounds", () => {
  const low = "650\u00a0460,11\u00a0₽";
  const high = "767\u00a0473,46\u00a0₽";
  const range = fork("650460.11", "767473.46");
  expect(range).toContain(low);
  expect(range).toContain(high);
  expect(range).toContain("…");
  expect(fork("12000.58", "12000.58")).toBe("12\u00a0000,58\u00a0₽");
});

test("mass, minutes and factors use their display precision", () => {
  expect(tonnes("13.485")).toBe("13,485");
  expect(tonnes("0")).toBe("0,000");
  expect(minutes("12.5")).toBe("12,50");
  expect(factor(tonnageCard.inquiry.load_factor)).toBe("1,04");
  expect(factor("1.0050")).toBe("1,01");
});

test.each([
  { name: "tonnes", format: tonnes, input: "1E+2", expected: "100,000" },
  { name: "minutes", format: minutes, input: "1E+2", expected: "100,00" },
  { name: "tonnes", format: tonnes, input: "1.5E-1", expected: "0,150" },
  {
    name: "tonnes", format: tonnes, input: "9.007199254740993123E+15",
    expected: "9\u00a0007\u00a0199\u00a0254\u00a0740\u00a0993,123",
  },
  { name: "factor", format: factor, input: "1005e-3", expected: "1,01" },
])("$name formats $input as $expected", ({ format, input, expected }) => {
  expect(format(input)).toBe(expected);
});

test("fork reads exponential amounts as exact kopecks", () => {
  expect(fork("1E+3", "1E+3")).toBe("1\u00a0000,00\u00a0₽");
  expect(fork("9.00719925474099301E+15", "9007199254740993.01")).toBe(
    "9\u00a0007\u00a0199\u00a0254\u00a0740\u00a0993,01\u00a0₽",
  );
});

test("share is the percentage of all origins with one decimal place", () => {
  expect(share("2835.00", {
    reference: "3595.60", program: "2997.00", expert: "2572.98", manual: "2835.00",
  })).toBe("23,6");
  const zero = { reference: "0.00", program: "0.00", expert: "0.00", manual: "0.00" };
  expect(share("0.00", zero)).toBe("0,0");
  expect(share("1.00", { ...zero, reference: "1.00", program: "31.00" })).toBe("3,1");
});

test("share reads exponential amounts in the part and the breakdown", () => {
  expect(share("2.835E+3", {
    reference: "359560E-2", program: "2997.00", expert: "2572.98", manual: "2.835E+3",
  })).toBe("23,6");
});

type StatusCase = [
  Parameters<typeof statusOf>[0], ReturnType<typeof statusOf>["tone"], MessageKey, "clock" | null,
];
const statuses: StatusCase[] = [
  [{ status: "draft", outcome: null, review_note: null }, "neutral", "inquiry.status.draft", null],
  [{ status: "draft", outcome: null, review_note: "check mass" }, "warning", "inquiry.status.returned", null],
  [{ status: "review", outcome: null, review_note: null }, "neutral", "inquiry.status.review", "clock"],
  [{ status: "confirmed", outcome: null, review_note: null }, "good", "inquiry.status.confirmed", null],
  [{ status: "confirmed", outcome: "order", review_note: null }, "good", "inquiry.status.order", null],
  [{ status: "review", outcome: "client_declined", review_note: null }, "neutral", "inquiry.status.client_declined", null],
  [{ status: "draft", outcome: "shop_declined", review_note: "check mass" }, "neutral", "inquiry.status.shop_declined", null],
];

test.each(statuses)("status of %j", (row, tone, key, icon) => {
  expect(statusOf(row)).toEqual({ tone, key, icon });
  expect(ru[key]).toBeTruthy();
});

test("draft and review are editable until there is an outcome", () => {
  expect(editable(operationsCard)).toBe(true);
  expect(editable(tonnageCard)).toBe(true);

  const confirmed: InquiryCard = {
    ...tonnageCard, status: "confirmed", inquiry: { ...tonnageCard.inquiry, status: "confirmed" },
  };
  expect(editable(confirmed)).toBe(false);
  for (const outcome of ["order", "client_declined", "shop_declined"] as const) {
    expect(editable({ ...tonnageCard, inquiry: { ...tonnageCard.inquiry, outcome } })).toBe(false);
  }
});

test("only a human actor with a login has a display login", () => {
  expect(actorLogin("human:ivan")).toBe("ivan");
  expect(actorLogin("human:")).toBeNull();
  expect(actorLogin("system:demo-inquiries")).toBeNull();
  expect(actorLogin("agent:demo")).toBeNull();
  expect(actorLogin(null)).toBeNull();
});
