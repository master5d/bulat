import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import intakeView from "../test/fixtures/inquiry-intake.json";
import { fieldLabel } from "./labels";
import { IntakeTable } from "./intake-table";
import type { ApplyOps, IntakeFlag, IntakeTable as Table_, IntakeView } from "./types";

afterEach(cleanup);

function fresh(): IntakeView {
  return structuredClone(intakeView) as unknown as IntakeView;
}

type Props = { table: Table_; flags: IntakeFlag[]; editable?: boolean };

function Shown({ table, flags, editable = true, apply }: Props & { apply: ApplyOps }) {
  return (
    <MemoryRouter>
      <IntakeTable table={table} flags={flags} tableFlags={[]} editable={editable} inquiryId="q" fileId="f" apply={apply} busy={false} />
    </MemoryRouter>
  );
}

const never: ApplyOps = async () => ({ ok: false, message: null });
const rowsOf = () => screen.getAllByRole("row");
const rowWith = (text: string) => {
  const row = rowsOf().find((candidate) => candidate.textContent?.includes(text));
  if (row === undefined) throw new Error(`no row with ${text}`);
  return row;
};
const editIn = (row: HTMLElement) => within(row).getByRole("button", { name: t("intake.row.edit") });

test("an open form is its own row across the whole table, right under its data row", async () => {
  const user = userEvent.setup();
  const view = fresh();
  const table = view.tables[0] as Table_;
  render(<Shown table={table} flags={[]} apply={never} />);
  const columns = screen.getAllByRole("columnheader").length;
  const before = rowsOf().length;
  await user.click(editIn(rowWith("Балка 20Б1")));
  const all = rowsOf();
  expect(all).toHaveLength(before + 1);
  const index = all.findIndex((row) => row.textContent?.includes("Балка 20Б1") && within(row).queryByRole("button", { name: t("intake.row.exclude") }) !== null);
  const detail = all[index + 1] as HTMLElement;
  const cells = within(detail).getAllByRole("cell");
  expect(cells).toHaveLength(1);
  expect(cells[0]?.getAttribute("colspan")).toBe(String(columns));
  expect(within(detail).getByLabelText(fieldLabel("profile"))).toBeTruthy();
});

test("a table read from a scan has no title of its own: the heading names its page and mark", () => {
  const table = { ...(fresh().tables[0] as Table_), title: "", page: 3, mark: "Ф3" };
  render(<Shown table={table} flags={[]} apply={never} />);
  expect(screen.getByRole("heading", { level: 2 }).textContent).toBe(t("intake.table.untitled_spec", { page: 3, mark: "Ф3" }));
  cleanup();
  render(<Shown table={{ ...table, mark: null }} flags={[]} apply={never} />);
  expect(screen.getByRole("heading", { level: 2 }).textContent).toBe(t("intake.table.untitled", { page: 3 }));
});

test("a titled table keeps its own title as heading", () => {
  const table = { ...(fresh().tables[0] as Table_), title: "Спецификация стали. Марка Ф1" };
  render(<Shown table={table} flags={[]} apply={never} />);
  expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("Спецификация стали. Марка Ф1");
});

test("two forms stay open at once and their legends tell the rows apart", async () => {
  const user = userEvent.setup();
  const table = fresh().tables[0] as Table_;
  render(<Shown table={table} flags={[]} apply={never} />);
  const columns = screen.getAllByRole("columnheader").length;
  await user.click(editIn(rowWith("Балка 20Б1")));
  await user.click(editIn(rowWith("Лист 10")));
  const first = screen.getByRole("group", { name: t("intake.row.fields_of", { position: "1" }) });
  const third = screen.getByRole("group", { name: t("intake.row.fields_of", { position: "3" }) });
  expect(first).not.toBe(third);
  for (const group of [first, third]) {
    expect(group.closest("td")?.getAttribute("colspan")).toBe(String(columns));
  }
});

test("a form keeps its typing when another row is confirmed and the rows reorder", async () => {
  const user = userEvent.setup();
  const view = fresh();
  const table = view.tables[0] as Table_;
  const flags = view.flags.filter((flag) => flag.row !== null || flag.table === "t1");
  function Host() {
    const [current, setCurrent] = useState<IntakeFlag[]>(flags);
    const apply: ApplyOps = async () => {
      setCurrent(flags.filter((flag) => flag.row !== "t1r2"));
      return { ok: true, view: {} } as never;
    };
    return <Shown table={table} flags={current} apply={apply} />;
  }
  render(<Host />);
  expect(rowsOf()[1]?.textContent).toContain("Уголок 50х5");
  // The row of the form changes its index: 1 before the confirm, 0 after it.
  await user.click(editIn(rowWith("Балка 20Б1")));
  const length = screen.getByLabelText(fieldLabel("length"));
  await user.clear(length);
  await user.type(length, "6100");
  await user.click(within(rowWith("Уголок 50х5")).getByRole("button", { name: t("intake.row.confirm") }));
  const all = rowsOf();
  // Header row, then the data row of the beam at index 0 and its form right under it.
  expect(all[1]?.textContent).toContain("Балка 20Б1");
  expect(within(all[2] as HTMLElement).getAllByRole("cell")).toHaveLength(1);
  expect((within(all[2] as HTMLElement).getByLabelText(fieldLabel("length")) as HTMLInputElement).value).toBe("6100");
  expect(all[3]?.textContent).toContain("Уголок 50х5");
  expect(screen.getAllByRole("group")).toHaveLength(1);
});

test("a row that leaves the table takes its form with it, and the others stay", async () => {
  const user = userEvent.setup();
  const table = fresh().tables[0] as Table_;
  const { rerender } = render(<Shown table={table} flags={[]} apply={never} />);
  await user.click(editIn(rowWith("Балка 20Б1")));
  await user.click(editIn(rowWith("Лист 10")));
  expect(screen.getAllByRole("group")).toHaveLength(2);
  const smaller: Table_ = { ...table, rows: table.rows.filter((row) => row.id !== "t1r3") };
  rerender(<Shown table={smaller} flags={[]} apply={never} />);
  const groups = screen.getAllByRole("group");
  expect(groups).toHaveLength(1);
  expect(groups[0]?.textContent).toContain(fieldLabel("profile"));
  expect((screen.getByLabelText(fieldLabel("profile")) as HTMLInputElement).value).toBe("Балка 20Б1");
});

test("a row that left the table and came back with the same id has no form and no old typing", async () => {
  const user = userEvent.setup();
  const table = fresh().tables[0] as Table_;
  const { rerender } = render(<Shown table={table} flags={[]} apply={never} />);
  await user.click(editIn(rowWith("Балка 20Б1")));
  const profile = screen.getByLabelText(fieldLabel("profile"));
  await user.type(profile, " старый ввод");
  rerender(<Shown table={{ ...table, rows: table.rows.filter((row) => row.id !== "t1r1") }} flags={[]} apply={never} />);
  expect(screen.queryByRole("group")).toBeNull();
  rerender(<Shown table={table} flags={[]} apply={never} />);
  expect(screen.queryByRole("group")).toBeNull();
  await user.click(editIn(rowWith("Балка 20Б1")));
  expect((screen.getByLabelText(fieldLabel("profile")) as HTMLInputElement).value).toBe("Балка 20Б1");
});

test("rows without a position get legends with their ordinals, never their ids", async () => {
  const user = userEvent.setup();
  const table = fresh().tables[0] as Table_;
  const bare: Table_ = {
    ...table,
    rows: table.rows.map((row) => (row.fields === null ? row : { ...row, fields: { ...row.fields, position: "" } })),
  };
  render(<Shown table={bare} flags={[]} apply={never} />);
  await user.click(editIn(rowWith("Балка 20Б1")));
  await user.click(editIn(rowWith("Лист 10")));
  const groups = screen.getAllByRole("group");
  const names = groups.map((group) => group.querySelector("legend")?.textContent);
  expect(names).toEqual([t("intake.row.fields_of", { position: "1" }), t("intake.row.fields_of", { position: "3" })]);
  for (const name of names) expect(name).not.toContain("t1r");
});

test("while a request of the page is in flight the open form and the row buttons do not send a second one", async () => {
  const user = userEvent.setup();
  const table = fresh().tables[0] as Table_;
  let release: () => void = () => undefined;
  const apply = vi.fn<ApplyOps>(
    () => new Promise((resolve) => {
      release = () => resolve({ ok: true, view: {} } as never);
    }),
  );
  function Host() {
    const [busy, setBusy] = useState(false);
    const guarded: ApplyOps = async (ops) => {
      setBusy(true);
      try {
        return await apply(ops);
      } finally {
        setBusy(false);
      }
    };
    return (
      <MemoryRouter>
        <IntakeTable table={table} flags={[]} tableFlags={[]} editable inquiryId="q" fileId="f" apply={guarded} busy={busy} />
      </MemoryRouter>
    );
  }
  render(<Host />);
  await user.click(editIn(rowWith("Балка 20Б1")));
  const beam = rowsOf().findIndex((row) => within(row).queryByRole("button", { name: t("intake.row.exclude") }) !== null && row.textContent?.includes("Балка 20Б1"));
  await user.click(within(rowsOf()[beam] as HTMLElement).getByRole("button", { name: t("intake.row.exclude") }));
  expect(apply).toHaveBeenCalledTimes(1);
  const save = screen.getByRole("button", { name: t("intake.row.save") }) as HTMLButtonElement;
  expect(save.disabled).toBe(true);
  for (const button of screen.getAllByRole("button", { name: t("intake.row.exclude") }) as HTMLButtonElement[]) {
    expect(button.disabled).toBe(true);
  }
  await user.click(save);
  expect(apply).toHaveBeenCalledTimes(1);
  await act(async () => release());
});

test("excluding a row closes its open form; Save cannot reach an excluded row; focus lands on Restore", async () => {
  const user = userEvent.setup();
  const table = fresh().tables[0] as Table_;
  const apply = vi.fn<ApplyOps>(async () => ({ ok: true, view: {} } as never));
  function Host() {
    const [rows, setRows] = useState(table.rows);
    const send: ApplyOps = async (ops) => {
      const op = ops[0];
      if (op?.op === "exclude" && "row" in op) setRows((current) => current.map((row) => (row.id === op.row ? { ...row, excluded: op.excluded } : row)));
      return apply(ops);
    };
    return <Shown table={{ ...table, rows }} flags={[]} apply={send} />;
  }
  render(<Host />);
  await user.click(editIn(rowWith("Балка 20Б1")));
  const typed = screen.getByLabelText(fieldLabel("profile"));
  await user.type(typed, "!");
  const beam = rowsOf().find((row) => row.textContent?.includes("Балка 20Б1") && within(row).queryByRole("button", { name: t("intake.row.exclude") }) !== null) as HTMLElement;
  await user.click(within(beam).getByRole("button", { name: t("intake.row.exclude") }));
  expect(screen.queryByRole("group")).toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.row.save") })).toBeNull();
  const restore = within(rowWith("Балка 20Б1")).getByRole("button", { name: t("intake.row.restore") });
  expect(document.activeElement).toBe(restore);
  // Brought back, the row opens a fresh form, not the old typing.
  await user.click(restore);
  await user.click(editIn(rowWith("Балка 20Б1")));
  expect((screen.getByLabelText(fieldLabel("profile")) as HTMLInputElement).value).toBe("Балка 20Б1");
  expect(apply).toHaveBeenCalledTimes(2);
});

test("an empty header cell is named by the column number, in the th too", () => {
  const view = fresh();
  const table = { ...(view.tables[1] as Table_), header: ["", "Наименование", "Число"] };
  render(<Shown table={table} flags={[]} apply={never} />);
  expect(screen.getByRole("columnheader", { name: t("intake.col.cell", { n: 1 }) })).toBeTruthy();
});

test("a table that is not editable has no Edit button and no form", () => {
  const table = fresh().tables[0] as Table_;
  render(<Shown table={table} flags={[]} editable={false} apply={vi.fn(never)} />);
  expect(screen.queryByRole("button", { name: t("intake.row.edit") })).toBeNull();
  expect(screen.queryByRole("group")).toBeNull();
});

function twoPages(): Table_ {
  const table = fresh().tables[0] as Table_;
  const last = table.rows[2];
  if (last === undefined) throw new Error("fixture");
  last.page = 2;
  return table;
}

test.each([true, false])("every row has a link to its own page of the file (editable: %s)", (editable) => {
  render(<Shown table={twoPages()} flags={[]} editable={editable} apply={never} />);
  const linksOf = (page: number) => screen.getAllByRole("link", { name: t("intake.row.page_link", { page }) });
  expect(linksOf(1)).toHaveLength(2);
  expect(linksOf(2)).toHaveLength(1);
  for (const link of linksOf(1)) expect(link.getAttribute("href")?.endsWith("#page=1")).toBe(true);
  const link = linksOf(2)[0] as HTMLElement;
  expect(link.getAttribute("href")?.endsWith("#page=2")).toBe(true);
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  expect(link.textContent).toBe("2");
});

test("a read only table has no edit buttons but keeps the page links", () => {
  render(<Shown table={twoPages()} flags={[]} editable={false} apply={never} />);
  expect(screen.queryByRole("button", { name: t("intake.row.edit") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.row.exclude") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.table.exclude") })).toBeNull();
  expect(screen.getAllByRole("link", { name: t("intake.row.page_link", { page: 1 }) })).toHaveLength(2);
});

test("the row total field is called the total of the row in the header and in the form", async () => {
  const user = userEvent.setup();
  const table = fresh().tables[0] as Table_;
  render(<Shown table={table} flags={[]} apply={never} />);
  expect(screen.getByRole("columnheader", { name: "Итог строки, кг" })).toBeTruthy();
  await user.click(editIn(rowWith("Балка 20Б1")));
  expect(screen.getByLabelText("Итог строки, кг")).toBeTruthy();
  expect(document.body.textContent).not.toContain("Итог, кг");
});


test("elements table shows element columns and edits rows", async () => {
  const user = userEvent.setup();
  const table = fresh().tables[0] as Table_;
  table.kind = "elements";
  const row = table.rows[0]!;
  row.fields = { mark: "К1", profile: "Балка", total: "50" };
  const apply = vi.fn<ApplyOps>(async () => ({ ok: true, view: {} } as never));
  render(<Shown table={table} flags={[]} apply={apply} />);
  expect(screen.getByRole("columnheader", { name: fieldLabel("mark") })).toBeTruthy();
  expect(screen.queryByRole("columnheader", { name: fieldLabel("length") })).toBeNull();
  await user.click(editIn(rowWith("К1")));
  const total = screen.getByLabelText(fieldLabel("total"));
  await user.clear(total);
  await user.type(total, "75");
  await user.click(screen.getByRole("button", { name: t("intake.row.save") }));
  expect(apply).toHaveBeenCalledWith([{ op: "set_fields", row: row.id, fields: { total: "75" } }]);
});
