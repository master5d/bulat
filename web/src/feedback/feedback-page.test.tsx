import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import { resetBuildVersion } from "./version";
import { feedbackTime, type FeedbackRow } from "./feedback-page";

// Invented messages: the shop's own feedback never enters git.
function row(over: Partial<FeedbackRow>): FeedbackRow {
  return {
    id: "00000000-0000-4000-8000-0000000000a1",
    created_at: "2026-12-01T09:00:00Z",
    kind: "bug",
    text: "Тестовый отзыв",
    screen: "/orders",
    app: "office",
    author_kind: "human",
    author: "staff1",
    role: "staff",
    version: "abc1234",
    status: "new",
    status_note: null,
    lab_pulled_at: null,
    files: [],
    ...over,
  };
}

const OLDER = row({ id: "00000000-0000-4000-8000-0000000000a1", created_at: "2026-12-01T09:00:00Z", text: "Старый отзыв" });
const NEWER = row({
  id: "00000000-0000-4000-8000-0000000000a2",
  created_at: "2026-12-03T15:30:00Z",
  kind: "idea",
  text: "Новый отзыв",
  screen: "/w/hours",
  app: "worker",
  author_kind: "worker",
  author: "Иванов",
  role: null,
  version: "def5678",
});
const WORKING = row({ id: "00000000-0000-4000-8000-0000000000a3", status: "in_progress", text: "Отзыв в работе", status_note: "Смотрим" });

// GET /feedback by its query: the stub keys drop the query, so one function answers every filter.
function feedbackReply(rows: FeedbackRow[]) {
  return (url: URL) => {
    const status = url.searchParams.get("status");
    return rows.filter((item) => status === null || item.status === status);
  };
}

function renderAt(path: string, rows: FeedbackRow[], routes: StubRoutes = {}): { calls: StubCall[]; user: ReturnType<typeof userEvent.setup> } {
  setToken("owner-token");
  const answer = feedbackReply(rows);
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /health": { status: 200, body: { status: "ok", version: "abc1234" } },
    ...routes,
  });
  // The stub keys drop the query: wrap it once more to answer GET /feedback by its status.
  const inner = vi.mocked(fetch);
  const keyed = inner.getMockImplementation();
  inner.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://127.0.0.1");
    const method = (init?.method ?? "GET").toUpperCase();
    if (method === "GET" && url.pathname === "/api/v1/feedback" && routes["GET /feedback"] === undefined) {
      calls.push({ key: `GET /feedback?${url.searchParams.toString()}`, init });
      return new Response(JSON.stringify(answer(url)), { status: 200, headers: { "Content-Type": "application/json" } });
    }
    return keyed!(input, init);
  });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  return { calls, user };
}

// Invented attachments: the bytes are made up in the test, the object URLs are stubbed.
const PNG_ID = "00000000-0000-4000-8000-0000000000f1";
const PDF_ID = "00000000-0000-4000-8000-0000000000f2";
const WITH_FILES = row({
  id: "00000000-0000-4000-8000-0000000000b1",
  text: "Отзыв с вложениями",
  files: [
    { id: PNG_ID, name: "снимок-экрана.png", mime: "image/png", size: 4096 },
    { id: PDF_ID, name: "накладная.pdf", mime: "application/pdf", size: 2048 },
  ],
});
const PNG_PATH = `GET /feedback/${WITH_FILES.id}/files/${PNG_ID}`;
const PDF_PATH = `GET /feedback/${WITH_FILES.id}/files/${PDF_ID}`;
const FAKE_BYTES = { status: 200, text: "invented-bytes" };

function stubObjectUrls() {
  let n = 0;
  const create = vi.fn(() => `blob:test-${++n}`);
  const revoke = vi.fn();
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL = create;
    static revokeObjectURL = revoke;
  });
  return { create, revoke };
}

function reads(calls: StubCall[]): string[] {
  return calls.filter((call) => call.key.startsWith("GET /feedback")).map((call) => call.key);
}

function nav() {
  return screen.getByRole("navigation", { name: t("nav.label") });
}

describe("owner feedback page", () => {
  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
    resetBuildVersion();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("lists newest first with kind screen app author time version", async () => {
    renderAt("/feedback", [OLDER, NEWER]);
    const list = await screen.findByRole("list", { name: t("feedback.page.list") });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((item) => within(item).getByText(/отзыв/).textContent)).toEqual(["Новый отзыв", "Старый отзыв"]);
    const first = items[0]!;
    expect(within(first).getByText(t("feedback.kind.idea"))).toBeTruthy();
    expect(within(first).getByText(t("feedback.page.screen", { screen: "/w/hours" }))).toBeTruthy();
    expect(within(first).getByText(t("feedback.app.worker"))).toBeTruthy();
    expect(within(first).getByText(t("feedback.page.author", { who: t("actor.worker", { name: "Иванов" }) }))).toBeTruthy();
    expect(within(first).getByText(feedbackTime(NEWER.created_at))).toBeTruthy();
    expect(within(first).getByText(t("feedback.page.version", { version: "def5678" }))).toBeTruthy();
    const second = items[1]!;
    expect(within(second).getByText(t("feedback.page.author", { who: "staff1" }))).toBeTruthy();
    expect(within(second).getByText(t("feedback.app.office"))).toBeTruthy();
  });

  it("filters by status", async () => {
    const { calls, user } = renderAt("/feedback", [OLDER, WORKING]);
    await screen.findByText("Старый отзыв");
    // New ones by default: the page asks the server for them only.
    expect(reads(calls)).toContain("GET /feedback?status=new&limit=200");
    expect(screen.queryByText("Отзыв в работе")).toBeNull();
    const tabs = screen.getByRole("tablist", { name: t("feedback.page.filter_label") });
    await user.click(within(tabs).getByRole("tab", { name: t("feedback.status.in_progress") }));
    expect(await screen.findByText("Отзыв в работе")).toBeTruthy();
    expect(screen.getByText(t("feedback.page.note_value", { note: "Смотрим" }))).toBeTruthy();
    expect(screen.queryByText("Старый отзыв")).toBeNull();
    expect(reads(calls)).toContain("GET /feedback?status=in_progress&limit=200");
    await user.click(within(tabs).getByRole("tab", { name: t("feedback.page.tab.all") }));
    expect(await screen.findByText("Старый отзыв")).toBeTruthy();
    expect(screen.getByText("Отзыв в работе")).toBeTruthy();
    expect(reads(calls)).toContain("GET /feedback?limit=200");
  });

  it("changes status with note", async () => {
    const puts: unknown[] = [];
    const rows = [OLDER];
    const { calls, user } = renderAt("/feedback", rows, {
      [`PUT /feedback/${OLDER.id}/status`]: (init) => {
        const body = JSON.parse(String(init?.body)) as { status: FeedbackRow["status"]; note?: string };
        puts.push(body);
        rows[0] = { ...OLDER, status: body.status, status_note: body.note ?? null };
        return { status: 200, body: rows[0] };
      },
    });
    const item = (await screen.findByText("Старый отзыв")).closest("li")!;
    await screen.findByRole("link", { name: t("feedback.nav_count", { count: "1" }) });
    await user.click(within(item).getByRole("button", { name: t("feedback.page.change") }));
    const dialog = await screen.findByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText(t("feedback.page.status")), "done");
    await user.type(within(dialog).getByLabelText(t("feedback.page.note")), "  Исправлено  ");
    const before = reads(calls).length;
    await user.click(within(dialog).getByRole("button", { name: t("feedback.page.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(puts).toEqual([{ status: "done", note: "Исправлено" }]);
    // The list and the counter in the nav read again: the done one leaves the list of new ones.
    await waitFor(() => expect(screen.queryByText("Старый отзыв")).toBeNull());
    expect(reads(calls).length).toBeGreaterThanOrEqual(before + 2);
    // The nav counter is gone: the link is the bare label, without the count of new ones.
    await waitFor(() => expect(screen.getByRole("link", { name: t("nav.feedback") })).toBeTruthy());
    expect(screen.queryByText(t("feedback.nav_count", { count: "1" }))).toBeNull();
  });

  it("status without note sends no note and a refusal is said in words", async () => {
    const puts: unknown[] = [];
    const { user } = renderAt("/feedback", [OLDER], {
      [`PUT /feedback/${OLDER.id}/status`]: (init) => {
        puts.push(JSON.parse(String(init?.body)));
        return { status: 404, body: { error: "not_found" } };
      },
    });
    const item = (await screen.findByText("Старый отзыв")).closest("li")!;
    await user.click(within(item).getByRole("button", { name: t("feedback.page.change") }));
    const dialog = await screen.findByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText(t("feedback.page.status")), "in_progress");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.page.save") }));
    expect(await within(dialog).findByRole("alert")).toBeTruthy();
    expect(puts).toEqual([{ status: "in_progress" }]);
  });

  it("nav shows count of new for owner only", async () => {
    const { calls } = renderAt("/orders", [OLDER, NEWER, WORKING], { "GET /orders": { status: 200, body: [] } });
    const link = await within(await screen.findByRole("navigation", { name: t("nav.label") })).findByRole("link", { name: t("feedback.nav_count", { count: 2 }) });
    expect(link.getAttribute("href")).toBe("/feedback");
    expect(within(link).getByText("2")).toBeTruthy();
    expect(reads(calls)).toContain("GET /feedback?status=new&limit=500");
    // The counter reads again with the read screens: focus brings a silent read.
    const before = reads(calls).length;
    act(() => {
      fireEvent.focus(window);
    });
    await waitFor(() => expect(reads(calls).length).toBeGreaterThan(before));
  });

  it("nav shows the bare link when nothing is new", async () => {
    renderAt("/orders", [WORKING], { "GET /orders": { status: 200, body: [] } });
    const link = await within(await screen.findByRole("navigation", { name: t("nav.label") })).findByRole("link", { name: t("nav.feedback") });
    expect(link.getAttribute("href")).toBe("/feedback");
  });

  it("staff gets role refusal", async () => {
    const { calls } = renderAt("/feedback", [OLDER], {
      "GET /auth/me": { status: 200, body: { ...authMe, login: "staff1", role: "staff" } },
    });
    expect(await screen.findByText(t("errors.role_forbidden"))).toBeTruthy();
    expect(screen.queryByText("Старый отзыв")).toBeNull();
    // Neither the page nor the counter reads the owner's list for staff, and the nav has no link to it.
    expect(reads(calls)).toEqual([]);
    expect(within(nav()).queryByRole("link", { name: new RegExp(t("nav.feedback")) })).toBeNull();
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });

  it("shows thumbnails for images and a link for pdf", async () => {
    const { create } = stubObjectUrls();
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const { calls, user } = renderAt("/feedback", [WITH_FILES], { [PNG_PATH]: FAKE_BYTES, [PDF_PATH]: FAKE_BYTES });
    const files = await screen.findByRole("list", { name: t("feedback.page.files") });
    // The picture comes as a blob with the owner's token, not by a bare src the browser would ask without it.
    const thumb = await within(files).findByRole("img", { name: "снимок-экрана.png" });
    expect(thumb.getAttribute("src")).toBe("blob:test-1");
    const full = thumb.closest("a")!;
    expect(full.getAttribute("href")).toBe("blob:test-1");
    expect(full.getAttribute("target")).toBe("_blank");
    const read = calls.find((call) => call.key === PNG_PATH)!;
    expect(new Headers(read.init?.headers).get("Authorization")).toBe("Bearer owner-token");
    // The PDF is read only on a press, then opened in a new tab.
    expect(calls.some((call) => call.key === PDF_PATH)).toBe(false);
    const pdf = within(files).getByRole("button", { name: `накладная.pdf (${t("feedback.attach_kb", { n: "2" })})` });
    await user.click(pdf);
    await waitFor(() => expect(open).toHaveBeenCalledWith("blob:test-2", "_blank", "noopener"));
    // A second press opens the same blob without a second read.
    await user.click(pdf);
    expect(open).toHaveBeenCalledTimes(2);
    expect(calls.filter((call) => call.key === PDF_PATH)).toHaveLength(1);
    expect(create).toHaveBeenCalledTimes(2);
  });

  it("thumbnail failure shows the name", async () => {
    const { create } = stubObjectUrls();
    renderAt("/feedback", [WITH_FILES], { [PNG_PATH]: { status: 404, body: { error: "not_found" } } });
    const files = await screen.findByRole("list", { name: t("feedback.page.files") });
    expect(await within(files).findByText(t("feedback.page.file_failed"))).toBeTruthy();
    expect(within(files).getByText("снимок-экрана.png")).toBeTruthy();
    expect(within(files).queryByRole("img")).toBeNull();
    expect(create).not.toHaveBeenCalled();
  });

  it("object urls are revoked on unmount", async () => {
    const { create, revoke } = stubObjectUrls();
    vi.spyOn(window, "open").mockReturnValue(null);
    const { user } = renderAt("/feedback", [WITH_FILES], { [PNG_PATH]: FAKE_BYTES, [PDF_PATH]: FAKE_BYTES });
    const files = await screen.findByRole("list", { name: t("feedback.page.files") });
    await within(files).findByRole("img", { name: "снимок-экрана.png" });
    await user.click(within(files).getByRole("button", { name: /накладная/ }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(2));
    expect(revoke).not.toHaveBeenCalled();
    cleanup();
    expect(revoke.mock.calls.map(([url]) => url).sort()).toEqual(["blob:test-1", "blob:test-2"]);
  });

  it("feedback without files shows no attachments block", async () => {
    const { create } = stubObjectUrls();
    const { calls } = renderAt("/feedback", [OLDER]);
    await screen.findByText("Старый отзыв");
    expect(screen.queryByRole("list", { name: t("feedback.page.files") })).toBeNull();
    expect(calls.some((call) => call.key.includes("/files/"))).toBe(false);
    expect(create).not.toHaveBeenCalled();
  });
});
