import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { ApiError } from "../api/client";
import { t } from "../i18n/t";
import inquiry from "../test/fixtures/inquiry-operations.json";
import operations from "../test/fixtures/quote-operations.json";
import { OperationsForm } from "./operations-form";
import type { OperationsPositionInput } from "./types";

const value = inquiry.positions[0] as OperationsPositionInput;

test("the operation mode controls loads and the comparison quantities must be whole numbers", async () => {
  const user = userEvent.setup();
  const onSubmit = vi.fn();
  render(<OperationsForm value={value} operations={operations as Parameters<typeof OperationsForm>[0]["operations"]} onSubmit={onSubmit} />);
  const [load, piece] = screen.getAllByRole("group", { name: /\d/ });
  expect(within(load!).getByLabelText(t("inquiry.edit.loads"))).not.toBeNull();
  expect(within(piece!).queryByLabelText(t("inquiry.edit.loads"))).toBeNull();
  const compare = screen.getByLabelText(t("inquiry.card.runs"));
  const save = screen.getByRole("button", { name: t("editor.save") });
  await user.clear(compare);
  await user.paste(`18 ${String.fromCharCode(0x448, 0x442)}`);
  await user.click(save);
  expect(compare.getAttribute("aria-invalid")).toBe("true");
  expect(document.activeElement).toBe(compare);
  expect(onSubmit).not.toHaveBeenCalled();

  await user.clear(compare);
  await user.type(compare, "18, 72");
  await user.click(save);
  expect(onSubmit).toHaveBeenCalledExactlyOnceWith({ ...value, compare_quantities: [18, 72] });
});

test.each(["too_many", "invalid_type"] as const)("a server error on lines describes and focuses the operations group (%s)", async (reason) => {
  const user = userEvent.setup();
  const onSubmit = vi.fn().mockRejectedValue(new ApiError(422, "inquiry_invalid", {
    position: 2, line: null, field: "lines", reason,
  }));
  render(<OperationsForm value={value} operations={operations as Parameters<typeof OperationsForm>[0]["operations"]}
    position={2} onSubmit={onSubmit} />);

  await user.click(screen.getByRole("button", { name: t("editor.save") }));

  const add = screen.getByRole("button", { name: t("inquiry.edit.add_operation") });
  const row = screen.getByRole("group", { name: t("inquiry.edit.operation_row", { number: 1 }) });
  const group = add.closest("fieldset")!;
  await waitFor(() => expect(document.activeElement).toBe(group));
  expect(group.contains(row)).toBe(true);
  expect(group.contains(screen.getByLabelText(t("inquiry.edit.quantity")))).toBe(false);
  expect(group.getAttribute("aria-invalid")).toBe("true");
  expect(document.getElementById(group.getAttribute("aria-describedby") ?? "")?.textContent)
    .toBe(t(`inquiry.reason.${reason}`));
});

test("a server error on a numbered line describes and focuses only that operation row", async () => {
  const user = userEvent.setup();
  const onSubmit = vi.fn().mockRejectedValue(new ApiError(422, "inquiry_invalid", {
    position: 2, line: 2, field: "lines", reason: "invalid_type",
  }));
  render(<OperationsForm value={value} operations={operations as Parameters<typeof OperationsForm>[0]["operations"]}
    position={2} onSubmit={onSubmit} />);

  await user.click(screen.getByRole("button", { name: t("editor.save") }));

  const row = screen.getByRole("group", { name: t("inquiry.edit.operation_row", { number: 2 }) });
  const first = screen.getByRole("group", { name: t("inquiry.edit.operation_row", { number: 1 }) });
  const group = screen.getByRole("group", { name: t("inquiry.edit.operations") });
  await waitFor(() => expect(document.activeElement).toBe(row));
  expect(row.getAttribute("aria-invalid")).toBe("true");
  expect(document.getElementById(row.getAttribute("aria-describedby") ?? "")?.textContent)
    .toBe(t("inquiry.reason.invalid_type"));
  expect(first.hasAttribute("aria-invalid")).toBe(false);
  expect(group.hasAttribute("aria-invalid")).toBe(false);
});

test.each(["lines", "program_minutes"] as const)("a server error on %s follows the same operation when rows change", async (field) => {
  const user = userEvent.setup();
  const onSubmit = vi.fn().mockRejectedValue(new ApiError(422, "inquiry_invalid", {
    position: 2, line: 2, field, reason: "invalid_type",
  }));
  render(<OperationsForm value={{ ...value, lines: [...value.lines, value.lines[0]!] }}
    operations={operations as Parameters<typeof OperationsForm>[0]["operations"]} position={2} onSubmit={onSubmit} />);

  const rows = () => screen.getAllByRole("group", { name: /\d/ });
  const remove = (row: HTMLElement) => user.click(within(row).getByRole("button", { name: t("inquiry.edit.delete_operation") }));
  const add = () => user.click(screen.getByRole("button", { name: t("inquiry.edit.add_operation") }));
  const [first, second, third] = rows() as [HTMLElement, HTMLElement, HTMLElement];
  const invalid = field === "lines" ? second : within(second).getByLabelText(t("inquiry.edit.program_piece"));
  const reason = t("inquiry.reason.invalid_type");

  await user.click(screen.getByRole("button", { name: t("editor.save") }));
  await waitFor(() => expect(document.activeElement).toBe(invalid));
  await remove(first);

  expect(rows()).toEqual([second, third]);
  expect(invalid.getAttribute("aria-invalid")).toBe("true");
  const description = document.getElementById(invalid.getAttribute("aria-describedby") ?? "");
  expect(description?.textContent).toBe(reason);
  expect(description?.closest("fieldset")).toBe(second);
  expect(third.matches('[aria-invalid="true"]')).toBe(false);
  expect(third.querySelector('[aria-invalid="true"]')).toBeNull();
  expect(within(third).queryByText(reason)).toBeNull();

  await add();
  expect(within(second).getByText(reason)).toBeTruthy();
  expect(within(rows()[2]!).queryByText(reason)).toBeNull();

  await remove(second);
  await add();
  expect(screen.queryByText(reason)).toBeNull();
});
