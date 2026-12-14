import type { Failure } from "../components/field-error";
import { t } from "../i18n/t";
import { formatDate } from "../lib/format";

// Helpers that the tabs of the settings share.

// A day of a settings history keeps its year: the history spans years.
export function dayText(iso: string): string {
  return t("settings.date", { date: formatDate(iso), year: iso.slice(0, 4) });
}

// A refusal for a key that is already taken (409 conflict) is said at the field of that key.
export function takenAt(failure: Failure, field: string, text: string): Failure {
  return failure.form?.code === "conflict" ? { fields: { [field]: text }, form: null } : failure;
}
