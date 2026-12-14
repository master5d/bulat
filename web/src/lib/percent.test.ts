// @vitest-environment node
import { expect, test } from "vitest";

import { percentShare, percentText, shiftPercent } from "./percent";

test.each([
  ["30", "0.3"],
  ["12,5", "0.125"],
  ["0,3", "0.003"],
  ["500", "5"],
  ["0", "0"],
  ["1 00", "1"],
  ["20.25", "0.2025"],
])("percent %s goes as the share %s, without Number", (typed, share) => {
  expect(percentShare(typed)).toEqual({ share });
});

test("more than two places of a percent is an error at the field", () => {
  expect(percentShare("12,345")).toEqual({ share: "12.345", error: "Введите не больше двух знаков после запятой." });
});

test("text that is not a plain decimal goes as typed: the server says at the field", () => {
  expect(percentShare("")).toEqual({ share: "" });
  expect(percentShare("abc")).toEqual({ share: "abc" });
  expect(percentShare("-1")).toEqual({ share: "-1" });
});

test("a share from the server is shown as a percent with a comma", () => {
  expect(percentText("0.1250")).toBe("12,5");
  expect(percentText("0.3000")).toBe("30");
  expect(percentText("0.0030")).toBe("0,3");
  expect(percentText("1.0000")).toBe("100");
  expect(percentText("0.0000")).toBe("0");
  expect(percentText("")).toBe("");
  expect(percentText("oops")).toBe("oops");
});

test("shift keeps the digits exact", () => {
  expect(shiftPercent("0.30000000000000004", 2)).toBe("30.000000000000004");
  expect(shiftPercent("30", -2)).toBe("0.3");
});
