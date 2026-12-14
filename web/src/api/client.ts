import { clearToken, getToken } from "../auth/session";
import { hasKey, t } from "../i18n/t";

const BASE = "/api/v1";
export const REQUEST_TIMEOUT_MS = 20_000;
export const UPLOAD_TIMEOUT_MS = 120_000;
export const COMPUTE_TIMEOUT_MS = 120_000;

export class ApiError extends Error {
  status: number;
  code: string;
  detail: unknown;

  constructor(status: number, code: string, detail: unknown) {
    super(code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

let onUnauthorized: () => void = () => {};

// The auth provider registers the session-expiry handler; a wrong current password is handled by its form.
export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn;
}

async function errorFrom(response: Response): Promise<ApiError> {
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return new ApiError(response.status, `http_${response.status}`, null);
  }
  if (body !== null && typeof body === "object" && typeof (body as { error?: unknown }).error === "string") {
    const { error, detail } = body as { error: string; detail?: unknown };
    return new ApiError(response.status, error, detail ?? null);
  }
  return new ApiError(response.status, `http_${response.status}`, null);
}

export type RequestAuth = { token: string | null; onUnauthorized: () => void };

export type ApiRequestInit = RequestInit & {
  json?: unknown;
  onResponse?: (response: Response) => void;
  responseType?: "blob";
  timeoutMs?: number;
};

export async function apiRequest<T>(
  path: string,
  init: ApiRequestInit = {},
  auth?: RequestAuth,
): Promise<T> {
  const { json, onResponse: onRes, headers: given, responseType, timeoutMs: customTimeoutMs, ...rest } = init;
  const headers = new Headers(given);
  if (auth && auth.token !== null) {
    headers.set("Authorization", `Bearer ${auth.token}`);
  }
  let body = rest.body;
  if (json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }
  let response: Response;
  const controller = new AbortController();
  const timeoutMs = customTimeoutMs ?? (body instanceof FormData ? UPLOAD_TIMEOUT_MS : REQUEST_TIMEOUT_MS);
  let timedOut = false;
  const timeout = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const forwardAbort = () => controller.abort();
  rest.signal?.addEventListener("abort", forwardAbort, { once: true });
  if (rest.signal?.aborted) controller.abort();
  try {
    response = await fetch(`${BASE}${path}`, { ...rest, headers, body, signal: controller.signal });
    onRes?.(response);
    if (!response.ok) {
      const error = await errorFrom(response);
      const wrongCurrentPassword = path === "/auth/password"
        && rest.method?.toUpperCase() === "PUT"
        && error.code === "invalid_credentials";
      if (response.status === 401 && !wrongCurrentPassword) {
        auth?.onUnauthorized();
      }
      if (responseType === "blob") controller.signal.throwIfAborted();
      throw error;
    }
    if (responseType === "blob") return (await response.blob()) as T;
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(0, timedOut ? "network_timeout" : "network_error", null);
  } finally {
    window.clearTimeout(timeout);
    rest.signal?.removeEventListener("abort", forwardAbort);
  }
}

export async function apiFetch<T>(path: string, init: ApiRequestInit = {}): Promise<T> {
  return apiRequest<T>(path, init, {
    token: getToken(),
    onUnauthorized: () => {
      clearToken();
      onUnauthorized();
    },
  });
}

// Error words by code; an unknown code gets the generic text that still names the code.
export function errorText(error: ApiError): string {
  const key = `errors.${error.code}`;
  return hasKey(key) ? t(key) : t("errors.unknown", { code: error.code });
}
