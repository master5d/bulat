import { act, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import * as ReactDOM from "react-dom/client";
import { afterEach, beforeAll, expect, test, vi } from "vitest";

import { clearToken, setToken } from "../auth/session";
import { stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";

vi.mock("react-dom/client", { spy: true });

let application: ReactNode;
beforeAll(async () => {
  const container = document.createElement("div");
  container.id = "root";
  document.body.append(container);
  vi.mocked(ReactDOM.createRoot).mockReturnValueOnce({
    render(node) { application = node; },
    unmount() {},
  });
  try {
    await import("../main");
  } finally {
    container.remove();
  }
});

afterEach(() => {
  clearToken();
  localStorage.removeItem("bulat.demo");
  vi.unstubAllGlobals();
});

test.each(["/login", "/password"].flatMap((path) =>
  [true, false, undefined].map((demo) => ({ path, demo })),
))("application at $path with demo=$demo", async ({ path, demo }) => {
  window.history.replaceState(null, "", path);
  if (path === "/password") setToken("test-office-token");
  const calls = stubFetch({
    "GET /health": { status: 200, body: { status: "ok", version: "test", demo } },
    "GET /auth/me": { status: 200, body: authMe },
    "GET /feedback": { status: 200, body: [] },
    "GET /reports/morning": { status: 200, body: { on: "2026-11-05" } },
  });
  render(application);
  await act(async () => {});
  expect(path === "/password" ? screen.getByRole("navigation") : screen.getByLabelText("Логин")).toBeTruthy();
  expect(calls.some(({ key }) => key === "GET /health")).toBe(true);
  const banners = screen.queryAllByText("ДЕМО — данные выдуманные");
  expect(banners).toHaveLength(demo ? 1 : 0);
  if (demo) {
    expect(banners[0]!.compareDocumentPosition(screen.getByRole("main")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  }
});
