import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { setToken } from "../auth/session";
import { stubFetch } from "../test/fetch-stub";
import { REFRESH_EVERY_MS, useApi } from "./use-api";

// A read screen with { refresh: true } reads again on its own: when the window gets focus back, when the page becomes
// visible again and every few minutes while it stays open. The shown data stays until the new answer lands.

let value = 1;
let fail = false;

function routes() {
  return stubFetch({
    "GET /numbers": () => (fail ? { status: 500, body: { error: "bulat_error" } } : { status: 200, body: { value } }),
  });
}

beforeEach(() => {
  value = 1;
  fail = false;
  setToken("owner-token");
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("refresh: focus reads again and keeps the old data while it reads", async () => {
  const calls = routes();
  const { result } = renderHook(() => useApi<{ value: number }>("/numbers", { refresh: true }));
  await waitFor(() => expect(result.current.data).toEqual({ value: 1 }));
  value = 2;
  act(() => {
    window.dispatchEvent(new Event("focus"));
  });
  // No loading flash: the old answer is on screen during the silent read.
  expect(result.current.loading).toBe(false);
  expect(result.current.data).toEqual({ value: 1 });
  await waitFor(() => expect(result.current.data).toEqual({ value: 2 }));
  expect(calls.filter((call) => call.key === "GET /numbers")).toHaveLength(2);
});

test("refresh: a failed silent read keeps the shown data and shows no error", async () => {
  const calls = routes();
  const { result } = renderHook(() => useApi<{ value: number }>("/numbers", { refresh: true }));
  await waitFor(() => expect(result.current.data).toEqual({ value: 1 }));
  fail = true;
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await waitFor(() => expect(calls.filter((call) => call.key === "GET /numbers")).toHaveLength(2));
  expect(result.current.error).toBeNull();
  expect(result.current.data).toEqual({ value: 1 });
});

test("refresh: an open screen reads again every few minutes", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const calls = routes();
  const { result } = renderHook(() => useApi<{ value: number }>("/numbers", { refresh: true }));
  await waitFor(() => expect(result.current.data).toEqual({ value: 1 }));
  value = 3;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(REFRESH_EVERY_MS);
  });
  await waitFor(() => expect(result.current.data).toEqual({ value: 3 }));
  expect(calls.filter((call) => call.key === "GET /numbers").length).toBeGreaterThanOrEqual(2);
});

test("without refresh a read stays put: focus does not read again", async () => {
  const calls = routes();
  const { result } = renderHook(() => useApi<{ value: number }>("/numbers"));
  await waitFor(() => expect(result.current.data).toEqual({ value: 1 }));
  act(() => {
    window.dispatchEvent(new Event("focus"));
  });
  await Promise.resolve();
  expect(calls.filter((call) => call.key === "GET /numbers")).toHaveLength(1);
});
