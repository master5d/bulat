import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import intakeView from "../test/fixtures/inquiry-intake.json";
import { fieldLabel } from "./labels";
import { RowActions, RowForm, useRowEdits } from "./row-editor";
import type { ApplyOps, ApplyResult, IntakeRow, IntakeView } from "./types";

afterEach(cleanup);

function rowOf(index: number): IntakeRow {
  const view = structuredClone(intakeView) as unknown as IntakeView;
  const row = view.tables[0]?.rows[index];
  if (row === undefined) throw new Error("fixture");
  return row;
}

const okResult = { ok: true, view: {} } as unknown as ApplyResult;

function Host({ row, apply, busy = false, ordinal = 1 }: { row: IntakeRow; apply: ApplyOps; busy?: boolean; ordinal?: number }) {
  const edits = useRowEdits();
  const edit = edits.drafts.get(row.id);
  return (
    <>
      <RowActions row={row} apply={apply} busy={busy} editing={edit !== undefined} onEdit={() => edits.open(row)} />
      {edit !== undefined && (
        <RowForm
          row={row}
          ordinal={ordinal}
          edit={edit}
          apply={apply}
          busy={busy}
          onChange={(field, value) => edits.change(row.id, field, value)}
          onClose={() => edits.close(row.id)}
        />
      )}
    </>
  );
}

test("the row buttons stand in one line and do not wrap under each other", () => {
  render(<Host row={rowOf(0)} apply={vi.fn()} />);
  const box = screen.getByRole("button", { name: t("intake.row.edit") }).parentElement as HTMLElement;
  expect(box.classList.contains("flex-nowrap")).toBe(true);
  expect(box.classList.contains("flex-wrap")).toBe(false);
});

const editButton = () => screen.getByRole("button", { name: t("intake.row.edit") });
const saveButton = () => screen.getByRole("button", { name: t("intake.row.save") });

test("only the changed field goes, and the legend names the row position", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(editButton());
  expect(screen.getByRole("group", { name: t("intake.row.fields_of", { position: "1" }) })).toBeTruthy();
  const profile = screen.getByLabelText(fieldLabel("profile"));
  await user.clear(profile);
  await user.type(profile, "Балка 25Б1");
  await user.click(saveButton());
  expect(apply).toHaveBeenCalledTimes(1);
  expect(apply).toHaveBeenCalledWith([{ op: "set_fields", row: "t1r1", fields: { profile: "Балка 25Б1" } }]);
  expect(screen.queryByLabelText(fieldLabel("profile"))).toBeNull();
});

test("a cleared field goes as an empty string and never as zero", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(editButton());
  await user.clear(screen.getByLabelText(fieldLabel("weight")));
  await user.click(saveButton());
  expect(apply).toHaveBeenCalledWith([{ op: "set_fields", row: "t1r1", fields: { weight: "" } }]);
});

test("the snapshot is taken at open: a field changed in the view afterwards is not sent", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  const row = rowOf(0);
  const { rerender } = render(<Host row={row} apply={apply} />);
  await user.click(editButton());
  const length = screen.getByLabelText(fieldLabel("length"));
  await user.clear(length);
  await user.type(length, "6100");
  const other = structuredClone(row);
  if (other.fields === null) throw new Error("fixture");
  other.fields.profile = "Балка 30Б1";
  rerender(<Host row={other} apply={apply} />);
  await user.click(saveButton());
  expect(apply).toHaveBeenCalledWith([{ op: "set_fields", row: "t1r1", fields: { length: "6100" } }]);
});

test("saving without a change sends nothing and closes the form", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(editButton());
  await user.click(saveButton());
  expect(apply).not.toHaveBeenCalled();
  expect(screen.queryByLabelText(fieldLabel("profile"))).toBeNull();
});

test("Enter in a field saves the form", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(editButton());
  const steel = screen.getByLabelText(fieldLabel("steel"));
  await user.clear(steel);
  await user.type(steel, "С345{Enter}");
  expect(apply).toHaveBeenCalledWith([{ op: "set_fields", row: "t1r1", fields: { steel: "С345" } }]);
});

test("a stale answer leaves the form as typed", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => ({ ok: false, message: null }));
  render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(editButton());
  const profile = screen.getByLabelText(fieldLabel("profile"));
  await user.clear(profile);
  await user.type(profile, "Балка 25Б1");
  await user.click(saveButton());
  expect(apply).toHaveBeenCalledTimes(1);
  expect((screen.getByLabelText(fieldLabel("profile")) as HTMLInputElement).value).toBe("Балка 25Б1");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a refusal is shown inside the form and the form stays open", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => ({ ok: false, message: "не принято" }));
  render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(editButton());
  const profile = screen.getByLabelText(fieldLabel("profile"));
  await user.type(profile, "!");
  await user.click(saveButton());
  const form = screen.getByLabelText(fieldLabel("profile")).closest("form") as HTMLElement;
  expect((await screen.findByRole("alert")).textContent).toContain("не принято");
  expect(form.contains(screen.getByRole("alert"))).toBe(true);
});

test("on open the first field has the focus; after Save or Cancel the Edit button of the row has it", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(editButton());
  expect(document.activeElement).toBe(screen.getByLabelText(fieldLabel("position")));
  expect(screen.queryByRole("button", { name: t("intake.row.edit") })).toBeNull();
  await user.click(screen.getByRole("button", { name: t("intake.row.cancel_edit") }));
  expect(document.activeElement).toBe(editButton());
  await user.click(editButton());
  const profile = screen.getByLabelText(fieldLabel("profile"));
  await user.type(profile, "!");
  await user.click(saveButton());
  expect(document.activeElement).toBe(editButton());
});

test("confirm is offered only for a vision row that is not confirmed", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  const { unmount } = render(<Host row={rowOf(0)} apply={apply} />);
  expect(screen.queryByRole("button", { name: t("intake.row.confirm") })).toBeNull();
  unmount();
  render(<Host row={rowOf(1)} apply={apply} />);
  await user.click(screen.getByRole("button", { name: t("intake.row.confirm") }));
  expect(apply).toHaveBeenCalledWith([{ op: "confirm", row: "t1r2" }]);
});

test("exclude sends excluded true; an excluded row offers restore and no edit", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  const { unmount } = render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(screen.getByRole("button", { name: t("intake.row.exclude") }));
  expect(apply).toHaveBeenCalledWith([{ op: "exclude", row: "t1r1", excluded: true }]);
  unmount();
  const excluded = rowOf(0);
  excluded.excluded = true;
  render(<Host row={excluded} apply={apply} />);
  expect(screen.queryByRole("button", { name: t("intake.row.edit") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("intake.row.exclude") })).toBeNull();
  await user.click(screen.getByRole("button", { name: t("intake.row.restore") }));
  expect(apply).toHaveBeenLastCalledWith([{ op: "exclude", row: "t1r1", excluded: false }]);
});

test("a refused exclude says why next to the row actions", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => ({ ok: false, message: "нет такой строки" }));
  render(<Host row={rowOf(0)} apply={apply} />);
  await user.click(screen.getByRole("button", { name: t("intake.row.exclude") }));
  expect((await screen.findByRole("alert")).textContent).toContain("нет такой строки");
});

test("a row without a position is named by its ordinal and never by its id", async () => {
  const user = userEvent.setup();
  const apply = vi.fn<ApplyOps>(async () => okResult);
  const row = rowOf(0);
  if (row.fields === null) throw new Error("fixture");
  row.fields.position = "";
  render(<Host row={row} apply={apply} ordinal={4} />);
  await user.click(editButton());
  const legend = screen.getByRole("group", { name: t("intake.row.fields_of", { position: "4" }) });
  expect(legend).toBeTruthy();
  expect(legend.textContent).not.toContain(row.id);
});


test("row editor offers element fields only", () => {
  const row = rowOf(0);
  const draft = { position: "", profile: "", standard: "", steel: "", length: "", quantity: "", weight: "", total: "", mark: "К1" };
  render(<RowForm row={row} kind="elements" ordinal={1} edit={{ draft, snapshot: draft }} apply={vi.fn()} busy={false} onChange={() => {}} onClose={() => {}} />);
  expect(screen.getAllByRole("textbox").map((input) => input.getAttribute("id")).length).toBe(6);
  for (const field of ["mark", "profile", "steel", "quantity", "weight", "total"] as const) {
    expect(screen.getByRole("textbox", { name: fieldLabel(field) })).toBeTruthy();
  }
});
