// @vitest-environment node
import { expect, test } from "vitest";

import { t, tp } from "./t";

test("plural one few many", () => {
  expect(tp("orders.count", 1)).toBe("1 заказ");
  expect(tp("orders.count", 2)).toBe("2 заказа");
  expect(tp("orders.count", 5)).toBe("5 заказов");
  expect(tp("orders.count", 21)).toBe("21 заказ");
});

test("plural other for fractions", () => {
  expect(tp("orders.count", 1.5)).toBe(t("orders.count_other", { count: 1.5 }));
});

test("t substitutes params", () => {
  expect(t("errors.unknown", { code: "x_y" })).toContain("x_y");
});

test("missing param left visible", () => {
  expect(t("errors.unknown")).toContain("{code}");
});
