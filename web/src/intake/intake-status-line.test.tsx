import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import intakeView from "../test/fixtures/inquiry-intake.json";
import { IntakeStatusLine } from "./intake-status-line";

const read = "GET /inquiries/i1/intake";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderLine() {
  render(<MemoryRouter><IntakeStatusLine inquiryId="i1" /></MemoryRouter>);
}

test("an open intake shows status, file name, counts and the link", async () => {
  stubFetch({ [read]: { status: 200, body: { ...intakeView, summary: { ...intakeView.summary, flagged_rows: 5, blocking: 2 } } } });
  renderLine();
  expect(await screen.findByText(t("intake.status.open"))).not.toBeNull();
  expect(screen.getByText(/demo-project\.pdf/)).not.toBeNull();
  expect(screen.getByText(/помечено 5, блокирует 2/)).not.toBeNull();
  expect(screen.getByRole("link", { name: t("intake.line.open") }).getAttribute("href")).toBe("/inquiries/i1/intake");
});

test("an accepted intake is shown by its status", async () => {
  stubFetch({ [read]: { status: 200, body: { ...intakeView, status: "accepted" } } });
  renderLine();
  expect(await screen.findByText(t("intake.status.accepted"))).not.toBeNull();
});

test("no intake: the live region stays, empty, without a retry button", async () => {
  const calls = stubFetch({ [read]: { status: 404, body: { error: "not_found" } } });
  const { container } = render(<MemoryRouter><IntakeStatusLine inquiryId="i1" /></MemoryRouter>);
  expect(screen.getByRole("status")).not.toBeNull();
  await vi.waitFor(() => expect(calls).toHaveLength(1));
  // The read is answered (the stub resolved) and React has applied the result before the line is checked.
  await act(async () => {
    await vi.mocked(fetch).mock.results[0]?.value;
  });
  expect(screen.getByRole("status").textContent).toBe("");
  expect(container.textContent).toBe("");
  expect(screen.queryByRole("button")).toBeNull();
});

test("a failed read is told, and retry reads again", async () => {
  let n = 0;
  const calls = stubFetch({
    [read]: () => (++n === 1 ? { status: 500, body: { error: "bulat_error" } } : { status: 200, body: intakeView }),
  });
  renderLine();
  expect(screen.getByRole("status")).not.toBeNull();
  expect(await screen.findByText(t("intake.line.read_failed"))).not.toBeNull();
  fireEvent.click(screen.getByRole("button", { name: t("intake.line.retry") }));
  expect(await screen.findByText(t("intake.status.open"))).not.toBeNull();
  expect(calls).toHaveLength(2);
  expect(screen.queryByText(t("intake.line.read_failed"))).toBeNull();
  expect(screen.getByRole("status")).not.toBeNull();
});

test("a 404 with another code is an error, not 'no intake'", async () => {
  stubFetch({ [read]: { status: 404, body: { error: "inquiry_not_found" } } });
  renderLine();
  expect(await screen.findByText(t("intake.line.read_failed"))).not.toBeNull();
  expect(screen.getByRole("button", { name: t("intake.line.retry") })).not.toBeNull();
});
