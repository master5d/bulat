import type { LedgerLine, LedgerMovement, LedgerReply, MaterialSource, MaterialUnit, MovementKind } from "../ledger/types";

const DEFAULT_ORDER_ID = "00000000-0000-4000-8000-000000000101";

function toThousandths(value: string): bigint {
  const [whole = "0", frac = ""] = value.split(".");
  return BigInt(whole) * 1000n + BigInt(frac.slice(0, 3).padEnd(3, "0"));
}

function fromThousandths(value: bigint): string {
  const neg = value < 0n;
  const abs = neg ? -value : value;
  const whole = abs / 1000n;
  const frac = (abs % 1000n).toString().padStart(3, "0");
  return `${neg ? "-" : ""}${whole}.${frac}`;
}

export function makeMovement(overrides: Partial<LedgerMovement> = {}): LedgerMovement {
  return {
    id: overrides.id ?? "00000000-0000-4000-8000-000000005201",
    line_id: overrides.line_id ?? "00000000-0000-4000-8000-000000005101",
    kind: overrides.kind ?? ("issue" as MovementKind),
    qty: overrides.qty ?? "100.000",
    moved_on: overrides.moved_on ?? "2026-11-20",
    note: overrides.note ?? null,
    created_at: overrides.created_at ?? "2026-11-20T08:00:00+00:00",
  };
}

export function makeLine(overrides: Partial<LedgerLine> = {}): LedgerLine {
  const id = overrides.id ?? "00000000-0000-4000-8000-000000005101";
  const orderId = overrides.order_id ?? DEFAULT_ORDER_ID;
  const need = overrides.need ?? "500.000";
  const movements = overrides.movements ?? [];

  let issued = 0n;
  let used = 0n;
  let returned = 0n;
  for (const m of movements) {
    const q = toThousandths(m.qty);
    if (m.kind === "issue") issued += q;
    else if (m.kind === "use") used += q;
    else if (m.kind === "return") returned += q;
  }
  const onHand = issued - used - returned;
  const needT = toThousandths(need);
  const missing = needT - issued + returned > 0n ? needT - issued + returned : 0n;

  return {
    id,
    order_id: orderId,
    position: overrides.position ?? 1,
    material_name: overrides.material_name ?? "Труба 140x140x5 С355",
    unit: overrides.unit ?? ("kg" as MaterialUnit),
    source: overrides.source ?? ("stock" as MaterialSource),
    need,
    note: overrides.note ?? null,
    issued: overrides.issued ?? fromThousandths(issued),
    used: overrides.used ?? fromThousandths(used),
    returned: overrides.returned ?? fromThousandths(returned),
    on_hand: overrides.on_hand ?? fromThousandths(onHand),
    missing: overrides.missing ?? fromThousandths(missing),
    movements,
  };
}

export function ledgerReply(lines: LedgerLine[], orderId: string = DEFAULT_ORDER_ID): LedgerReply {
  return { order_id: orderId, lines };
}
