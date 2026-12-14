// Types of the intake view as the server sends it (src/bulat/api/schemas.py, src/bulat/intake/recognize.py).

export const INTAKE_FIELDS = ["position", "profile", "standard", "steel", "length", "quantity", "weight", "total"] as const;
export const ELEMENT_FIELDS = ["mark", "profile", "steel", "quantity", "weight", "total"] as const;
export type IntakeField = (typeof INTAKE_FIELDS)[number] | (typeof ELEMENT_FIELDS)[number];

export type IntakeStatus = "open" | "accepted" | "cancelled";

export type IntakeFlag = {
  code: string;
  blocking: boolean;
  table: string | null;
  row: string | null;
  page: number | null;
};

export type FillEmptyField = "steel" | "standard" | "profile";

export type IntakeRow = {
  id: string;
  page: number;
  cells: string[];
  // Null while the table has no column mapping.
  fields: Partial<Record<IntakeField, string>> | null;
  origin: "text" | "vision" | "step";
  edited: boolean;
  confirmed: boolean;
  excluded: boolean;
  note?: string | null;
  material?: string | null;
};

export type IntakeTable = {
  id: string;
  page: number;
  title: string;
  kind: "spec" | "elements" | "unknown";
  header: string[];
  // Field -> column index; null while unknown.
  mapping: Partial<Record<IntakeField, number>> | null;
  mapped_by: string | null;
  mark: string | null;
  mark_count: number | null;
  // Optional in the view: a table that carries no flag is a table with a mark.
  no_mark?: boolean;
  excluded: boolean;
  declared_total: string | null;
  total_cells?: string[];
  unit_suspect?: boolean;
  model?: string;
  rows: IntakeRow[];
};

export type IntakeSummary = {
  pages: number;
  unread_pages: number[];
  tables: number;
  unknown_tables: number;
  rows: number;
  flagged_rows: number;
  blocking: number;
  waiting_model: number;
  model_failed: number;
  skipped_no_volume?: number;
  step_unit?: string | null;
  step_extent_mm?: number | null;
};

export type IntakeView = {
  id: string;
  status: IntakeStatus;
  revision: number;
  file: { id: string; name: string; size: number; pages: number };
  summary: IntakeSummary;
  vision: Record<string, string>;
  tables: IntakeTable[];
  flags: IntakeFlag[];
  can_accept: boolean;
  result: { position: number; rows: string[]; pages: number[] }[] | null;
};

// The answer to edits also names what the edit reset and what the shop dictionary skipped.
export type IntakeEditView = IntakeView & {
  reset_tables: string[];
  remember_skipped: ({ header: string; reason: "duplicate" | "too_long" } | { header: "…"; reason: "truncated"; count: number })[];
};

// What the page's one apply() tells the editor that asked: the new view, or words for an error to show at it.
// message null = a stale answer, which the page itself shows with its refresh block.
export type ApplyResult = { ok: true; view: IntakeEditView } | { ok: false; message: string | null };
export type ApplyOps = (ops: IntakeOp[]) => Promise<ApplyResult>;

export type IntakeOp =
  | { op: "set_fields"; row: string; fields: Partial<Record<IntakeField, string>> }
  | { op: "confirm"; row: string }
  | { op: "confirm"; table: string }
  | { op: "exclude"; row: string; excluded: boolean }
  | { op: "exclude"; table: string; excluded: boolean }
  | { op: "map_columns"; table: string; kind: "spec" | "elements"; mapping: Partial<Record<IntakeField, number>>; remember: boolean }
  | { op: "set_mark"; table: string; mark: string | null; mark_count: number | null; no_mark: boolean }
  | { op: "fill_empty"; table: string; field: FillEmptyField; value: string };
