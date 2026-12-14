import { CircleX } from "lucide-react";
import { useState } from "react";

import { type ApiState, reloadReads, useApi } from "../api/use-api";
import { useShopDate } from "../app/shop-date";
import { Block, type BlockState } from "../components/block";
import { StatusBadge } from "../components/status-badge";
import { Table } from "../components/table";
import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import { formatDate, formatPercent, formatRub } from "../lib/format";
import { money, type OrderEconomics } from "./economics-block";
import { type GanttInput, type GanttMoney, type GanttRow, ganttMoney, ganttTimeline } from "./gantt-geometry";

// The plan row of a section in the order (GET /orders/{id}/sections); the chart reads its dates.
type OrderSection = { section_id: string; position: number; planned_start: string | null; planned_end: string | null };
type ShopSection = { id: string; name: string; position: number };
type View = "chart" | "table";

type Line = GanttInput & { name: string; estimate: string | null; fact: string | null; row: GanttRow; spend: GanttMoney };
type Chart = { on: string; axisStart: string; days: number; todayX: number; lines: Line[] };

// Rows follow the shop order (position in /sections); a section the shop list does not know goes last, by its id.
// Shop sections without a record in the order are not shown, and neither are unplanned rows of the economics.
function chartOf(on: string, plan: OrderSection[], shop: ShopSection[], economics: OrderEconomics): Chart {
  const position = new Map(shop.map((section) => [section.id, section.position]));
  const names = new Map(shop.map((section) => [section.id, section.name]));
  const rank = (id: string) => position.get(id) ?? Number.MAX_SAFE_INTEGER;
  const sorted = [...plan].sort((a, b) => rank(a.section_id) - rank(b.section_id) || a.section_id.localeCompare(b.section_id));
  const bySection = new Map(economics.sections.map((section) => [section.section_id, section]));
  const inputs: GanttInput[] = sorted.map((section) => ({
    sectionId: section.section_id,
    plannedStart: section.planned_start,
    plannedEnd: section.planned_end,
    readiness: bySection.get(section.section_id)?.readiness ?? null,
  }));
  const timeline = ganttTimeline(inputs, on);
  const lines = inputs.map((input, index) => {
    const estimate = bySection.get(input.sectionId)?.estimate?.total ?? null;
    const fact = bySection.get(input.sectionId)?.fact?.total ?? null;
    return {
      ...input,
      name: names.get(input.sectionId) ?? t("gantt.section_unknown", { id: input.sectionId }),
      estimate,
      fact,
      // ganttTimeline keeps the order and the length of its input.
      row: timeline.rows[index] as GanttRow,
      spend: ganttMoney(estimate, fact),
    };
  });
  return { on, axisStart: timeline.axisStart, days: timeline.days, todayX: timeline.todayX, lines };
}

// The three answers of the block as they came, with the shop date they were read for.
type Reads = { on: string; plan: OrderSection[]; shop: ShopSection[]; economics: OrderEconomics };

// Three reads, one block: it waits for all of them and fails with the first error; retry repeats the failed reads, or
// all of them when the drawing failed. The answers stay as they came: the chart is computed while the block draws its
// body, under its boundary, so a sum the chart cannot read fails this block and not the order card. While a read is
// under way the block waits, so a new answer gets a fresh body.
function combine(
  on: string,
  plan: ApiState<OrderSection[]>,
  shop: ApiState<ShopSection[]>,
  economics: ApiState<OrderEconomics>,
): BlockState<Reads> {
  const error = plan.error ?? shop.error ?? economics.error;
  const data =
    error === null && plan.data !== null && shop.data !== null && economics.data !== null
      ? { on, plan: plan.data, shop: shop.data, economics: economics.data }
      : null;
  return {
    loading: error === null && (data === null || plan.loading || shop.loading || economics.loading),
    error,
    data,
    reload: () => reloadReads([plan, shop, economics]),
  };
}

function overspendText(kopecks: bigint): string {
  return t("gantt.overspend", { amount: formatRub(kopecks, { kopecks: true }) });
}

function datesText(line: Line): string {
  if (line.plannedStart === null || line.plannedEnd === null) return t("gantt.no_dates");
  return t("gantt.dates_range", { start: formatDate(line.plannedStart), end: formatDate(line.plannedEnd) });
}

function readinessText(line: Line): string {
  return line.readiness === null ? t("gantt.readiness_none") : formatPercent(line.readiness);
}

// The hover hint of a row repeats its table row; the table view keeps every value reachable without hovering.
function hintText(line: Line): string {
  const none = t("gantt.hint_none");
  return t("gantt.hint", {
    name: line.name,
    dates: datesText(line),
    readiness: readinessText(line),
    estimate: line.estimate === null ? none : money(line.estimate),
    fact: line.fact === null ? none : money(line.fact),
  });
}

// The last day of the axis for its label: calendar arithmetic in UTC, the browser time zone takes no part.
function lastDay(axisStart: string, days: number): string {
  const [year, month, day] = axisStart.split("-").map(Number) as [number, number, number];
  return new Date(Date.UTC(year, month - 1, day + days - 1)).toISOString().slice(0, 10);
}

// Heights of the plot in px from its top. The side columns repeat TOP and ROW as pt-5 and h-10 (20 and 40 px).
const TOP = 20;
const ROW = 40;
const BOTTOM = 20;
const TIME_Y = 6;
const TIME_H = 14;
const MONEY_Y = 24;
const MONEY_H = 8;

function percent(share: number): string {
  return `${(share * 100).toFixed(3)}%`;
}

// The money bar lies under the time bar and spans it, as in the sketch: the estimate is the length of the bar.
// A section without dates has nothing to span, so its money bar spans the whole axis.
function moneySpan(row: GanttRow): { left: number; width: number } {
  return row.kind === "bar" ? { left: row.left, width: row.width } : { left: 0, width: 1 };
}

function moneyEnd(line: Line): number {
  const { left, width } = moneySpan(line.row);
  return left + width * (1 + (line.spend.kind === "bar" ? line.spend.over : 0));
}

function PlotRow({ line, top, at }: { line: Line; top: number; at: (share: number) => string }) {
  const { row, spend } = line;
  const span = moneySpan(row);
  const moneyY = top + MONEY_Y;
  return (
    <g>
      <title>{hintText(line)}</title>
      {/* The hover target is the whole row, not the thin bars alone. */}
      <rect className="fill-transparent" x={0} y={top} width="100%" height={ROW} />
      {row.kind === "bar" ? (
        <>
          <rect className="fill-seq-200" x={at(row.left)} y={top + TIME_Y} width={at(row.width)} height={TIME_H} rx={4} />
          {row.readinessWidth > 0 && (
            // Readiness above 100 % (more volume than planned) fills the bar and does not run past its end.
            <rect
              className="fill-seq-600"
              x={at(row.left)}
              y={top + TIME_Y}
              width={at(Math.min(row.readinessWidth, row.width))}
              height={TIME_H}
              rx={4}
            />
          )}
        </>
      ) : (
        <text x={0} y={top + TIME_Y + 11} className="fill-text-secondary">
          {t("gantt.no_dates")}
        </text>
      )}
      {spend.kind !== "no_estimate" && (
        <rect className="fill-surface-variant" x={at(span.left)} y={moneyY} width={at(span.width)} height={MONEY_H} rx={4} />
      )}
      {spend.kind === "bar" && spend.fill > 0 && (
        <rect className="fill-money" x={at(span.left)} y={moneyY} width={at(span.width * spend.fill)} height={MONEY_H} rx={4} />
      )}
      {spend.kind === "bar" && spend.over > 0 && (
        <rect
          className="fill-status-critical"
          x={at(span.left + span.width)}
          y={moneyY}
          width={at(span.width * spend.over)}
          height={MONEY_H}
          rx={4}
        />
      )}
    </g>
  );
}

// Words of the money bar, on its line in the right column: the overspend is color, icon and the exact sum together;
// a missing estimate or fact is said in words, never drawn as a zero. A long sum wraps instead of being cut.
function MoneyWords({ spend }: { spend: GanttMoney }) {
  if (spend.kind === "no_estimate" || spend.kind === "no_fact") {
    return (
      <span className="text-text-secondary">{t(spend.kind === "no_estimate" ? "gantt.no_estimate" : "gantt.no_fact")}</span>
    );
  }
  if (spend.overKopecks === null) return null;
  return (
    <span className="inline-flex items-start gap-1 text-text-primary">
      <CircleX aria-hidden="true" className="mt-0.5 size-3 shrink-0 text-status-critical" />
      <span className="font-mono tabular-nums">{overspendText(spend.overKopecks)}</span>
    </span>
  );
}

const SWATCH = "inline-block h-2 w-4 shrink-0 rounded-sm";

function Legend() {
  const items = [
    { swatch: "bg-seq-200", label: t("gantt.legend_dates") },
    { swatch: "bg-seq-600", label: t("gantt.legend_readiness") },
    { swatch: "bg-surface-variant", label: t("gantt.legend_estimate") },
    { swatch: "bg-money", label: t("gantt.legend_spent") },
  ];
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-dense text-text-secondary">
      {items.map((item) => (
        <span key={item.swatch} className="inline-flex items-center gap-1">
          <span aria-hidden="true" className={`${SWATCH} ${item.swatch}`} />
          {item.label}
        </span>
      ))}
      <span className="inline-flex items-center gap-1">
        <span aria-hidden="true" className={`${SWATCH} bg-status-critical`} />
        <CircleX aria-hidden="true" className="size-3.5 shrink-0 text-status-critical" />
        {t("gantt.legend_overspend")}
      </span>
    </div>
  );
}

// Names on the left, the SVG of the time axis in the middle, the money words on the right; the side columns are
// fixed in px, so their words wrap instead of being cut. The SVG is the image: its label counts the sections,
// and the words beside it are hidden from screen readers, which get every value from the table view.
// Static (motion 2): no bar grows and the today line does not move.
function ChartView({ chart }: { chart: Chart }) {
  // The overspend tail runs past the end of its bar: the axis gives up room on the right so that no tail is cut.
  const extent = Math.max(1, ...chart.lines.map(moneyEnd));
  const at = (share: number) => percent(share / extent);
  const bottom = TOP + chart.lines.length * ROW;
  const height = bottom + BOTTOM;
  const today = chart.todayX / extent;
  const anchor = today < 0.2 ? "start" : today > 0.8 ? "end" : "middle";
  // Without a single dated row the axis is today alone: the today line and the axis dates have nothing to tell.
  const dated = chart.lines.some((line) => line.row.kind === "bar");
  return (
    <div className="flex flex-col gap-2">
      <div className="flex gap-3">
        <div aria-hidden="true" className="w-28 shrink-0 pt-5">
          {chart.lines.map((line) => (
            <div
              key={line.sectionId}
              data-testid="gantt-name"
              title={line.name}
              className="h-10 truncate pt-0.5 text-sm text-text-primary"
            >
              {line.name}
            </div>
          ))}
        </div>
        <svg
          role="img"
          aria-label={t("gantt.label", { count: chart.lines.length })}
          height={height}
          className="min-w-0 flex-1 text-dense"
        >
          {chart.lines.map((line, index) => (
            <PlotRow key={line.sectionId} line={line} top={TOP + index * ROW} at={at} />
          ))}
          {dated && (
            <>
              <line
                className="stroke-text-secondary"
                x1={at(chart.todayX)}
                x2={at(chart.todayX)}
                y1={TOP - 2}
                y2={bottom}
                strokeWidth={2}
              />
              <text x={at(chart.todayX)} y={TOP - 7} textAnchor={anchor} className="fill-text-secondary">
                {t("gantt.today", { date: formatDate(chart.on) })}
              </text>
              <text x={0} y={height - 6} className="fill-text-secondary font-mono tabular-nums">
                {formatDate(chart.axisStart)}
              </text>
              {chart.days > 1 && (
                <text x={at(1)} y={height - 6} textAnchor="end" className="fill-text-secondary font-mono tabular-nums">
                  {formatDate(lastDay(chart.axisStart, chart.days))}
                </text>
              )}
            </>
          )}
        </svg>
        <div aria-hidden="true" className="w-44 shrink-0 pt-5">
          {chart.lines.map((line) => (
            <div key={line.sectionId} className="flex h-10 items-end pb-1 text-dense">
              <MoneyWords spend={line.spend} />
            </div>
          ))}
        </div>
      </div>
      <Legend />
    </div>
  );
}

function Verdict({ spend }: { spend: GanttMoney }) {
  if (spend.kind === "no_estimate") return <>{t("gantt.no_estimate")}</>;
  if (spend.kind === "no_fact") return <>{t("gantt.no_fact")}</>;
  if (spend.overKopecks === null) return <StatusBadge tone="good" label={t("gantt.within")} />;
  return <StatusBadge tone="critical" label={overspendText(spend.overKopecks)} />;
}

function TableView({ chart }: { chart: Chart }) {
  return (
    <Table
      caption={t("gantt.title")}
      columns={[
        { key: "section", label: t("gantt.section") },
        { key: "dates", label: t("gantt.dates") },
        { key: "readiness", label: t("gantt.readiness"), numeric: true },
        { key: "estimate", label: t("gantt.estimate"), numeric: true },
        { key: "fact", label: t("gantt.fact"), numeric: true },
        { key: "overspend", label: t("gantt.overspend_column"), numeric: true },
      ]}
      rows={chart.lines.map((line) => ({
        section: line.name,
        dates: datesText(line),
        readiness: readinessText(line),
        estimate: line.estimate === null ? t("gantt.no_estimate") : money(line.estimate),
        fact: line.fact === null ? t("gantt.no_fact") : money(line.fact),
        overspend: <Verdict spend={line.spend} />,
      }))}
    />
  );
}

// The sections tab of the order card: planned dates with readiness, the today line and under every section its money
// bar. Today is the shop date only: while it loads the block waits, and if it fails the block shows that error; the
// browser clock is never taken for the shop date.
export function SectionGantt({ orderId }: { orderId: string }) {
  const { on, error } = useShopDate();
  const plan = useApi<OrderSection[]>(on === null ? null : `/orders/${orderId}/sections`);
  const shop = useApi<ShopSection[]>(on === null ? null : "/sections");
  const economics = useApi<OrderEconomics>(on === null ? null : `/orders/${orderId}/economics?on=${on}`);
  const [view, setView] = useState<View>("chart");
  const state: BlockState<Reads> =
    on === null ? { loading: error === null, error, data: null } : combine(on, plan, shop, economics);
  // chartOf draws one line per row of the plan, so an empty plan is an empty chart.
  return (
    <section aria-label={t("gantt.title")} className="min-w-0">
      <Block
        title={t("gantt.title")}
        state={state}
        empty={(reads) => reads.plan.length === 0}
        emptyText={t("gantt.empty")}
      >
        {(reads) => {
          const chart = chartOf(reads.on, reads.plan, reads.shop, reads.economics);
          return (
            <div className="flex flex-col gap-3">
              <Tabs
                label={t("gantt.view_label")}
                items={[
                  { id: "chart", label: t("gantt.view_chart") },
                  { id: "table", label: t("gantt.view_table") },
                ]}
                value={view}
                onChange={setView}
              />
              {view === "chart" ? <ChartView chart={chart} /> : <TableView chart={chart} />}
            </div>
          );
        }}
      </Block>
    </section>
  );
}
