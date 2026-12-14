import { StrictMode } from "react";
import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { DemoModeProvider, useDemoMode } from "./demo-mode";

const DEMO_KEY = "bulat.demo";
const BANNER = "ДЕМО — данные выдуманные";

function Probe() {
  return <output aria-label="mode">{String(useDemoMode())}</output>;
}

function expectBranding(demo: boolean) {
  expect(Boolean(screen.queryByText(BANNER))).toBe(demo);
  expect(document.documentElement.dataset.theme).toBe(demo ? "demo" : undefined);
  expect(document.title).toBe(demo ? "ДЕМО · Булат" : "Булат");
}

afterEach(() => {
  localStorage.removeItem(DEMO_KEY);
  vi.unstubAllGlobals();
});

test.each([
  { label: "demo", demo: { demo: true }, expected: true },
  { label: "production", demo: { demo: false }, expected: false },
  { label: "older server", demo: {}, expected: false },
  { label: "malformed flag", demo: { demo: "true" }, expected: false },
])("$label mode uses the health flag", async ({ demo, expected }) => {
  const originalTitle = document.title;
  document.title = "Булат";
  const fetchHealth = vi.fn(async () => Response.json({ status: "ok", version: "test", ...demo }));
  vi.stubGlobal("fetch", fetchHealth);
  const page = render(
    <StrictMode>
      <DemoModeProvider><Probe /></DemoModeProvider>
    </StrictMode>,
  );
  try {
    await act(async () => {});
    expect(fetchHealth).toHaveBeenCalledTimes(1);
    expect(fetchHealth).toHaveBeenCalledWith("/api/v1/health", expect.anything());
    expect(screen.getByRole("status", { name: "mode" }).textContent).toBe(String(expected));
    expect(document.documentElement.dataset.theme).toBe(expected ? "demo" : undefined);
    expect(document.title).toBe(expected ? "ДЕМО · Булат" : "Булат");
    expect(localStorage.getItem(DEMO_KEY)).toBe(String(expected));
  } finally {
    page.unmount();
    const titleAfterUnmount = document.title;
    document.title = originalTitle;
    expect(titleAfterUnmount).toBe("Булат");
    expect(document.documentElement.dataset.theme).toBeUndefined();
  }
});

test.each([true, false])("offline startup uses the cached flag (previous demo=%s)", async (cachedDemo) => {
  if (cachedDemo) localStorage.setItem(DEMO_KEY, "true");
  const originalTitle = document.title;
  document.title = "Булат";
  let rejectHealth!: (error: Error) => void;
  const pendingHealth = new Promise<Response>((_, reject) => {
    rejectHealth = reject;
  });
  const fetchHealth = vi.fn()
    .mockReturnValueOnce(pendingHealth)
    .mockResolvedValueOnce(Response.json({ status: "ok", version: "test", demo: !cachedDemo }));
  vi.stubGlobal("fetch", fetchHealth);
  const page = render(<DemoModeProvider><Probe /></DemoModeProvider>);

  try {
    expectBranding(cachedDemo);
    await act(async () => rejectHealth(new Error("offline")));
    expectBranding(cachedDemo);
    expect(localStorage.getItem(DEMO_KEY)).toBe(cachedDemo ? "true" : null);

    await act(async () => window.dispatchEvent(new Event("online")));
    expect(fetchHealth).toHaveBeenCalledTimes(2);
    expect(fetchHealth).toHaveBeenLastCalledWith("/api/v1/health", expect.anything());
    expectBranding(!cachedDemo);
    expect(localStorage.getItem(DEMO_KEY)).toBe(String(!cachedDemo));

    page.unmount();
    await act(async () => window.dispatchEvent(new Event("online")));
    expect(fetchHealth).toHaveBeenCalledTimes(2);
  } finally {
    page.unmount();
    document.title = originalTitle;
  }
});

test.each([
  { label: "enables demo after a newer failure", cached: null, first: true, second: null, expected: true },
  { label: "disables cached demo after a newer failure", cached: "true", first: false, second: null, expected: false },
  { label: "keeps the newer success after an older success", cached: null, first: false, second: true, expected: true },
])("overlapping health reads: $label", async ({ cached, first, second, expected }) => {
  if (cached !== null) localStorage.setItem(DEMO_KEY, cached);
  const originalTitle = document.title;
  document.title = "Булат";
  let resolveFirst!: (response: Response) => void;
  let resolveSecond!: (response: Response) => void;
  const fetchHealth = vi.fn()
    .mockReturnValueOnce(new Promise<Response>((resolve) => { resolveFirst = resolve; }))
    .mockReturnValueOnce(new Promise<Response>((resolve) => { resolveSecond = resolve; }));
  vi.stubGlobal("fetch", fetchHealth);
  const page = render(<DemoModeProvider><Probe /></DemoModeProvider>);

  try {
    expect(fetchHealth).toHaveBeenCalledTimes(1);
    expectBranding(cached === "true");
    await act(async () => window.dispatchEvent(new Event("online")));
    expect(fetchHealth).toHaveBeenCalledTimes(2);
    await act(async () => resolveSecond(second === null
      ? Response.json({ error: "unavailable" }, { status: 503 })
      : Response.json({ demo: second })));
    expectBranding(second ?? (cached === "true"));
    expect(localStorage.getItem(DEMO_KEY)).toBe(second === null ? cached : String(second));

    await act(async () => resolveFirst(Response.json({ demo: first })));
    expectBranding(expected);
    expect(localStorage.getItem(DEMO_KEY)).toBe(String(expected));
  } finally {
    page.unmount();
    document.title = originalTitle;
  }
});

test.each(["recover", "unmount"])("503 schedules a bounded retry until %s", async (outcome) => {
  vi.useFakeTimers();
  const fetchHealth = vi.fn()
    .mockResolvedValueOnce(Response.json({}, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ demo: true }));
  vi.stubGlobal("fetch", fetchHealth);
  const page = render(<DemoModeProvider><Probe /></DemoModeProvider>);
  try {
    await act(async () => {});
    await act(async () => vi.advanceTimersByTimeAsync(4999));
    expect(fetchHealth).toHaveBeenCalledTimes(1);
    if (outcome === "unmount") page.unmount();
    await act(async () => vi.advanceTimersByTimeAsync(1));
    expect(Boolean(screen.queryByText(BANNER))).toBe(outcome === "recover");
    await act(async () => vi.advanceTimersByTimeAsync(120_000));
    expect(fetchHealth).toHaveBeenCalledTimes(outcome === "recover" ? 2 : 1);
    expect(vi.getTimerCount()).toBe(0);
  } finally {
    page.unmount();
    vi.useRealTimers();
  }
});
