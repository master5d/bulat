import { Button } from "@desops/ui-kit/components/button";
import type { ReactNode } from "react";

import { BlockFrame } from "../components/block";
import { StatusBadge } from "../components/status-badge";
import { Table, type TableRow } from "../components/table";
import { hasKey, t } from "../i18n/t";
import { kg } from "../materials/format";
import { OriginBadge } from "./badges";
import { fork, minutes, tonnes } from "./format";
import type { InquiryBlockProps, InquiryEdit } from "./inquiry-card";
import type { InquiryCard, OperationsPositionInput, OtherLineInput, PositionFacts, QuoteLine, QuotePosition, TonnagePositionInput } from "./types";

const NUMERIC = "font-mono tabular-nums";

export function quoteLineValue(line: QuoteLine): string {
  if (line.missing == null) return fork(line.amount_min, line.amount_max);
  const key = `inquiry.missing.${line.missing}`;
  return hasKey(key) ? t(key) : t("inquiry.missing.unknown", { reason: line.missing });
}

function quoteLineLabel(line: QuoteLine): string {
  const key = `inquiry.line.${line.label}`;
  return hasKey(key) ? t(key) : line.label;
}

export function otherLineLabel(line: OtherLineInput | undefined): ReactNode {
  if (line === undefined) return t("inquiry.line.other");
  return <>{t(`cost_kind.${line.kind}`)}{line.note && <> · <span>{line.note}</span></>}</>;
}

function quoteRow(line: QuoteLine, label: ReactNode): TableRow {
  return {
    label,
    origin: <OriginBadge origin={line.origin} />,
    amount: line.missing == null ? quoteLineValue(line) : <span className="font-sans">{quoteLineValue(line)}</span>,
  };
}

export function QuoteLinesTable({ caption, rows, label, factored = false, actions = false }: {
  caption: string; rows: TableRow[]; label?: string; factored?: boolean; actions?: boolean;
}) {
  return (
    <Table caption={caption} columns={[
      { key: "label", label: label ?? t("inquiry.card.line") },
      { key: "origin", label: t("inquiry.card.origin") },
      { key: "amount", label: t(factored ? "inquiry.card.amount_factored" : "inquiry.card.amount"), numeric: true },
      ...(actions ? [{ key: "actions", label: t("editor.actions") }] : []),
    ]} rows={rows} />
  );
}

export function quoteRows(lines: QuoteLine[]) {
  return lines.map((line) => quoteRow(line, quoteLineLabel(line)));
}

function ClassFacts({ facts }: { facts: PositionFacts }) {
  const signs = [
    facts.marks == null ? null : t("inquiry.card.facts.marks", { count: facts.marks }),
    facts.pieces == null ? null : t("inquiry.card.facts.pieces", { count: facts.pieces }),
    facts.pieces_per_t == null ? null : t("inquiry.card.facts.pieces_per_t", { count: kg(facts.pieces_per_t) }),
    facts.mark_mass_min_t == null || facts.mark_mass_max_t == null ? null : t("inquiry.card.facts.mark_mass", {
      min: tonnes(facts.mark_mass_min_t), max: tonnes(facts.mark_mass_max_t),
    }),
  ].filter((sign) => sign !== null);
  if (signs.length === 0) return null;

  return (
    <div className="rounded-md bg-surface-variant px-2 py-1 text-dense">
      <p className="font-medium">{t("inquiry.card.facts.title")}</p>
      <ul className={`flex flex-wrap gap-x-4 ${NUMERIC}`}>
        {signs.map((sign) => <li key={sign}>{sign}</li>)}
      </ul>
    </div>
  );
}

function classTariff(name: string, rate: string | null | undefined) {
  return rate == null ? name : t("inquiry.card.class_tariff", { name, rate: fork(rate, rate) });
}

function TonnageDetails({ input, facts, references }: {
  input: TonnagePositionInput; facts: PositionFacts | undefined; references: InquiryCard["references"];
}) {
  const mass = facts?.mass_t ?? input.mass_t;
  const tariffs = references?.tariffs?.[input.product_type];
  const marks = input.marks ?? [];
  return (
    <>
      <p className="flex flex-wrap items-center gap-x-3 text-dense text-text-secondary">
        <span>{t("inquiry.line.tonnage")}</span>
        <span className={NUMERIC}>{mass == null ? t("materials.no_value") : t("inquiry.card.tonnes", { mass: tonnes(mass) })}</span>
        {input.mass_source === "manual" ? <OriginBadge origin="manual" /> : (
          <span>{marks.length === 0 ? t("inquiry.card.from_marks") : t("inquiry.card.marks", { marks: marks.join(", ") })}</span>
        )}
      </p>
      <p className="flex flex-wrap gap-x-3 text-dense">
        <span>{input.product_type}</span>
        <span className={NUMERIC}>{classTariff(input.class_name, tariffs?.[input.class_name])}</span>
        {input.alt_class_name && <span className={NUMERIC}>
          {t("inquiry.card.alt_class", { tariff: classTariff(input.alt_class_name, tariffs?.[input.alt_class_name]) })}
        </span>}
      </p>
      {facts !== undefined && <ClassFacts facts={facts} />}
    </>
  );
}

function operationLabel(line: QuoteLine, input: OperationsPositionInput["lines"][number] | undefined,
  references: InquiryCard["references"]): string {
  const label = quoteLineLabel(line);
  if (line.label === "fixture") return t("inquiry.card.fixture", { label });
  if (input === undefined) return label;

  const reference = references?.operations?.[input.operation_id];
  const mode = reference?.mode ?? (input.loads == null ? "per_piece" : "per_load");
  const norm = input.default_minutes ?? reference?.default_minutes;
  switch (line.label) {
    case "program":
      return t(`inquiry.card.program.${mode}`, { label, minutes: minutes(input.program_minutes) });
    case "loads":
      return norm == null || input.loads == null ? label : t("inquiry.card.loads", { label, count: input.loads, minutes: minutes(norm) });
    case "per_piece_default":
      return norm == null ? label : t("inquiry.card.per_piece_default", { label, minutes: minutes(norm) });
    case "setup":
      return t("inquiry.card.setup", { label, minutes: minutes(input.setup_minutes) });
    default:
      return label;
  }
}

function incompleteBadge() {
  return <span className="font-sans"><StatusBadge tone="warning" label={t("inquiry.card.position_incomplete")} /></span>;
}

function positionIncomplete(quote: QuotePosition): boolean {
  return (quote.lines ?? []).some((line) => line.missing != null);
}

function OperationRuns({ input, quote }: { input: OperationsPositionInput; quote: QuotePosition }) {
  const comparisons = quote.comparisons ?? [];
  const actual = comparisons.find((comparison) => comparison.quantity === input.quantity);
  const incomplete = positionIncomplete(quote);
  const batchPrice = incomplete ? incompleteBadge() : <strong>{fork(quote.total_min, quote.total_max)}</strong>;
  const piecePrice = actual === undefined ? t("materials.no_value") : <strong>{fork(actual.per_piece, actual.per_piece)}</strong>;
  return (
    <Table caption={t("inquiry.card.runs")} columns={[
      { key: "quantity", label: t("inquiry.card.runs") },
      { key: "batch", label: t("inquiry.card.batch"), numeric: true },
      { key: "piece", label: t("inquiry.card.per_piece"), numeric: true },
    ]} rows={[
      {
        quantity: <strong className={NUMERIC}>{t("inquiry.card.calculated_run", { quantity: input.quantity })}</strong>,
        batch: batchPrice,
        piece: incomplete ? null : piecePrice,
      },
      ...comparisons.filter((comparison) => comparison.quantity !== input.quantity).map(({ quantity, batch, per_piece }) => ({
        quantity: <span className={NUMERIC}>{t("inquiry.card.estimated_run", { quantity })}</span>,
        batch: incomplete ? incompleteBadge() : fork(batch, batch),
        piece: incomplete ? null : fork(per_piece, per_piece),
      })),
    ]} />
  );
}

function PositionQuoteTable({ title, input, quote, references }: {
  title: string; input: InquiryCard["positions"][number]; quote: QuotePosition; references: InquiryCard["references"];
}) {
  const lines = quote.lines ?? [];
  let operationIndex = -1;
  const rows = lines.map((line) => {
    // Each operation starts with its program row, followed by its norm and optional setup.
    if (line.label === "program") operationIndex += 1;
    const label = input.method === "operations"
      ? operationLabel(line, input.lines?.[operationIndex], references)
      : quoteLineLabel(line);
    const perLineBase = lines.length > 1 && line.missing == null && (
      line.base_min !== line.amount_min || line.base_max !== line.amount_max
    );
    return quoteRow(line, <>
      <span className={input.method === "operations" ? NUMERIC : undefined}>{label}</span>
      {perLineBase && <span className={`block text-text-secondary ${NUMERIC}`}>
        {t("inquiry.card.line_base", { amount: fork(line.base_min, line.base_max) })}
      </span>}
    </>);
  });
  rows.push({
    label: <strong>{t("inquiry.card.position_total")}</strong>,
    amount: positionIncomplete(quote) ? incompleteBadge() : <strong>{fork(quote.total_min, quote.total_max)}</strong>,
  });
  return <QuoteLinesTable caption={title} rows={rows} factored />;
}

export function PositionsBlock({ card, canEdit, onEdit }: InquiryBlockProps & { onEdit?: (edit: InquiryEdit) => void }) {
  const figures = new Map(card.position_facts?.map((facts) => [facts.index, facts]));
  const priced = new Map(card.quote?.positions?.map((quote) => [quote.index, quote]));
  const edit = canEdit ? onEdit : undefined;
  const otherInputs = card.other_lines ?? [];
  const otherQuotes = card.quote?.other ?? [];
  const extraRows = [
    ...(card.quote?.work ?? []).map((line) => quoteRow(line, <>
      {quoteLineLabel(line)} <span className="text-text-secondary">{t("inquiry.card.work_factored")}</span>
    </>)),
    ...Array.from({ length: Math.max(otherInputs.length, otherQuotes.length) }, (_, index) => {
      const input = otherInputs[index];
      const quote = otherQuotes[index];
      const label = otherLineLabel(input);
      return {
        ...(quote === undefined ? { label, amount: t("materials.no_value") } : quoteRow(quote, label)),
        actions: edit && input !== undefined && (
          <div className="flex flex-wrap gap-1">
            <Button type="button" size="sm" variant="ghost" onClick={() => edit({ kind: "other", index })}>
              {t("order.edit")}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => edit({ kind: "delete_other", index })}>
              {t("inquiry.edit.delete_other")}
            </Button>
          </div>
        ),
      };
    }),
  ];
  const positions = card.positions ?? [];

  return (
    <BlockFrame title={t("inquiry.card.positions")}>
      <div className="space-y-4">
        {positions.length === 0 && <p className="text-dense text-text-secondary">{t("inquiry.card.no_positions")}</p>}
        {positions.map((input, index) => {
          const number = index + 1;
          const quote = priced.get(number);
          const title = t("inquiry.card.position_heading", { number, title: input.title });
          return (
            <section key={number} className="space-y-2 border-b border-surface-variant pb-4 last:border-b-0 last:pb-0">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="break-words text-sm font-semibold">{title}</h3>
                {edit && <div className="flex flex-wrap gap-1">
                  <Button type="button" size="sm" variant="ghost" onClick={() => edit({ kind: "position", index })}>
                    {t("order.edit")}
                  </Button>
                  <Button type="button" size="sm" variant="ghost" onClick={() => edit({ kind: "delete_position", index })}>
                    {t("inquiry.edit.delete_position")}
                  </Button>
                </div>}
              </div>
              {input.method === "tonnage" ? (
                <TonnageDetails input={input} facts={figures.get(number)} references={card.references} />
              ) : (
                <p className="flex flex-wrap gap-x-3 text-dense text-text-secondary">
                  <span>{t("inquiry.card.operations")}</span>
                  <span className={NUMERIC}>{t("inquiry.card.quantity", { quantity: input.quantity })}</span>
                </p>
              )}
              {quote !== undefined && <PositionQuoteTable title={title} input={input} quote={quote} references={card.references} />}
              {input.method === "operations" && quote !== undefined && <OperationRuns input={input} quote={quote} />}
            </section>
          );
        })}
        {edit && <Button type="button" size="sm" variant="outline" onClick={() => edit({ kind: "add_position" })}>
          {t("inquiry.edit.add_position")}
        </Button>}
        {extraRows.length > 0 && (
          <QuoteLinesTable caption={t("inquiry.card.extra_lines")} label={t("inquiry.card.extra_lines")}
            rows={extraRows} actions={edit !== undefined && otherInputs.length > 0} />
        )}
        {edit && <div><Button type="button" size="sm" variant="outline" onClick={() => edit({ kind: "other", index: null })}>
          {t("inquiry.edit.add_other")}
        </Button></div>}
      </div>
    </BlockFrame>
  );
}
