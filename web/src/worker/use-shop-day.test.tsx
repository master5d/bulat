import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useShopDay } from "./use-shop-day";

describe("useShopDay", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("useShopDay changes day only on checks", () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date("2026-11-04T20:59:00Z"));
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });

    const { result, rerender, unmount } = renderHook(({ timezone }) => useShopDay(timezone), {
      initialProps: { timezone: null as string | null },
    });
    expect(result.current).toBe("");

    rerender({ timezone: "Europe/Moscow" });
    expect(result.current).toBe("2026-11-04");

    vi.setSystemTime(new Date("2026-11-04T21:01:00Z"));
    rerender({ timezone: "Europe/Moscow" });
    expect(result.current).toBe("2026-11-04");

    act(() => vi.advanceTimersByTime(60_000));
    expect(result.current).toBe("2026-11-05");

    vi.setSystemTime(new Date("2026-11-05T21:01:00Z"));
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(result.current).toBe("2026-11-06");

    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});
