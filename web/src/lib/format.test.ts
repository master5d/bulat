// @vitest-environment node
import { afterEach, expect, test } from "vitest";

import { formatDate, formatDateWithYear, formatDuration, formatHours, formatQuantity, formatRub } from "./format";

const NBSP = String.fromCharCode(0xa0);
const savedTz = process.env.TZ;

afterEach(() => {
  if (savedTz === undefined) delete process.env.TZ;
  else process.env.TZ = savedTz;
});

test("formatRub table with kopecks", () => {
  // ru-RU groups digits with U+00A0; the same space goes before the ruble sign.
  expect(formatRub(123456789n, { kopecks: true })).toBe(`1${NBSP}234${NBSP}567,89${NBSP}₽`);
  expect(formatRub(-1n, { kopecks: true })).toBe(`−0,01${NBSP}₽`);
  expect(formatRub(123456789n, { kopecks: false })).toBe(`1${NBSP}234${NBSP}568${NBSP}₽`);
});

test("date ignores browser timezone", () => {
  process.env.TZ = "America/Los_Angeles";
  expect(formatDate("2026-11-04")).toBe("4 ноября");
  expect(formatDateWithYear("2027-11-04")).toBe("4 ноября 2027 г.");
});

test("formatHours trims zeros", () => {
  expect(formatHours("7.50")).toBe("7,5 ч");
  expect(formatHours("8.00")).toBe("8 ч");
  expect(formatHours("0.25")).toBe("0,25 ч");
});

test("formatQuantity trims zeros", () => {
  expect(formatQuantity("1.500")).toBe("1,5");
  expect(formatQuantity("2.000")).toBe("2");
  expect(formatQuantity("10")).toBe("10");
  expect(formatQuantity("0.250")).toBe("0,25");
});

test("formatDuration h mm ss", () => {
  expect(formatDuration(3_909_000)).toBe("1:05:09");
});
