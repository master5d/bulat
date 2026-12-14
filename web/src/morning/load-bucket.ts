export type LoadBucket = { kind: "none" } | { kind: "seq"; step: 100 | 200 | 300 | 450 | 600 } | { kind: "critical" };

const RATIO = /^(-)?(\d+)(?:\.(\d+))?$/;

// The load share arrives as a string; it becomes whole ten-thousandths (bigint) and never passes through number.
function parseUnits(value: string): bigint {
  const match = RATIO.exec(value);
  if (match === null) throw new Error("ratio_format");
  const [, minus, whole, fraction = ""] = match;
  if (fraction.length > 4 && !/^0+$/.test(fraction.slice(4))) throw new Error("ratio_scale");
  const units = BigInt(whole as string) * 10000n + BigInt(fraction.slice(0, 4).padEnd(4, "0"));
  return minus ? -units : units;
}

// load — доля строкой ("0.8500"), сравнение в целых десятитысячных (parse как parseKopecks с масштабом 4)
// null → none (нет смены); 0 → none
// (0, 0.25] → 100; (0.25, 0.5] → 200; (0.5, 0.75] → 300; (0.75, 0.9] → 450; (0.9, 1] → 600; > 1 → critical
export function loadBucket(load: string | null): LoadBucket {
  if (load === null) return { kind: "none" };
  const units = parseUnits(load);
  if (units <= 0n) return { kind: "none" };
  if (units <= 2500n) return { kind: "seq", step: 100 };
  if (units <= 5000n) return { kind: "seq", step: 200 };
  if (units <= 7500n) return { kind: "seq", step: 300 };
  if (units <= 9000n) return { kind: "seq", step: 450 };
  if (units <= 10000n) return { kind: "seq", step: 600 };
  return { kind: "critical" };
}
