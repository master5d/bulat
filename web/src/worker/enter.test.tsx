import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";

import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import { openWorkerDb, promisifyRequest, waitTx } from "./db";
import { getDeviceSid, getDeviceToken, setDeviceToken } from "./device-session";
import { EnterPage } from "./enter-page";
import WorkerApp from "./worker-app";

describe("enter-page", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    globalThis.indexedDB = new IDBFactory();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("enter page signs in and strips fragment", async () => {
    const secret = "a".repeat(43);
    const replaceSpy = vi.spyOn(window.history, "replaceState");

    let resolveSignIn!: (res: Response) => void;
    const signInPromise = new Promise<Response>((resolve) => {
      resolveSignIn = resolve;
    });

    const fetchSpy = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/worker/sign-in")) {
        const body = JSON.parse(String(init?.body ?? "{}"));
        if (body.badge === secret) {
          return signInPromise;
        }
        return Promise.resolve(
          new Response(JSON.stringify({ error: "badge_rejected" }), {
            status: 403,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.reject(new Error("unexpected url " + url));
    });
    vi.stubGlobal("fetch", fetchSpy);

    // Provide initial window.location.hash
    window.location.hash = `#b=${secret}`;

    render(
      <StrictMode>
        <MemoryRouter initialEntries={[`/w/enter#b=${secret}`]}>
          <Routes>
            <Route path="/w/enter" element={<EnterPage />} />
            <Route path="/w/*" element={<div>Worker Home</div>} />
          </Routes>
        </MemoryRouter>
      </StrictMode>,
    );

    // While response is pending:
    // fetch called exactly once, hash is empty, href does not contain #b=,
    // replaceState called with (null, "", "/w/"), no role="alert"
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(window.location.hash).toBe("");
    expect(window.location.href).not.toContain("#b=");
    expect(replaceSpy).toHaveBeenCalledWith(null, "", "/w/");
    expect(screen.queryByRole("alert")).toBeNull();

    // Resolve delayed response with 201
    resolveSignIn(
      new Response(
        JSON.stringify({
          token: "bulat_w_new_token_123",
          expires_at: "2027-01-01T00:00:00Z",
          worker: {
            id: "w-1",
            full_name: "Иван Иванов",
            personnel_no: "00-001",
            section_id: "sec-1",
          },
        }),
        {
          status: 201,
          headers: { "Content-Type": "application/json" },
        },
      ),
    );

    await waitFor(() => {
      expect(getDeviceToken("worker")).toBe("bulat_w_new_token_123");
    });

    expect(fetchSpy).toHaveBeenCalledTimes(1);

    // Check secrets are not stored anywhere in localStorage or sessionStorage
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)!;
      expect(localStorage.getItem(key)).not.toContain(secret);
    }
    for (let i = 0; i < sessionStorage.length; i++) {
      const key = sessionStorage.key(i)!;
      expect(sessionStorage.getItem(key)).not.toContain(secret);
    }

    // Check secret is not stored in any IndexedDB store
    const db = await openWorkerDb();
    try {
      for (const storeName of ["queue", "timers", "rejected", "roster", "meta"]) {
        const tx = db.transaction(storeName, "readonly");
        const all = await promisifyRequest(tx.objectStore(storeName).getAll());
        expect(JSON.stringify(all)).not.toContain(secret);
      }
    } finally {
      db.close();
    }

    // Controller decision addition:
    // With pre-existing bulat.tablet, /w/enter#b=... does NOT fetch, strips fragment, no bulat.worker, shows PIN form.
    localStorage.clear();
    setDeviceToken("tablet", "tablet_token_456");
    const fetchSpy2 = vi.fn();
    vi.stubGlobal("fetch", fetchSpy2);
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    // Offline without a cached `me` the app falls to «Нет связи» and the PIN form disappears; that would make the
    // check below race the cache read. Seed the tablet's cached `me` so the PIN form is the stable screen.
    const dbMe = await openWorkerDb();
    try {
      const txMe = dbMe.transaction("meta", "readwrite");
      txMe.objectStore("meta").put({
        key: "me",
        value: {
          kind: "tablet",
          worker: null,
          tablet: { id: "tab-1", label: "Планшет 1", section_id: "sec-1" },
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Участок 1", position: 1 }],
        },
        sid: getDeviceSid("tablet"),
      });
      await waitTx(txMe);
    } finally {
      dbMe.close();
    }
    window.location.hash = `#b=${secret}`;

    render(
      <MemoryRouter initialEntries={[`/w/enter#b=${secret}`]}>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(window.location.hash).toBe("");
    });
    expect(fetchSpy2).not.toHaveBeenCalled();
    expect(getDeviceToken("worker")).toBeNull();
    // PIN form input is visible (with the cached `me` it is the settled screen, not a passing one)
    expect(await screen.findByLabelText(/ПИН/i)).toBeTruthy();
    expect(screen.queryByText(t("worker.me_offline"))).toBeNull();
  });

  it("enter page shows badge_rejected", async () => {
    const secret = "b".repeat(43);
    stubFetch({
      "POST /worker/sign-in": { status: 403, body: { error: "badge_rejected" } },
    });

    window.location.hash = `#b=${secret}`;

    const { unmount } = render(
      <MemoryRouter initialEntries={[`/w/enter#b=${secret}`]}>
        <Routes>
          <Route path="/w/enter" element={<EnterPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText(t("errors.badge_rejected"))).toBeTruthy();
    expect(window.location.hash).toBe("");

    unmount();

    // Part 2: fetch rejects with TypeError("Failed to fetch")
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );
    const secret2 = "d".repeat(43);
    window.location.hash = `#b=${secret2}`;

    render(
      <MemoryRouter initialEntries={[`/w/enter#b=${secret2}`]}>
        <Routes>
          <Route path="/w/enter" element={<EnterPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText(t("errors.network_error"))).toBeTruthy();
    expect(window.location.hash).toBe("");
  });

  it("badge sign-in shows home without reload", async () => {
    window.location.hash = `#b=${"e".repeat(43)}`;
    stubFetch({
      "POST /worker/sign-in": {
        status: 201,
        body: { token: "bulat_w_t23", expires_at: "2027-01-01T00:00:00Z", worker: { id: "w-1", full_name: "Иванов И.И.", personnel_no: "001", section_id: "s-1" } },
      },
      "GET /worker/me": {
        status: 200,
        body: { kind: "worker", worker: { id: "w-1", full_name: "Иванов И.И.", personnel_no: "001", section_id: "s-1", scheme: "hourly" }, tablet: null, today: "2026-11-05", timezone: "Europe/Moscow", sections: [{ id: "s-1", name: "Участок 1", position: 1 }] },
      },
      "GET /worker/orders": { status: 200, body: [] },
    });

    render(<MemoryRouter initialEntries={["/w/enter"]}><Routes><Route path="/w/*" element={<WorkerApp />} /></Routes></MemoryRouter>);

    expect(await screen.findByText(t("worker.home.no_orders"))).toBeTruthy();
    expect(screen.queryByText(t("worker.how_to_enter"))).toBeNull();
  });
});
