import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("modern-screenshot", () => ({ domToBlob: vi.fn() }));

import { domToBlob } from "modern-screenshot";

import { BadgePrintPage } from "../credentials/badge-print";
import { t } from "../i18n/t";

import {
  ATTACH_MAX_BYTES,
  ATTACH_MAX_FILES,
  attachmentForm,
  checkAdd,
  type FeedbackAttachment,
  toAttachment,
} from "./attachments";
import { captureScreen, keepNode, maskClone, sameOriginOnly } from "./screenshot";

// Made-up bytes: the PNG signature and a few bytes after it.
const PNG = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3]);

function attachment(size: number, name = "a.png"): FeedbackAttachment {
  return { id: crypto.randomUUID(), name, mime: "image/png", size, bytes: new ArrayBuffer(0) };
}

describe("attachments", () => {
  afterEach(() => {
    vi.mocked(domToBlob).mockReset();
    document.body.innerHTML = "";
  });

  it("checkAdd refuses fourth file, sum over 10 MiB, and a .txt", () => {
    expect(ATTACH_MAX_FILES).toBe(3);
    expect(ATTACH_MAX_BYTES).toBe(10 * 1024 * 1024);
    const three = [attachment(10), attachment(10), attachment(10)];
    expect(checkAdd(three.slice(0, 2), 10, "image/png")).toBeNull();
    expect(checkAdd(three, 10, "image/png")).toBe("count");
    expect(checkAdd([attachment(ATTACH_MAX_BYTES - 5)], 5, "application/pdf")).toBeNull();
    expect(checkAdd([attachment(ATTACH_MAX_BYTES - 5)], 6, "image/jpeg")).toBe("size");
    expect(checkAdd([], 10, "text/plain")).toBe("type");
    expect(checkAdd([], 10, "")).toBe("type");
    expect(checkAdd([], 10, "image/webp")).toBeNull();
  });

  it("toAttachment keeps name, type, size and bytes; the form carries id and file", async () => {
    const file = new File([PNG], "схема.png", { type: "image/png" });
    const a = await toAttachment(file);
    expect(a).toMatchObject({ name: "схема.png", mime: "image/png", size: PNG.length });
    expect(a.id).toMatch(/^[0-9a-f-]{36}$/);
    expect(new Uint8Array(a.bytes)).toEqual(PNG);
    const form = attachmentForm(a);
    expect(form.get("id")).toBe(a.id);
    const sent = form.get("file") as File;
    expect(sent.name).toBe("схема.png");
    expect(sent.type).toBe("image/png");
    expect(new Uint8Array(await sent.arrayBuffer())).toEqual(PNG);
  });

  it("maskClone paints password and data-feedback-mask", () => {
    document.body.innerHTML = `
      <input id="pw" type="password" value="секрет-1">
      <div id="qr" data-feedback-mask><svg><path d="M0,0h1v1h-1z"></path></svg>код</div>
      <input id="plain" type="text" value="видно">
    `;
    const pw = document.getElementById("pw") as HTMLInputElement;
    const qr = document.getElementById("qr") as HTMLElement;
    const plain = document.getElementById("plain") as HTMLInputElement;
    maskClone(pw);
    maskClone(qr);
    maskClone(plain);
    maskClone(document.createTextNode("текст"));
    expect(pw.value).toBe("");
    expect(pw.getAttribute("value")).toBe("");
    expect(pw.style.getPropertyValue("background")).not.toBe("");
    expect(qr.childNodes).toHaveLength(0);
    expect(qr.textContent).toBe("");
    expect(qr.style.getPropertyValue("background")).not.toBe("");
    expect(plain.value).toBe("видно");
    expect(plain.style.getPropertyValue("background")).toBe("");
  });

  it("keepNode drops data-feedback-exclude", () => {
    document.body.innerHTML = `<button id="b" data-feedback-exclude>Сообщить</button><p id="p">Заказ</p>`;
    expect(keepNode(document.getElementById("b")!)).toBe(false);
    expect(keepNode(document.getElementById("p")!)).toBe(true);
    expect(keepNode(document.createTextNode("x"))).toBe(true);
  });

  it("sameOriginOnly refuses other origins", async () => {
    expect(await sameOriginOnly(`${location.origin}/assets/logo.png`)).toBe(false);
    expect(await sameOriginOnly("/assets/logo.png")).toBe(false);
    const other = await sameOriginOnly("https://example.invalid/pixel.png");
    expect(other).toMatch(/^data:image\/png;base64,/);
  });

  it("captureScreen gives a jpeg named by the time and tries a lower quality when large", async () => {
    document.body.innerHTML = `<div id="root"></div>`;
    const big = new Blob([new Uint8Array(2 * 1024 * 1024 + 1)], { type: "image/jpeg" });
    const small = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 1])], { type: "image/jpeg" });
    vi.mocked(domToBlob).mockResolvedValueOnce(big).mockResolvedValueOnce(small);
    const shot = await captureScreen();
    expect(domToBlob).toHaveBeenCalledTimes(2);
    // domToBlob is overloaded; its calls are (node, options) here.
    const calls = vi.mocked(domToBlob).mock.calls as unknown as [Node, Record<string, unknown>][];
    const [node, first] = calls[0]!;
    expect(node).toBe(document.getElementById("root"));
    expect(first).toMatchObject({ type: "image/jpeg", quality: 0.8, filter: keepNode, onCloneEachNode: maskClone, fetchFn: sameOriginOnly });
    // Fonts and their @import go around fetchFn: the snapshot does not embed fonts at all, so it makes no request.
    expect(first.font).toBe(false);
    expect(calls[1]![1].font).toBe(false);
    expect(calls[1]![1]).toMatchObject({ quality: 0.6 });
    expect(shot).toMatchObject({ mime: "image/jpeg", size: 4 });
    expect(shot.name).toMatch(/^screen-\d{8}-\d{6}\.jpg$/);
  });

  it("the QR of a printed badge is masked on a screenshot", () => {
    const state = { secret: "made-up-secret-for-the-test-only", worker: { full_name: "Тест Тестов", personnel_no: "0001" }, origin: "http://testserver" };
    render(
      <MemoryRouter initialEntries={[{ pathname: "/badge", state }]}>
        <BadgePrintPage />
      </MemoryRouter>,
    );
    const qr = screen.getByRole("img", { name: t("credentials.badge_title") });
    expect(qr.closest("[data-feedback-mask]")).not.toBeNull();
    cleanup();
  });
});
