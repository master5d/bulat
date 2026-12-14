import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { clearToken, setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import intakeView from "../test/fixtures/inquiry-intake.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import morning from "../test/fixtures/morning.json";
import { fieldLabel } from "./labels";
import type { IntakeEditView, IntakeView } from "./types";

const id = tonnage.inquiry.id;
const intakeKey = `GET /inquiries/${id}/intake`;
const editsKey = `POST /inquiries/${id}/intake/edits`;

afterEach(() => {
  cleanup();
  clearToken();
  vi.unstubAllGlobals();
});

function view(): IntakeView {
  return structuredClone(intakeView) as unknown as IntakeView;
}

function edited(patch: Partial<IntakeView> = {}): IntakeEditView {
  return { ...view(), ...patch, reset_tables: [], remember_skipped: [] };
}

function renderPage(routes: StubRoutes = {}, intake: IntakeView = view()) {
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } },
    "GET /reports/morning": { status: 200, body: morning },
    [`GET /inquiries/${id}`]: { status: 200, body: tonnage },
    [intakeKey]: { status: 200, body: intake },
    ...routes,
  });
  render(
    <MemoryRouter initialEntries={[`/inquiries/${id}/intake`]}>
      <AuthProvider><AppRoutes /></AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

async function rowOf(text: string): Promise<HTMLElement> {
  const table = await screen.findByRole("table", { name: "Спецификация металла" });
  const row = within(table).getAllByRole("row").find((candidate) => candidate.textContent?.includes(text));
  if (row === undefined) throw new Error(`no row with ${text}`);
  return row;
}

function sentBody(calls: { key: string; init: RequestInit | undefined }[]) {
  const sent = calls.filter(({ key }) => key === editsKey);
  expect(sent).toHaveLength(1);
  return JSON.parse(String(sent[0]?.init?.body));
}

test("editing the profile sends one set_fields with the changed field only", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited({ revision: 4 }) } });
  const row = await rowOf("Балка 20Б1");
  await user.click(within(row).getByRole("button", { name: t("intake.row.edit") }));
  const profile = screen.getByLabelText(fieldLabel("profile"));
  await user.clear(profile);
  await user.type(profile, "Балка 25Б1");
  await user.click(screen.getByRole("button", { name: t("intake.row.save") }));
  await waitFor(() => expect(calls.some(({ key }) => key === editsKey)).toBe(true));
  expect(sentBody(calls)).toEqual({
    revision: intakeView.revision,
    ops: [{ op: "set_fields", row: "t1r1", fields: { profile: "Балка 25Б1" } }],
  });
});

test("a cleared field goes as an empty string and never as zero", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const row = await rowOf("Балка 20Б1");
  await user.click(within(row).getByRole("button", { name: t("intake.row.edit") }));
  await user.clear(screen.getByLabelText(fieldLabel("weight")));
  await user.click(screen.getByRole("button", { name: t("intake.row.save") }));
  await waitFor(() => expect(calls.some(({ key }) => key === editsKey)).toBe(true));
  const body = sentBody(calls);
  expect(body.ops[0].fields).toEqual({ weight: "" });
  expect(JSON.stringify(body)).not.toContain('"0"');
});

test("only what the person changed against the opened form goes, not a field that another window changed", async () => {
  const user = userEvent.setup();
  const other = view();
  const changed = other.tables[0]?.rows[0];
  if (changed?.fields == null) throw new Error("fixture");
  changed.fields.profile = "Балка 30Б1";
  changed.edited = true;
  other.revision = 4;
  const reads = [view(), other];
  let read = 0;
  let sent = 0;
  const calls = renderPage({
    [intakeKey]: () => ({ status: 200, body: reads[Math.min(read++, 1)] }),
    [editsKey]: () => {
      sent += 1;
      return sent === 1 ? { status: 409, body: { error: "intake_stale" } } : { status: 200, body: edited({ revision: 5 }) };
    },
  });
  const row = await rowOf("Балка 20Б1");
  await user.click(within(row).getByRole("button", { name: t("intake.row.edit") }));
  const length = screen.getByLabelText(fieldLabel("length"));
  await user.clear(length);
  await user.type(length, "6100");
  await user.click(screen.getByRole("button", { name: t("intake.row.save") }));
  const alert = await screen.findByRole("alert");
  await user.click(within(alert).getByRole("button", { name: t("intake.stale.reload") }));
  await waitFor(() => expect(screen.queryByText(t("intake.stale.text"))).toBeNull());
  // The other window changed the profile in the view; the open form still holds what it had when it was opened.
  await user.click(screen.getByRole("button", { name: t("intake.row.save") }));
  await waitFor(() => expect(calls.filter(({ key }) => key === editsKey)).toHaveLength(2));
  const second = JSON.parse(String(calls.filter(({ key }) => key === editsKey)[1]?.init?.body));
  expect(second).toEqual({ revision: 4, ops: [{ op: "set_fields", row: "t1r1", fields: { length: "6100" } }] });
});

test("saving without a change sends nothing and closes the form", async () => {
  const user = userEvent.setup();
  const calls = renderPage();
  const row = await rowOf("Балка 20Б1");
  await user.click(within(row).getByRole("button", { name: t("intake.row.edit") }));
  await user.click(screen.getByRole("button", { name: t("intake.row.save") }));
  expect(calls.some(({ key }) => key === editsKey)).toBe(false);
  expect(screen.queryByLabelText(fieldLabel("profile"))).toBeNull();
});

test("the saved answer replaces the view", async () => {
  const user = userEvent.setup();
  const answer = edited({ revision: 4 });
  const first = answer.tables[0]?.rows[0];
  if (first?.fields == null) throw new Error("fixture");
  first.fields.profile = "Балка 25Б1";
  first.edited = true;
  renderPage({ [editsKey]: { status: 200, body: answer } });
  const row = await rowOf("Балка 20Б1");
  await user.click(within(row).getByRole("button", { name: t("intake.row.edit") }));
  const profile = screen.getByLabelText(fieldLabel("profile"));
  await user.clear(profile);
  await user.type(profile, "Балка 25Б1");
  await user.click(screen.getByRole("button", { name: t("intake.row.save") }));
  expect((await rowOf("Балка 25Б1")).textContent).toContain(t("intake.origin.edited"));
});

test("confirm sends confirm row, only for a vision row that is not confirmed", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const textRow = await rowOf("Балка 20Б1");
  expect(within(textRow).queryByRole("button", { name: t("intake.row.confirm") })).toBeNull();
  const row = await rowOf("Уголок 50х5");
  await user.click(within(row).getByRole("button", { name: t("intake.row.confirm") }));
  await waitFor(() => expect(calls.some(({ key }) => key === editsKey)).toBe(true));
  expect(sentBody(calls)).toEqual({ revision: intakeView.revision, ops: [{ op: "confirm", row: "t1r2" }] });
});

test("exclude sends excluded true, and an excluded row offers to bring it back", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const row = await rowOf("Балка 20Б1");
  await user.click(within(row).getByRole("button", { name: t("intake.row.exclude") }));
  await waitFor(() => expect(calls.some(({ key }) => key === editsKey)).toBe(true));
  expect(sentBody(calls).ops).toEqual([{ op: "exclude", row: "t1r1", excluded: true }]);
});

test("an excluded row has a restore button that sends excluded false", async () => {
  const user = userEvent.setup();
  const marked = view();
  const target = marked.tables[0]?.rows[0];
  if (target === undefined) throw new Error("fixture");
  target.excluded = true;
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } }, marked);
  const row = await rowOf("Балка 20Б1");
  expect(within(row).queryByRole("button", { name: t("intake.row.exclude") })).toBeNull();
  await user.click(within(row).getByRole("button", { name: t("intake.row.restore") }));
  await waitFor(() => expect(calls.some(({ key }) => key === editsKey)).toBe(true));
  expect(sentBody(calls).ops).toEqual([{ op: "exclude", row: "t1r1", excluded: false }]);
});

test("a refused edit says why next to the row that was edited", async () => {
  const user = userEvent.setup();
  renderPage({
    [editsKey]: { status: 422, body: { error: "inquiry_invalid", detail: { op: 0, reason: "unknown_row" } } },
  });
  const row = await rowOf("Балка 20Б1");
  await user.click(within(row).getByRole("button", { name: t("intake.row.exclude") }));
  expect((await within(row).findByRole("alert")).textContent).toContain(t("intake.edit_reason.unknown_row"));
  const other = await rowOf("Лист 10");
  expect(within(other).queryByRole("alert")).toBeNull();
});

test("a stale edit offers to refresh and keeps what was typed", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 409, body: { error: "intake_stale" } } });
  const row = await rowOf("Балка 20Б1");
  await user.click(within(row).getByRole("button", { name: t("intake.row.edit") }));
  const profile = screen.getByLabelText(fieldLabel("profile"));
  await user.clear(profile);
  await user.type(profile, "Балка 25Б1");
  await user.click(screen.getByRole("button", { name: t("intake.row.save") }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(t("intake.stale.text"));
  expect((screen.getByLabelText(fieldLabel("profile")) as HTMLInputElement).value).toBe("Балка 25Б1");
  const reads = () => calls.filter(({ key }) => key === intakeKey).length;
  await user.click(within(alert).getByRole("button", { name: t("intake.stale.reload") }));
  await waitFor(() => expect(reads()).toBe(2));
});

test.each(["accepted", "cancelled"] as const)("an intake that is %s has no edit buttons", async (status) => {
  renderPage({}, { ...view(), status });
  await screen.findByRole("table", { name: "Спецификация металла" });
  for (const key of ["intake.row.edit", "intake.row.confirm", "intake.row.exclude", "intake.table.exclude"] as const) {
    expect(screen.queryByRole("button", { name: t(key) })).toBeNull();
  }
});
