import { expect, test } from "vitest";

import { ApiError } from "../api/client";
import { ru } from "../i18n/ru";
import { t } from "../i18n/t";
import { EDIT_REASONS, FLAG_CODES, UPLOAD_REASONS, editErrorText, fieldLabel, flagText, toneOf, uploadErrorText } from "./labels";
import { INTAKE_FIELDS } from "./types";

test("every flag code has its own text", () => {
  expect(FLAG_CODES).toHaveLength(36);
  expect(new Set(FLAG_CODES).size).toBe(36);
  for (const code of FLAG_CODES) {
    expect(`intake.flag.${code}` in ru, code).toBe(true);
    expect(flagText(code)).toBe(ru[`intake.flag.${code}` as keyof typeof ru]);
  }
});

test("STEP flags have Russian labels", () => {
  expect(FLAG_CODES).toContain("step_mass_from_geometry");
  expect(FLAG_CODES).toContain("material_not_steel");
  expect(FLAG_CODES).toContain("step_length_suspect");
  expect(flagText("step_length_suspect")).toBe(ru["intake.flag.step_length_suspect"]);
  expect(flagText("step_mass_from_geometry")).toBe(ru["intake.flag.step_mass_from_geometry"]);
  expect(flagText("material_not_steel")).toBe(ru["intake.flag.material_not_steel"]);
});

test("an unknown flag code shows the code and does not throw", () => {
  expect(flagText("new_code_xyz")).toContain("new_code_xyz");
  expect(flagText("unknown")).toContain("unknown");
});

test("mass and mark blockers explain invalid values and duplicates", () => {
  expect(flagText("bad_total")).toBe("Масса или итог строки не читается, не больше нуля или указан у марки повторно");
  expect(flagText("mark_repeated")).toBe("Марка повторяется");
});

test("the lookalike flag names no field", () => {
  expect(flagText("lookalike_letters")).toBe("Похожие буквы разных алфавитов: сверьте профиль, ГОСТ и сталь");
});

test("each field has a label", () => {
  expect(INTAKE_FIELDS).toHaveLength(8);
  for (const field of INTAKE_FIELDS) expect(fieldLabel(field)).toBe(t(`intake.field.${field}`));
});

test("a refused edit names the operation number and the field", () => {
  const text = editErrorText(new ApiError(422, "inquiry_invalid", { op: 2, field: "mark_count", reason: "bad_mark_count" }));
  expect(text).toBe(
    t("intake.edit_error_field", {
      op: 2,
      field: t("intake.edit_field.mark_count"),
      text: t("intake.edit_reason.bad_mark_count"),
    }),
  );
});

test("every edit reason has a text", () => {
  for (const reason of EDIT_REASONS) {
    const text = editErrorText(new ApiError(422, "inquiry_invalid", { op: 1, field: "row", reason }));
    expect(text, reason).toContain(t(`intake.edit_reason.${reason}`));
  }
  // Accept over an unknown mark carries no operation number.
  const accept = editErrorText(new ApiError(422, "inquiry_invalid", { position: 1, line: null, field: "marks", reason: "unknown_mark" }));
  expect(accept).not.toBeNull();
  expect(accept).not.toContain("{");
});

test("other errors are not an edit error", () => {
  expect(editErrorText(new ApiError(409, "intake_stale", { revision: 4 }))).toBeNull();
  expect(editErrorText(new ApiError(422, "inquiry_invalid", { op: 1, field: "row", reason: "from_the_future" }))).toBeNull();
  expect(editErrorText(new ApiError(422, "inquiry_invalid", null))).toBeNull();
  expect(editErrorText(new Error("x"))).toBeNull();
});

test("a refused acceptance explains why the mark mass is too small", () => {
  const error = new ApiError(422, "inquiry_invalid", {
    position: 1, line: null, field: "marks", reason: "mass_too_small",
  });

  expect(editErrorText(error)).toBe(t("inquiry.reason.mass_too_small"));
  expect(EDIT_REASONS).toContain("mass_too_small");
});

test("every upload reason has its own text, an unknown one gets the generic error", () => {
  expect(UPLOAD_REASONS).toHaveLength(11);
  const texts = UPLOAD_REASONS.map((reason) => uploadErrorText(new ApiError(422, "project_file_invalid", { reason })));
  expect(new Set(texts).size).toBe(11);
  for (const text of texts) expect(text).not.toBe(t("errors.project_file_invalid"));
  expect(uploadErrorText(new ApiError(422, "project_file_invalid", { reason: "from_the_future" }))).toBe(
    t("errors.project_file_invalid"),
  );
  expect(uploadErrorText(new ApiError(409, "intake_open", null))).toBe(t("errors.intake_open"));
});

test("a refused edit names a row or a table in Russian, not in Latin", () => {
  for (const field of ["row", "table"]) {
    const text = editErrorText(new ApiError(422, "inquiry_invalid", { op: 1, field, reason: "unknown_row" }));
    expect(text).toContain(t(`intake.edit_field.${field}` as Parameters<typeof t>[0]));
    expect(text).not.toContain(`«${field}»`);
  }
});

test("a bad mark count does not name the field twice", () => {
  const text = editErrorText(new ApiError(422, "inquiry_invalid", { op: 2, field: "mark_count", reason: "bad_mark_count" }));
  const name = t("intake.edit_field.mark_count");
  expect(text?.split(name)).toHaveLength(2);
});

test("one tone for the status, shared", () => {
  expect(toneOf("accepted", 0)).toBe("good");
  expect(toneOf("open", 2)).toBe("warning");
  expect(toneOf("open", 0)).toBe("neutral");
  expect(toneOf("cancelled", 3)).toBe("neutral");
});
