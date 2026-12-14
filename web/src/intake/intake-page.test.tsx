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
import { flagText } from "./labels";
import type { IntakeView } from "./types";

const id = tonnage.inquiry.id;
const cardKey = `GET /inquiries/${id}`;
const intakeKey = `GET /inquiries/${id}/intake`;
const acceptKey = `POST /inquiries/${id}/intake/accept`;
const cancelKey = `POST /inquiries/${id}/intake/cancel`;

afterEach(() => {
  cleanup();
  clearToken();
  vi.unstubAllGlobals();
});

function view(patch: Partial<IntakeView> = {}): IntakeView {
  return { ...(structuredClone(intakeView) as unknown as IntakeView), ...patch };
}

function renderPage(routes: StubRoutes = {}, intake: IntakeView | null = view(), card: unknown = tonnage) {
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } },
    "GET /reports/morning": { status: 200, body: morning },
    [cardKey]: { status: 200, body: card },
    ...(intake === null ? {} : { [intakeKey]: { status: 200, body: intake } }),
    ...routes,
  });
  render(
    <MemoryRouter initialEntries={[`/inquiries/${id}/intake`]}>
      <AuthProvider><AppRoutes /></AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

function valueOf(label: string): HTMLElement {
  return screen.getByText(label, { selector: "dt" }).nextElementSibling as HTMLElement;
}

function tableOf(title: string): HTMLElement {
  return screen.getByRole("table", { name: title });
}

function bodyRows(table: HTMLElement): HTMLElement[] {
  return within(table).getAllByRole("row").slice(1);
}

test("the summary shows the counters of the view in a mono face", async () => {
  renderPage();
  await screen.findByText(t("intake.summary.pages"), { selector: "dt" });
  const { summary } = intakeView;
  const expected: [string, number][] = [
    ["intake.summary.pages", summary.pages],
    ["intake.summary.tables", summary.tables],
    ["intake.summary.rows", summary.rows],
    ["intake.summary.flagged_rows", summary.flagged_rows],
    ["intake.summary.blocking", summary.blocking],
    ["intake.summary.unknown_tables", summary.unknown_tables],
    ["intake.summary.waiting_model", summary.waiting_model],
    ["intake.summary.model_failed", summary.model_failed],
  ];
  for (const [key, count] of expected) {
    const value = valueOf(t(key as Parameters<typeof t>[0]));
    expect(value.textContent).toBe(String(count));
    expect(value.className).toContain("font-mono");
  }
});

test("the header links back to the inquiry and to the PDF, and shows the status of the intake", async () => {
  renderPage();
  const link = await screen.findByRole("link", { name: intakeView.file.name });
  expect(link.getAttribute("href")).toBe(`/api/v1/inquiries/${id}/project-files/${intakeView.file.id}`);
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  expect(screen.getByRole("link", { name: t("intake.page.back") }).getAttribute("href")).toBe(`/inquiries/${id}`);
  expect(screen.getByText(t("intake.status.open"))).not.toBeNull();
});

test("a page link of a table opens that page of the PDF in a new tab", async () => {
  renderPage();
  const table = await screen.findByRole("table", { name: "Таблица на странице 2" });
  const heading = table.closest("section") as HTMLElement;
  const link = within(heading).getByRole("link", { name: t("intake.table.page", { page: 2 }) });
  expect(link.getAttribute("href")).toBe(`/api/v1/inquiries/${id}/project-files/${intakeView.file.id}#page=2`);
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
});

test("a flagged row goes before the others", async () => {
  renderPage();
  const rows = bodyRows(await screen.findByRole("table", { name: "Спецификация металла" }));
  expect(rows).toHaveLength(3);
  expect(rows[0]?.textContent).toContain("Уголок 50х5");
  expect(rows[1]?.textContent).toContain("Балка 20Б1");
  expect(rows[2]?.textContent).toContain("Лист 10");
  expect(rows[0]?.textContent).toContain(flagText("vision_row"));
});

test("the source of a row is an icon and words: PDF text, read by the model, edited by a person", async () => {
  const edited = view();
  const row = edited.tables[0]?.rows[2];
  if (row === undefined) throw new Error("fixture");
  row.edited = true;
  renderPage({}, edited);
  const rows = bodyRows(await screen.findByRole("table", { name: "Спецификация металла" }));
  const vision = within(rows[0] as HTMLElement).getByText(t("intake.origin.vision"));
  expect(vision.previousElementSibling?.tagName.toLowerCase()).toBe("svg");
  const text = within(rows[1] as HTMLElement).getByText(t("intake.origin.text"));
  expect(text.previousElementSibling?.tagName.toLowerCase()).toBe("svg");
  const person = within(rows[2] as HTMLElement).getByText(t("intake.origin.edited"));
  expect(person.previousElementSibling?.tagName.toLowerCase()).toBe("svg");
});

test("confirmed and excluded rows say so in words with an icon", async () => {
  const marked = view();
  const [first, second] = marked.tables[0]?.rows ?? [];
  if (first === undefined || second === undefined) throw new Error("fixture");
  first.confirmed = true;
  second.excluded = true;
  renderPage({}, marked);
  const table = await screen.findByRole("table", { name: "Спецификация металла" });
  const confirmed = within(table).getByText(t("intake.row.confirmed"));
  expect(confirmed.previousElementSibling?.tagName.toLowerCase()).toBe("svg");
  const excluded = within(table).getByText(t("intake.row.excluded"));
  expect(excluded.previousElementSibling?.tagName.toLowerCase()).toBe("svg");
});

test("an empty value is shown as no value and never as zero", async () => {
  const empty = view();
  const row = empty.tables[0]?.rows[2];
  if (row?.fields == null) throw new Error("fixture");
  row.fields.weight = "";
  row.fields.total = "";
  renderPage({}, empty);
  const table = await screen.findByRole("table", { name: "Спецификация металла" });
  const rows = bodyRows(table);
  expect(within(rows[2] as HTMLElement).getAllByText(t("intake.no_value"))).toHaveLength(2);
  expect(within(table).queryByText("0")).toBeNull();
});

test("an unknown table shows its raw cells under its own header", async () => {
  renderPage();
  const table = await screen.findByRole("table", { name: "Таблица на странице 2" });
  expect(within(table).getByRole("columnheader", { name: "Наименование" })).not.toBeNull();
  expect(bodyRows(table)[0]?.textContent).toContain("Косынка");
  expect(within(table).getByText("К-1")).not.toBeNull();
});

test("page and table flags are a list with words, an icon and the blocking caption", async () => {
  const flagged = view();
  flagged.flags.push({ code: "page_unread", blocking: true, table: null, row: null, page: 2 });
  renderPage({}, flagged);
  const list = await screen.findByRole("list", { name: t("intake.flags.title") });
  const items = within(list).getAllByRole("listitem");
  // Only the page-level flag is in the top list: the table flag stands in the heading of its own table.
  expect(items).toHaveLength(1);
  const hard = items[0] as HTMLElement;
  expect(hard.textContent).toContain(flagText("page_unread"));
  expect(within(hard).getByText(t("intake.flags.blocking"))).not.toBeNull();
  expect(hard.querySelector("svg")).not.toBeNull();
  expect(list.textContent).not.toContain(flagText("table_unknown"));
  expect(list.textContent).not.toContain(flagText("vision_row"));
  const section = (await screen.findByRole("table", { name: "Таблица на странице 2" })).closest("section") as HTMLElement;
  const soft = within(section).getByText(flagText("table_unknown")).closest("li") as HTMLElement;
  expect(within(soft).getByText(t("intake.flags.non_blocking"))).not.toBeNull();
  expect(soft.querySelector("svg")).not.toBeNull();
});

test("accept is locked while the view cannot be accepted", async () => {
  renderPage();
  const button = await screen.findByRole<HTMLButtonElement>("button", { name: t("intake.accept.open") });
  expect(button.disabled).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: t("intake.cancel.open") }).disabled).toBe(false);
});

test("accept asks first, sends both revisions and goes to the inquiry card", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [acceptKey]: { status: 200, body: { parts: 3 } } }, view({ can_accept: true }));
  await user.click(await screen.findByRole("button", { name: t("intake.accept.open") }));
  expect(calls.some(({ key }) => key === acceptKey)).toBe(false);
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(t("intake.accept.text"))).not.toBeNull();
  await user.click(within(dialog).getByRole("button", { name: t("intake.accept.confirm") }));
  const heading = `${tonnage.inquiry.number} ${tonnage.inquiry.title}`;
  expect(await screen.findByRole("heading", { name: heading })).not.toBeNull();
  const sent = calls.filter(({ key }) => key === acceptKey);
  expect(sent).toHaveLength(1);
  expect(JSON.parse(String(sent[0]?.init?.body))).toEqual({
    revision: intakeView.revision,
    inquiry_revision: tonnage.inquiry.revision,
  });
});

test.each(["intake_stale", "inquiry_stale"])("a stale %s on accept offers to refresh the view and reads both again", async (code) => {
  const user = userEvent.setup();
  const calls = renderPage({ [acceptKey]: { status: 409, body: { error: code } } }, view({ can_accept: true }));
  await user.click(await screen.findByRole("button", { name: t("intake.accept.open") }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("intake.accept.confirm") }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(t("intake.stale.text"));
  const reads = () => calls.filter(({ key }) => key === intakeKey).length;
  const cardReads = () => calls.filter(({ key }) => key === cardKey).length;
  expect(reads()).toBe(1);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: t("intake.accept.open") }).disabled).toBe(true);
  await user.click(within(alert).getByRole("button", { name: t("intake.stale.reload") }));
  await waitFor(() => expect(reads()).toBe(2));
  expect(cardReads()).toBe(2);
  await waitFor(() => expect(screen.queryByText(t("intake.stale.text"))).toBeNull());
});

test("a blocked accept says why in words and the intake stays", async () => {
  const user = userEvent.setup();
  renderPage({ [acceptKey]: { status: 409, body: { error: "intake_blocked", detail: { blocking: 1 } } } }, view({ can_accept: true }));
  await user.click(await screen.findByRole("button", { name: t("intake.accept.open") }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("intake.accept.confirm") }));
  expect((await screen.findByRole("alert")).textContent).toContain(t("errors.intake_blocked"));
  expect(screen.getByRole("table", { name: "Спецификация металла" })).not.toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.stale.reload") })).toBeNull();
});

test("an unknown mark on accept is told in its own words", async () => {
  const user = userEvent.setup();
  renderPage(
    { [acceptKey]: { status: 422, body: { error: "inquiry_invalid", detail: { reason: "unknown_mark" } } } },
    view({ can_accept: true }),
  );
  await user.click(await screen.findByRole("button", { name: t("intake.accept.open") }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("intake.accept.confirm") }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toBe(t("intake.edit_reason.unknown_mark").replace(/^./, (c) => c.toUpperCase()));
});

test("cancel asks first, sends the revision and shows the cancelled status", async () => {
  const user = userEvent.setup();
  const cancelled = view({ status: "cancelled" });
  let reads = 0;
  const calls = renderPage({
    [cancelKey]: { status: 200, body: cancelled },
    [intakeKey]: () => {
      reads += 1;
      return { status: 200, body: reads === 1 ? view() : cancelled };
    },
  });
  await user.click(await screen.findByRole("button", { name: t("intake.cancel.open") }));
  expect(calls.some(({ key }) => key === cancelKey)).toBe(false);
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("button", { name: t("intake.cancel.confirm") }));
  await waitFor(() => expect(screen.getByText(t("intake.status.cancelled"))).not.toBeNull());
  const sent = calls.filter(({ key }) => key === cancelKey);
  expect(sent).toHaveLength(1);
  expect(JSON.parse(String(sent[0]?.init?.body))).toEqual({ revision: intakeView.revision });
  expect(screen.queryByRole("button", { name: t("intake.cancel.open") })).toBeNull();
});

test("keeping the intake in the dialog sends nothing", async () => {
  const user = userEvent.setup();
  const calls = renderPage();
  await user.click(await screen.findByRole("button", { name: t("intake.cancel.open") }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("intake.cancel.keep") }));
  expect(calls.some(({ key }) => key === cancelKey)).toBe(false);
});

test.each(["accepted", "cancelled"] as const)("an intake that is %s is read only and its status is in words", async (status) => {
  renderPage({}, view({ status, can_accept: true }));
  await screen.findByRole("table", { name: "Спецификация металла" });
  expect(screen.getByText(t(`intake.status.${status}`))).not.toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.accept.open") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.cancel.open") })).toBeNull();
  expect(screen.getByText(t("intake.page.read_only"))).not.toBeNull();
});

test("an inquiry that is closed leaves the intake read only", async () => {
  const closed = { ...tonnage, inquiry: { ...tonnage.inquiry, outcome: "client_declined" } };
  renderPage({}, view({ can_accept: true }), closed);
  await screen.findByRole("table", { name: "Спецификация металла" });
  expect(screen.getByText(t("intake.status.open"))).not.toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.accept.open") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.cancel.open") })).toBeNull();
  expect(screen.getByText(t("intake.page.read_only"))).not.toBeNull();
});

test("no intake: the words and a way back to the inquiry", async () => {
  renderPage({}, null);
  expect(await screen.findByText(t("intake.page.missing"))).not.toBeNull();
  expect(screen.getByRole("link", { name: t("intake.page.back") }).getAttribute("href")).toBe(`/inquiries/${id}`);
  expect(screen.queryByRole("button", { name: t("intake.accept.open") })).toBeNull();
});

test.each(["intake_not_open", "inquiry_not_draft", "inquiry_closed"])("a %s answer turns the page read only and offers to refresh", async (code) => {
  const user = userEvent.setup();
  renderPage({ [acceptKey]: { status: 409, body: { error: code } } }, view({ can_accept: true }));
  await user.click(await screen.findByRole("button", { name: t("intake.accept.open") }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("intake.accept.confirm") }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(t(`errors.${code}` as Parameters<typeof t>[0]));
  expect(within(alert).getByRole("button", { name: t("intake.stale.reload") })).not.toBeNull();
  expect(screen.getByRole<HTMLButtonElement>("button", { name: t("intake.accept.open") }).disabled).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: t("intake.cancel.open") }).disabled).toBe(true);
  for (const button of screen.getAllByRole<HTMLButtonElement>("button", { name: t("intake.row.edit") })) {
    expect(button.disabled).toBe(true);
  }
});

test("while the refresh waits, the saved edits stay on the page and the buttons stay locked", async () => {
  const user = userEvent.setup();
  const editsKey = `POST /inquiries/${id}/intake/edits`;
  const excluded = view({ revision: 4, can_accept: true });
  const first = excluded.tables[0];
  if (first === undefined) throw new Error("fixture");
  first.excluded = true;
  let reads = 0;
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  renderPage({
    [editsKey]: { status: 200, body: { ...excluded, reset_tables: [], remember_skipped: [] } },
    [acceptKey]: { status: 409, body: { error: "intake_stale" } },
    [intakeKey]: () => { reads += 1; return { status: 200, body: view({ can_accept: true }) }; },
  });
  const original = globalThis.fetch;
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    if (reads >= 1 && String(input).endsWith("/intake") && (init?.method ?? "GET") === "GET") await gate;
    return original(input, init);
  });
  const section = (await screen.findByRole("table", { name: "Спецификация металла" })).closest("section") as HTMLElement;
  await user.click(within(section).getByRole("button", { name: t("intake.table.exclude") }));
  expect(await screen.findByText(t("intake.table.excluded"))).not.toBeNull();
  await user.click(screen.getByRole("button", { name: t("intake.accept.open") }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("intake.accept.confirm") }));
  const alert = await screen.findByRole("alert");
  await user.click(within(alert).getByRole("button", { name: t("intake.stale.reload") }));
  expect(screen.getByText(t("intake.table.excluded"))).not.toBeNull();
  expect(screen.getByRole<HTMLButtonElement>("button", { name: t("intake.accept.open") }).disabled).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: t("intake.cancel.open") }).disabled).toBe(true);
  release();
  await waitFor(() => expect(screen.queryByText(t("intake.table.excluded"))).toBeNull());
  await waitFor(() => expect(screen.queryByText(t("intake.stale.text"))).toBeNull());
});

test("a table without a mark says so in the heading as a common sheet", async () => {
  const marked = view();
  const table = marked.tables[0];
  if (table === undefined) throw new Error("fixture");
  table.no_mark = true;
  table.mark = null;
  table.mark_count = null;
  renderPage({}, marked);
  const section = (await screen.findByRole("table", { name: "Спецификация металла" })).closest("section") as HTMLElement;
  const heading = section.querySelector("h2")?.parentElement as HTMLElement;
  expect(within(heading).getByText(t("intake.table.no_mark_common"))).not.toBeNull();
});

test("a stale accept closes the dialog and puts the focus on the refresh button", async () => {
  const user = userEvent.setup();
  renderPage({ [acceptKey]: { status: 409, body: { error: "intake_stale" } } }, view({ can_accept: true }));
  await user.click(await screen.findByRole("button", { name: t("intake.accept.open") }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("intake.accept.confirm") }));
  const reload = await screen.findByRole("button", { name: t("intake.stale.reload") });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(document.activeElement).toBe(reload));
});

test("a closed inquiry keeps the page links of the rows and has no edit buttons", async () => {
  const closed = { ...tonnage, inquiry: { ...tonnage.inquiry, outcome: "client_declined" } };
  renderPage({}, view(), closed);
  const table = await screen.findByRole("table", { name: "Спецификация металла" });
  expect(screen.queryByRole("button", { name: t("intake.row.edit") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.table.exclude") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.row.exclude") })).toBeNull();
  expect(screen.queryAllByRole("combobox")).toHaveLength(0);
  expect(within(table).getAllByRole("link", { name: t("intake.row.page_link", { page: 1 }) }).length).toBeGreaterThan(0);
});


test("accept dialog mentions marks replace parts when elements present", async () => {
  const user = userEvent.setup();
  const next = view();
  next.tables[0]!.kind = "elements";
  next.can_accept = true;
  renderPage({}, next);
  await user.click(await screen.findByRole("button", { name: t("intake.accept.open") }));
  expect(screen.getByText(t("intake.accept.text_elements"))).toBeTruthy();
});
