export type VariantKey = "no_splice" | "splice";

export type Method = "optimal" | "improved" | "heuristic";

export type Piece = {
  position: number;
  length_mm: number;
  part: 0 | 1 | 2;
};

export type Bar = {
  stock_mm: number;
  remnant_mm: number;
  pieces: Piece[];
};

export type GroupPlan = {
  group: string;
  standard: string;
  steel: string;
  bars_by_stock: Record<string, number>;
  net_kg: string;
  purchased_kg: string;
  waste_kg: string;
  splices: number;
  cost: string | null;
  method: Method;
  lower_bound_bars: number;
  uncuttable: number[];
  bars: Bar[];
};

export type Variant = {
  key: VariantKey;
  net_kg: string;
  purchased_kg: string;
  waste_kg: string;
  waste_pct: string;
  splices: number;
  bars: number;
  plate_kg: string;
  cost: string | null;
  cost_complete: boolean;
  uncuttable: number[];
  groups: GroupPlan[];
};

export type SummaryRow = {
  group: string;
  standard: string;
  steel: string;
  plate: boolean;
  parts: number;
  length_mm: number;
  net_kg: string;
};

export type FlatEstimate = {
  allowance_pct: string;
  rolled_kg: string;
  plate_kg: string;
  cost: string | null;
  cost_complete: boolean;
};

export type PlanData = {
  summary: SummaryRow[];
  variants: Variant[];
  flat: FlatEstimate;
  recommended: VariantKey | null;
  recommended_by: "cost" | "mass" | "none";
};

export type CuttingState = {
  parts: number;
  fingerprint: string | null;
  summary: SummaryRow[];
  plan: {
    fingerprint: string;
    computed_at: string;
    stale: boolean;
    data: PlanData;
  } | null;
  applied: {
    variant: VariantKey;
    fingerprint: string;
    at: string;
    amount: string;
  } | null;
  manual_materials: boolean;
  proposed: boolean;
};
