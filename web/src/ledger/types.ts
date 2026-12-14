export type MaterialUnit = "kg" | "m";
export type MaterialSource = "client" | "stock";
export type MovementKind = "issue" | "use" | "return";

export type LedgerMovement = {
  id: string;
  line_id: string;
  kind: MovementKind;
  qty: string;
  moved_on: string;
  note: string | null;
  created_at: string;
};

export type LedgerLine = {
  id: string;
  order_id: string;
  position: number;
  material_name: string;
  unit: MaterialUnit;
  source: MaterialSource;
  need: string;
  note: string | null;
  issued: string;
  used: string;
  returned: string;
  on_hand: string;
  missing: string;
  movements: LedgerMovement[];
};

export type LedgerReply = {
  order_id: string;
  lines: LedgerLine[];
};

const QTY_RE = /^(\d+)(?:\.(\d+))?$/;
const MAX_THOUSANDTHS = 99_999_999_999_999n;
const GROUPS = new Intl.NumberFormat("ru-RU");

// Parses a normalized decimal string ("125.375") to exact thousandths without touching Number.
export function parseQtyThousandths(value: string, opts: { allowZero: boolean }): bigint | null {
  const match = QTY_RE.exec(value);
  if (match === null) return null;
  const [, whole = "", frac = ""] = match;
  if (frac.length > 3) return null;
  if (whole.length > 12) return null;
  const thousandths = BigInt(whole) * 1000n + BigInt(frac.padEnd(3, "0"));
  if (thousandths > MAX_THOUSANDTHS) return null;
  if (!opts.allowZero && thousandths <= 0n) return null;
  return thousandths;
}

// Formats a 3-decimal quantity string for display without losing precision.
export function formatLedgerQty(value: string): string {
  const match = /^(-)?(\d+)(?:\.(\d+))?$/.exec(value);
  if (match === null) return value;
  const [, minus, whole = "0", rawFrac = ""] = match;
  const frac = rawFrac.replace(/0+$/, "");
  const formattedWhole = GROUPS.format(BigInt(whole));
  const sign = minus && (formattedWhole !== "0" || frac.length > 0) ? "\u2212" : "";
  return frac.length > 0 ? `${sign}${formattedWhole},${frac}` : `${sign}${formattedWhole}`;
}

export function isPositiveQty(value: string): boolean {
  const parsed = parseQtyThousandths(value, { allowZero: true });
  return parsed !== null && parsed > 0n;
}
