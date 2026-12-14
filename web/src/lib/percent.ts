import { decimalText } from "../components/field-error";
import { t } from "../i18n/t";

// Percent fields over share APIs: the owner types 30 for 30 %, the API keeps the share 0.30. The point is moved in
// the text, never through Number, so "30" is "0.3" and not "0.30000000000000004".

const DECIMAL = /^(?:\d+(?:\.\d*)?|\.\d+)$/;
// Two places of a percent are the four places of a share that the API stores.
const PLACES = 2;

// Move the decimal point for a percentage without rounding or converting to Number.
export function shiftPercent(value: string, places: 2 | -2): string {
  const [whole = "", fraction = ""] = value.split(".");
  const digits = whole + fraction;
  const point = whole.length + places;
  const left = point <= 0 ? "0" : digits.slice(0, point).padEnd(point, "0");
  const right = point <= 0 ? "0".repeat(-point) + digits : digits.slice(point);
  const integer = left.replace(/^0+(?=\d)/, "");
  const decimal = right.replace(/0+$/, "");
  return decimal === "" ? integer : `${integer}.${decimal}`;
}

// The typed percent as the share for the API: "30" → "0.3", "12,5" → "0.125". Text that is not a plain non-negative
// decimal (or is empty) goes as typed, so the server says at the field what is wrong; more than two places of a
// percent is an error at the field before the send.
export function percentShare(raw: string): { share: string; error?: string } {
  const text = decimalText(raw);
  if (!DECIMAL.test(text)) return { share: text };
  if ((text.split(".")[1] ?? "").length > PLACES) return { share: text, error: t("field.percent_precision") };
  return { share: shiftPercent(text, -2) };
}

// A share of the API as the percent to edit: "0.1250" → "12,5". Text in another form is shown as it came.
export function percentText(share: string): string {
  return DECIMAL.test(share) ? shiftPercent(share, 2).replace(".", ",") : share;
}
