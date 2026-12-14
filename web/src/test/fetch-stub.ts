import { vi } from "vitest";

export type StubReply = { status: number; body?: unknown; text?: string };
export type StubRoutes = Record<string, StubReply | ((init: RequestInit | undefined) => StubReply)>;
export type StubCall = { key: string; init: RequestInit | undefined };

// Fetch stub keyed by "METHOD /path" (path without /api/v1 and without query); unknown route -> 404 not_found.
export function stubFetch(routes: StubRoutes): StubCall[] {
  const calls: StubCall[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      const path = url.pathname.replace(/^\/api\/v1/, "");
      const key = `${(init?.method ?? "GET").toUpperCase()} ${path}`;
      calls.push({ key, init });
      const route = routes[key];
      const reply: StubReply =
        route === undefined ? { status: 404, body: { error: "not_found" } } : typeof route === "function" ? route(init) : route;
      if (reply.status === 204) return new Response(null, { status: 204 });
      if (reply.text !== undefined) {
        return new Response(reply.text, { status: reply.status, headers: { "Content-Type": "text/html" } });
      }
      return new Response(JSON.stringify(reply.body ?? null), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}
