import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "../../auth/auth-context";
import { setToken } from "../../auth/session";
import { ApiError, errorText } from "../../api/client";
import { IssueBadgeButton } from "../../credentials/issue-badge";
import { PinDialog } from "../../credentials/pin-dialog";
import { BadgePrintPage } from "../../credentials/badge-print";
import { InShellContext } from "../../auth/require-role";
import { TabletsList } from "../../credentials/tablets-list";
import { t } from "../../i18n/t";
import { stubFetch } from "../../test/fetch-stub";
import authMe from "../../test/fixtures/auth-me.json";
import { flush, pending } from "../queue";
import { openWorkerDb, promisifyRequest, waitTx } from "../db";
import { makeSender } from "../worker-client";
import { BrigadeEntry } from "./brigade-entry";
import { DayApproval } from "./day-approval";
import { MasterApp } from "./master-app";
import WorkerApp from "../worker-app";

function LocationProbe() {
  const loc = useLocation();
  return (
    <>
      <div data-testid="location-state">
        {JSON.stringify(loc.state)}
      </div>
      <div data-testid="location-url">
        {loc.pathname + loc.search + loc.hash}
      </div>
    </>
  );
}

const SAMPLE_WORKER = {
  id: "w-1",
  full_name: "Иванов И.И.",
  personnel_no: "00-001",
  section_id: "sec-1",
  archived_at: null,
  has_badge: false,
  has_pin: false,
};

const SAMPLE_TABLET = {
  id: "tab-1",
  label: "Планшет участка 1",
  section_id: "sec-1",
  created_at: "2026-11-01T08:00:00Z",
  expires_at: "2027-11-01T08:00:00Z",
  revoked_at: null,
};

describe("Master mode tests", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    globalThis.indexedDB = new IDBFactory();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("master route admits master and owner", async () => {
    setToken("master-token");
    stubFetch({
      "GET /auth/me": {
        status: 200,
        body: { ...authMe, login: "master1", role: "master", section_id: "sec-1" },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "human",
          worker: null,
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Участок 1", position: 1 }],
        },
      },
      "GET /workers": { status: 200, body: [SAMPLE_WORKER] },
      "GET /worker/orders": { status: 200, body: [] },
      "GET /time-entries": { status: 200, body: [] },
      "GET /tablets": { status: 200, body: [SAMPLE_TABLET] },
    });

    const { unmount } = render(
      <MemoryRouter initialEntries={["/w/master"]}>
        <AuthProvider>
          <Routes>
            <Route path="/w/*" element={<WorkerApp />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByRole("tab", { name: t("master.tabs.brigade") })).toBeTruthy();
    expect(screen.getByRole("tab", { name: t("master.tabs.day") })).toBeTruthy();
    expect(screen.getByRole("tab", { name: t("master.tabs.credentials") })).toBeTruthy();
    expect(screen.getByRole("tab", { name: t("master.tabs.tablets") })).toBeTruthy();
    unmount();

    // Owner should also be admitted
    setToken("owner-token");
    stubFetch({
      "GET /auth/me": {
        status: 200,
        body: { ...authMe, login: "owner1", role: "owner", section_id: null },
      },
      "GET /worker/me": {
        status: 200,
        body: {
          kind: "human",
          worker: null,
          tablet: null,
          today: "2026-11-23",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Участок 1", position: 1 }],
        },
      },
      "GET /workers": { status: 200, body: [SAMPLE_WORKER] },
      "GET /worker/orders": { status: 200, body: [] },
      "GET /time-entries": { status: 200, body: [] },
      "GET /tablets": { status: 200, body: [SAMPLE_TABLET] },
    });

    const { unmount: unmountOwner } = render(
      <MemoryRouter initialEntries={["/w/master"]}>
        <AuthProvider>
          <Routes>
            <Route path="/w/*" element={<WorkerApp />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByRole("tab", { name: t("master.tabs.brigade") })).toBeTruthy();
    unmountOwner();

    // Staff should be forbidden
    setToken("staff-token");
    stubFetch({
      "GET /auth/me": {
        status: 200,
        body: { ...authMe, login: "staff1", role: "staff", section_id: null },
      },
    });

    render(
      <MemoryRouter initialEntries={["/w/master"]}>
        <AuthProvider>
          <Routes>
            <Route path="/w/*" element={<WorkerApp />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(t("errors.role_forbidden"))).toBeTruthy();
  });

  it("master sees and dismisses rejected entries", async () => {
    setToken("master-token-t23");
    const db = await openWorkerDb();
    const tx = db.transaction("rejected", "readwrite");
    tx.objectStore("rejected").put({ id: "rej-1", channel: "master", owner: "human:master1", path: "/time-entries", body: { id: "rej-1", worker_id: "w-3", order_id: "o-1", section_id: "sec-1", source: "master", work_date: "2026-11-05", hours: "3" }, createdAt: 1, attempts: 0, nextAt: 1, status: 422, code: "no_effective_rate", rejectedAt: 2 });
    await waitTx(tx);
    db.close();
    stubFetch({
      "GET /auth/me": { status: 200, body: { kind: "human", login: "master1", agent_name: null, role: "master", section_id: "sec-1", worker_id: null } },
      "GET /worker/me": { status: 200, body: { kind: "human", worker: null, tablet: null, today: "2026-11-05", timezone: "Europe/Moscow", sections: [{ id: "sec-1", name: "Заготовка", position: 1 }] } },
      "GET /workers": { status: 200, body: [{ id: "w-3", full_name: "Демо-Тарасов Т.Т.", section_id: "sec-1", archived_at: null, personnel_no: "00-003" }] },
      "GET /worker/orders": { status: 200, body: [{ id: "o-1", number: "Д-005" }] },
    });
    render(<MemoryRouter initialEntries={["/w/master"]}><AuthProvider><Routes><Route path="/w/*" element={<WorkerApp />} /></Routes></AuthProvider></MemoryRouter>);
    const rejectedLink = await screen.findByText("отклонена 1");
    expect(rejectedLink.closest("a")?.getAttribute("href")).toBe("/w/master/rejected");
    fireEvent.click(rejectedLink);
    expect(await screen.findByText("Демо-Тарасов Т.Т.")).toBeTruthy();
    expect(screen.getByText("Д-005")).toBeTruthy();
    expect(screen.getByText("Заготовка")).toBeTruthy();
    expect(screen.getByText("5 ноября · 3 ч")).toBeTruthy();
    expect(screen.getByText(errorText(new ApiError(422, "no_effective_rate", null)))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: t("worker.rejected.dismiss") }));
    expect(await screen.findByText(t("worker.rejected.empty"))).toBeTruthy();
    expect(await screen.findByText(t("worker.queue.synced"))).toBeTruthy();
    const verifyDb = await openWorkerDb();
    const remaining = await promisifyRequest(verifyDb.transaction("rejected", "readonly").objectStore("rejected").getAll());
    verifyDb.close();
    expect(remaining).toHaveLength(0);
    fireEvent.click(screen.getByText(t("master.rejected.back")));
    expect(await screen.findByRole("tab", { name: t("master.tabs.brigade") })).toBeTruthy();
  });

  it("brigade entry enqueues master channel with source master", async () => {
    setToken("master-token");
    const sentCalls = stubFetch({
      "GET /workers": { status: 200, body: [SAMPLE_WORKER] },
      "GET /worker/orders": {
        status: 200,
        body: [
          {
            id: "ord-1",
            number: "00-101",
            title: "Заказ 1",
            mass_t: "10.000",
            status: "active",
            sections: [{ section_id: "sec-1", name: "Участок 1", position: 1 }],
          },
        ],
      },
      "POST /time-entries": (init) => {
        const body = JSON.parse(init?.body as string);
        return { status: 201, body: { ...body } };
      },
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <BrigadeEntry sectionId="sec-1" today="2026-11-23" login="master1" />
        </AuthProvider>
      </MemoryRouter>,
    );

    await screen.findByLabelText(t("master.brigade.worker"));

    fireEvent.change(screen.getByLabelText(t("master.brigade.worker")), {
      target: { value: "w-1" },
    });
    fireEvent.change(screen.getByLabelText(t("master.brigade.order")), {
      target: { value: "ord-1" },
    });
    // Both hours "8" and quantity "2" -> error, nothing enqueued
    fireEvent.change(screen.getByLabelText(t("master.brigade.hours")), {
      target: { value: "8" },
    });
    fireEvent.change(screen.getByLabelText(t("master.brigade.quantity")), {
      target: { value: "2" },
    });
    fireEvent.click(screen.getByRole("button", { name: t("master.brigade.submit") }));

    expect(await screen.findByText(t("master.brigade.hours_or_quantity"))).toBeTruthy();
    expect(await pending("human:master1")).toHaveLength(0);

    // Both empty -> same error, nothing enqueued
    fireEvent.change(screen.getByLabelText(t("master.brigade.hours")), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByLabelText(t("master.brigade.quantity")), {
      target: { value: "" },
    });
    fireEvent.click(screen.getByRole("button", { name: t("master.brigade.submit") }));

    expect(await screen.findByText(t("master.brigade.hours_or_quantity"))).toBeTruthy();
    expect(await pending("human:master1")).toHaveLength(0);

    // Comma decimal quantity is normalized before enqueue.
    fireEvent.change(screen.getByLabelText(t("master.brigade.quantity")), {
      target: { value: "1,5" },
    });
    fireEvent.click(screen.getByRole("button", { name: t("master.brigade.submit") }));

    await waitFor(async () => {
      const items = await pending("human:master1");
      expect(items).toHaveLength(1);
      expect(items[0]!.body.quantity).toBe("1.5");
    });

    // Quantity cleared, hours "8" -> enqueued with body.hours === "8", no quantity
    fireEvent.change(screen.getByLabelText(t("master.brigade.quantity")), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByLabelText(t("master.brigade.hours")), {
      target: { value: "8" },
    });
    fireEvent.click(screen.getByRole("button", { name: t("master.brigade.submit") }));

    await waitFor(async () => {
      const items = await pending("human:master1");
      expect(items).toHaveLength(2);
      const hoursItem = items.find((item) => item.body.hours === "8");
      expect(hoursItem).toBeDefined();
      expect(hoursItem!.path).toBe("/time-entries");
      expect(hoursItem!.channel).toBe("master");
      expect(hoursItem!.body.source).toBe("master");
      expect("quantity" in hoursItem!.body).toBe(false);
    });

    // Flush and verify authorization header
    await flush({
      owner: "human:master1",
      channel: "master",
      send: makeSender("master"),
      now: Date.now(),
    });

    const postCall = sentCalls.find((c) => c.key === "POST /time-entries");
    expect(postCall).toBeTruthy();
    const authHeader = new Headers(postCall!.init?.headers).get("Authorization");
    expect(authHeader).toBe("Bearer master-token");
  });

  it("approve day summary is a status", async () => {
    setToken("master-token");
    stubFetch({
      "GET /time-entries": {
        status: 200,
        body: [
          {
            id: "entry-1",
            worker_id: "w-1",
            order_id: "ord-1",
            section_id: "sec-1",
            work_date: "2026-11-23",
            hours: "8.00",
            quantity: null,
            started_at: null,
            ended_at: null,
            source: "master",
            status: "pending",
            approved_by: null,
            approved_at: null,
            created_at: "2026-11-23T08:00:00Z",
          },
          {
            id: "entry-2",
            worker_id: "w-1",
            order_id: "ord-1",
            section_id: "sec-1",
            work_date: "2026-11-23",
            hours: "0.00",
            quantity: "1.500",
            started_at: null,
            ended_at: null,
            source: "master",
            status: "pending",
            approved_by: null,
            approved_at: null,
            created_at: "2026-11-23T08:00:00Z",
          },
        ],
      },
      "POST /time-entries/approve": {
        status: 200,
        body: { approved: 3, skipped_own: 1 },
      },
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <DayApproval sectionId="sec-1" today="2026-11-23" />
        </AuthProvider>
      </MemoryRouter>,
    );

    await screen.findAllByRole("button", { name: t("master.reject_entry") });

    // Source label shows "Мастер", not raw "master"
    expect(screen.getAllByText(t("master.day.source_master")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/^master$/)).toBeNull();

    // Hours and quantity formatting
    expect(screen.getByText("8 ч")).toBeTruthy();
    expect(screen.getByText("1,5")).toBeTruthy();
    expect(screen.queryByText(/0\s*ч/)).toBeNull();

    const approveBtn = screen.getByRole("button", { name: t("master.approve_day") });
    fireEvent.click(approveBtn);

    // Confirm dialog
    const confirmBtn = await screen.findByRole("button", { name: t("master.approve_confirm") });
    fireEvent.click(confirmBtn);

    const summary = await screen.findByText(t("master.approved", { approved: 3, skipped: 1 }));
    expect(summary.closest('[role="status"]')).not.toBeNull();
  });

  it("reject requires reason", async () => {
    setToken("master-token");
    let rejectedBody: { reason?: string } | null = null;
    stubFetch({
      "GET /time-entries": {
        status: 200,
        body: [
          {
            id: "entry-1",
            worker_id: "w-1",
            order_id: "ord-1",
            section_id: "sec-1",
            work_date: "2026-11-23",
            hours: "8.00",
            quantity: null,
            started_at: null,
            ended_at: null,
            source: "master",
            status: "pending",
            approved_by: null,
            approved_at: null,
            created_at: "2026-11-23T08:00:00Z",
          },
        ],
      },
      "POST /time-entries/entry-1/reject": (init) => {
        rejectedBody = JSON.parse(init?.body as string);
        return { status: 409, body: { error: "already_decided" } };
      },
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <DayApproval sectionId="sec-1" today="2026-11-23" />
        </AuthProvider>
      </MemoryRouter>,
    );

    const rejectBtn = await screen.findByRole("button", { name: t("master.reject_entry") });
    fireEvent.click(rejectBtn);

    // Dialog opens with textarea for reason
    const submitRejectBtn = await screen.findByRole("button", { name: t("master.reject_confirm") });
    const reasonInput = screen.getByLabelText(t("master.reject_reason"));

    // Empty reason should not submit
    fireEvent.click(submitRejectBtn);
    expect(rejectedBody).toBeNull();

    // With reason
    fireEvent.change(reasonInput, { target: { value: "Брак детали" } });
    fireEvent.click(submitRejectBtn);

    await waitFor(() => {
      expect(rejectedBody).toEqual({ reason: "Брак детали" });
    });
    expect(await screen.findByText(errorText(new ApiError(409, "already_decided", null)))).toBeTruthy();
  });

  it("badge print in cockpit has one main", async () => {
    setToken("master-token");
    const secret = "test-secret-43chars-urlsafe-badge-secret-12";
    stubFetch({
      "POST /workers/w-1/badge": {
        status: 201,
        body: { worker_id: "w-1", badge: secret, issued_at: "2026-11-23T10:00:00Z" },
      },
    });

    const { unmount: initialUnmount } = render(
      <MemoryRouter initialEntries={["/w/master"]}>
        <LocationProbe />
        <Routes>
          <Route
            path="/w/master"
            element={<IssueBadgeButton worker={SAMPLE_WORKER} printPath="/w/master/badge" />}
          />
          <Route path="/w/master/badge" element={<BadgePrintPage />} />
        </Routes>
      </MemoryRouter>,
    );

    const issueBtn = screen.getByRole("button", { name: t("credentials.issue_badge") });
    fireEvent.click(issueBtn);

    // Confirm dialog warns about old badge
    expect(screen.getByText(t("credentials.issue_badge_warning"))).toBeTruthy();
    const confirmBtn = screen.getByRole("button", { name: t("credentials.issue_badge_confirm") });
    fireEvent.click(confirmBtn);

    // After issue, QR code is displayed with secret in data-qr-text
    const qrEl = await screen.findByRole("img", { name: t("credentials.badge_title") });
    expect(qrEl.getAttribute("data-qr-text")).toContain(secret);

    // Location state probe should have no secret (it was cleared via replaceState)
    await waitFor(() => {
      const probe = screen.getByTestId("location-state");
      expect(probe.textContent).toBe("null");
    });

    const urlProbe = screen.getByTestId("location-url");
    expect(urlProbe.textContent).toBe("/w/master/badge");
    expect(urlProbe.textContent).not.toContain(secret);
    expect(window.location.href).not.toContain(secret);
    initialUnmount();

    const cockpit = render(
      <MemoryRouter initialEntries={[{ pathname: "/w/master/badge", state: { secret, worker: SAMPLE_WORKER, origin: "http://testserver" } }]}>
        <main><InShellContext.Provider value={true}><BadgePrintPage /></InShellContext.Provider></main>
      </MemoryRouter>,
    );
    expect(document.querySelectorAll("main").length).toBe(1);
    expect(screen.getByText(SAMPLE_WORKER.full_name)).toBeTruthy();
    expect(screen.getByRole("img", { name: t("credentials.badge_title") })).toBeTruthy();
    cockpit.unmount();

    // Opening print page directly without state shows badge_shown
    const { unmount } = render(
      <MemoryRouter initialEntries={["/w/master/badge"]}>
        <BadgePrintPage />
      </MemoryRouter>,
    );
    expect(screen.getByText(t("credentials.badge_shown"))).toBeTruthy();
    expect(document.querySelectorAll("main").length).toBe(1);
    unmount();
  });

  it("badge print outside cockpit has one main", () => {
    const { unmount } = render(
      <MemoryRouter initialEntries={[{ pathname: "/w/master/badge", state: { secret: "secret", worker: SAMPLE_WORKER, origin: "http://testserver" } }]}>
        <BadgePrintPage />
      </MemoryRouter>,
    );
    expect(document.querySelectorAll("main").length).toBe(1);
    unmount();
  });

  it("pin dialog validates 4-6 digits", async () => {
    setToken("master-token");
    let putPinBody: { pin?: string } | null = null;
    let shouldFail403 = true;
    stubFetch({
      "PUT /workers/w-1/pin": (init) => {
        putPinBody = JSON.parse(init?.body as string);
        if (shouldFail403) {
          return { status: 403, body: { error: "section_forbidden" } };
        }
        return { status: 200, body: { worker_id: "w-1", pin_set_at: "2026-11-23T10:00:00Z" } };
      },
    });

    const onDone = vi.fn();
    const onClose = vi.fn();

    render(
      <PinDialog worker={SAMPLE_WORKER} open={true} onClose={onClose} onDone={onDone} />,
    );

    const input = screen.getByLabelText(t("credentials.pin_label"));
    const submitBtn = screen.getByRole("button", { name: t("credentials.pin_submit") });

    // "12" -> error at field
    fireEvent.change(input, { target: { value: "12" } });
    fireEvent.click(submitBtn);

    expect(await screen.findByText(t("credentials.pin_invalid"))).toBeTruthy();
    expect(putPinBody).toBeNull();

    // "4826" -> server returns 403 section_forbidden -> error at field
    fireEvent.change(input, { target: { value: "4826" } });
    fireEvent.click(submitBtn);

    expect(await screen.findByText(t("errors.section_forbidden"))).toBeTruthy();
    expect(onDone).not.toHaveBeenCalled();

    // Now succeeds
    shouldFail403 = false;
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(putPinBody).toEqual({ pin: "4826" });
      expect(onDone).toHaveBeenCalled();
    });
  });

  it("tablet revoke confirm", async () => {
    setToken("master-token");
    let revoked = false;
    stubFetch({
      "GET /tablets": () => ({
        status: 200,
        body: [
          {
            ...SAMPLE_TABLET,
            revoked_at: revoked ? "2026-11-23T12:00:00Z" : null,
          },
        ],
      }),
      "POST /tablets/tab-1/revoke": () => {
        revoked = true;
        return {
          status: 200,
          body: { ...SAMPLE_TABLET, revoked_at: "2026-11-23T12:00:00Z" },
        };
      },
    });

    render(
      <MemoryRouter>
        <TabletsList sectionId="sec-1" />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Планшет участка 1")).toBeTruthy();
    expect(screen.getByText(t("credentials.tablet_active"))).toBeTruthy();

    const revokeBtn = screen.getByRole("button", { name: t("credentials.tablet_revoke") });
    fireEvent.click(revokeBtn);

    const confirmBtn = await screen.findByRole("button", { name: t("credentials.tablet_revoke_confirm") });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(screen.getByText(t("credentials.tablet_revoked"))).toBeTruthy();
    });
  });

  it("master date defaults to shop day", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-04T21:30:00Z"));
    setToken("master-token");

    let resolveWorkerMe!: (res: Response) => void;
    const workerMePromise = new Promise<Response>((resolve) => {
      resolveWorkerMe = resolve;
    });

    stubFetch({
      "GET /auth/me": {
        status: 200,
        body: { ...authMe, login: "master1", role: "master", section_id: "sec-1" },
      },
      "GET /workers": { status: 200, body: [SAMPLE_WORKER] },
      "GET /worker/orders": { status: 200, body: [] },
      "GET /time-entries": { status: 200, body: [] },
      "GET /tablets": { status: 200, body: [SAMPLE_TABLET] },
    });

    const origFetch = globalThis.fetch;
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes("/worker/me")) {
          return workerMePromise;
        }
        return origFetch(input, init);
      }),
    );

    render(
      <MemoryRouter initialEntries={["/w/master"]}>
        <AuthProvider>
          <Routes>
            <Route path="/w/*" element={<WorkerApp />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(t("block.loading"))).toBeTruthy();
    expect(screen.queryByLabelText(new RegExp(t("master.brigade.date")))).toBeNull();

    resolveWorkerMe(
      new Response(
        JSON.stringify({
          kind: "human",
          worker: null,
          tablet: null,
          today: "2026-11-04",
          timezone: "Europe/Moscow",
          sections: [{ id: "sec-1", name: "Участок 1", position: 1 }],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const brigadeDate = (await screen.findByLabelText(
      new RegExp(t("master.brigade.date")),
    )) as HTMLInputElement;
    expect(brigadeDate.value).toBe("2026-11-05");

    fireEvent.click(screen.getByRole("tab", { name: t("master.tabs.day") }));

    const dayDate = (await screen.findByLabelText(
      new RegExp(t("master.day.date")),
    )) as HTMLInputElement;
    expect(dayDate.value).toBe("2026-11-05");
  });

  it("master date follows shop day across midnight", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-04T20:59:00Z"));
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    setToken("master-token");
    stubFetch({
      "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master", section_id: "sec-1" } },
      "GET /worker/me": {
        status: 200,
        body: { kind: "human", worker: null, tablet: null, today: "2026-11-04", timezone: "Europe/Moscow", sections: [{ id: "sec-1", name: "Участок 1", position: 1 }] },
      },
      "GET /workers": { status: 200, body: [SAMPLE_WORKER] },
      "GET /worker/orders": { status: 200, body: [] },
      "GET /time-entries": { status: 200, body: [] },
      "GET /tablets": { status: 200, body: [SAMPLE_TABLET] },
    });

    render(<MemoryRouter initialEntries={["/w/master"]}><AuthProvider><Routes><Route path="/w/*" element={<WorkerApp />} /></Routes></AuthProvider></MemoryRouter>);
    const brigadeDate = (await screen.findByLabelText(new RegExp(t("master.brigade.date")))) as HTMLInputElement;
    expect(brigadeDate.value).toBe("2026-11-04");

    vi.setSystemTime(new Date("2026-11-04T21:01:00Z"));
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() => expect(brigadeDate.value).toBe("2026-11-05"));

    fireEvent.change(brigadeDate, { target: { value: "2026-11-01" } });
    vi.setSystemTime(new Date("2026-11-05T21:01:00Z"));
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() => expect(brigadeDate.value).toBe("2026-11-01"));

    fireEvent.click(screen.getByRole("tab", { name: t("master.tabs.day") }));
    const dayDate = (await screen.findByLabelText(new RegExp(t("master.day.date")))) as HTMLInputElement;
    expect(dayDate.value).toBe("2026-11-06");
    vi.setSystemTime(new Date("2026-11-06T21:01:00Z"));
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() => expect(dayDate.value).toBe("2026-11-07"));
    await waitFor(() => {
      const urls = vi.mocked(globalThis.fetch).mock.calls.map(([input]) => String(input));
      expect(urls.some((url) => url.includes("work_date=2026-11-07"))).toBe(true);
    });
    vi.useRealTimers();
  });

  it("master sees 'Ждут приёмки' of his section without his own task", async () => {
    setToken("master-token");
    const task = (id: string, workerId: string, text: string) => ({
      id, worker_id: workerId, section_id: "sec-1", order_id: null, task_date: "2026-11-23", position: 1, text,
      norm_hours: null, status: "submitted", worker_name: "Иванов", order_number: null, section_name: "Участок 1", hours: "1",
    });
    const calls = stubFetch({
      "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master", section_id: "sec-1", worker_id: "w-me" } },
      "GET /worker/me": {
        status: 200,
        body: { kind: "human", worker: null, tablet: null, today: "2026-11-23", timezone: "Europe/Moscow", sections: [{ id: "sec-1", name: "Участок 1", position: 1 }] },
      },
      "GET /workers": { status: 200, body: [SAMPLE_WORKER] },
      "GET /time-entries": { status: 200, body: [] },
      "GET /tasks": {
        status: 200,
        body: { date: "2026-11-23", tasks: [], tails: [], awaiting: [task("t-1", "w-1", "Чужое задание"), task("t-2", "w-me", "Своё задание")] },
      },
      "POST /tasks/t-1/accept": { status: 200, body: task("t-1", "w-1", "Чужое задание") },
    });
    render(
      <MemoryRouter initialEntries={["/w/master"]}>
        <AuthProvider>
          <Routes>
            <Route path="/w/*" element={<WorkerApp />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByRole("tab", { name: t("master.tabs.day") }));
    expect(await screen.findByText("Чужое задание")).toBeTruthy();
    expect(screen.queryByText("Своё задание")).toBeNull();
    expect(screen.getByRole("button", { name: "Вернуть" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Принять" }));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /tasks/t-1/accept")).toBe(true));
  });

  it("after accepting a task the day block rereads the marks", async () => {
    setToken("master-token");
    const task = {
      id: "t-1", worker_id: "w-1", section_id: "sec-1", order_id: null, task_date: "2026-11-23", position: 1, text: "Чужое задание",
      norm_hours: null, status: "submitted", worker_name: "Иванов", order_number: null, section_name: "Участок 1", hours: "1",
    };
    const calls = stubFetch({
      "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master", section_id: "sec-1", worker_id: "w-me" } },
      "GET /worker/me": {
        status: 200,
        body: { kind: "human", worker: null, tablet: null, today: "2026-11-23", timezone: "Europe/Moscow", sections: [{ id: "sec-1", name: "Участок 1", position: 1 }] },
      },
      "GET /workers": { status: 200, body: [SAMPLE_WORKER] },
      "GET /time-entries": { status: 200, body: [] },
      "GET /tasks": { status: 200, body: { date: "2026-11-23", tasks: [], tails: [], awaiting: [task] } },
      "POST /tasks/t-1/accept": { status: 200, body: task },
    });
    render(
      <MemoryRouter initialEntries={["/w/master"]}>
        <AuthProvider>
          <Routes>
            <Route path="/w/*" element={<WorkerApp />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByRole("tab", { name: t("master.tabs.day") }));
    await screen.findByText("Чужое задание");
    await waitFor(() => expect(calls.filter((c) => c.key === "GET /time-entries").length).toBeGreaterThan(0));
    const before = calls.filter((c) => c.key === "GET /time-entries").length;
    fireEvent.click(screen.getByRole("button", { name: "Принять" }));
    await waitFor(() => expect(calls.filter((c) => c.key === "GET /time-entries").length).toBeGreaterThan(before));
  });
});
