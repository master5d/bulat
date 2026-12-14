import "fake-indexeddb/auto";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { actorText } from "../lib/actor";
import { formatDateWithYear } from "../lib/format";
import { badgeLink } from "../qr/links";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import sections from "../test/fixtures/sections.json";
import shop from "../test/fixtures/shop.json";
import tablets from "../test/fixtures/tablets.json";
import workers from "../test/fixtures/workers.json";
import { shopDay } from "../worker/shop-day";

function LocationProbe() {
  const loc = useLocation();
  return (
    <>
      <div data-testid="location-state">{JSON.stringify(loc.state ?? null)}</div>
      <div data-testid="location-url">{loc.pathname + loc.search + loc.hash}</div>
    </>
  );
}

const ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /shop": { status: 200, body: shop },
  "GET /sections": { status: 200, body: sections },
  "GET /workers": { status: 200, body: workers },
  "GET /tablets": { status: 200, body: tablets },
};

function renderAt(path: string, routes: StubRoutes = ROUTES) {
  setToken("owner-token");
  const calls = stubFetch(routes);
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[path]}>
      <LocationProbe />
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  return { user, calls };
}

async function storedText(): Promise<string> {
  const parts: string[] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i);
    if (key !== null) {
      parts.push(key, localStorage.getItem(key) ?? "");
    }
  }
  for (let i = 0; i < sessionStorage.length; i++) {
    const key = sessionStorage.key(i);
    if (key !== null) {
      parts.push(key, sessionStorage.getItem(key) ?? "");
    }
  }
  if (typeof indexedDB !== "undefined" && typeof indexedDB.databases === "function") {
    const dbs = await indexedDB.databases();
    for (const info of dbs) {
      if (!info.name) continue;
      await new Promise<void>((resolve) => {
        const req = indexedDB.open(info.name!);
        req.onerror = () => resolve();
        req.onsuccess = () => {
          const db = req.result;
          const storeNames = Array.from(db.objectStoreNames);
          if (storeNames.length === 0) {
            db.close();
            resolve();
            return;
          }
          const tx = db.transaction(storeNames, "readonly");
          let pending = storeNames.length;
          for (const sName of storeNames) {
            const storeReq = tx.objectStore(sName).getAll();
            storeReq.onsuccess = () => {
              parts.push(JSON.stringify(storeReq.result));
              pending--;
              if (pending === 0) {
                db.close();
                resolve();
              }
            };
            storeReq.onerror = () => {
              pending--;
              if (pending === 0) {
                db.close();
                resolve();
              }
            };
          }
        };
      });
    }
  }
  return parts.join("\n");
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("workers tab shows badge and pin status with actions", async () => {
  const worker = workers[0]!;
  const badgeSecret = "mock-secret-43chars-badge-url-safe-token_12";
  const { user } = renderAt("/settings?tab=workers", {
    ...ROUTES,
    [`POST /workers/${worker.id}/badge`]: {
      status: 200,
      body: { worker_id: worker.id, badge: badgeSecret, issued_at: "2026-11-04T22:00:00Z" },
    },
  });

  // Verify worker name is displayed
  expect(await screen.findByText(worker.full_name)).toBeTruthy();

  // Flags from workers.json in words ("нет" for has_badge=false and has_pin=false)
  const noStatus = t("credentials.status_no");
  const noBadges = screen.getAllByText(noStatus);
  expect(noBadges.length).toBeGreaterThanOrEqual(2);

  // Issue badge action
  const issueButtons = screen.getAllByRole("button", { name: t("credentials.issue_badge") });
  expect(issueButtons.length).toBeGreaterThanOrEqual(1);
  await user.click(issueButtons[0]!);

  // Confirm dialog opens
  expect(await screen.findByText(t("credentials.issue_badge_warning"))).toBeTruthy();
  const confirmBtn = screen.getByRole("button", { name: t("credentials.issue_badge_confirm") });
  await user.click(confirmBtn);

  // Navigates to /settings/badge with QR
  const qr = await screen.findByRole("img", { name: t("credentials.badge_title") }, { timeout: 3000 });
  expect(qr).toBeTruthy();

  expect(qr.getAttribute("data-qr-text")).toBe(badgeLink(window.location.origin, badgeSecret));
  await waitFor(() => {
    expect(screen.getByTestId("location-state").textContent).toBe("null");
  });
  expect(screen.getByTestId("location-url").textContent).toBe("/settings/badge");
  expect(document.body.textContent).not.toContain(badgeSecret);
  expect(document.body.textContent).toContain(window.location.origin);
  expect(window.location.href).not.toContain(badgeSecret);
  expect(await storedText()).not.toContain(badgeSecret);
});

test("workers tab sets pin through dialog", async () => {
  const worker = workers[0]!;
  let hasPin = false;
  const { user, calls } = renderAt("/settings?tab=workers", {
    ...ROUTES,
    "GET /workers": () => ({
      status: 200,
      body: workers.map((w) => (w.id === worker.id ? { ...w, has_pin: hasPin } : w)),
    }),
    [`PUT /workers/${worker.id}/pin`]: () => {
      hasPin = true;
      return {
        status: 200,
        body: { worker_id: worker.id, pin_set_at: "2026-11-04T22:00:00Z" },
      };
    },
  });

  const workerRow = (await screen.findByText(worker.full_name)).closest("tr");
  expect(workerRow).toBeTruthy();

  const setPinBtn = within(workerRow!).getByRole("button", { name: t("credentials.set_pin") });
  await user.click(setPinBtn);

  expect(await screen.findByText(t("credentials.pin_title"))).toBeTruthy();
  const input = screen.getByLabelText(t("credentials.pin_label"));
  const submitBtn = screen.getByRole("button", { name: t("credentials.pin_submit") });

  // Invalid PIN (less than 4 digits)
  await user.type(input, "12");
  await user.click(submitBtn);

  expect(await screen.findByText(t("credentials.pin_invalid"))).toBeTruthy();
  expect(calls.filter((c) => c.key === `PUT /workers/${worker.id}/pin`)).toHaveLength(0);

  // Clear and submit valid PIN
  await user.clear(input);
  await user.type(input, "1234");
  await user.click(submitBtn);

  const putCalls = calls.filter((c) => c.key === `PUT /workers/${worker.id}/pin`);
  expect(putCalls).toHaveLength(1);
  expect(JSON.parse(putCalls[0]!.init?.body as string)).toEqual({ pin: "1234" });

  await waitFor(() => {
    expect(screen.queryByText(t("credentials.pin_title"))).toBeNull();
  });

  // After PUT another GET /workers was recorded
  const getWorkersCalls = calls.filter((c) => c.key === "GET /workers");
  expect(getWorkersCalls.length).toBeGreaterThanOrEqual(2);

  // In worker row, PIN column has "есть" (t("credentials.status_yes"))
  await waitFor(async () => {
    const row = (await screen.findByText(worker.full_name)).closest("tr");
    expect(within(row!).getByText(t("credentials.status_yes"))).toBeTruthy();
  });

  expect(await storedText()).not.toContain("1234");
});

test("settings tablets tab lists and revokes", async () => {
  const tablet = tablets[0]!;
  const { user } = renderAt("/settings?tab=workers", {
    ...ROUTES,
    "GET /worker/me": {
      status: 200,
      body: {
        kind: "human",
        worker: null,
        tablet: null,
        today: "2026-11-23",
        timezone: "Europe/Moscow",
        sections: [{ id: tablet.section_id, name: "Сборка", position: 2 }],
      },
    },
    [`POST /tablets/${tablet.id}/revoke`]: {
      status: 200,
      body: { ...tablet, revoked_at: "2026-11-04T22:00:00Z" },
    },
  });

  // Switch to tablets tab
  const tabletsTabBtn = await screen.findByRole("tab", { name: t("settings.tab.tablets") });
  await user.click(tabletsTabBtn);

  // Row from tablets.json
  expect(await screen.findByText(tablet.label)).toBeTruthy();
  expect(screen.getByText("Сборка")).toBeTruthy();
  expect(screen.getByText(formatDateWithYear(shopDay("Europe/Moscow", Date.parse(tablet.created_at))))).toBeTruthy();
  expect(screen.getByText(formatDateWithYear(shopDay("Europe/Moscow", Date.parse(tablet.expires_at))))).toBeTruthy();
  expect(screen.getByText(t("credentials.tablet_active"))).toBeTruthy();

  // Revoke with confirmation
  const revokeBtn = screen.getByRole("button", { name: t("credentials.tablet_revoke") });
  await user.click(revokeBtn);

  expect(await screen.findByText(t("credentials.tablet_revoke_warning"))).toBeTruthy();
  const confirmBtn = screen.getByRole("button", { name: t("credentials.tablet_revoke_confirm") });
  await user.click(confirmBtn);

  // Status changes to revoked
  await waitFor(() => {
    expect(screen.getByText(t("credentials.tablet_revoked"))).toBeTruthy();
  });
});

test("actorText worker and tablet", () => {
  expect(actorText("worker:T-7")).toBe(t("actor.worker", { name: "T-7" }));
  expect(actorText("tablet:00000000-0000-4000-8000-000000000001")).toBe(t("actor.tablet"));
});
