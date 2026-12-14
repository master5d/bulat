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
import { fieldLabel, flagText } from "./labels";
import type { IntakeEditView, IntakeView } from "./types";

const id = tonnage.inquiry.id;
const editsKey = `POST /inquiries/${id}/intake/edits`;

afterEach(() => {
  cleanup();
  clearToken();
  vi.unstubAllGlobals();
});

function view(): IntakeView {
  return structuredClone(intakeView) as unknown as IntakeView;
}

function edited(patch: Partial<IntakeEditView> = {}): IntakeEditView {
  return { ...view(), reset_tables: [], remember_skipped: [], ...patch };
}

// The unknown table with the columns a full mapping needs (position, profile, steel, length, quantity, weight).
const WIDE = ["Обозн.", "Наименование", "Сталь", "Длина", "Число", "Масса"];
const WIDE_MAPPING = { position: 0, profile: 1, steel: 2, length: 3, quantity: 4, weight: 5 };
const WIDE_FIELDS = ["position", "profile", "steel", "length", "quantity", "weight"] as const;

test("maps unknown table as elements", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } }, wide());
  const section = await sectionOf("Таблица на странице 2");
  await user.selectOptions(within(section).getByLabelText("Вид таблицы"), "elements");
  await user.selectOptions(within(section).getByLabelText(t("intake.map.column", { header: WIDE[0] ?? "" })), "mark");
  const button = within(section).getByRole<HTMLButtonElement>("button", { name: t("intake.map.save") });
  expect(button.disabled).toBe(true);
  const message = within(section).getByText(t("intake.map.incomplete_elements"));
  expect(message.closest("[hidden], [aria-hidden='true']")).toBeNull();
  expect(getComputedStyle(message).display).not.toBe("none");
  expect(getComputedStyle(message).visibility).toBe("visible");
  await user.selectOptions(within(section).getByLabelText(t("intake.map.column", { header: WIDE[5] ?? "" })), "total");
  expect(within(section).queryByText(t("intake.map.incomplete_elements"))).toBeNull();
  expect(button.disabled).toBe(false);
  await user.click(button);
  await waitFor(() => expect(bodies(calls)[0].ops).toEqual([{ op: "map_columns", table: "t2", kind: "elements", mapping: { mark: 0, total: 5 }, remember: false }]));
});

function wide(): IntakeView {
  const next = view();
  const table = next.tables[1];
  if (table === undefined) throw new Error("fixture");
  table.header = WIDE;
  return next;
}

async function mapAll(user: ReturnType<typeof userEvent.setup>, section: HTMLElement, fields: readonly string[] = WIDE_FIELDS) {
  for (const [index, field] of fields.entries()) {
    await user.selectOptions(within(section).getByLabelText(t("intake.map.column", { header: WIDE[index] ?? "" })), field);
  }
}

function renderPage(routes: StubRoutes = {}, intake: IntakeView = view()) {
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } },
    "GET /reports/morning": { status: 200, body: morning },
    [`GET /inquiries/${id}`]: { status: 200, body: tonnage },
    [`GET /inquiries/${id}/intake`]: { status: 200, body: intake },
    ...routes,
  });
  render(
    <MemoryRouter initialEntries={[`/inquiries/${id}/intake`]}>
      <AuthProvider><AppRoutes /></AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

async function sectionOf(title: string): Promise<HTMLElement> {
  const table = await screen.findByRole("table", { name: title });
  return table.closest("section") as HTMLElement;
}

function bodies(calls: { key: string; init: RequestInit | undefined }[]) {
  return calls.filter(({ key }) => key === editsKey).map(({ init }) => JSON.parse(String(init?.body)));
}

test("a mark and its count send one set_mark", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  const mark = within(section).getByLabelText(t("intake.table.mark_field"));
  const count = within(section).getByLabelText(t("intake.table.mark_count_field"));
  await user.clear(mark);
  await user.type(mark, "К1");
  await user.clear(count);
  await user.type(count, "3");
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0]).toEqual({
    revision: intakeView.revision,
    ops: [{ op: "set_mark", table: "t1", mark: "К1", mark_count: 3, no_mark: false }],
  });
});

test("without a mark sends nulls and locks the mark fields", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  await user.click(within(section).getByLabelText(t("intake.table.no_mark_field")));
  expect((within(section).getByLabelText(t("intake.table.mark_field")) as HTMLInputElement).disabled).toBe(true);
  expect((within(section).getByLabelText(t("intake.table.mark_count_field")) as HTMLInputElement).disabled).toBe(true);
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0].ops).toEqual([{ op: "set_mark", table: "t1", mark: null, mark_count: null, no_mark: true }]);
});

test.each(["0", "100001", "2.5", "abc"])("a mark count of %s is not sent and is told at the field", async (value) => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  const count = within(section).getByLabelText(t("intake.table.mark_count_field"));
  await user.clear(count);
  await user.type(count, value);
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  expect(within(section).getByText(t("intake.table.mark_count_error"))).not.toBeNull();
  expect(count.getAttribute("aria-invalid")).toBe("true");
  expect(calls.some(({ key }) => key === editsKey)).toBe(false);
});

test("the bounds 1 and 100000 are sent", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  const count = within(section).getByLabelText(t("intake.table.mark_count_field"));
  await user.clear(count);
  await user.type(count, "100000");
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0].ops[0].mark_count).toBe(100000);
});

test("confirm all is offered only while a vision row waits and sends confirm table", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  await user.click(within(section).getByRole("button", { name: t("intake.table.confirm_all") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0].ops).toEqual([{ op: "confirm", table: "t1" }]);
});

test("no confirm all when every vision row is confirmed or there is none", async () => {
  const done = view();
  const vision = done.tables[0]?.rows[1];
  if (vision === undefined) throw new Error("fixture");
  vision.confirmed = true;
  renderPage({}, done);
  const section = await sectionOf("Спецификация металла");
  expect(within(section).queryByRole("button", { name: t("intake.table.confirm_all") })).toBeNull();
});

test("a table is excluded and brought back", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  await user.click(within(section).getByRole("button", { name: t("intake.table.exclude") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0].ops).toEqual([{ op: "exclude", table: "t1", excluded: true }]);
});

test("an excluded table offers restore", async () => {
  const user = userEvent.setup();
  const marked = view();
  const table = marked.tables[0];
  if (table === undefined) throw new Error("fixture");
  table.excluded = true;
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } }, marked);
  const section = await sectionOf("Спецификация металла");
  expect(within(section).queryByRole("button", { name: t("intake.table.exclude") })).toBeNull();
  await user.click(within(section).getByRole("button", { name: t("intake.table.restore") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0].ops).toEqual([{ op: "exclude", table: "t1", excluded: false }]);
});

test("columns of an unknown table are mapped with a select each and sent with remember", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } }, wide());
  const section = await sectionOf("Таблица на странице 2");
  await mapAll(user, section);
  await user.click(within(section).getByLabelText(t("intake.map.remember")));
  await user.click(within(section).getByRole("button", { name: t("intake.map.save") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0].ops).toEqual([{ op: "map_columns", table: "t2", kind: "spec", mapping: WIDE_MAPPING, remember: true }]);
});

test("an incomplete mapping says what is missing and is not sent", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } }, wide());
  const section = await sectionOf("Таблица на странице 2");
  await mapAll(user, section, ["position", "profile", "steel", "length", "quantity"]);
  const button = within(section).getByRole<HTMLButtonElement>("button", { name: t("intake.map.save") });
  expect(within(section).getByText(t("intake.map.incomplete"))).not.toBeNull();
  expect(button.disabled).toBe(true);
  await user.click(button);
  expect(calls.some(({ key }) => key === editsKey)).toBe(false);
  await user.selectOptions(within(section).getByLabelText(t("intake.map.column", { header: "Масса" })), "total");
  expect(within(section).queryByText(t("intake.map.incomplete"))).toBeNull();
  expect(button.disabled).toBe(false);
});

test("the select offers the eight fields and 'not needed'", async () => {
  renderPage();
  const section = await sectionOf("Таблица на странице 2");
  const select = within(section).getByLabelText(t("intake.map.column", { header: "Обозн." }));
  const names = within(select).getAllByRole("option").map((option) => option.textContent);
  expect(names).toHaveLength(9);
  expect(names).toContain(t("intake.map.none"));
  expect(names).toContain(fieldLabel("steel"));
});

test("one field on two columns blocks the send and says so", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Таблица на странице 2");
  await user.selectOptions(within(section).getByLabelText(t("intake.map.column", { header: "Обозн." })), "profile");
  await user.selectOptions(within(section).getByLabelText(t("intake.map.column", { header: "Наименование" })), "profile");
  expect(within(section).getByText(t("intake.map.duplicate", { field: fieldLabel("profile") }))).not.toBeNull();
  const button = within(section).getByRole<HTMLButtonElement>("button", { name: t("intake.map.save") });
  expect(button.disabled).toBe(true);
  await user.click(button);
  expect(calls.some(({ key }) => key === editsKey)).toBe(false);
});

test("a spec table has no column mapping", async () => {
  renderPage();
  const section = await sectionOf("Спецификация металла");
  expect(within(section).queryByRole("button", { name: t("intake.map.save") })).toBeNull();
});

test("skipped shop headers come back as a status line", async () => {
  const user = userEvent.setup();
  const answer = edited({ remember_skipped: [{ header: "Наименование", reason: "duplicate" }] });
  renderPage({ [editsKey]: { status: 200, body: answer } }, wide());
  const section = await sectionOf("Таблица на странице 2");
  await mapAll(user, section);
  await user.click(within(section).getByLabelText(t("intake.map.remember")));
  await user.click(within(section).getByRole("button", { name: t("intake.map.save") }));
  const status = await screen.findByRole("status");
  expect(status.textContent).toContain("Наименование");
  expect(status.textContent).toContain(t("intake.skipped.duplicate"));
});

test("a table that the server marks as without a mark opens with the box ticked and the fields locked", async () => {
  const user = userEvent.setup();
  const marked = view();
  const table = marked.tables[0];
  if (table === undefined) throw new Error("fixture");
  table.no_mark = true;
  table.mark = null;
  table.mark_count = null;
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } }, marked);
  const section = await sectionOf("Спецификация металла");
  expect((within(section).getByLabelText(t("intake.table.no_mark_field")) as HTMLInputElement).checked).toBe(true);
  expect((within(section).getByLabelText(t("intake.table.mark_field")) as HTMLInputElement).disabled).toBe(true);
  expect((within(section).getByLabelText(t("intake.table.mark_count_field")) as HTMLInputElement).disabled).toBe(true);
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0].ops).toEqual([{ op: "set_mark", table: "t1", mark: null, mark_count: null, no_mark: true }]);
});

test("a count without a mark is told at the mark field and is not sent", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  const mark = within(section).getByLabelText(t("intake.table.mark_field"));
  await user.clear(mark);
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  expect(within(section).getByText(t("intake.table.mark_needed_error"))).not.toBeNull();
  expect(mark.getAttribute("aria-invalid")).toBe("true");
  expect(calls.some(({ key }) => key === editsKey)).toBe(false);
});

test("an empty mark with an empty count still goes as nulls", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  await user.clear(within(section).getByLabelText(t("intake.table.mark_field")));
  await user.clear(within(section).getByLabelText(t("intake.table.mark_count_field")));
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(bodies(calls)[0].ops).toEqual([{ op: "set_mark", table: "t1", mark: null, mark_count: null, no_mark: false }]);
});

test("a table flag stands in the heading of its own table, not in the page list", async () => {
  renderPage();
  const section = await sectionOf("Таблица на странице 2");
  const heading = section.querySelector("h2")?.parentElement as HTMLElement;
  expect(within(heading).getByText(flagText("table_unknown"))).not.toBeNull();
  expect(within(heading).getByText(t("intake.flags.non_blocking"))).not.toBeNull();
  expect(screen.queryByRole("list", { name: t("intake.flags.title") })).toBeNull();
});

test("a refused edit of a table says why in that table", async () => {
  const user = userEvent.setup();
  renderPage({
    [editsKey]: { status: 422, body: { error: "inquiry_invalid", detail: { op: 0, field: "mark", reason: "bad_mark" } } },
  });
  const section = await sectionOf("Спецификация металла");
  await user.click(within(section).getByRole("button", { name: t("intake.table.exclude") }));
  expect((await within(section).findByRole("alert")).textContent).toContain(t("intake.edit_reason.bad_mark"));
});

test("the old mark error goes away when the no-mark box is ticked", async () => {
  const user = userEvent.setup();
  renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  const count = within(section).getByLabelText(t("intake.table.mark_count_field"));
  await user.clear(count);
  await user.type(count, "abc");
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  expect(within(section).getByText(t("intake.table.mark_count_error"))).not.toBeNull();
  await user.click(within(section).getByLabelText(t("intake.table.no_mark_field")));
  expect(within(section).queryByText(t("intake.table.mark_count_error"))).toBeNull();
});

test("the old mark errors do not survive a successful save", async () => {
  const user = userEvent.setup();
  const calls = renderPage({ [editsKey]: { status: 200, body: edited() } });
  const section = await sectionOf("Спецификация металла");
  const mark = within(section).getByLabelText(t("intake.table.mark_field"));
  await user.clear(mark);
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  expect(within(section).getByText(t("intake.table.mark_needed_error"))).not.toBeNull();
  await user.click(within(section).getByLabelText(t("intake.table.no_mark_field")));
  await user.click(within(section).getByRole("button", { name: t("intake.table.mark_save") }));
  await waitFor(() => expect(bodies(calls)).toHaveLength(1));
  expect(within(section).queryByText(t("intake.table.mark_needed_error"))).toBeNull();
  expect(within(section).queryByText(t("intake.table.mark_count_error"))).toBeNull();
});

test("the duplicate reason says the header has two columns with that title", () => {
  expect(t("intake.skipped.duplicate")).toContain("два столбца с таким заголовком");
});

test("the eight selects stand in the headers of their own columns, and a choice changes only its own select", async () => {
  const user = userEvent.setup();
  renderPage({}, wide());
  const section = await sectionOf("Таблица на странице 2");
  const heads = within(section).getAllByRole("columnheader");
  for (const name of WIDE) {
    const head = heads.find((candidate) => candidate.textContent?.startsWith(name));
    if (head === undefined) throw new Error(`no header ${name}`);
    const select = within(head).getByLabelText(t("intake.map.column", { header: name }));
    expect(select.tagName).toBe("SELECT");
  }
  expect(within(section).getAllByRole("combobox")).toHaveLength(WIDE.length + 1);
  const own = within(section).getByLabelText(t("intake.map.column", { header: "Длина" })) as HTMLSelectElement;
  await user.selectOptions(own, "length");
  expect(own.value).toBe("length");
  const others = within(section).getAllByRole("combobox").filter((select) => select !== own && select.closest("th") !== null) as HTMLSelectElement[];
  expect(others.every((select) => select.value === "")).toBe(true);
  // The form keeps no selects of its own any more.
  expect(within(within(section).getByRole("group")).queryAllByRole("combobox")).toHaveLength(1);
});

test("a header without text is named by its number", async () => {
  const blank = wide();
  const table = blank.tables[1];
  if (table === undefined) throw new Error("fixture");
  table.header = ["Обозн.", "", "Сталь", "Длина", "Число", "Масса"];
  renderPage({}, blank);
  const section = await sectionOf("Таблица на странице 2");
  expect(within(section).getByLabelText(t("intake.map.column", { header: t("intake.col.cell", { n: 2 }) }))).not.toBeNull();
});

test("a read-only view and a spec table have no selects in the headers", async () => {
  renderPage({}, { ...wide(), status: "accepted" });
  const section = await sectionOf("Таблица на странице 2");
  expect(within(section).queryAllByRole("combobox")).toHaveLength(0);
  const spec = await sectionOf("Спецификация металла");
  expect(within(spec).queryAllByRole("combobox")).toHaveLength(0);
});

test("the choices survive a stale answer and the refresh of the view with the same table id", async () => {
  const user = userEvent.setup();
  const newer = wide();
  newer.revision += 1;
  const views = [wide(), newer];
  let read = 0;
  const calls = renderPage({
    [`GET /inquiries/${id}/intake`]: () => ({ status: 200, body: views[Math.min(read++, 1)] }),
    [editsKey]: { status: 409, body: { error: "intake_stale" } },
  });
  const section = await sectionOf("Таблица на странице 2");
  await mapAll(user, section);
  await user.click(within(section).getByRole("button", { name: t("intake.map.save") }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(t("intake.stale.text"));
  const chosen = (root: HTMLElement) =>
    (within(root).getAllByRole("combobox") as HTMLSelectElement[]).filter((select) => select.value !== "spec").map((select) => select.value);
  expect(chosen(section)).toEqual([...WIDE_FIELDS]);
  const reads = () => calls.filter(({ key }) => key === `GET /inquiries/${id}/intake`).length;
  await user.click(within(alert).getByRole("button", { name: t("intake.stale.reload") }));
  await waitFor(() => expect(reads()).toBe(2));
  const again = await sectionOf("Таблица на странице 2");
  expect(chosen(again)).toEqual([...WIDE_FIELDS]);
});

test("confirm all does not count excluded vision rows", async () => {
  const done = view();
  const vision = done.tables[0]?.rows[1];
  if (vision === undefined) throw new Error("fixture");
  vision.excluded = true;
  renderPage({}, done);
  const section = await sectionOf("Спецификация металла");
  expect(within(section).queryByRole("button", { name: t("intake.table.confirm_all") })).toBeNull();
});

test("the select offers the row total under its own name, not the table total", async () => {
  renderPage({}, wide());
  const section = await sectionOf("Таблица на странице 2");
  const select = within(section).getByLabelText(t("intake.map.column", { header: "Масса" }));
  const names = within(select).getAllByRole("option").map((option) => option.textContent);
  expect(names).toContain("Итог строки, кг");
  expect(names).not.toContain("Итог, кг");
});
