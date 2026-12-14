import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, errorText } from "../api/client";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { resetBuildVersion } from "../feedback/version";
import { t } from "../i18n/t";
import { type StubCall, stubFetch, type StubRoutes } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import { openWorkerDb, waitTx } from "./db";
import { setDeviceToken } from "./device-session";
import { enqueueAll, flush, isFileItem, pending, type QueueItem, rejectedItems } from "./queue";
import { makeSender } from "./worker-client";
import WorkerApp from "./worker-app";

const WORKER = { id: "w-1", full_name: "Петров П.П.", personnel_no: "00-007", section_id: "s-1", scheme: "hourly" };

const me = (kind: "worker" | "tablet") => ({
  kind,
  worker: kind === "worker" ? WORKER : null,
  tablet: kind === "tablet" ? { id: "tab-1", label: "Планшет 1", section_id: "s-1" } : null,
  today: "2026-11-05",
  timezone: "Europe/Moscow",
  sections: [{ id: "s-1", name: "Участок 1", position: 1 }],
});

// Bytes are built here: a PDF signature and a PNG signature, the rest zeros.
function pdfBytes(size = 64): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(size);
  bytes.set([0x25, 0x50, 0x44, 0x46, 0x2d]);
  return bytes;
}

function pngBytes(size = 32): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(size);
  bytes.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  return bytes;
}

function pdfFile(name: string, size = 64): File {
  return new File([pdfBytes(size)], name, { type: "application/pdf" });
}

function goesOffline() {
  const net = { online: true };
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => net.online);
  return net;
}

let calls: StubCall[] = [];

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

function fileInput(dialog: HTMLElement): HTMLInputElement {
  return dialog.querySelector('input[type="file"]:not([capture])') as HTMLInputElement;
}

async function sendWithFiles(user: ReturnType<typeof userEvent.setup>, text: string, files: File[]) {
  await user.click(await screen.findByRole("button", { name: t("feedback.open") }));
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("radio", { name: t("feedback.kind.bug") }));
  await user.type(within(dialog).getByLabelText(t("feedback.text")), text);
  await user.upload(fileInput(dialog), files);
  for (const file of files) expect(await within(dialog).findByText(file.name)).toBeTruthy();
  await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
  return dialog;
}

function feedbackItem(id: string, owner = "worker:w-1"): Pick<QueueItem, "id" | "channel" | "owner" | "path" | "body"> {
  return {
    id,
    channel: "worker",
    owner,
    path: "/worker/feedback",
    body: { id, kind: "bug", text: "Не видно кнопку", screen: "/w/", app: "worker" },
  };
}

function fileItem(id: string, feedbackId: string, name: string, bytes: Uint8Array, mime = "application/pdf") {
  return {
    id,
    channel: "worker" as const,
    owner: "worker:w-1",
    path: `/worker/feedback/${feedbackId}/files` as const,
    body: { id, feedback_id: feedbackId, name, mime, bytes: bytes.buffer.slice(0) as ArrayBuffer },
  };
}

describe("worker feedback attachments through the queue", () => {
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

  it("feedback and its files are queued in one go, feedback first", async () => {
    const net = goesOffline();
    setDeviceToken("worker", "worker-token");
    const user = renderWorker("/w/hours", {
      "GET /worker/me": { status: 200, body: me("worker") },
      "GET /worker/orders": { status: 200, body: [] },
    });
    await screen.findByRole("button", { name: t("feedback.open") });
    net.online = false;
    const dialog = await sendWithFiles(user, "Таймер мигает", [pdfFile("акт.pdf", 100), pdfFile("смета.pdf", 200)]);
    expect(await within(dialog).findByText(t("feedback.will_send"))).toBeTruthy();
    const queued = await pending("worker:w-1");
    expect(queued).toHaveLength(3);
    const [feedback, first, second] = queued as [QueueItem, QueueItem, QueueItem];
    expect(feedback).toMatchObject({ path: "/worker/feedback", channel: "worker" });
    expect(isFileItem(feedback)).toBe(false);
    for (const [item, name, size] of [[first, "акт.pdf", 100], [second, "смета.pdf", 200]] as const) {
      expect(isFileItem(item)).toBe(true);
      expect(item).toMatchObject({ channel: "worker", owner: "worker:w-1", path: `/worker/feedback/${feedback.id}/files` });
      expect(item.body).toMatchObject({ id: item.id, feedback_id: feedback.id, name, mime: "application/pdf" });
      const bytes = new Uint8Array(item.body.bytes as ArrayBuffer);
      expect(bytes.byteLength).toBe(size);
      expect([...bytes.slice(0, 5)]).toEqual([0x25, 0x50, 0x44, 0x46, 0x2d]);
    }
    expect(feedback.createdAt).toBeLessThan(first.createdAt);
    expect(first.createdAt).toBeLessThan(second.createdAt);
  });

  it("queued feedback and its files are not shown as queued marks on the hours page", async () => {
    setDeviceToken("worker", "worker-token");
    // In backoff for a minute: the flush leaves them in the queue.
    await enqueueAll([feedbackItem("fb-1"), fileItem("f-1", "fb-1", "акт.pdf", pdfBytes())], Date.now() + 60_000);
    renderWorker("/w/hours", {
      "GET /worker/me": { status: 200, body: me("worker") },
      "GET /worker/orders": { status: 200, body: [] },
    });
    await screen.findByRole("button", { name: t("feedback.open") });
    await waitFor(() => expect(pending("worker:w-1")).resolves.toHaveLength(2));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByText(t("worker.hours.status_queued"))).toBeNull();
  });

  it("offline: files wait behind the feedback in backoff", async () => {
    await enqueueAll(
      [feedbackItem("fb-1"), fileItem("f-1", "fb-1", "скрин.png", pngBytes(), "image/png"), fileItem("f-2", "fb-1", "акт.pdf", pdfBytes())],
      1000,
    );
    const seen: string[] = [];
    let up = false;
    const send = async (item: QueueItem) => {
      seen.push(item.id);
      return up ? { status: 201, code: null } : { status: 0, code: null };
    };
    expect(await flush({ owner: "worker:w-1", send, now: 2000 })).toMatchObject({ sent: 0, stopped: "backoff" });
    expect(seen).toEqual(["fb-1"]);
    // Still in backoff: nothing goes, files included.
    expect(await flush({ owner: "worker:w-1", send, now: 3000 })).toMatchObject({ sent: 0, stopped: "backoff" });
    expect(seen).toEqual(["fb-1"]);
    up = true;
    expect(await flush({ owner: "worker:w-1", send, now: 2000 + 60_000 })).toMatchObject({ sent: 3, stopped: "done" });
    expect(seen).toEqual(["fb-1", "fb-1", "f-1", "f-2"]);
  });

  it("file item is sent as multipart with its id and bytes", async () => {
    setDeviceToken("tablet", "tablet-token");
    const posted: { path: string; init: RequestInit | undefined }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        posted.push({ path: new URL(String(input), "http://127.0.0.1").pathname, init });
        const form = init?.body as FormData;
        return new Response(JSON.stringify({ id: form.get("id"), name: "акт.pdf" }), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    const source = fileItem("f-9", "fb-9", "акт.pdf", pdfBytes(48));
    const item: QueueItem = { ...source, channel: "tablet", owner: "tablet:tab-1", createdAt: 1, attempts: 0, nextAt: 1 };
    expect(await makeSender("tablet")(item)).toEqual({ status: 201, code: null });
    expect(posted).toHaveLength(1);
    expect(posted[0]!.path).toBe("/api/v1/worker/feedback/fb-9/files");
    const init = posted[0]!.init!;
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer tablet-token");
    expect(new Headers(init.headers).get("Content-Type")).toBeNull();
    const form = init.body as FormData;
    expect(form).toBeInstanceOf(FormData);
    expect(form.get("id")).toBe("f-9");
    const file = form.get("file") as File;
    expect(file.name).toBe("акт.pdf");
    expect(file.type).toBe("application/pdf");
    const bytes = new Uint8Array(await file.arrayBuffer());
    expect(bytes.byteLength).toBe(48);
    expect([...bytes.slice(0, 5)]).toEqual([0x25, 0x50, 0x44, 0x46, 0x2d]);
  });

  it("master files go to /feedback/{id}/files with the office token", async () => {
    setToken("office-token");
    const user = renderWorker("/w/master", {
      "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master", section_id: "s-1" } },
      "GET /worker/me": { status: 200, body: { ...me("worker"), kind: "human", worker: null } },
      "GET /workers": { status: 200, body: [] },
      "POST /feedback": (init) => ({ status: 201, body: JSON.parse(String(init?.body)) }),
    });
    const files: { path: string; id: string; name: string; auth: string | null }[] = [];
    const stub = globalThis.fetch;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input), "http://127.0.0.1").pathname;
        if (/\/files$/.test(path) && init?.method === "POST") {
          const form = init.body as FormData;
          const file = form.get("file") as File;
          files.push({ path, id: String(form.get("id")), name: file.name, auth: new Headers(init.headers).get("Authorization") });
          return new Response(JSON.stringify({ id: form.get("id") }), { status: 201, headers: { "Content-Type": "application/json" } });
        }
        return stub(input, init);
      }),
    );
    await sendWithFiles(user, "Список бригады обрезан", [pdfFile("бригада.pdf")]);
    await waitFor(() => expect(pending("human:master1")).resolves.toHaveLength(0));
    const feedback = calls.filter((call) => call.key === "POST /feedback").map((call) => JSON.parse(String(call.init?.body)));
    expect(feedback).toHaveLength(1);
    expect(files).toHaveLength(1);
    expect(files[0]).toMatchObject({
      path: `/api/v1/feedback/${feedback[0].id}/files`,
      name: "бригада.pdf",
      auth: "Bearer office-token",
    });
    expect(calls.some((call) => call.key.startsWith("POST /worker/feedback"))).toBe(false);
  });

  it("rejected attachment shows its name, reason and remove", async () => {
    setDeviceToken("worker", "worker-token");
    const db = await openWorkerDb();
    const tx = db.transaction("rejected", "readwrite");
    tx.objectStore("rejected").put({
      ...fileItem("f-1", "fb-1", "скрин.png", pngBytes(), "image/png"),
      createdAt: 1, attempts: 0, nextAt: 1, status: 422, code: "feedback_files_limit", rejectedAt: 2,
    });
    await waitTx(tx);
    db.close();
    renderWorker("/w/rejected", {
      "GET /worker/me": { status: 200, body: me("worker") },
      "GET /worker/orders": { status: 200, body: [] },
    });
    expect(await screen.findByText(t("worker.rejected.feedback_file", { name: "скрин.png" }))).toBeTruthy();
    expect(screen.getByText(errorText(new ApiError(422, "feedback_files_limit", null)))).toBeTruthy();
    expect(screen.queryByText(t("worker.rejected.order_unknown"))).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: t("worker.rejected.feedback_remove") }));
    expect(await screen.findByText(t("worker.rejected.empty"))).toBeTruthy();
    expect(await rejectedItems("worker:w-1")).toHaveLength(0);
  });

  it("a refused file goes to rejected alone: the feedback keeps its id and is not queued again", async () => {
    await enqueueAll([feedbackItem("fb-1"), fileItem("f-1", "fb-1", "акт.pdf", pdfBytes())], 1000);
    const seen: string[] = [];
    const send = async (item: QueueItem) => {
      seen.push(`${item.path} ${String(item.body.id)}`);
      return isFileItem(item) ? { status: 409, code: "feedback_conflict" } : { status: 201, code: null };
    };
    expect(await flush({ owner: "worker:w-1", send, now: 2000 })).toMatchObject({ sent: 1, rejected: 1, stopped: "done" });
    expect(seen).toEqual(["/worker/feedback fb-1", "/worker/feedback/fb-1/files f-1"]);
    expect(await pending("worker:w-1")).toHaveLength(0);
    const rejected = await rejectedItems("worker:w-1");
    expect(rejected.map((item) => [item.id, item.path, item.code])).toEqual([["f-1", "/worker/feedback/fb-1/files", "feedback_conflict"]]);
  });

  it("repeat enqueue of the same ids adds nothing", async () => {
    const items = [feedbackItem("fb-1"), fileItem("f-1", "fb-1", "акт.pdf", pdfBytes())];
    await enqueueAll(items, 1000);
    await enqueueAll(items, 5000);
    const queued = await pending("worker:w-1");
    expect(queued.map((item) => [item.id, item.createdAt])).toEqual([["fb-1", 1000], ["f-1", 1001]]);
  });
});
