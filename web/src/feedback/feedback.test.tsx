import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("modern-screenshot", () => ({ domToBlob: vi.fn() }));

import { domToBlob } from "modern-screenshot";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import { FeedbackDialog } from "./feedback-dialog";
import { resetBuildVersion } from "./version";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

// The reply of POST /feedback echoes the id of the body, like the server does.
const ECHO = (init: RequestInit | undefined) => {
  const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
  return { status: 201, body: { ...body, status: "new", author_kind: "human", author: "owner", role: "owner", version: "abc1234" } };
};

const ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /health": { status: 200, body: { status: "ok", version: "abc1234" } },
  "POST /feedback": ECHO,
};

function renderAt(
  path: string,
  routes: StubRoutes = {},
  options: { applyAccept?: boolean } = {},
): { calls: StubCall[]; user: ReturnType<typeof userEvent.setup> } {
  setToken("owner-token");
  const calls = stubFetch({ ...ROUTES, ...routes });
  const user = userEvent.setup(options);
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  return { calls, user };
}

async function openDialog(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: t("feedback.open") }));
  return screen.findByRole("dialog");
}

function posts(calls: StubCall[]): Record<string, unknown>[] {
  return calls.filter((call) => call.key === "POST /feedback").map((call) => JSON.parse(String(call.init?.body)));
}

describe("office feedback", () => {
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

  it("button opens dialog on every office screen", async () => {
    for (const path of ["/", "/orders", "/settings"]) {
      const { user } = renderAt(path);
      const dialog = await openDialog(user);
      expect(within(dialog).getByText(t("feedback.title"))).toBeTruthy();
      for (const kind of ["bug", "inconvenience", "idea"] as const) {
        expect(within(dialog).getByRole("radio", { name: t(`feedback.kind.${kind}`) })).toBeTruthy();
      }
      // The context line names the screen and the build version, read once from /health.
      await waitFor(() => expect(within(dialog).getByText(t("feedback.context", { screen: path, version: "abc1234" }))).toBeTruthy());
      cleanup();
      vi.unstubAllGlobals();
    }
  });

  it("sends kind text screen and app", async () => {
    const { calls, user } = renderAt("/orders");
    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("radio", { name: t("feedback.kind.idea") }));
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "  Кнопка печати далеко  ");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    const body = posts(calls)[0]!;
    expect(Object.keys(body).sort()).toEqual(["app", "id", "kind", "screen", "text"]);
    expect(body).toMatchObject({ kind: "idea", text: "Кнопка печати далеко", screen: "/orders", app: "office" });
    expect(String(body.id)).toMatch(UUID);
  });

  it("thank you after send", async () => {
    const { calls, user } = renderAt("/");
    let dialog = await openDialog(user);
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Не видно сумму");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("feedback.thanks"))).toBeTruthy();
    await user.click(within(dialog).getByRole("button", { name: t("feedback.close") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    // The draft is gone after a send; the next message gets a new id.
    dialog = await openDialog(user);
    expect((within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement).value).toBe("");
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Ещё одно");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    await waitFor(() => expect(posts(calls)).toHaveLength(2));
    expect(posts(calls)[1]!.id).not.toBe(posts(calls)[0]!.id);
  });

  it("blank text blocks send with field error", async () => {
    const { calls, user } = renderAt("/orders");
    const dialog = await openDialog(user);
    const field = within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement;
    await user.type(field, "   ");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("feedback.text_required"))).toBeTruthy();
    expect(field.getAttribute("aria-invalid")).toBe("true");
    expect(field.value).toBe("   ");
    expect(posts(calls)).toHaveLength(0);
  });

  it("too long text blocks send and keeps the text", async () => {
    const { calls, user } = renderAt("/orders");
    const dialog = await openDialog(user);
    const field = within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement;
    await user.click(field);
    await user.paste("ж".repeat(4001));
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("feedback.text_too_long"))).toBeTruthy();
    expect(field.value).toHaveLength(4001);
    expect(posts(calls)).toHaveLength(0);
  });

  it("server field error stays at the field and keeps the text", async () => {
    const { user } = renderAt("/orders", {
      "POST /feedback": {
        status: 422,
        body: { error: "invalid_request", detail: [{ loc: ["body", "text"], type: "string_too_short" }] },
      },
    });
    const dialog = await openDialog(user);
    const field = within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement;
    await user.type(field, "Текст");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("field.invalid"))).toBeTruthy();
    expect(field.value).toBe("Текст");
  });

  it("network failure keeps text and offers retry", async () => {
    const { calls, user } = renderAt("/orders");
    const stub = globalThis.fetch;
    let down = true;
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        if (down && init?.method === "POST") {
          calls.push({ key: "POST /feedback", init });
          return Promise.reject(new TypeError("Failed to fetch"));
        }
        return stub(input, init);
      }),
    );
    const dialog = await openDialog(user);
    const field = within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement;
    await user.type(field, "Падает печать");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("errors.network_error"))).toBeTruthy();
    expect(field.value).toBe("Падает печать");
    down = false;
    await user.click(within(dialog).getByRole("button", { name: t("block.retry") }));
    expect(await within(dialog).findByText(t("feedback.thanks"))).toBeTruthy();
    const sent = posts(calls);
    expect(sent).toHaveLength(2);
    // A retry is the same message: the same id, so the server keeps one record.
    expect(sent[1]!.id).toBe(sent[0]!.id);
    expect(sent[1]!.text).toBe("Падает печать");
  });

  it("conflict on a repeat gives the next retry a new id", async () => {
    let first = true;
    const { calls, user } = renderAt("/orders", {
      "POST /feedback": (init) => {
        if (first) {
          first = false;
          return { status: 409, body: { error: "feedback_conflict" } };
        }
        return ECHO(init);
      },
    });
    const dialog = await openDialog(user);
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Другой текст");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("errors.feedback_conflict"))).toBeTruthy();
    await user.click(within(dialog).getByRole("button", { name: t("block.retry") }));
    expect(await within(dialog).findByText(t("feedback.thanks"))).toBeTruthy();
    const sent = posts(calls);
    expect(sent).toHaveLength(2);
    expect(sent[1]!.id).not.toBe(sent[0]!.id);
  });

  it("draft survives reload", async () => {
    let { user } = renderAt("/orders");
    let dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("radio", { name: t("feedback.kind.inconvenience") }));
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Черновик");
    cleanup();
    vi.unstubAllGlobals();

    ({ user } = renderAt("/orders"));
    dialog = await openDialog(user);
    expect((within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement).value).toBe("Черновик");
    expect((within(dialog).getByRole("radio", { name: t("feedback.kind.inconvenience") }) as HTMLInputElement).checked).toBe(true);
  });

  it("Esc closes the dialog and gives the focus back to the button", async () => {
    const { user } = renderAt("/orders");
    const trigger = await screen.findByRole("button", { name: t("feedback.open") });
    await user.click(trigger);
    const dialog = await screen.findByRole("dialog");
    // On open the focus goes to the text.
    await waitFor(() => expect(document.activeElement).toBe(within(dialog).getByLabelText(t("feedback.text"))));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("the limit counts characters, not UTF-16 units", async () => {
    const { calls, user } = renderAt("/orders");
    const dialog = await openDialog(user);
    const field = within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement;
    await user.click(field);
    // 4000 characters outside the BMP: 8000 UTF-16 units, but within the 4000 characters of the server.
    await user.paste("😀".repeat(4000));
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(within(dialog).queryByText(t("feedback.text_too_long"))).toBeNull();
  });

  it("no button on the sign-in screen", async () => {
    stubFetch(ROUTES);
    render(
      <MemoryRouter initialEntries={["/login"]}>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("button", { name: t("auth.submit") })).toBeTruthy();
    expect(screen.queryByRole("button", { name: t("feedback.open") })).toBeNull();
  });
});

// Made-up bytes: a PNG and a PDF signature with a few bytes after them.
function pngFile(name: string, size = 16): File {
  const bytes = new Uint8Array(size);
  bytes.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  return new File([bytes], name, { type: "image/png" });
}

function pdfFile(name: string, size = 2048): File {
  const bytes = new Uint8Array(size);
  bytes.set([0x25, 0x50, 0x44, 0x46, 0x2d]);
  return new File([bytes], name, { type: "application/pdf" });
}

const JPEG = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3])], { type: "image/jpeg" });

const FILES_PATH = /^\/api\/v1\/feedback\/([^/]+)\/files$/;

type FilePost = { feedback: string; id: string; name: string; type: string };

// Wraps the stub of renderAt: POST /feedback/{id}/files answers by `reply` (201 by default) and is recorded in order
// together with POST /feedback.
function stubFiles(calls: StubCall[], reply: (post: FilePost, n: number) => "ok" | "network" | { status: number; body: unknown } = () => "ok") {
  const stub = globalThis.fetch;
  const order: string[] = [];
  const files: FilePost[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://127.0.0.1").pathname;
      const match = FILES_PATH.exec(path);
      if (match !== null && init?.method === "POST") {
        const form = init.body as FormData;
        const file = form.get("file") as File;
        const post = { feedback: match[1]!, id: String(form.get("id")), name: file.name, type: file.type };
        files.push(post);
        order.push(`file ${post.name}`);
        calls.push({ key: "POST /feedback/{id}/files", init });
        const answer = reply(post, files.length);
        if (answer === "network") throw new TypeError("Failed to fetch");
        const { status, body } = answer === "ok" ? { status: 201, body: { id: post.id, name: post.name } } : answer;
        return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
      }
      if (path === "/api/v1/feedback" && init?.method === "POST") order.push("feedback");
      return stub(input, init);
    }),
  );
  return { order, files };
}

function stubObjectUrls() {
  const create = vi.fn(() => "blob:preview");
  const revoke = vi.fn();
  vi.stubGlobal("URL", Object.assign(class extends URL {}, { createObjectURL: create, revokeObjectURL: revoke }));
  return { create, revoke };
}

function fileInput(dialog: HTMLElement): HTMLInputElement {
  return dialog.querySelector('input[type="file"]:not([capture])') as HTMLInputElement;
}

function thumbs(dialog: HTMLElement): HTMLImageElement[] {
  return Array.from(dialog.querySelectorAll("img"));
}

function removeButton(dialog: HTMLElement, name: string): HTMLElement {
  return within(dialog).getByRole("button", { name: `${t("feedback.attach_remove")}: ${name}` });
}

describe("office feedback attachments", () => {
  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
    resetBuildVersion();
    vi.mocked(domToBlob).mockReset();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("screenshot adds a preview that can be removed", async () => {
    const { user } = renderAt("/orders");
    stubObjectUrls();
    vi.mocked(domToBlob).mockResolvedValue(JPEG);
    // The button of the dialog is not on the picture.
    expect((await screen.findByRole("button", { name: t("feedback.open") })).hasAttribute("data-feedback-exclude")).toBe(true);
    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: t("feedback.screenshot") }));
    const name = (await within(dialog).findByText(/^screen-\d{8}-\d{6}\.jpg$/)).textContent!;
    const preview = thumbs(dialog)[0]!;
    // The name stands next to it: for a screen reader the picture itself is decoration.
    expect(preview.getAttribute("alt")).toBe("");
    expect(preview.getAttribute("src")).toBe("blob:preview");
    // After the picture is taken the focus is back on its button.
    expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: t("feedback.screenshot") }));
    await user.click(removeButton(dialog, name));
    expect(thumbs(dialog)).toHaveLength(0);
    // Nothing left: the focus goes to "Attach a file".
    expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: t("feedback.attach") }));
  });

  it("attach file shows name and size; over limit shows words and keeps text and other files", async () => {
    const { user } = renderAt("/orders", {}, { applyAccept: false });
    stubObjectUrls();
    const dialog = await openDialog(user);
    const field = within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement;
    await user.type(field, "Счёт не печатается");
    await user.upload(fileInput(dialog), pdfFile("счёт.pdf", 2048));
    expect(await within(dialog).findByText("счёт.pdf")).toBeTruthy();
    expect(within(dialog).getByText(t("feedback.attach_kb", { n: "2" }))).toBeTruthy();

    // A text file is refused by its type.
    await user.upload(fileInput(dialog), new File(["просто текст"], "заметка.txt", { type: "text/plain" }));
    expect(await within(dialog).findByText(t("feedback.attach_type"))).toBeTruthy();

    // Together over 10 MiB.
    await user.upload(fileInput(dialog), pngFile("большой.png", 10 * 1024 * 1024));
    expect(await within(dialog).findByText(t("feedback.attach_size"))).toBeTruthy();

    await user.upload(fileInput(dialog), [pngFile("раз.png"), pngFile("два.png")]);
    expect(await within(dialog).findByText("два.png")).toBeTruthy();
    // The fourth file.
    await user.upload(fileInput(dialog), pngFile("три.png"));
    expect(await within(dialog).findByText(t("feedback.attach_count"))).toBeTruthy();

    expect(field.value).toBe("Счёт не печатается");
    expect(within(dialog).getByText("счёт.pdf")).toBeTruthy();
    expect(within(dialog).getByText("раз.png")).toBeTruthy();
    expect(within(dialog).getByText("два.png")).toBeTruthy();
    expect(thumbs(dialog)).toHaveLength(2);
    expect(within(dialog).queryByText("три.png")).toBeNull();
  });

  it("send posts feedback then each file as multipart with its id", async () => {
    const { calls, user } = renderAt("/orders");
    stubObjectUrls();
    const { order, files } = stubFiles(calls);
    const dialog = await openDialog(user);
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Смотрите вложения");
    await user.upload(fileInput(dialog), [pngFile("раз.png"), pdfFile("два.pdf")]);
    await within(dialog).findByText("два.pdf");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("feedback.thanks"))).toBeTruthy();
    expect(order).toEqual(["feedback", "file раз.png", "file два.pdf"]);
    const feedbackId = String(posts(calls)[0]!.id);
    expect(files.map((f) => f.feedback)).toEqual([feedbackId, feedbackId]);
    expect(files.map((f) => f.type)).toEqual(["image/png", "application/pdf"]);
    expect(files[0]!.id).toMatch(UUID);
    expect(files[1]!.id).toMatch(UUID);
    expect(files[0]!.id).not.toBe(files[1]!.id);
  });

  it("retry after file failure resends feedback and files with the same ids", async () => {
    const { calls, user } = renderAt("/orders");
    stubObjectUrls();
    const { order, files } = stubFiles(calls, (_post, n) => (n === 2 ? "network" : "ok"));
    const dialog = await openDialog(user);
    const field = within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement;
    await user.type(field, "Второй файл не ушёл");
    await user.upload(fileInput(dialog), [pngFile("раз.png"), pngFile("два.png"), pdfFile("три.pdf")]);
    await within(dialog).findByText("три.pdf");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("errors.network_error"))).toBeTruthy();
    expect(field.value).toBe("Второй файл не ушёл");
    expect(within(dialog).getByText("три.pdf")).toBeTruthy();
    // The first file is already on the server: marked as sent, it cannot be removed any more.
    const first = within(dialog).getByText("раз.png").closest("li")!;
    expect(within(first).getByText(t("feedback.attach_sent"))).toBeTruthy();
    expect(within(dialog).queryByRole("button", { name: `${t("feedback.attach_remove")}: раз.png` })).toBeNull();
    expect(removeButton(dialog, "два.png")).toBeTruthy();
    expect(within(within(dialog).getByText("два.png").closest("li")!).queryByText(t("feedback.attach_sent"))).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: t("block.retry") }));
    expect(await within(dialog).findByText(t("feedback.thanks"))).toBeTruthy();
    expect(order).toEqual(["feedback", "file раз.png", "file два.png", "feedback", "file раз.png", "file два.png", "file три.pdf"]);
    const sent = posts(calls);
    expect(sent[1]!.id).toBe(sent[0]!.id);
    // The retry sends the files that already went (and the one that failed) under the same ids.
    expect(files).toHaveLength(5);
    expect(files.slice(2, 4).map((f) => f.id)).toEqual(files.slice(0, 2).map((f) => f.id));
    expect(new Set(files.map((f) => f.id)).size).toBe(3);
  });

  it("file refused by the server shows words and keeps text and files", async () => {
    const { calls, user } = renderAt("/orders");
    stubObjectUrls();
    stubFiles(calls, () => ({ status: 422, body: { error: "feedback_files_limit", detail: { max_files: 3 } } }));
    const dialog = await openDialog(user);
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Ещё файл");
    await user.upload(fileInput(dialog), pngFile("раз.png"));
    await within(dialog).findByText("раз.png");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("errors.feedback_files_limit"))).toBeTruthy();
    expect(within(dialog).getByText("раз.png")).toBeTruthy();
    expect(thumbs(dialog)).toHaveLength(1);
    expect((within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement).value).toBe("Ещё файл");
  });

  for (const [status, error] of [[413, "file_too_large"], [409, "feedback_not_new"], [404, "not_found"]] as const) {
    it(`file refused with ${status} ${error} shows words and keeps text and files`, async () => {
      const { calls, user } = renderAt("/orders");
      stubFiles(calls, () => ({ status, body: { error, detail: status === 413 ? { max_bytes: 10 * 1024 * 1024 } : null } }));
      const dialog = await openDialog(user);
      const field = within(dialog).getByLabelText(t("feedback.text")) as HTMLTextAreaElement;
      await user.type(field, "Отказ по файлу");
      await user.upload(fileInput(dialog), pdfFile("акт.pdf"));
      await within(dialog).findByText("акт.pdf");
      await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
      expect(await within(dialog).findByText(t(`errors.${error}`))).toBeTruthy();
      expect(field.value).toBe("Отказ по файлу");
      expect(within(dialog).getByText("акт.pdf")).toBeTruthy();
    });
  }

  it("a 409 conflict on a file keeps the id of the feedback; the retry makes no new feedback", async () => {
    const { calls, user } = renderAt("/orders");
    const { order, files } = stubFiles(calls, (_post, n) =>
      n === 1 ? { status: 409, body: { error: "feedback_conflict" } } : "ok",
    );
    const dialog = await openDialog(user);
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Файл с чужим номером");
    await user.upload(fileInput(dialog), pdfFile("акт.pdf"));
    await within(dialog).findByText("акт.pdf");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("errors.feedback_conflict"))).toBeTruthy();
    await user.click(within(dialog).getByRole("button", { name: t("block.retry") }));
    expect(await within(dialog).findByText(t("feedback.thanks"))).toBeTruthy();
    expect(order).toEqual(["feedback", "file акт.pdf", "feedback", "file акт.pdf"]);
    const sent = posts(calls);
    expect(sent[1]!.id).toBe(sent[0]!.id);
    expect(files.map((f) => f.feedback)).toEqual([sent[0]!.id, sent[0]!.id]);
    // The id of the file is the one taken elsewhere: the file goes again under a new one.
    expect(files[1]!.id).not.toBe(files[0]!.id);
    expect(files[1]!.id).toMatch(UUID);
  });

  it("while a file is read, send, screenshot and remove wait; a removed file does not come back", async () => {
    const { user } = renderAt("/orders");
    const dialog = await openDialog(user);
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Медленный файл");
    await user.upload(fileInput(dialog), [pdfFile("раз.pdf"), pdfFile("два.pdf")]);
    await within(dialog).findByText("два.pdf");
    let release: (bytes: ArrayBuffer) => void = () => {};
    const slow = pdfFile("три.pdf");
    const bytes = await slow.arrayBuffer();
    slow.arrayBuffer = () => new Promise<ArrayBuffer>((resolve) => (release = resolve));
    await user.upload(fileInput(dialog), slow);
    const disabled = (name: string) => (within(dialog).getByRole("button", { name }) as HTMLButtonElement).disabled;
    expect(disabled(t("feedback.send"))).toBe(true);
    expect(disabled(t("feedback.screenshot"))).toBe(true);
    expect(disabled(`${t("feedback.attach_remove")}: раз.pdf`)).toBe(true);
    release(bytes);
    expect(await within(dialog).findByText("три.pdf")).toBeTruthy();
    expect(disabled(t("feedback.send"))).toBe(false);
    await user.click(removeButton(dialog, "раз.pdf"));
    expect(within(dialog).queryByText("раз.pdf")).toBeNull();
    // The focus goes to the next attachment.
    expect(document.activeElement).toBe(removeButton(dialog, "два.pdf"));
    expect(within(dialog).getByText("два.pdf")).toBeTruthy();
    expect(within(dialog).getByText("три.pdf")).toBeTruthy();
  });

  it("screenshot failure shows words, dialog stays usable", async () => {
    const { calls, user } = renderAt("/orders");
    vi.mocked(domToBlob).mockRejectedValue(new Error("canvas tainted"));
    const dialog = await openDialog(user);
    const shot = within(dialog).getByRole("button", { name: t("feedback.screenshot") });
    await user.click(shot);
    expect(await within(dialog).findByText(t("feedback.screenshot_failed"))).toBeTruthy();
    expect((shot as HTMLButtonElement).disabled).toBe(false);
    await user.type(within(dialog).getByLabelText(t("feedback.text")), "Без снимка");
    await user.click(within(dialog).getByRole("button", { name: t("feedback.send") }));
    expect(await within(dialog).findByText(t("feedback.thanks"))).toBeTruthy();
    expect(posts(calls)).toHaveLength(1);
  });

  it("camera input in worker and master apps, not in the office", () => {
    const props = { open: true, onClose: () => {}, draftKey: "k", screen: "/", send: async () => {} };
    const { unmount } = render(
      <MemoryRouter>
        <FeedbackDialog {...props} app="worker" />
      </MemoryRouter>,
    );
    let dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: t("feedback.camera") })).toBeTruthy();
    const camera = dialog.querySelector('input[type="file"][capture]') as HTMLInputElement;
    expect(camera.getAttribute("capture")).toBe("environment");
    expect(camera.getAttribute("accept")).toBe("image/*");
    unmount();

    // The master's phone or tablet has a camera too (spec, item 1).
    const master = render(
      <MemoryRouter>
        <FeedbackDialog {...props} app="master" />
      </MemoryRouter>,
    );
    dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: t("feedback.camera") })).toBeTruthy();
    expect(dialog.querySelector('input[type="file"][capture]')?.getAttribute("capture")).toBe("environment");
    master.unmount();

    render(
      <MemoryRouter>
        <FeedbackDialog {...props} app="office" />
      </MemoryRouter>,
    );
    dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByRole("button", { name: t("feedback.camera") })).toBeNull();
    expect(dialog.querySelector("input[capture]")).toBeNull();
    expect(fileInput(dialog).getAttribute("accept")).toBe("image/png,image/jpeg,image/webp,application/pdf");
  });
});
