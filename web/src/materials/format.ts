import { t } from "../i18n/t";
import { formatRub, parseKopecks } from "../lib/format";
import type { Bar, GroupPlan, PlanData, SummaryRow, Variant, VariantKey } from "./types";

const DECIMAL_RE = /^(-)?(\d+)(?:\.(\d+))?$/;
const NBSP = String.fromCharCode(0xa0);
const MINUS = String.fromCharCode(0x2212);
const groups = new Intl.NumberFormat("ru-RU");

function formatTenths(tenths: bigint, negative: boolean): string {
  const sign = negative && tenths !== 0n ? MINUS : "";
  return `${sign}${groups.format(tenths / 10n)},${tenths % 10n}`;
}

export function kg(value: string): string {
  if (typeof value !== "string") throw new Error("decimal_format");
  const match = DECIMAL_RE.exec(value.trim());
  if (match === null) throw new Error("decimal_format");
  const [, minus, whole, fraction = ""] = match;
  const hundredths = BigInt(whole as string) * 100n + BigInt(fraction.slice(0, 2).padEnd(2, "0"));
  const tenths = (hundredths + 5n) / 10n;
  return formatTenths(tenths, Boolean(minus));
}

export function meters(mm: number): string {
  if (!Number.isFinite(mm)) throw new Error("meters_format");
  const negative = mm < 0;
  const absMm = BigInt(Math.round(Math.abs(mm)));
  const tenths = (absMm + 50n) / 100n;
  return formatTenths(tenths, negative);
}

export function percent(value: string): string {
  return `${kg(value)}${NBSP}%`;
}

export function rub(value: string | null): string | null {
  return value === null ? null : formatRub(parseKopecks(value), { kopecks: true });
}

function barKey(bar: Bar): string {
  const pieces = bar.pieces.map((piece) => `${piece.position}:${piece.length_mm}:${piece.part}`).join(",");
  return `${bar.stock_mm}|${pieces}`;
}

export function barRows(bars: Bar[]): { count: number; bar: Bar }[] {
  const rows: { count: number; bar: Bar }[] = [];
  const byKey = new Map<string, { count: number; bar: Bar }>();
  for (const bar of bars) {
    const key = barKey(bar);
    const existing = byKey.get(key);
    if (existing !== undefined) {
      existing.count += 1;
    } else {
      const row = { count: 1, bar };
      byKey.set(key, row);
      rows.push(row);
    }
  }
  return rows;
}

export function stockText(group: GroupPlan): string {
  return Object.entries(group.bars_by_stock)
    .map(([mm, count]) => {
      const stockMm = Number(mm);
      const length = stockMm % 1000 === 0 ? groups.format(stockMm / 1000) : meters(stockMm);
      return t("materials.stock_item", { count, length });
    })
    .join(t("materials.stock_join"));
}

export function variantOf(data: PlanData, key: VariantKey): Variant {
  const found = data.variants.find((variant) => variant.key === key);
  if (found === undefined) throw new Error(`variant_missing:${key}`);
  return found;
}

export function groupOf(variant: Variant, row: SummaryRow): GroupPlan | null {
  if (row.plate) return null;
  return (
    variant.groups.find(
      (group) => group.group === row.group && group.standard === row.standard && group.steel === row.steel,
    ) ?? null
  );
}
