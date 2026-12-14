import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";

import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import { badgeHash } from "../qr/badge-hash";
import { badgeLink, orderLink } from "../qr/links";
import { pending } from "./queue";
import { openWorkerDb, promisifyRequest, waitTx } from "./db";
import { getDeviceToken, setDeviceToken } from "./device-session";
import { KioskSessionProvider, TabletLogin, useKioskSession } from "./tablet-login";
import { WorkerMeProvider } from "./worker-me";
import { TabletSetup } from "./tablet-setup";
import WorkerApp from "./worker-app";

const scan = vi.hoisted(() => ({ text: "" }));
vi.mock("../qr/qr-scanner", () => ({
  QrScanner: ({ onResult }: { onResult: (text: string) => void }) => (
    <button type="button" onClick={() => onResult(scan.text)}>fake-scan</button>
  ),
}));

describe("tablet setup and kiosk login", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    const idb = new IDBFactory();
    globalThis.indexedDB = idb;
    window.indexedDB = idb;
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("tablet setup enrolls and logs human out", async () => {
    setToken("master_token_123");
    setDeviceToken("worker", "stale_worker_token");

    const stubCalls = stubFetch({
      "GET /auth/me": {
        status: 200,
        body: {
          kind: "human",
          login: "master-1",
          agent_name: null,
          role: "master",
          section_id: "sec-1",
          worker_id: null,
        },
      },
      "POST /tablets": {
        status: 201,
        body: {
          token: "bulat_t_tablet_456",
          tablet: { id: "tab-1", section_id: "sec-1", label: "Планшет цеха" },
        },
      },
      "POST /auth/logout": { status: 200, body: {} },
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <TabletSetup />
        </AuthProvider>
      </MemoryRouter>,
    );

    const labelInput = screen.getByLabelText(/название/i);
    fireEvent.change(labelInput, { target: { value: "Планшет цеха" } });

    const submitBtn = screen.getByRole("button", { name: /зарегистрировать/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(getDeviceToken("tablet")).toBe("bulat_t_tablet_456");
    });

    // Worker token is cleared per controller decision
    expect(getDeviceToken("worker")).toBeNull();
    // Human session is cleared
    expect(sessionStorage.getItem("bulat.session")).toBeNull();
    expect(localStorage.getItem("bulat.session")).toBeNull();
    // Logout was called
    expect(stubCalls.some((c) => c.key === "POST /auth/logout")).toBe(true);
    expect(stubCalls.some((c) => c.key === "POST /tablets")).toBe(true);
  });

  it("tablet setup chooses section from list", async () => {
    setToken("owner_token");
    const calls = stubFetch({
      "GET /auth/me": {
        status: 200,
        body: {
          kind: "human",
          login: "owner-1",
          agent_name: null,
          role: "owner",
          section_id: null,
          worker_id: null,
        },
      },
      "GET /sections": {
        status: 200,
        body: [
          { id: "sec-1", name: "Заготовка", position: 1 },
          { id: "sec-2", name: "Сборка", position: 2 },
        ],
      },
      "POST /tablets": {
        status: 201,
        body: { token: "tablet-token", tablet: { id: "tab-2", section_id: "sec-2", label: "Планшет" } },
      },
      "POST /auth/logout": { status: 200, body: {} },
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <TabletSetup />
        </AuthProvider>
      </MemoryRouter>,
    );

    const submit = await screen.findByRole("button", { name: /зарегистрировать/i });
    expect((submit as HTMLButtonElement).disabled).toBe(true);
    const section = await screen.findByLabelText(t("worker.tablet_section"));
    expect(section.tagName).toBe("SELECT");
    await screen.findByRole("option", { name: "Сборка" });
    await userEvent.selectOptions(section, "sec-2");
    await waitFor(() => expect((submit as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(submit);

    await waitFor(() => expect(calls.some((call) => call.key === "POST /tablets")).toBe(true));
    const post = calls.find((call) => call.key === "POST /tablets");
    expect(JSON.parse(post?.init?.body as string).section_id).toBe("sec-2");
  });

  it("tablet setup lands on tablet login", async () => {
    setToken("master_token_t23");
    stubFetch({
      "GET /auth/me": { status: 200, body: { kind: "human", login: "master-1", agent_name: null, role: "master", section_id: "sec-1", worker_id: null } },
      "POST /tablets": { status: 201, body: { token: "bulat_t_t23", tablet: { id: "tab-1", section_id: "sec-1", label: "Планшет участка" } } },
      "POST /auth/logout": { status: 200, body: {} },
      "GET /worker/me": { status: 200, body: { kind: "tablet", worker: null, tablet: { id: "tab-1", label: "Планшет участка", section_id: "sec-1" }, today: "2026-11-05", timezone: "Europe/Moscow", sections: [] } },
      "GET /worker/tablet/roster": { status: 200, body: [] },
    });

    render(<MemoryRouter initialEntries={["/w/tablet/setup"]}><AuthProvider><Routes><Route path="/login" element={<p>login-screen</p>} /><Route path="/w/*" element={<WorkerApp />} /></Routes></AuthProvider></MemoryRouter>);

    const label = await screen.findByLabelText(t("worker.tablet_label")) as HTMLInputElement;
    expect(label.value).toBe(t("worker.tablet_label_default"));
    fireEvent.click(screen.getByRole("button", { name: t("worker.tablet_submit") }));
    await screen.findByLabelText(t("worker.pin"));
    expect(screen.queryByText("login-screen")).toBeNull();
    expect(getDeviceToken("tablet")).toBe("bulat_t_t23");
    expect(sessionStorage.getItem("bulat.session")).toBeNull();
  });

  it("tablet rejected link keeps worker signed in", async () => {
    setDeviceToken("tablet", "tab_tok_t23");
    stubFetch({
      "GET /worker/me": { status: 200, body: { kind: "tablet", worker: null, tablet: { id: "tab-1", label: "Планшет 1", section_id: "sec-1" }, today: "2026-11-05", timezone: "Europe/Moscow", sections: [] } },
      "GET /worker/tablet/roster": { status: 200, body: [] },
      "GET /worker/orders": { status: 200, body: [] },
      "POST /worker/tablet/pin": { status: 200, body: { worker: { id: "w-2", full_name: "Пётр Петров", personnel_no: "00-002", section_id: "sec-1", scheme: "hourly" }, summary: null } },
    });
    const db = await openWorkerDb();
    const tx = db.transaction("rejected", "readwrite");
    tx.objectStore("rejected").put({ id: "rej-t23", channel: "tablet", owner: "tablet:tab-1", path: "/worker/time-entries", body: { worker_id: "w-2" }, createdAt: 1, attempts: 0, nextAt: 1, status: 403, code: "section_forbidden", rejectedAt: 2 });
    await waitTx(tx);
    db.close();

    render(<MemoryRouter initialEntries={["/w/"]}><Routes><Route path="/w/*" element={<WorkerApp />} /></Routes></MemoryRouter>);
    fireEvent.change(screen.getByLabelText(/табельный/i), { target: { value: "00-002" } });
    fireEvent.change(screen.getByLabelText(t("worker.pin")), { target: { value: "1234" } });
    fireEvent.click(screen.getByRole("button", { name: /войти/i }));
    expect(await screen.findByText("Пётр Петров")).toBeTruthy();
    fireEvent.click(await screen.findByText("отклонена 1"));
    expect(await screen.findByText(t("worker.rejected.title"))).toBeTruthy();
    expect(screen.getByText("Пётр Петров")).toBeTruthy();
    expect(screen.queryByLabelText(t("worker.pin"))).toBeNull();
    expect(await screen.findByText("Нет доступа к этому участку.")).toBeTruthy();
  });

  it("tablet pin login and auto logout after 60 s", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"] });
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    setDeviceToken("tablet", "tab_tok_1");

    stubFetch({
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "tablet",
          worker: null,
          tablet: { id: "tab-1", label: "Планшет 1", section_id: "sec-1" },
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [],
        },
      },
      "GET /worker/tablet/roster": {
        status: 200,
        body: [],
      },
      "GET /worker/orders": {
        status: 200,
        body: [],
      },
      "POST /worker/tablet/pin": {
        status: 200,
        body: {
          worker: {
            id: "w-1",
            full_name: "Иван Иванов",
            personnel_no: "00-001",
            section_id: "sec-1",
            scheme: "hourly",
          },
          summary: null,
        },
      },
    });

    render(
      <MemoryRouter initialEntries={["/w/"]}>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>,
    );

    const personnelInput = screen.getByLabelText(/табельный/i);
    const pinInput = screen.getByLabelText(/пин/i);
    fireEvent.change(personnelInput, { target: { value: "00-001" } });
    fireEvent.change(pinInput, { target: { value: "1234" } });

    const submitBtn = screen.getByRole("button", { name: /войти/i });
    fireEvent.click(submitBtn);

    await vi.waitFor(() => {
      expect(screen.getByText("Иван Иванов")).toBeTruthy();
    });

    // Advance 60 seconds of fake time without pointer/key interaction
    await vi.advanceTimersByTimeAsync(60_000);

    await vi.waitFor(() => {
      // Worker is logged out, PIN input is visible again
      expect(screen.queryByText("Иван Иванов")).toBeNull();
      const pInput = screen.getByLabelText(/табельный/i) as HTMLInputElement;
      const passInput = screen.getByLabelText(/пин/i) as HTMLInputElement;
      expect(pInput).toBeTruthy();
      expect(passInput).toBeTruthy();
      expect(pInput.value).toBe("");
      expect(passInput.value).toBe("");
    });
  });

  it("tablet badge scan offline uses roster hash", async () => {
    setDeviceToken("tablet", "tab_tok_1");
    const secret = "c".repeat(43);
    const hash = await badgeHash(secret);

    const w2Entry = {
      worker_id: "w-2",
      full_name: "Пётр Петров",
      personnel_no: "00-002",
      section_id: "sec-1",
      badge_hash: hash,
      has_pin: false,
      scheme: "hourly",
    };

    const archivedSecret = "e".repeat(43);
    const archivedHash = await badgeHash(archivedSecret);
    const w9Entry = {
      worker_id: "w-9",
      full_name: "Архивный Работник",
      personnel_no: "00-009",
      section_id: "sec-1",
      badge_hash: archivedHash,
      has_pin: false,
      scheme: "hourly",
    };

    // --- Part A: Online sync replaces roster entirely ---
    const onlineSpy = vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);

    // Pre-populate roster in IndexedDB with archived worker w-9
    const db = await openWorkerDb();
    try {
      const tx = db.transaction("roster", "readwrite");
      tx.objectStore("roster").put(w9Entry);
      await waitTx(tx);
    } finally {
      db.close();
    }

    const calls = stubFetch({
      "GET /worker/tablet/roster": {
        status: 200,
        body: [w2Entry],
      },
    });

    const { unmount } = render(
      <MemoryRouter>
        <WorkerMeProvider kind="tablet">
          <KioskSessionProvider>
            <TabletLogin />
          </KioskSessionProvider>
        </WorkerMeProvider>
      </MemoryRouter>,
    );

    // Wait for GET /worker/tablet/roster to be called exactly once and roster in DB to contain w-2 and NOT w-9
    await waitFor(async () => {
      const rosterCalls = calls.filter((c) => c.key === "GET /worker/tablet/roster");
      expect(rosterCalls.length).toBe(1);

      const verifyDb = await openWorkerDb();
      try {
        const tx = verifyDb.transaction("roster", "readonly");
        const all = await promisifyRequest(tx.objectStore("roster").getAll());
        expect(all).toEqual([w2Entry]);
      } finally {
        verifyDb.close();
      }
    });

    unmount();

    // --- Part B: Offline scan uses roster hash ---
    onlineSpy.mockReturnValue(false);
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    vi.stubGlobal("isSecureContext", true);

    function Probe() {
      const { worker } = useKioskSession();
      return <div>{worker?.full_name}</div>;
    }

    render(
      <MemoryRouter>
        <WorkerMeProvider kind="tablet">
          <KioskSessionProvider>
            <TabletLogin />
            <Probe />
          </KioskSessionProvider>
        </WorkerMeProvider>
      </MemoryRouter>,
    );

    const scanBtn = screen.getByRole("button", { name: /сканировать бейдж/i });
    expect(scanBtn).toBeTruthy();
    fireEvent.click(scanBtn);

    const fakeScanBtn = await screen.findByRole("button", { name: "fake-scan" });

    // First scan archived w-9 badge -> badge_rejected
    scan.text = badgeLink(window.location.origin, archivedSecret);
    fireEvent.click(fakeScanBtn);

    expect(await screen.findByText(t("errors.badge_rejected"))).toBeTruthy();

    // Next scan active w-2 badge -> "Пётр Петров"
    scan.text = badgeLink(window.location.origin, secret);
    fireEvent.click(fakeScanBtn);

    await waitFor(() => {
      expect(screen.getByText("Пётр Петров")).toBeTruthy();
    });

    // No network requests were made during offline login
    expect(fetchSpy).not.toHaveBeenCalled();

    // Verify secret is not in any IndexedDB store
    const verifyDb = await openWorkerDb();
    try {
      for (const storeName of ["queue", "timers", "rejected", "roster", "meta"]) {
        const tx = verifyDb.transaction(storeName, "readonly");
        const all = await promisifyRequest(tx.objectStore(storeName).getAll());
        expect(JSON.stringify(all)).not.toContain(secret);
        expect(JSON.stringify(all)).not.toContain(archivedSecret);
      }
    } finally {
      verifyDb.close();
    }
  });

  it("kiosk badge sign-in hints pay only to piece workers", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    setDeviceToken("tablet", "tab_tok_1");
    vi.stubGlobal("isSecureContext", true);

    const secretPiece = "a".repeat(43);
    const hashPiece = await badgeHash(secretPiece);
    const secretHourly = "b".repeat(43);
    const hashHourly = await badgeHash(secretHourly);

    let summaryBody: any = {
      on: "2026-11-04",
      scheme: "piece",
      month: { piece_pay: "100.00", hours: "0", hours_pending: "0", piece_pay_pending: null },
      day: { piece_pay: "0", hours: "0", hours_pending: "0", piece_pay_pending: null },
      entries: [],
    };

    stubFetch({
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "tablet",
          worker: null,
          tablet: { id: "tab-1", label: "Планшет 1", section_id: "sec-1" },
          today: "2026-11-04",
          timezone: "Europe/Moscow",
          sections: [],
        },
      },
      "GET /worker/tablet/roster": {
        status: 200,
        body: [
          {
            worker_id: "w-piece",
            full_name: "Сдельщик",
            personnel_no: "00-001",
            section_id: "sec-1",
            badge_hash: hashPiece,
            has_pin: false,
            scheme: "piece",
          },
          {
            worker_id: "w-hourly",
            full_name: "Почасовик",
            personnel_no: "00-002",
            section_id: "sec-1",
            badge_hash: hashHourly,
            has_pin: false,
            scheme: "hourly",
          },
        ],
      },
      "GET /worker/summary": () => ({
        status: 200,
        body: summaryBody,
      }),
      "GET /worker/orders": { status: 200, body: [] }
    });

    const { unmount } = render(
      <MemoryRouter initialEntries={["/w/"]}>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>
    );

    const scanBtn = await screen.findByRole("button", { name: /сканировать бейдж/i });
    fireEvent.click(scanBtn);
    const fakeScanBtn = await screen.findByRole("button", { name: "fake-scan" });

    // 1. Piece worker
    scan.text = badgeLink(window.location.origin, secretPiece);
    fireEvent.click(fakeScanBtn);

    await waitFor(() => {
      expect(screen.getByText("Сдельщик")).toBeTruthy();
    });

    const hoursLink = screen.getByRole("link", { name: /часы/i });
    fireEvent.click(hoursLink);

    await waitFor(() => {
      expect(screen.getByText(t("worker.hours.pay_by_pin"))).toBeTruthy();
    });

    const calls = vi.mocked(fetch).mock.calls.map(([u]) => {
      let url = "";
      if (typeof u === "string") url = u;
      else if (u instanceof URL) url = u.toString();
      else if (u instanceof Request) url = u.url;
      return url;
    });
    expect(calls.some(url => url.includes("/worker/summary?worker_id=w-piece"))).toBe(true);

    // 2. Log out
    const homeLink = screen.getByRole("link", { name: /заказы/i });
    fireEvent.click(homeLink);
    const outBtn = screen.getByRole("button", { name: /выйти/i });
    fireEvent.click(outBtn);

    // 3. Hourly worker
    summaryBody = {
      on: "2026-11-04",
      scheme: "hourly",
      month: { piece_pay: "200.00", hours: "0", hours_pending: "0", piece_pay_pending: null },
      day: { piece_pay: "0", hours: "0", hours_pending: "0", piece_pay_pending: null },
      entries: [],
    };

    const scanBtn2 = await screen.findByRole("button", { name: /сканировать бейдж/i });
    fireEvent.click(scanBtn2);
    const fakeScanBtn2 = await screen.findByRole("button", { name: "fake-scan" });

    scan.text = badgeLink(window.location.origin, secretHourly);
    fireEvent.click(fakeScanBtn2);

    await waitFor(() => {
      expect(screen.getByText("Почасовик")).toBeTruthy();
    });

    const hoursLink2 = screen.getByRole("link", { name: /часы/i });
    fireEvent.click(hoursLink2);

    await waitFor(() => {
      expect(screen.queryByText(t("worker.hours.pay_by_pin"))).toBeNull();
    });

    const calls2 = vi.mocked(fetch).mock.calls.map(([u]) => {
      let url = "";
      if (typeof u === "string") url = u;
      else if (u instanceof URL) url = u.toString();
      else if (u instanceof Request) url = u.url;
      return url;
    });
    expect(calls2.some(url => url.includes("/worker/summary?worker_id=w-hourly"))).toBe(true);

    unmount();
  });

  it("tablet timer uses the tablet section only", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    const t0 = new Date(2026, 10, 23, 8, 0, 0).getTime();
    vi.setSystemTime(t0);

    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    setDeviceToken("tablet", "tab_tok_1");

    const calls = stubFetch({
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "tablet",
          worker: null,
          tablet: { id: "tab-1", label: "Планшет участка B", section_id: "sec-B" },
          today: "2026-11-04",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-A", title: "Участок A" }, { id: "sec-B", title: "Участок B" }],
        },
      },
      "POST /worker/tablet/pin": {
        status: 200,
        body: {
          worker: { id: "w-1", full_name: "Рабочий", personnel_no: "00-001", section_id: "sec-A", scheme: "piece" },
          summary: null,
        },
      },
      "GET /worker/orders": {
        status: 200,
        body: [
          { id: "11111111-1111-1111-1111-111111111111", number: "Z-1", title: "Z-1", status: "active", sections: [{ section_id: "sec-A" }, { section_id: "sec-B" }] },
          { id: "22222222-2222-2222-2222-222222222222", number: "Z-2", title: "Z-2", status: "active", sections: [{ section_id: "sec-A" }] },
        ],
      },
      "GET /worker/orders/11111111-1111-1111-1111-111111111111": {
        status: 200,
        body: { id: "11111111-1111-1111-1111-111111111111", number: "Z-1", title: "Z-1", status: "active", sections: [{ section_id: "sec-A" }, { section_id: "sec-B" }] }
      },
      "GET /worker/orders/22222222-2222-2222-2222-222222222222": {
        status: 200,
        body: { id: "22222222-2222-2222-2222-222222222222", number: "Z-2", title: "Z-2", status: "active", sections: [{ section_id: "sec-A" }] }
      },
      "GET /worker/tablet/roster": { status: 200, body: [] }
    });

    let navigateFn!: (to: string) => void;
    function RouteTracker() {
      const { useNavigate } = require("react-router");
      const nav = useNavigate();
      navigateFn = nav;
      return null;
    }

    const { unmount } = render(
      <MemoryRouter initialEntries={["/w/"]}>
        <RouteTracker />
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>
    );

    fireEvent.change(screen.getByLabelText(/табельный/i), { target: { value: "00-001" } });
    fireEvent.change(screen.getByLabelText(/пин/i), { target: { value: "1234" } });
    fireEvent.click(screen.getByRole("button", { name: /войти/i }));

    await waitFor(() => {
      expect(screen.getByText("Рабочий")).toBeTruthy();
    });

    // Check home page filter
    // Order Z-1 has sec-B, Order Z-2 only has sec-A. So Z-1 is visible, Z-2 is not.
    await waitFor(() => {
      expect(screen.getByText(/Z-1/)).toBeTruthy();
      expect(screen.queryByText(/Z-2/)).toBeNull();
    });

    // Go to Z-1
    fireEvent.click(screen.getByText(/Z-1/));
    await waitFor(() => {
      expect(screen.getByText(/Z-1/)).toBeTruthy();
      // Should not see select section
      expect(screen.queryByRole("combobox")).toBeNull();
      // Click start
      expect(screen.getByRole("button", { name: /начал/i })).toBeTruthy();
    });
    const startBtn = screen.getByRole("button", { name: /начал/i });
    fireEvent.click(startBtn);

    // After 1 hour, click Pause
    vi.setSystemTime(t0 + 3_600_000);

    const pauseBtn = await screen.findByRole("button", { name: /пауза/i }, { timeout: 5000 });
    fireEvent.click(pauseBtn);

    await vi.waitFor(async () => {
      const q = await pending("tablet:tab-1");
      expect(q).toHaveLength(1);
      const first = q[0]!;
      expect(first.body.section_id).toBe("sec-B");
    }, { timeout: 5000 });

    navigateFn("/w/o/22222222-2222-2222-2222-222222222222");

    await waitFor(() => {
      expect(screen.getByText(t("worker.timer.not_on_tablet_section"))).toBeTruthy();
      expect(screen.queryByRole("button", { name: /начал/i })).toBeNull();
    });
    unmount();
  });

  it("pin lock names the time", async () => {
    setDeviceToken("tablet", "tab_tok_1");

    stubFetch({
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "tablet",
          worker: null,
          tablet: { id: "tab-1", label: "Планшет 1", section_id: "sec-1" },
          today: "2026-11-04",
          timezone: "Europe/Moscow",
          sections: [],
        },
      },
      "GET /worker/tablet/roster": { status: 200, body: [] },
      "POST /worker/tablet/pin": {
        status: 429,
        body: {
          error: "pin_locked",
          detail: { until: "2026-11-04T19:15:00Z" },
        },
      },
    });

    const { unmount } = render(
      <MemoryRouter initialEntries={["/w/"]}>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>
    );

    const personnelInput = screen.getByLabelText(/табельный/i) as HTMLInputElement;
    const pinInput = screen.getByLabelText(/пин/i) as HTMLInputElement;

    expect(personnelInput.inputMode).toBe("text");
    expect(pinInput.inputMode).toBe("numeric");

    fireEvent.change(personnelInput, { target: { value: "00-001" } });
    fireEvent.change(pinInput, { target: { value: "1234" } });
    fireEvent.click(screen.getByRole("button", { name: /войти/i }));

    await waitFor(() => {
      expect(screen.getByText(t("errors.pin_locked_until", { time: "22:15" }))).toBeTruthy();
    });

    unmount();
  });

  it("kiosk scanner keeps reading after a foreign code", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    setDeviceToken("tablet", "tab_tok_1");
    vi.stubGlobal("isSecureContext", true);

    const secretPiece = "a".repeat(43);
    const hashPiece = await badgeHash(secretPiece);

    stubFetch({
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "tablet",
          worker: null,
          tablet: { id: "tab-1", label: "Планшет 1", section_id: "sec-1" },
          today: "2026-11-04",
          timezone: "Europe/Moscow",
          sections: [],
        },
      },
      "GET /worker/tablet/roster": {
        status: 200,
        body: [
          {
            worker_id: "w-piece",
            full_name: "Рабочий",
            personnel_no: "00-001",
            section_id: "sec-1",
            badge_hash: hashPiece,
            has_pin: false,
            scheme: "piece",
          },
        ],
      },
      "GET /worker/orders": { status: 200, body: [] }
    });

    const { unmount } = render(
      <MemoryRouter initialEntries={["/w/"]}>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>
    );

    const scanBtn = await screen.findByRole("button", { name: /сканировать бейдж/i });
    fireEvent.click(scanBtn);
    const fakeScanBtn = await screen.findByRole("button", { name: "fake-scan" });

    // 1. Scan foreign code
    scan.text = orderLink(window.location.origin, "11111111-1111-1111-1111-111111111111");
    fireEvent.click(fakeScanBtn);

    await waitFor(() => {
      expect(screen.getByText(/Это не бейдж рабочего/)).toBeTruthy();
    });

    // 2. Scan valid badge
    scan.text = badgeLink(window.location.origin, secretPiece);
    fireEvent.click(fakeScanBtn);

    await waitFor(() => {
      expect(screen.getByText("Рабочий")).toBeTruthy();
    });

    unmount();
  });

});
