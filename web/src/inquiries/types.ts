import type { Variant, VariantKey } from "../materials/types";
import type { CostKind } from "../orders/cost-lines-editor";

export type InquiryStatus = "draft" | "review" | "confirmed";
export type InquiryOutcome = "order" | "client_declined" | "shop_declined";
export type Origin = "reference" | "program" | "expert" | "manual";

type MetalMode = "shop" | "customer";
type OperationMode = "per_load" | "per_piece";
type TimeOrigin = Extract<Origin, "program" | "expert">;

type InquiryReview = {
  last_edited_by: string | null;
  submitted_by: string | null;
  submitted_at: string | null;
  review_note: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
};

export type InquiryHeader = InquiryReview & {
  id: string;
  revision: number;
  number: string;
  inquiry_date: string;
  client_name: string;
  counterparty_id: string | null;
  legal_entity_id: string | null;
  title: string;
  reply_due: string | null;
  note: string | null;
  status: InquiryStatus;
  load_factor: string;
  urgency_factor: string;
  metal_mode: MetalMode;
  metal_variant: VariantKey;
  confirmed_fingerprint: string | null;
  outcome: InquiryOutcome | null;
  outcome_reason: string | null;
  outcome_at: string | null;
  order_id: string | null;
};

export type InquiryRow = InquiryHeader & {
  total_min: string;
  total_max: string;
  complete: boolean;
  references_changed: boolean;
};

export type QuoteLine = {
  label: string;
  origin: Origin;
  base_min: string;
  base_max: string;
  amount_min: string;
  amount_max: string;
  factored: boolean;
  missing: string | null;
};

export type QuotePosition = {
  index: number;
  lines: QuoteLine[];
  total_min: string;
  total_max: string;
  comparisons: { quantity: number; batch: string; per_piece: string; approximate: boolean }[];
};

export type Quote = {
  positions: QuotePosition[];
  work: QuoteLine[];
  metal: QuoteLine[];
  metal_total: string;
  other: QuoteLine[];
  work_base_min: string;
  work_base_max: string;
  work_min: string;
  work_max: string;
  total_min: string;
  total_max: string;
  provenance_min: Record<Origin, string>;
  provenance_max: Record<Origin, string>;
  complete: boolean;
};

export type TonnagePositionInput = {
  method: "tonnage";
  title: string;
  product_type: string;
  class_name: string;
  alt_class_name: string | null;
  mass_t: string | null;
  mass_source: "parts" | "manual";
  marks: string[];
};

type OperationLineInput = {
  operation_id: string;
  program_minutes: string;
  program_origin: TimeOrigin;
  default_minutes: string | null;
  loads: number | null;
  setup_minutes: string;
  setup_origin: TimeOrigin | null;
};

export type OperationsPositionInput = {
  method: "operations";
  title: string;
  quantity: number;
  lines: OperationLineInput[];
  fixture_amount: string;
  compare_quantities: number[];
  material_mode: MetalMode | "none";
  material_amount: string;
};

export type PositionInput = TonnagePositionInput | OperationsPositionInput;

export type OtherLineInput = {
  kind: Exclude<CostKind, "materials">;
  amount: string;
  note: string | null;
};

export type PositionFacts = {
  index: number;
  mass_t: string | null;
  marks: number | null;
  pieces: number | null;
  pieces_per_t: string | null;
  mark_mass_min_t: string | null;
  mark_mass_max_t: string | null;
};

type UnassignedMark = { mark: string; mass_t: string };
export type MarkMass = UnassignedMark & { pieces: number | null };

export type NeedRow = {
  profile: string;
  standard: string;
  steel: string;
  bars_by_stock: Record<string, number>;
  purchased_kg: string;
} & ({ kind: "rolled" } | { kind: "plate"; allowance: string });

export type MetalState = {
  elements?: { mark: string; profile: string; steel: string; total_kg: string; price_per_tonne: string | null; price_source: string; amount: string | null }[];
  km_waste?: string;
  elements_purchase?: string | null;
  mode: MetalMode;
  variant: VariantKey;
  manual_amount?: string | null;
  markup: string;
  flat_allowance: string;
  parts: number;
  plan: { stale: boolean; computed_at: string; variants: Variant[] } | null;
  need: NeedRow[];
  need_total_t?: string | null;
  /** @deprecated Read the card-level unassigned_marks list. */
  unassigned_marks: UnassignedMark[];
};

export type InquiryMetalUpdate = Pick<MetalState, "mode" | "variant"> & {
  revision: number;
  manual_amount: string | null;
};

export type InquiryCard = {
  inquiry: InquiryHeader;
  status: InquiryStatus;
  review: InquiryReview;
  references_changed: boolean;
  positions: PositionInput[];
  position_facts?: PositionFacts[] | null;
  marks?: MarkMass[];
  other_lines: OtherLineInput[];
  quote: Quote;
  fingerprint: string;
  references: {
    tariffs: Record<string, Record<string, string | null>>;
    operations: Record<string, { mode: OperationMode; hour_price: string | null; default_minutes: string }>;
  };
  metal: MetalState;
  unassigned_marks: UnassignedMark[];
};

export type Tariff = {
  id: string;
  product_type: string;
  class_name: string;
  description: string | null;
  valid_from: string;
  price_per_t: string;
};

export type QuoteOperation = {
  id: string;
  name: string;
  mode: OperationMode;
  position: number;
  rates: { id: string; operation_id: string; valid_from: string; hour_price: string; default_minutes: string }[];
};
