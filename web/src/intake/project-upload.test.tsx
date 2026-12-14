import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import intakeView from "../test/fixtures/inquiry-intake.json";
import { ProjectUpload } from "./project-upload";

const upload = "POST /inquiries/i1/project-files";
const read = "GET /inquiries/i1/intake";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function pickAndSubmit(user: ReturnType<typeof userEvent.setup>) {
  const file = new File(["%PDF-1.4"], "project.pdf", { type: "application/pdf" });
  await user.upload(screen.getByLabelText(t("intake.upload.file")), file);
  await user.click(screen.getByRole("button", { name: t("intake.upload.submit") }));
}

function bodyOf(init: RequestInit | undefined): FormData {
  return init?.body as FormData;
}

test("a file is taken as PDF or STEP", () => {
  render(<ProjectUpload inquiryId="i1" onDone={vi.fn()} />);
  expect(screen.getByLabelText(t("intake.upload.file")).getAttribute("accept")).toBe(".pdf,.stp,.step");
});

test("a STEP file is uploaded and reports the intake id", async () => {
  const user = userEvent.setup();
  const onDone = vi.fn();
  const calls = stubFetch({ [upload]: { status: 201, body: { file_id: "f2", intake_id: "k2" } } });
  render(<ProjectUpload inquiryId="i1" onDone={onDone} />);
  const file = new File(["ISO-10303-21;\nEND-ISO-10303-21;"], "model.step", { type: "application/octet-stream" });
  await user.upload(screen.getByLabelText(t("intake.upload.file")), file);
  await user.click(screen.getByRole("button", { name: t("intake.upload.submit") }));
  await waitFor(() => expect(onDone).toHaveBeenCalledWith("k2"));
  expect(calls.map(({ key }) => key)).toEqual([upload]);
});

test.each([
  ["not_step", "intake.upload.reason.not_step"],
  ["step_units", "intake.upload.reason.step_units"],
  ["step_units_implausible", "intake.upload.reason.step_units_implausible"],
] as const)("STEP rejection %s shows Russian text", async (reason, key) => {
  const user = userEvent.setup();
  stubFetch({ [upload]: { status: 422, body: { error: "project_file_invalid", detail: { reason } } } });
  render(<ProjectUpload inquiryId="i1" onDone={vi.fn()} />);
  const file = new File(["not step"], "bad.step", { type: "application/octet-stream" });
  await user.upload(screen.getByLabelText(t("intake.upload.file")), file);
  await user.click(screen.getByRole("button", { name: t("intake.upload.submit") }));
  const alert = (await screen.findByRole("alert")).textContent ?? "";
  expect(alert).toContain(t(key));
  expect(alert).not.toBe(t("errors.project_file_invalid"));
});

test("a successful upload reports the intake id", async () => {
  const user = userEvent.setup();
  const onDone = vi.fn();
  const calls = stubFetch({ [upload]: { status: 201, body: { file_id: "f1", intake_id: "k1" } } });
  render(<ProjectUpload inquiryId="i1" onDone={onDone} />);
  await pickAndSubmit(user);
  await waitFor(() => expect(onDone).toHaveBeenCalledWith("k1"));
  expect(calls.map(({ key }) => key)).toEqual([upload]);
  expect(bodyOf(calls[0]?.init).has("replace")).toBe(false);
});

test("while the request runs the words say so and the button is locked", async () => {
  const user = userEvent.setup();
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => { release = resolve; });
  const calls = stubFetch({ [upload]: () => ({ status: 201, body: { file_id: "f1", intake_id: "k1" } }) });
  const original = globalThis.fetch;
  vi.stubGlobal("fetch", vi.fn(async (...args: Parameters<typeof fetch>) => {
    await gate;
    return original(...args);
  }));
  const onSending = vi.fn();
  render(<ProjectUpload inquiryId="i1" onDone={vi.fn()} onSendingChange={onSending} />);
  await pickAndSubmit(user);
  expect(screen.getByRole("status").textContent).toBe(t("intake.upload.sending"));
  expect(screen.getByRole<HTMLButtonElement>("button", { name: t("intake.upload.submit") }).disabled).toBe(true);
  expect(onSending).toHaveBeenCalledWith(true);
  release();
  await waitFor(() => expect(onSending).toHaveBeenLastCalledWith(false));
  expect(calls).toHaveLength(1);
});

test("an encrypted PDF shows the reason", async () => {
  const user = userEvent.setup();
  stubFetch({ [upload]: { status: 422, body: { error: "project_file_invalid", detail: { reason: "encrypted" } } } });
  render(<ProjectUpload inquiryId="i1" onDone={vi.fn()} />);
  await pickAndSubmit(user);
  expect((await screen.findByRole("alert")).textContent).toContain(t("intake.upload.reason.encrypted"));
});

test("a file over the limit shows the common words", async () => {
  const user = userEvent.setup();
  stubFetch({ [upload]: { status: 413, body: { error: "file_too_large" } } });
  render(<ProjectUpload inquiryId="i1" onDone={vi.fn()} />);
  await pickAndSubmit(user);
  expect((await screen.findByRole("alert")).textContent).toContain(t("errors.file_too_large"));
});

test.each([
  ["inquiry_not_draft", t("errors.inquiry_not_draft")],
  ["inquiry_closed", t("errors.inquiry_closed")],
])("%s is shown as the error text", async (code, text) => {
  const user = userEvent.setup();
  stubFetch({ [upload]: { status: 409, body: { error: code } } });
  render(<ProjectUpload inquiryId="i1" onDone={vi.fn()} />);
  await pickAndSubmit(user);
  expect((await screen.findByRole("alert")).textContent).toContain(text);
});

test("over an open intake the person is asked, and consent repeats the request with the revision", async () => {
  const user = userEvent.setup();
  const onDone = vi.fn();
  let posts = 0;
  const calls = stubFetch({
    [upload]: () => (++posts === 1
      ? { status: 409, body: { error: "intake_open" } }
      : { status: 201, body: { file_id: "f2", intake_id: "k2" } }),
    [read]: { status: 200, body: intakeView },
  });
  render(<ProjectUpload inquiryId="i1" onDone={onDone} />);
  await pickAndSubmit(user);
  expect(await screen.findByText(t("intake.replace.text"))).not.toBeNull();
  expect(calls.filter(({ key }) => key === upload)).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: t("intake.replace.confirm") }));
  await waitFor(() => expect(onDone).toHaveBeenCalledWith("k2"));
  const second = bodyOf(calls.filter(({ key }) => key === upload)[1]?.init);
  expect(second.get("replace")).toBe("true");
  expect(second.get("revision")).toBe(String(intakeView.revision));
});

test("keeping the open intake sends nothing more", async () => {
  const user = userEvent.setup();
  const onDone = vi.fn();
  const calls = stubFetch({
    [upload]: { status: 409, body: { error: "intake_open" } },
    [read]: { status: 200, body: intakeView },
  });
  render(<ProjectUpload inquiryId="i1" onDone={onDone} />);
  await pickAndSubmit(user);
  await user.click(await screen.findByRole("button", { name: t("intake.replace.keep") }));
  await waitFor(() => expect(screen.queryByText(t("intake.replace.text"))).toBeNull());
  expect(calls.filter(({ key }) => key === upload)).toHaveLength(1);
  expect(onDone).not.toHaveBeenCalled();
});

test("intake_open without an open intake on re-read: consent repeats the plain request once", async () => {
  const user = userEvent.setup();
  const onDone = vi.fn();
  let posts = 0;
  const calls = stubFetch({
    [upload]: () => (++posts === 1
      ? { status: 409, body: { error: "intake_open" } }
      : { status: 201, body: { file_id: "f2", intake_id: "k3" } }),
    [read]: { status: 200, body: { ...intakeView, status: "cancelled" } },
  });
  render(<ProjectUpload inquiryId="i1" onDone={onDone} />);
  await pickAndSubmit(user);
  await user.click(await screen.findByRole("button", { name: t("intake.replace.confirm") }));
  await waitFor(() => expect(onDone).toHaveBeenCalledWith("k3"));
  const uploads = calls.filter(({ key }) => key === upload);
  expect(uploads).toHaveLength(2);
  expect(bodyOf(uploads[1]?.init).has("replace")).toBe(false);
});
