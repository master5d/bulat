import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { getToken, setToken } from "../auth/session";
import { stubFetch } from "../test/fetch-stub";
import {
  ApiError,
  apiFetch,
  apiRequest,
  COMPUTE_TIMEOUT_MS,
  errorText,
  REQUEST_TIMEOUT_MS,
  UPLOAD_TIMEOUT_MS,
  setUnauthorizedHandler,
} from "./client";

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  setUnauthorizedHandler(() => {});
  vi.unstubAllGlobals();
});

test("401 clears token and calls handler", async () => {
  setToken("stale");
  const handler = vi.fn();
  setUnauthorizedHandler(handler);
  stubFetch({ "GET /orders": { status: 401, body: { error: "auth_required" } } });
  const error = await apiFetch("/orders").catch((caught: unknown) => caught);
  expect(error).toBeInstanceOf(ApiError);
  expect((error as ApiError).status).toBe(401);
  expect(getToken()).toBeNull();
  expect(handler).toHaveBeenCalledTimes(1);
});

test("the authenticated client can return a Blob", async () => {
  setToken("demo-token");
  const bytes = Uint8Array.of(0x50, 0x4b, 0x03, 0x04, 0xff);
  const type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
    new Response(bytes, { headers: { "Content-Type": type } }),
  );
  vi.stubGlobal("fetch", fetchMock);

  const workbook = await apiFetch<Blob>("/inquiries/demo/metal-need.xlsx", { responseType: "blob" });

  expect(workbook.type).toBe(type);
  expect(new Uint8Array(await workbook.arrayBuffer())).toEqual(bytes);
  expect(fetchMock).toHaveBeenCalledOnce();
  expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/v1/inquiries/demo/metal-need.xlsx");
  expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get("Authorization")).toBe("Bearer demo-token");
});

test("a Blob request still parses a 401 and clears the session", async () => {
  setToken("expired-token");
  const handler = vi.fn();
  setUnauthorizedHandler(handler);
  stubFetch({ "GET /inquiries/demo/metal-need.xlsx": { status: 401, body: { error: "auth_required" } } });

  await expect(apiFetch<Blob>("/inquiries/demo/metal-need.xlsx", { responseType: "blob" })).rejects.toMatchObject({
    status: 401,
    code: "auth_required",
  });
  expect(getToken()).toBeNull();
  expect(handler).toHaveBeenCalledOnce();
});

test("error body parsed into ApiError", async () => {
  stubFetch({
    "GET /money/profit": { status: 403, body: { error: "role_forbidden" } },
    "GET /reports/morning": { status: 502, text: "<html><body>Bad Gateway</body></html>" },
  });
  const forbidden = await apiFetch("/money/profit").catch((caught: unknown) => caught);
  expect(forbidden).toBeInstanceOf(ApiError);
  expect((forbidden as ApiError).code).toBe("role_forbidden");
  const gateway = await apiFetch("/reports/morning").catch((caught: unknown) => caught);
  expect(gateway).toBeInstanceOf(ApiError);
  expect((gateway as ApiError).code).toBe("http_502");
});

test.each([
  { mode: "JSON", init: {}, status: 409, code: "http_409" },
  { mode: "Blob", init: { responseType: "blob" as const }, status: 0, code: "network_timeout" },
])("$mode request reports $code when reading a 409 body times out", async ({ init, status, code }) => {
  vi.useFakeTimers();
  try {
    const onResponse = vi.fn();
    vi.stubGlobal("fetch", async (_input: RequestInfo | URL, request?: RequestInit) => {
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          request?.signal?.addEventListener("abort", () => controller.error(request.signal?.reason), {
            once: true,
          });
        },
      });
      return new Response(body, { status: 409 });
    });

    const pending = apiRequest("/conflict", { ...init, onResponse }).catch((caught: unknown) => caught);
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS - 1);
    expect(onResponse).toHaveBeenCalledWith(expect.objectContaining({ status: 409, bodyUsed: true }));

    await vi.advanceTimersByTimeAsync(1);
    const error = await pending;
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status, code, detail: null });
  } finally {
    vi.useRealTimers();
  }
});

test("request times out as network_timeout", async () => {
  vi.useFakeTimers();
  const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
    new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), {
        once: true,
      });
    }),
  );
  vi.stubGlobal("fetch", fetchMock);

  const pending = apiRequest("/x").catch((caught: unknown) => caught);
  await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS);
  const error = await pending;
  expect(error).toBeInstanceOf(ApiError);
  expect((error as ApiError).status).toBe(0);
  expect((error as ApiError).code).toBe("network_timeout");
  expect(errorText(error as ApiError)).toBe("Сервер не ответил вовремя. Повторите.");

  const upload = new FormData();
  const uploadPending = apiRequest("/upload", { method: "POST", body: upload }).catch(
    (caught: unknown) => caught,
  );
  await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS);
  expect(fetchMock).toHaveBeenCalledTimes(2);
  await vi.advanceTimersByTimeAsync(UPLOAD_TIMEOUT_MS - REQUEST_TIMEOUT_MS);
  const uploadError = await uploadPending;
  expect(uploadError).toBeInstanceOf(ApiError);
  expect((uploadError as ApiError).code).toBe("network_timeout");
  vi.useRealTimers();
});

test("request with custom timeoutMs aborts before default timeout", async () => {
  expect(COMPUTE_TIMEOUT_MS).toBe(120_000);
  vi.useFakeTimers();
  const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
    new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), {
        once: true,
      });
    }),
  );
  vi.stubGlobal("fetch", fetchMock);

  let settled = false;
  const customPending = apiRequest("/compute", { method: "POST", timeoutMs: 50 })
    .catch((caught: unknown) => caught)
    .finally(() => {
      settled = true;
    });
  await vi.advanceTimersByTimeAsync(49);
  expect(settled).toBe(false);
  await vi.advanceTimersByTimeAsync(1);
  const customError = await customPending;
  expect(customError).toBeInstanceOf(ApiError);
  expect((customError as ApiError).status).toBe(0);
  expect((customError as ApiError).code).toBe("network_timeout");

  let defaultSettled = false;
  const defaultPending = apiRequest("/normal")
    .catch((caught: unknown) => caught)
    .finally(() => {
      defaultSettled = true;
    });
  await vi.advanceTimersByTimeAsync(50);
  expect(defaultSettled).toBe(false);
  await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS - 50);
  const defaultError = await defaultPending;
  expect(defaultError).toBeInstanceOf(ApiError);
  expect((defaultError as ApiError).code).toBe("network_timeout");
  vi.useRealTimers();
});

test("request honors an already aborted signal", async () => {
  const controller = new AbortController();
  controller.abort();
  const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
    if (!init?.signal?.aborted) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({}),
      } as Response);
    }
    return Promise.reject(new DOMException("aborted", "AbortError"));
  });
  vi.stubGlobal("fetch", fetchMock);

  const error = await apiRequest("/x", { signal: controller.signal }).catch(
    (caught: unknown) => caught,
  );

  expect(error).toBeInstanceOf(ApiError);
  expect((error as ApiError).status).toBe(0);
  expect((error as ApiError).code).toBe("network_error");
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(fetchMock.mock.calls[0]?.[1]?.signal?.aborted).toBe(true);
});
