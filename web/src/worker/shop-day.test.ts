import { describe, expect, it } from "vitest";

import { shopDay } from "./shop-day";

describe("shopDay", () => {
  it("shop day uses shop timezone", () => {
    expect(shopDay("Europe/Moscow", Date.parse("2026-11-04T21:30:00Z"))).toBe("2026-11-05");
    expect(shopDay("Europe/Moscow", Date.parse("2026-11-04T20:59:00Z"))).toBe("2026-11-04");
    expect(shopDay("America/Phoenix", Date.parse("2026-11-05T06:30:00Z"))).toBe("2026-11-04");
  });
});
