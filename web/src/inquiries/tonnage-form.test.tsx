import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import tariffs from "../test/fixtures/tariffs.json";
import inquiry from "../test/fixtures/inquiry-tonnage.json";
import { TonnageForm } from "./tonnage-form";
import type { TonnagePositionInput } from "./types";

const value = inquiry.positions[0] as TonnagePositionInput;

test("element marks are selectable and the source is labelled from marks", () => {
  render(<TonnageForm value={value} tariffs={tariffs} marks={[{ mark: "К1", mass_t: "1.250", occupied: false }]} onSubmit={vi.fn()} />);
  expect(screen.getByRole("option", { name: "Из марок" })).toBeTruthy();
  expect(screen.getByRole("checkbox", { name: /К1.*1,250/ })).toBeTruthy();
});

test("empty mark list explains how to load marks", () => {
  render(<TonnageForm value={value} tariffs={tariffs} marks={[]} onSubmit={vi.fn()} />);
  expect(screen.getByText("Марок нет: загрузите ведомость деталей или элементов")).toBeTruthy();
});

test("changing product type limits both classes and a duplicate marks the second field", async () => {
  const user = userEvent.setup();
  const onSubmit = vi.fn();
  render(<TonnageForm value={value} tariffs={[
    ...tariffs, { ...tariffs[0]!, id: "other-id", product_type: "Product B", class_name: "Class C" },
  ]} marks={value.marks.map((mark) => ({ mark, mass_t: "0.125", occupied: false }))} onSubmit={onSubmit} />);

  await user.selectOptions(screen.getByLabelText(t("inquiry.edit.product_type")), "Product B");
  const main = screen.getByLabelText(t("inquiry.edit.class_name"));
  const alternate = screen.getByLabelText(t("inquiry.edit.alt_class_name"));
  expect(within(main).queryByRole("option", { name: value.class_name })).toBeNull();
  expect(within(alternate).queryByRole("option", { name: value.alt_class_name! })).toBeNull();
  await user.selectOptions(main, "Class C");
  await user.selectOptions(alternate, "Class C");
  await user.click(screen.getByRole("button", { name: t("editor.save") }));
  expect(alternate.getAttribute("aria-invalid")).toBe("true");
  expect(document.activeElement).toBe(alternate);
  expect(onSubmit).not.toHaveBeenCalled();
});

test("occupied marks are unavailable and a comma mass is submitted as a manual decimal string", async () => {
  const user = userEvent.setup();
  const onSubmit = vi.fn();
  render(<TonnageForm value={value} tariffs={tariffs} marks={[
    ...value.marks.map((mark) => ({ mark, mass_t: "0.125", occupied: false })),
    { mark: "Busy", mass_t: "0.246", occupied: true },
  ]} onSubmit={onSubmit} />);
  const occupied = screen.getByRole<HTMLInputElement>("checkbox", { name: /Busy.*0,246/ });
  expect(occupied.disabled).toBe(true);
  expect(occupied.labels?.[0]?.textContent).toContain(t("inquiry.edit.mark_occupied"));

  await user.selectOptions(screen.getByLabelText(t("inquiry.edit.mass_source")), "manual");
  await user.type(screen.getByLabelText(t("inquiry.edit.mass_t")), "12,5");
  await user.click(screen.getByRole("button", { name: t("editor.save") }));
  expect(onSubmit).toHaveBeenCalledExactlyOnceWith({ ...value, mass_t: "12.5", mass_source: "manual", marks: [] });
});

test("the mark checkboxes follow Russian alphabetical order", () => {
  const yo = "\u04011";
  const a = "\u04101";
  const e = "\u04151";
  render(<TonnageForm value={value} tariffs={tariffs}
    marks={[yo, a, e].map((mark) => ({ mark, mass_t: "0.125", occupied: false }))} onSubmit={vi.fn()} />);

  const checkboxes = screen.getAllByRole("checkbox");
  expect(checkboxes).toHaveLength(3);
  [a, e, yo].forEach((mark, index) => {
    expect(checkboxes[index]).toBe(screen.getByRole("checkbox", { name: new RegExp(`^${mark} `) }));
  });
});
