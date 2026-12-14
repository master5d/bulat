import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { AuthProvider, type Role } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { stubFetch, type StubReply } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import { InquiryCardPage } from "./inquiry-card";
import { canConfirmInquiry } from "./review-actions";
import type { InquiryCard } from "./types";

const fixture = tonnage as InquiryCard;
const path = `/inquiries/${fixture.inquiry.id}`;
const SUBMIT = "Отправить на проверку";
const CONFIRM = "Подтвердить расчёт";
const RETURN = "Вернуть с замечанием";
const CLOSE = "Отказ";

function cardWith(status: InquiryCard["status"]): InquiryCard {
  return { ...fixture, status, inquiry: { ...fixture.inquiry, status } };
}

test.each([
  { role: "owner", login: "test", status: "review", outcome: null, expected: true },
  { role: "technologist", login: "other", status: "review", outcome: null, expected: true },
  { role: "technologist", login: "test", status: "review", outcome: null, expected: false },
  { role: "technologist", login: "test", status: "draft", outcome: null, expected: true },
  { role: "staff", login: "other", status: "review", outcome: null, expected: false },
  { role: "master", login: "other", status: "review", outcome: null, expected: false },
  { role: "owner", login: "test", status: "review", outcome: "order", expected: false },
  { role: "owner", login: "test", status: "review", outcome: "client_declined", expected: false },
  { role: "technologist", login: "other", status: "review", outcome: "shop_declined", expected: false },
] satisfies { role: Role; login: string; status: InquiryCard["status"]; outcome: InquiryCard["inquiry"]["outcome"]; expected: boolean }[])(
  "canConfirmInquiry: $role / $login / $status / $outcome => $expected",
  ({ role, login, status, outcome, expected }) => {
    const card = cardWith(status);
    card.inquiry = { ...card.inquiry, outcome };
    expect(canConfirmInquiry(card, { role, login })).toBe(expected);
  },
);

test("canConfirmInquiry with no human editor is not a self-confirm even when me.login is null", () => {
  const card = {
    ...fixture,
    review: { ...fixture.review, last_edited_by: null },
    inquiry: { ...fixture.inquiry, last_edited_by: null },
  };
  expect(canConfirmInquiry(card, { role: "technologist", login: null })).toBe(true);
});

test.each([null, undefined])("canConfirmInquiry without me (%s) is false", (me) => {
  expect(canConfirmInquiry(fixture, me)).toBe(false);
});

test.each([
  { reviewEditor: "human:other", inquiryEditor: "human:test", expected: true },
  { reviewEditor: "human:test", inquiryEditor: "human:other", expected: false },
  { reviewEditor: null, inquiryEditor: "human:test", expected: false },
  { reviewEditor: null, inquiryEditor: "human:other", expected: true },
])("canConfirmInquiry resolves the last editor: $reviewEditor / $inquiryEditor", ({ reviewEditor, inquiryEditor, expected }) => {
  const card = {
    ...fixture,
    review: { ...fixture.review, last_edited_by: reviewEditor },
    inquiry: { ...fixture.inquiry, last_edited_by: inquiryEditor },
  };
  expect(canConfirmInquiry(card, { role: "technologist", login: "test" })).toBe(expected);
});

function setup(card: InquiryCard, role: Role = "owner", replies: Record<string, StubReply> = {}, refreshed = card) {
  setToken("demo-token");
  let reads = 0;
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role, login: "test" } },
    [`GET ${path}`]: () => ({ status: 200, body: reads++ === 0 ? card : refreshed }),
    ...Object.fromEntries(Object.entries(replies).map(([action, reply]) => [`POST ${path}/${action}`, reply])),
  });
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><Routes>
    <Route path="/inquiries/:inquiryId" element={<InquiryCardPage />} />
  </Routes></AuthProvider></MemoryRouter>);
  const posts = () => calls.filter(({ key }) => key.startsWith("POST")).map(({ key, init }) => ({
    key, body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
  }));
  return { calls, posts, user: userEvent.setup() };
}

afterEach(() => {
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

test("submitting twice sends one POST and rereads the inquiry", async () => {
  const { calls, posts, user } = setup(cardWith("draft"), "staff", { submit: { status: 200 } }, fixture);
  await user.dblClick(await screen.findByRole("button", { name: SUBMIT }));
  expect(await screen.findByText("на проверке")).toBeTruthy();
  expect(posts()).toEqual([{ key: `POST ${path}/submit`, body: undefined }]);
  expect(calls.filter(({ key }) => key === `GET ${path}` || key === `POST ${path}/submit`).map(({ key }) => key))
    .toEqual([`GET ${path}`, `POST ${path}/submit`, `GET ${path}`]);
});

test.each([
  [{ ...cardWith("draft"), positions: [] }, "Добавьте хотя бы одну позицию перед проверкой."],
  [{ ...cardWith("draft"), quote: { ...fixture.quote, complete: false } }, "Завершите предрасчёт заявки перед проверкой."],
] satisfies [InquiryCard, string][])("draft with unavailable calculation gives a reason", async (card, reason) => {
  const { posts } = setup(card);
  const submit = await screen.findByRole<HTMLButtonElement>("button", { name: SUBMIT });
  expect(submit.disabled).toBe(true);
  expect(screen.getByText(reason).id).toBe(submit.getAttribute("aria-describedby"));
  expect(posts()).toEqual([]);
});

test("server reports an incomplete inquiry in words", async () => {
  const { user } = setup(cardWith("draft"), "staff", { submit: { status: 422, body: { error: "inquiry_incomplete" } } });
  await user.click(await screen.findByRole("button", { name: SUBMIT }));
  expect((await screen.findByRole("alert")).textContent).toContain("Завершите предрасчёт заявки перед проверкой.");
});

test("a stale confirmation rereads the fingerprint before re-enabling the button", async () => {
  const fresh = { ...fixture, fingerprint: "f".repeat(64) };
  const { calls, posts, user } = setup(fixture, "owner", {
    confirm: { status: 409, body: { error: "inquiry_fingerprint_mismatch" } },
  }, fresh);
  const confirm = await screen.findByRole("button", { name: CONFIRM });
  const fetchImpl = vi.mocked(fetch).getMockImplementation()!;
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    if (String(input).endsWith(path)) await pending;
    return fetchImpl(input, init);
  });

  await user.dblClick(confirm);
  expect(posts()).toEqual([{ key: `POST ${path}/confirm`, body: { fingerprint: fixture.fingerprint } }]);
  expect(screen.queryByRole<HTMLButtonElement>("button", { name: CONFIRM })?.disabled ?? true).toBe(true);
  await act(async () => { finish(); });
  expect((await screen.findByRole("alert")).textContent).toMatch(/Предрасчёт изменился/);
  const retry = await screen.findByRole<HTMLButtonElement>("button", { name: CONFIRM });
  expect(retry.disabled).toBe(false);
  expect(calls.filter(({ key }) => key === `GET ${path}`)).toHaveLength(2);
  await user.click(retry);
  expect(posts()[1]).toEqual({ key: `POST ${path}/confirm`, body: { fingerprint: fresh.fingerprint } });
  await waitFor(() => expect(calls.filter(({ key }) => key === `GET ${path}`)).toHaveLength(3));
});

test("staff can decline a review but cannot confirm or return it", async () => {
  setup(fixture, "staff");
  expect(await screen.findByRole("button", { name: CLOSE })).toBeTruthy();
  expect(screen.queryByRole("button", { name: CONFIRM })).toBeNull();
  expect(screen.queryByRole("button", { name: RETURN })).toBeNull();
});

test.each(["technologist", "owner"] as const)("last editor with role %s", async (role) => {
  setup(fixture, role);
  const confirm = await screen.findByRole<HTMLButtonElement>("button", { name: CONFIRM });
  expect(confirm.disabled).toBe(role === "technologist");
  if (role === "technologist") {
    expect(screen.getByText("Предрасчёт должен подтвердить другой технолог или владелец.").id)
      .toBe(confirm.getAttribute("aria-describedby"));
  }
  expect(screen.getByRole<HTMLButtonElement>("button", { name: RETURN }).disabled).toBe(false);
});

test("server's 403 is shown in words", async () => {
  const { user } = setup(fixture, "owner", { confirm: { status: 403, body: { error: "role_forbidden" } } });
  await user.click(await screen.findByRole("button", { name: CONFIRM }));
  expect((await screen.findByRole("alert")).textContent).toContain("Недостаточно прав для этого действия.");
});

test("return requires a note and sends it once", async () => {
  const returned = cardWith("draft");
  const note = "Проверьте массу.";
  returned.review = { ...returned.review, review_note: note };
  const { posts, user } = setup(fixture, "owner", { return: { status: 200 } }, returned);
  await user.click(await screen.findByRole("button", { name: RETURN }));
  const dialog = within(await screen.findByRole("dialog"));
  const send = dialog.getByRole("button", { name: RETURN });
  const text = dialog.getByRole("textbox", { name: "Замечание" });
  await user.type(text, "   ");
  await user.click(send);
  expect(text.getAttribute("aria-invalid")).toBe("true");
  expect(dialog.getByText("Заполните поле.")).toBeTruthy();
  expect(posts()).toEqual([]);
  await user.clear(text);
  await user.type(text, note);
  await user.dblClick(send);
  expect(await screen.findByText("возвращён с замечанием")).toBeTruthy();
  expect(posts()).toEqual([{ key: `POST ${path}/return`, body: { note } }]);
});

test.each(["client_declined", "shop_declined"] as const)("decline posts the selected outcome %s once", async (outcome) => {
  const reason = "Сроки изменились.";
  const closed = { ...fixture, inquiry: { ...fixture.inquiry, outcome, outcome_reason: reason } };
  const { posts, user } = setup(fixture, "staff", { close: { status: 200 } }, closed);
  await user.click(await screen.findByRole("button", { name: CLOSE }));
  const dialog = within(await screen.findByRole("dialog"));
  const send = dialog.getByRole("button", { name: "Закрыть заявку" });
  await user.click(send);
  expect(posts()).toEqual([]);
  expect(dialog.getByRole("textbox", { name: "Причина" }).getAttribute("aria-invalid")).toBe("true");
  await user.selectOptions(dialog.getByRole("combobox", { name: "Чей отказ" }), outcome);
  await user.type(dialog.getByRole("textbox", { name: "Причина" }), reason);
  await user.dblClick(send);
  expect(await screen.findByText(reason)).toBeTruthy();
  expect(posts()).toEqual([{ key: `POST ${path}/close`, body: { outcome, reason } }]);
  expect(screen.queryByRole("button", { name: CLOSE })).toBeNull();
});

test.each([false, true])("reopen confirms the return to draft (changed references: %s)", async (references_changed) => {
  const { posts, user } = setup({ ...cardWith("confirmed"), references_changed }, "staff", {
    reopen: { status: 200 },
  }, cardWith("draft"));
  const action = references_changed ? "Пересчитать" : "Переоткрыть";
  const reopen = await screen.findByRole("button", { name: action });
  if (references_changed) expect(screen.getByRole("button", { name: "Переоткрыть" })).toBeTruthy();
  await user.click(reopen);
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByText("Расчёт вернётся в черновик.")).toBeTruthy();
  expect(posts()).toEqual([]);
  await user.dblClick(dialog.getByRole("button", { name: action }));
  expect(await screen.findByRole("button", { name: SUBMIT })).toBeTruthy();
  expect(posts()).toEqual([{ key: `POST ${path}/reopen`, body: undefined }]);
});

test("an inquiry with an outcome offers no review, edit or order action", async () => {
  const confirmed = cardWith("confirmed");
  setup({ ...confirmed, references_changed: true, inquiry: { ...confirmed.inquiry, outcome: "order" } });
  const header = (await screen.findByRole("heading", { level: 1 })).parentElement!.parentElement!;
  expect(within(header).queryAllByRole("button")).toEqual([]);
});
