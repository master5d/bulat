import { CircleAlert } from "lucide-react";
import { type RefObject, useEffect } from "react";

import { ApiError } from "../api/client";
import { hasKey, t } from "../i18n/t";

// Form plumbing of the cockpit (D13): how a server error reaches its field, the words of a field error and the
// decimal text of an input. The frame of a field lives in form-field.tsx, the native select in select.tsx.

export function asApiError(caught: unknown): ApiError {
  return caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null);
}

// What a failed send leaves on a form: words per field (keyed by the body path) and one error above the form.
export type Failure = { fields: Record<string, string>; form: ApiError | null };

export const NO_FAILURE: Failure = { fields: {}, form: null };

// The body path of a 422 entry: ["body", "number"] → "number", ["body", 0, "planned_end"] → "0.planned_end".
function bodyPath(loc: unknown): string | null {
  if (!Array.isArray(loc) || loc.length < 2 || loc[0] !== "body") return null;
  return loc.slice(1).map(String).join(".");
}

// Words for a field by the kind of the 422 entry: the form's own words for the kind first (a bound means its own
// number on each form), then field.<kind>; a kind without words gets the general ones.
function fieldText(kind: unknown, words: Readonly<Record<string, string>>): string {
  const own = words[String(kind)];
  if (own !== undefined) return own;
  const key = `field.${String(kind)}`;
  return hasKey(key) ? t(key) : t("field.invalid");
}

// A 422 invalid_request is laid out to its fields by loc. An entry for a field the form does not show, a 422 without
// places and any other code go above the form, in words by code: errors.<code>, else errors.unknown (errorText).
// words: the form's own field words by the kind of the entry ({less_than_equal: "Не больше 500 %."}).
export function failureOf(
  caught: unknown,
  shown: (path: string) => boolean,
  words: Readonly<Record<string, string>> = {},
): Failure {
  const error = asApiError(caught);
  if (error.status !== 422 || error.code !== "invalid_request" || !Array.isArray(error.detail)) {
    return { fields: {}, form: error };
  }
  const fields: Record<string, string> = {};
  let unplaced = false;
  for (const entry of error.detail as unknown[]) {
    const { loc, type } = (entry ?? {}) as { loc?: unknown; type?: unknown };
    const path = bodyPath(loc);
    if (path !== null && shown(path)) fields[path] ??= fieldText(type, words);
    else unplaced = true;
  }
  return { fields, form: unplaced || Object.keys(fields).length === 0 ? error : null };
}

// The paths an editor of an array body shows: "<row>.<field>" for each of its rows and editable fields.
export function rowPaths(count: number, fields: readonly string[]): (path: string) => boolean {
  const paths = new Set(Array.from({ length: count }, (_, row) => fields.map((field) => `${row}.${field}`)).flat());
  return (path) => paths.has(path);
}

// The words of a field error under its control: the color sits on the icon, the words stay primary text.
export function FieldError({ id, text }: { id: string; text: string | undefined }) {
  if (text === undefined) return null;
  return (
    <p id={id} className="flex items-center gap-1 text-sm text-text-primary">
      <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
      <span>{text}</span>
    </p>
  );
}

// After a failed send the focus goes to the first marked control, so its words are read out with it.
export function useFocusFirstInvalid(ref: RefObject<HTMLElement | null>, failure: Failure): void {
  useEffect(() => {
    if (Object.keys(failure.fields).length === 0) return;
    ref.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [ref, failure]);
}

// Decimal text as the server reads it: spaces go ("1 250 000"), a lone comma becomes the point ("0,20" → "0.20").
// The value stays a string all the way: no Number (D1).
export function decimalText(raw: string): string {
  const text = raw.replace(/\s/g, "");
  return !text.includes(".") && text.split(",").length === 2 ? text.replace(",", ".") : text;
}
