import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { AuthProvider, useAuth } from "../auth/auth-context";
import { ApiError } from "../api/client";
import { stubFetch } from "../test/fetch-stub";
import { resetShopTimezone, useShopTimezone } from "./shop-timezone";

afterEach(() => { vi.unstubAllGlobals(); });

test("sequential mounts share the timezone until reset", async () => {
  const calls = stubFetch({ "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } } });
  const first = renderHook(() => useShopTimezone(true));
  expect(first.result.current.loading).toBe(true);
  await waitFor(() => expect(first.result.current.timezone).toBe("Europe/Moscow"));
  expect(first.result.current.loading).toBe(false);
  first.unmount();

  const second = renderHook(() => useShopTimezone(true));
  expect(second.result.current.timezone).toBe("Europe/Moscow");
  expect(second.result.current.loading).toBe(false);
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop"]);
  second.unmount();

  resetShopTimezone();
  const third = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(third.result.current.timezone).toBe("Europe/Moscow"));
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop", "GET /shop"]);
});

test("a 500 error is returned but not cached for the next mount", async () => {
  let failed = true;
  const calls = stubFetch({ "GET /shop": () => failed
    ? { status: 500, body: { error: "unexpected_error" } }
    : { status: 200, body: { timezone: "Asia/Yekaterinburg" } } });
  const first = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(first.result.current.error).toBeInstanceOf(ApiError));
  expect(first.result.current.error?.status).toBe(500);
  expect(first.result.current.timezone).toBeNull();
  expect(first.result.current.loading).toBe(false);
  first.unmount();

  failed = false;
  const second = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(second.result.current.timezone).toBe("Asia/Yekaterinburg"));
  expect(second.result.current.error).toBeNull();
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop", "GET /shop"]);
});

test("disabled hooks send no request, including reload, and can be enabled later", async () => {
  const calls = stubFetch({ "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } } });
  const snapshots: { timezone: string | null; loading: boolean; error: ApiError | null }[] = [];
  const hook = renderHook(({ enabled }) => {
    const { timezone, loading, error, reload } = useShopTimezone(enabled);
    snapshots.push({ timezone, loading, error });
    return { timezone, loading, error, reload };
  }, { initialProps: { enabled: false } });
  expect(hook.result.current).toMatchObject({ timezone: null, loading: false, error: null });
  act(() => hook.result.current.reload());
  expect(calls).toEqual([]);
  const firstEnabledRender = snapshots.length;
  hook.rerender({ enabled: true });
  expect(snapshots[firstEnabledRender]).toEqual({ timezone: null, loading: true, error: null });
  await waitFor(() => expect(hook.result.current.timezone).toBe("Europe/Moscow"));
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop"]);
});

test("a warm cache answers the first enabled render without a loading or empty frame", async () => {
  const calls = stubFetch({ "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } } });
  const warm = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(warm.result.current.timezone).toBe("Europe/Moscow"));
  warm.unmount();
  const snapshots: { timezone: string | null; loading: boolean }[] = [];
  const hook = renderHook(({ enabled }) => {
    const { timezone, loading } = useShopTimezone(enabled);
    snapshots.push({ timezone, loading });
    return { timezone, loading };
  }, { initialProps: { enabled: false } });
  const firstEnabledRender = snapshots.length;
  hook.rerender({ enabled: true });
  expect(snapshots[firstEnabledRender]).toEqual({ timezone: "Europe/Moscow", loading: false });
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop"]);
});

test("parallel hooks share the pending request even if the first unmounts", async () => {
  let respond!: (response: Response) => void;
  const fetch = vi.fn((_input: RequestInfo | URL, _init?: RequestInit) => new Promise<Response>((resolve) => { respond = resolve; }));
  vi.stubGlobal("fetch", fetch);
  const first = renderHook(() => useShopTimezone(true));
  const second = renderHook(() => useShopTimezone(true));
  expect(first.result.current.loading).toBe(true);
  expect(second.result.current.loading).toBe(true);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0]?.[0]).toBe("/api/v1/shop");
  first.unmount();
  await act(async () => { respond(Response.json({ timezone: "Europe/Moscow" })); });
  expect(second.result.current).toMatchObject({ timezone: "Europe/Moscow", loading: false, error: null });
});

test("reload reads a new timezone even after a cached success", async () => {
  let timezone = "Europe/Moscow";
  const calls = stubFetch({ "GET /shop": () => ({ status: 200, body: { timezone } }) });
  const hook = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(hook.result.current.timezone).toBe(timezone));
  timezone = "Asia/Yekaterinburg";
  act(() => hook.result.current.reload());
  expect(hook.result.current.loading).toBe(true);
  await waitFor(() => expect(hook.result.current.timezone).toBe(timezone));
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop", "GET /shop"]);
});

test("a request completed after reset cannot overwrite the new cached timezone", async () => {
  const replies: ((response: Response) => void)[] = [];
  const fetch = vi.fn(() => new Promise<Response>((resolve) => { replies.push(resolve); }));
  vi.stubGlobal("fetch", fetch);
  const old = renderHook(() => useShopTimezone(true));
  old.unmount();
  resetShopTimezone();
  const fresh = renderHook(() => useShopTimezone(true));
  expect(fetch).toHaveBeenCalledTimes(2);
  await act(async () => { replies[1]!(Response.json({ timezone: "Asia/Yekaterinburg" })); });
  expect(fresh.result.current.timezone).toBe("Asia/Yekaterinburg");
  await act(async () => { replies[0]!(Response.json({ timezone: "Europe/Moscow" })); });
  fresh.unmount();
  const next = renderHook(() => useShopTimezone(true));
  expect(next.result.current.timezone).toBe("Asia/Yekaterinburg");
  expect(fetch).toHaveBeenCalledTimes(2);
});

test.each([204, 500])("logout resets the timezone after the request (status %s)", async (status) => {
  sessionStorage.clear();
  let timezone = "Europe/Moscow";
  const calls = stubFetch({
    "GET /shop": () => ({ status: 200, body: { timezone } }),
    "POST /auth/logout": { status, body: { error: "unexpected_error" } },
  });
  const first = renderHook(() => ({ shop: useShopTimezone(true), auth: useAuth() }), { wrapper: AuthProvider });
  await waitFor(() => expect(first.result.current.shop.timezone).toBe(timezone));
  await act(async () => { await first.result.current.auth.logout(); });
  first.unmount();
  timezone = "Asia/Yekaterinburg";
  const next = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(next.result.current.timezone).toBe(timezone));
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop", "POST /auth/logout", "GET /shop"]);
});
