import type { StatusTone } from "../components/status-badge";
import type { MessageKey } from "../i18n/ru";
import { t } from "../i18n/t";
import { formatRub, parseKopecks } from "../lib/format";
import type { InquiryCard, InquiryOutcome, InquiryStatus, Origin } from "./types";

const decimal = /^(-?)(\d+)(?:\.(\d+))?$/;
const exponential = /^(-?)(\d+)(?:\.(\d+))?[eE]([+-]?\d+)$/;
const groups = new Intl.NumberFormat("ru-RU");

function expandDecimal(value: string): string {
  if (typeof value !== "string") return value;
  const match = exponential.exec(value);
  if (match === null) return value;

  const [, minus, whole, fraction = "", exponent] = match;
  const digits = `${whole}${fraction}`;
  if (/^0+$/.test(digits)) return "0";
  // Only the decimal point's position is numeric. Keep the mantissa as digits.
  const point = (whole as string).length + parseInt(exponent as string, 10);
  if (point <= 0) return `${minus}0.${"0".repeat(-point)}${digits}`;
  if (point >= digits.length) return `${minus}${digits.padEnd(point, "0")}`;
  return `${minus}${digits.slice(0, point)}.${digits.slice(point)}`;
}

function inquiryKopecks(value: string): bigint {
  return parseKopecks(expandDecimal(value));
}

function fixed(value: string, digits: number): string {
  const match = decimal.exec(expandDecimal(value));
  if (match === null) throw new Error("decimal_format");
  const [, minus, whole, fraction = ""] = match;
  const extended = fraction.padEnd(digits + 1, "0").slice(0, digits + 1);
  const units = (BigInt(`${whole}${extended}`) + 5n) / 10n;
  const scale = 10n ** BigInt(digits);
  const sign = minus && units !== 0n ? "−" : "";
  return `${sign}${groups.format(units / scale)},${String(units % scale).padStart(digits, "0")}`;
}

export function fork(min: string, max: string): string {
  const low = inquiryKopecks(min);
  const high = inquiryKopecks(max);
  const formatted = formatRub(low, { kopecks: true });
  return low === high ? formatted : t("inquiry.fork", { min: formatted, max: formatRub(high, { kopecks: true }) });
}

export function tonnes(value: string): string {
  return fixed(value, 3);
}

export function minutes(value: string): string {
  return fixed(value, 2);
}

export function factor(value: string): string {
  return fixed(value, 2);
}

export function share(part: string, parts: Record<Origin, string>): string {
  const total = Object.values(parts).reduce((sum, value) => sum + inquiryKopecks(value), 0n);
  if (total === 0n) return "0,0";
  const tenths = (inquiryKopecks(part) * 1000n + total / 2n) / total;
  return `${groups.format(tenths / 10n)},${tenths % 10n}`;
}

export function statusOf(row: { status: InquiryStatus; outcome: InquiryOutcome | null; review_note: string | null }):
  { tone: StatusTone; key: MessageKey; icon: "clock" | null } {
  if (row.outcome !== null) {
    return { tone: row.outcome === "order" ? "good" : "neutral", key: `inquiry.status.${row.outcome}`, icon: null };
  }
  if (row.status === "confirmed") return { tone: "good", key: "inquiry.status.confirmed", icon: null };
  if (row.status === "review") return { tone: "neutral", key: "inquiry.status.review", icon: "clock" };
  if (row.review_note !== null) return { tone: "warning", key: "inquiry.status.returned", icon: null };
  return { tone: "neutral", key: "inquiry.status.draft", icon: null };
}

export function editable(card: InquiryCard): boolean {
  return card.inquiry.outcome === null && (card.status === "draft" || card.status === "review");
}

export function actorLogin(actor: string | null): string | null {
  return actor?.match(/^human:(.+)$/)?.[1] ?? null;
}
