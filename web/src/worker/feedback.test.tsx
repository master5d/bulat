import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { resetBuildVersion } from "../feedback/version";
import { t } from "../i18n/t";
import { type StubCall, stubFetch, type StubRoutes } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import { setDeviceToken } from "./device-session";
import { ApiError, errorText } from "../api/client";
import { openWorkerDb, waitTx } from "./db";
import { pending, type RejectedItem, rejectedItems } from "./queue";
import WorkerApp from "./worker-app";

const WORKER = { id: "w-1", full_name: "Иванов И.И.", personnel_no: "00-001", section_id: "s-1", scheme: "hourly" };

const me = (kind: "worker" | "tablet") => ({
  kind,
  worker: kind === "worker" ? WORKER : null,
  tablet: kind === "tablet" ? { id: "tab-1", label: "Планшет 1", section_id: "s-1" } : null,
  today: "2026-11-05",
  timezone: "Europe/Moscow",
  sections: [{ id: "s-1", name: "Участок 1", position: 1 }],
});

// The app loads online (the device learns who it is), then the network drops before the message is sent.
function goesOffline() {
  const net = { online: true };
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => net.online);
  return net;
}

let calls: StubCall[] = [];

function posts(key: string): Record<string, unknown>[] {
  return calls.filter((call) => call.key === key).map((call) => JSON.parse(String(call.init?.body)));
}

function renderWorker(path: string, routes: StubRoutes) {
  calls = stubFetch({ "GET /health": { status: 200, body: { status: "ok", version: "abc1234" } }, ...routes });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
  return user;
}

async function sendFeedback(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.click(await screen.findByRole("button", { name: t("feedback.open") }));
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("radio", { name: t("feedback.kind.bug") }));
  await user.type(within(dialog).getByLabelText(t("feedback.text")), text);
  await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
  return dialog;
}

const REJECTED_TEXT = "Кнопка «Стоп» не нажимается в перчатках";

// A feedback the server turned down (403/422/409) lies in the rejected store: it has no worker, order or section.
async function seedRejectedFeedback(item: Pick<RejectedItem, "channel" | "owner" | "path">) {
  const db = await openWorkerDb();
  const tx = db.transaction("rejected", "readwrite");
  tx.objectStore("rejected").put({
    id: "fb-1",
    ...item,
    body: { id: "fb-1", kind: "bug", text: REJECTED_TEXT, screen: "/w/", app: item.channel === "master" ? "master" : "worker" },
    createdAt: 1, attempts: 0, nextAt: 1, status: 409, code: "feedback_conflict", rejectedAt: 2,
  });
  await waitTx(tx);
  db.close();
}

// The card shows the kind and the whole text (so it can be copied), the reason, and "Убрать" takes it off the queue.
async function removeRejectedFeedback(owner: string) {
  expect(await screen.findByText(REJECTED_TEXT)).toBeTruthy();
  expect(screen.getByText(t("worker.rejected.feedback", { kind: t("feedback.kind.bug") }))).toBeTruthy();
  expect(screen.getByText(errorText(new ApiError(409, "feedback_conflict", null)))).toBeTruthy();
  expect(screen.queryByText(t("worker.rejected.order_unknown"))).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: t("worker.rejected.feedback_remove") }));
  expect(await screen.findByText(t("worker.rejected.empty"))).toBeTruthy();
  expect(await rejectedItems(owner)).toHaveLength(0);
  expect(await screen.findByText(t("worker.queue.synced"))).toBeTruthy();
}

describe("worker feedback", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    const idb = new IDBFactory();
    globalThis.indexedDB = idb;
    window.indexedDB = idb;
    resetBuildVersion();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("worker feedback goes to queue offline and shows will-send words", async () => {
    const net = goesOffline();
    setDeviceToken("worker", "worker-token");
    const user = renderWorker("/w/hours", {
      "GET /worker/me": { status: 200, body: me("worker") },
      "GET /worker/orders": { status: 200, body: [] },
    });
    await screen.findByRole("button", { name: t("feedback.open") });
    net.online = false;
    const dialog = await sendFeedback(user, "Таймер не видно на солнце");
    expect(await within(dialog).findByText(t("feedback.will_send"))).toBeTruthy();
    const queued = await pending("worker:w-1");
    expect(queued).toHaveLength(1);
    const item = queued[0]!;
    expect(item).toMatchObject({ channel: "worker", owner: "worker:w-1", path: "/worker/feedback" });
    expect(item.body).toMatchObject({ kind: "bug", text: "Таймер не видно на солнце", screen: "/w/hours", app: "worker" });
    expect(item.body.id).toBe(item.id);
  });

  it("tablet feedback goes to the tablet queue after the worker signs in", async () => {
    const net = goesOffline();
    setDeviceToken("tablet", "tablet-token");
    const user = renderWorker("/w/", {
      "GET /worker/me": { status: 200, body: me("tablet") },
      "GET /worker/tablet/roster": { status: 200, body: [] },
      "GET /worker/orders": { status: 200, body: [] },
      "POST /worker/tablet/pin": { status: 200, body: { worker: WORKER, summary: null } },
    });
    await screen.findByLabelText(t("worker.pin"));
    // Before a worker signs in at the tablet there is no button.
    expect(screen.queryByRole("button", { name: t("feedback.open") })).toBeNull();
    fireEvent.change(screen.getByLabelText(/табельный/i), { target: { value: "00-001" } });
    fireEvent.change(screen.getByLabelText(t("worker.pin")), { target: { value: "1234" } });
    fireEvent.click(screen.getByRole("button", { name: /войти/i }));
    expect(await screen.findByText(WORKER.full_name)).toBeTruthy();
    net.online = false;
    const dialog = await sendFeedback(user, "Не тот участок");
    expect(await within(dialog).findByText(t("feedback.will_send"))).toBeTruthy();
    const queued = await pending("tablet:tab-1");
    expect(queued).toHaveLength(1);
    expect(queued[0]).toMatchObject({ channel: "tablet", path: "/worker/feedback" });
    expect(queued[0]!.body).toMatchObject({ app: "worker", screen: "/w/" });
  });

  it("master feedback uses /feedback channel", async () => {
    const net = goesOffline();
    setToken("master-token");
    const user = renderWorker("/w/master", {
      "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master", section_id: "s-1" } },
      "GET /worker/me": { status: 200, body: { ...me("worker"), kind: "human", worker: null } },
      "GET /workers": { status: 200, body: [] },
    });
    await screen.findByRole("button", { name: t("feedback.open") });
    net.online = false;
    const dialog = await sendFeedback(user, "Мало места в списке бригады");
    expect(await within(dialog).findByText(t("feedback.will_send"))).toBeTruthy();
    const queued = await pending("human:master1");
    expect(queued).toHaveLength(1);
    expect(queued[0]).toMatchObject({ channel: "master", path: "/feedback" });
    expect(queued[0]!.body).toMatchObject({ kind: "bug", screen: "/w/master", app: "master" });
  });

  it("online worker feedback is queued and sent with its own id", async () => {
    setDeviceToken("worker", "worker-token");
    const user = renderWorker("/w/", {
      "GET /worker/me": { status: 200, body: me("worker") },
      "GET /worker/orders": { status: 200, body: [] },
      "POST /worker/feedback": (init) => ({ status: 201, body: JSON.parse(String(init?.body)) }),
    });
    const dialog = await sendFeedback(user, "Хорошо бы крупнее цифры");
    expect(await within(dialog).findByText(t("feedback.queued"))).toBeTruthy();
    await waitFor(() => expect(pending("worker:w-1")).resolves.toHaveLength(0));
    const sent = posts("POST /worker/feedback");
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ kind: "bug", text: "Хорошо бы крупнее цифры", app: "worker" });
  });

  it("the POST body id is the id of the queue item, also on a repeat", async () => {
    setDeviceToken("worker", "worker-token");
    let up = false;
    const user = renderWorker("/w/", {
      "GET /worker/me": { status: 200, body: me("worker") },
      "GET /worker/orders": { status: 200, body: [] },
      "POST /worker/feedback": (init) =>
        up ? { status: 201, body: JSON.parse(String(init?.body)) } : { status: 503, body: { error: "unavailable" } },
    });
    await sendFeedback(user, "Хорошо бы крупнее цифры");
    await waitFor(() => expect(posts("POST /worker/feedback")).toHaveLength(1));
    let queued: Awaited<ReturnType<typeof pending>> = [];
    await waitFor(async () => {
      queued = await pending("worker:w-1");
      expect(queued[0]?.attempts).toBe(1);
    });
    const item = queued[0]!;
    expect(posts("POST /worker/feedback")[0]!.id).toBe(item.id);
    up = true;
    window.dispatchEvent(new Event("online"));
    await waitFor(() => expect(pending("worker:w-1")).resolves.toHaveLength(0));
    expect(posts("POST /worker/feedback").map((body) => body.id)).toEqual([item.id, item.id]);
  });

  it("rejected feedback is visible on the rejected page and can be removed (phone)", async () => {
    setDeviceToken("worker", "worker-token");
    await seedRejectedFeedback({ channel: "worker", owner: "worker:w-1", path: "/worker/feedback" });
    renderWorker("/w/rejected", {
      "GET /worker/me": { status: 200, body: me("worker") },
      "GET /worker/orders": { status: 200, body: [] },
    });
    expect(await screen.findByText("отклонена 1")).toBeTruthy();
    await removeRejectedFeedback("worker:w-1");
  });

  it("rejected feedback is visible on the rejected page and can be removed (tablet)", async () => {
    setDeviceToken("tablet", "tablet-token");
    await seedRejectedFeedback({ channel: "tablet", owner: "tablet:tab-1", path: "/worker/feedback" });
    renderWorker("/w/", {
      "GET /worker/me": { status: 200, body: me("tablet") },
      "GET /worker/tablet/roster": { status: 200, body: [] },
      "GET /worker/orders": { status: 200, body: [] },
      "POST /worker/tablet/pin": { status: 200, body: { worker: WORKER, summary: null } },
    });
    await screen.findByLabelText(t("worker.pin"));
    fireEvent.change(screen.getByLabelText(/табельный/i), { target: { value: "00-001" } });
    fireEvent.change(screen.getByLabelText(t("worker.pin")), { target: { value: "1234" } });
    fireEvent.click(screen.getByRole("button", { name: /войти/i }));
    fireEvent.click(await screen.findByText("отклонена 1"));
    await removeRejectedFeedback("tablet:tab-1");
  });

  it("rejected feedback is visible on the rejected page and can be removed (master)", async () => {
    setToken("master-token");
    await seedRejectedFeedback({ channel: "master", owner: "human:master1", path: "/feedback" });
    renderWorker("/w/master", {
      "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master", section_id: "s-1" } },
      "GET /worker/me": { status: 200, body: { ...me("worker"), kind: "human", worker: null } },
      "GET /workers": { status: 200, body: [] },
      "GET /worker/orders": { status: 200, body: [] },
    });
    fireEvent.click(await screen.findByText("отклонена 1"));
    expect(await screen.findByText(REJECTED_TEXT)).toBeTruthy();
    expect(screen.queryByText(t("master.rejected.worker_unknown"))).toBeNull();
    await removeRejectedFeedback("human:master1");
  });

  it("no button before sign-in", async () => {
    renderWorker("/w/", {});
    expect(await screen.findByText(t("worker.how_to_enter"))).toBeTruthy();
    expect(screen.queryByRole("button", { name: t("feedback.open") })).toBeNull();
  });
});
