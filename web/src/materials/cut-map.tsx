import { Scissors } from "lucide-react";

import { StatusBadge, type StatusTone } from "../components/status-badge";
import { t } from "../i18n/t";
import { barRows } from "./format";
import type { Bar, GroupPlan, Method, Piece } from "./types";

const NBSP = String.fromCharCode(0xa0);
const intFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });

// Below 5% of stock width (e.g. < 600 mm on a 12 000 mm bar), a piece label cannot fit inside the bar cell.
const MIN_PIECE_LABEL_SHARE = 0.05;

const METHOD_TONE: Record<Method, StatusTone> = {
  optimal: "good",
  improved: "neutral",
  heuristic: "warning",
};

const HATCH_BACKGROUND =
  "repeating-linear-gradient(135deg, var(--color-surface) 0 5px, var(--color-surface-variant) 5px 9px)";

function formatMm(mm: number): string {
  return intFormat.format(Math.round(mm)).replace(/\s/g, NBSP);
}

function pieceText(piece: Piece): string {
  const length = formatMm(piece.length_mm);
  if (piece.part === 1 || piece.part === 2) {
    return t("materials.piece_spliced_text", { position: piece.position, length, part: piece.part });
  }
  return t("materials.piece_text", { position: piece.position, length });
}

function barCompositionText(bar: Bar): string {
  const join = t("materials.text_join");
  const pieces = bar.pieces.map(pieceText);
  const remnant = t("materials.remnant_text", { length: formatMm(bar.remnant_mm) });
  return [...pieces, remnant].join(join);
}

export function CutMap({ group }: { group: GroupPlan }) {
  const rows = barRows(group.bars);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge tone={METHOD_TONE[group.method]} label={t(`materials.method.${group.method}`)} />
        <span className="text-dense text-text-secondary font-mono tabular-nums">
          {t("materials.lower_bound", { count: group.lower_bound_bars })}
        </span>
      </div>
      {group.uncuttable.length > 0 && (
        <div>
          <StatusBadge
            tone="warning"
            label={t("materials.uncuttable_group", { positions: group.uncuttable.join(t("materials.text_join")) })}
          />
        </div>
      )}
      <div className="flex flex-col gap-2">
        {rows.map(({ count, bar }, rowIndex) => (
          <div key={rowIndex} className="grid grid-cols-[2.75rem_minmax(0,1fr)] items-start gap-2">
            <span className="pt-1 text-right font-mono text-dense tabular-nums text-text-primary">
              {t("materials.bar_count", { count })}
            </span>
            <div className="flex min-w-0 flex-col gap-1">
              <div
                data-testid="cut-bar"
                className="flex h-7 min-w-0 overflow-hidden rounded-sm border border-outline bg-surface font-mono text-dense tabular-nums"
              >
                {bar.pieces.map((piece, pieceIndex) => {
                  const share = bar.stock_mm > 0 ? piece.length_mm / bar.stock_mm : 0;
                  const fits = share >= MIN_PIECE_LABEL_SHARE;
                  const spliced = piece.part === 1 || piece.part === 2;
                  return (
                    <div
                      key={pieceIndex}
                      data-testid="cut-piece"
                      style={{ width: `${share * 100}%` }}
                      className={`flex min-w-0 items-center justify-center gap-1 overflow-hidden whitespace-nowrap border-r border-surface px-1 text-text-primary ${
                        spliced ? "bg-seq-300" : "bg-seq-200"
                      }`}
                    >
                      {fits && (
                        <>
                          {spliced && <Scissors aria-hidden="true" className="size-3 shrink-0" />}
                          <span className="truncate">
                            {spliced
                              ? t("materials.piece_spliced_bar", {
                                  length: formatMm(piece.length_mm),
                                  part: piece.part,
                                })
                              : formatMm(piece.length_mm)}
                          </span>
                        </>
                      )}
                    </div>
                  );
                })}
                {bar.remnant_mm > 0 && (
                  <div
                    data-testid="cut-remnant"
                    style={{
                      width: `${bar.stock_mm > 0 ? (bar.remnant_mm / bar.stock_mm) * 100 : 0}%`,
                      backgroundImage: HATCH_BACKGROUND,
                    }}
                    className="flex min-w-0 flex-1 items-center justify-center overflow-hidden whitespace-nowrap px-1 text-text-secondary"
                  >
                    <span className="truncate">{t("materials.remnant_bar", { length: formatMm(bar.remnant_mm) })}</span>
                  </div>
                )}
              </div>
              <p data-testid="cut-bar-text" className="font-mono text-dense tabular-nums text-text-secondary">
                {barCompositionText(bar)}
              </p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
