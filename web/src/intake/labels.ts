import { ApiError, errorText } from "../api/client";
import type { StatusTone } from "../components/status-badge";
import { hasKey, t } from "../i18n/t";
import type { IntakeField, IntakeStatus } from "./types";

// Flag codes the server emits (src/bulat/intake/flags.py, src/bulat/imports/part_fields.py).
export const FLAG_CODES = [
  "vision_row", "bad_position", "profile_missing", "profile_too_long", "standard_too_long", "steel_missing",
  "steel_too_long", "bad_length", "length_too_large", "bad_quantity", "quantity_too_large", "bad_weight",
  "weight_too_large", "weight_too_precise", "weight_missing", "bad_total", "mark_count_missing", "mark_repeated",
  "mark_missing", "double_count", "unit_suspect", "page_unread", "duplicate_position", "weight_derived",
  "mixed_kinds", "mixed_profiles", "bad_mark", "weight_mismatch", "total_unreadable", "total_mismatch", "table_unknown", "model_mapped", "lookalike_letters",
  "step_mass_from_geometry", "step_length_suspect", "material_not_steel",
] as const;

export const EDIT_REASONS = [
  "unknown_row", "unknown_table", "not_spec", "unknown_field", "bad_mapping", "bad_mark", "bad_mark_count",
  "mass_too_small", "profile_missing", "standard_missing", "steel_missing", "profile_too_long", "standard_too_long", "steel_too_long",
] as const;

export const UPLOAD_REASONS = [
  "not_pdf", "not_step", "step_units", "step_units_implausible", "encrypted", "damaged", "too_large", "too_many_pages", "too_many_rows", "timeout", "read_timeout",
] as const;

export function flagText(code: string): string {
  const key = `intake.flag.${code}`;
  return hasKey(key) && code !== "unknown" ? t(key) : t("intake.flag.unknown", { code });
}

export function fieldLabel(field: IntakeField): string {
  return t(`intake.field.${field}`);
}

function detailOf(error: ApiError): Record<string, unknown> {
  return error.detail !== null && typeof error.detail === "object" ? (error.detail as Record<string, unknown>) : {};
}

// Words for a refused edit or acceptance; null for every other error.
export function editErrorText(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "inquiry_invalid") return null;
  const detail = detailOf(error);
  const reasonKey = `intake.edit_reason.${String(detail.reason)}`;
  if (typeof detail.reason !== "string" || !hasKey(reasonKey)) return null;
  const text = t(reasonKey);
  if (typeof detail.op !== "number") return text.charAt(0).toUpperCase() + text.slice(1);
  if (typeof detail.field !== "string") return t("intake.edit_error", { op: detail.op, text });
  const fieldKey = `intake.edit_field.${detail.field}`;
  return t("intake.edit_error_field", { op: detail.op, field: hasKey(fieldKey) ? t(fieldKey) : detail.field, text });
}

export function uploadErrorText(error: unknown): string {
  if (!(error instanceof ApiError)) return t("errors.unexpected_error");
  if (error.code === "project_file_invalid") {
    const reason = detailOf(error).reason;
    const key = `intake.upload.reason.${String(reason)}`;
    if (typeof reason === "string" && hasKey(key)) return t(key);
  }
  return errorText(error);
}

export function toneOf(status: IntakeStatus, blocking: number): StatusTone {
  if (status === "accepted") return "good";
  if (status === "open" && blocking > 0) return "warning";
  return "neutral";
}
