// @vitest-environment node
import { expect, test } from "vitest";

import { parseKopecks } from "./format";

test("parses -0.01", () => {
  expect(parseKopecks("-0.01")).toBe(-1n);
});

test("parses 1234567.89", () => {
  expect(parseKopecks("1234567.89")).toBe(123456789n);
});

test("parses 0", () => {
  expect(parseKopecks("0")).toBe(0n);
});

test("rejects 1.234", () => {
  expect(() => parseKopecks("1.234")).toThrow("money_scale");
  expect(parseKopecks("12.3400")).toBe(1234n);
});
