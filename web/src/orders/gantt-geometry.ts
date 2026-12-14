import { parseKopecks } from "../lib/format";

// Layout of the section chart as shares of the axis and of the estimate: no React, no t(), money in kopecks.
export type GanttInput = { sectionId: string; plannedStart: string | null; plannedEnd: string | null; readiness: string | null };
export type GanttRow =
  | { sectionId: string; kind: "bar"; left: number; width: number; readinessWidth: number }
  | { sectionId: string; kind: "no_dates" };
export type GanttMoney =
  | { kind: "no_estimate" }
  | { kind: "no_fact" }
  | { kind: "bar"; fill: number; over: number; overKopecks: bigint | null };

// Year, month and day of an ISO date: the tuple type answers noUncheckedIndexedAccess for the split below.
type Ymd = [number, number, number];

const DAY = 86_400_000;
const dayDiff = (a: string, b: string) => {          // ISO-даты "YYYY-MM-DD", без часовых поясов
  const [ay, am, ad] = a.split("-").map(Number) as Ymd, [by, bm, bd] = b.split("-").map(Number) as Ymd;
  return (Date.UTC(by, bm - 1, bd) - Date.UTC(ay, am - 1, ad)) / DAY;
};
// Ось: от min(всех planned_start, today) до max(всех planned_end, today); days = dayDiff(start, end) + 1.
// Строка: left = dayDiff(axisStart, ps) / days; width = (dayDiff(ps, pe) + 1) / days;
//         readinessWidth = width * readiness (readiness — строка "0.4000", Number допустим: это геометрия, не деньги).
// todayX = (dayDiff(axisStart, today) + 0.5) / days — середина дня.
// Строка без planned_start/planned_end → {kind: "no_dates"}, подпись t("gantt.no_dates") = «сроков нет»; в ось не входит.
export function ganttTimeline(
  rows: GanttInput[],
  today: string,
): { axisStart: string; days: number; todayX: number; rows: GanttRow[] } {
  // ISO dates compare as strings. A row short of either date has no span: it is no_dates and stays out of the axis.
  let axisStart = today;
  let axisEnd = today;
  for (const { plannedStart, plannedEnd } of rows) {
    if (plannedStart === null || plannedEnd === null) continue;
    if (plannedStart < axisStart) axisStart = plannedStart;
    if (plannedEnd > axisEnd) axisEnd = plannedEnd;
  }
  const days = dayDiff(axisStart, axisEnd) + 1;
  return {
    axisStart,
    days,
    todayX: (dayDiff(axisStart, today) + 0.5) / days,
    rows: rows.map(({ sectionId, plannedStart, plannedEnd, readiness }): GanttRow => {
      if (plannedStart === null || plannedEnd === null) return { sectionId, kind: "no_dates" };
      const width = (dayDiff(plannedStart, plannedEnd) + 1) / days;
      return {
        sectionId,
        kind: "bar",
        left: dayDiff(axisStart, plannedStart) / days,
        width,
        readinessWidth: readiness === null ? 0 : width * Number(readiness),
      };
    }),
  };
}

// Деньги — в копейках через parseKopecks (bigint), доли — Number только на выходе:
// estimate === null или 0n → {kind: "no_estimate"} («сметы нет»); иначе fact === null → {kind: "no_fact"} («факта нет»)
// fill = min(fact, est) / est;
// over = fact > est ? min(fact - est, est / 2) / est : 0;        // хвост перерасхода не длиннее половины сметы
// overKopecks = fact > est ? fact - est : null;   // точная разница, без обрезки; подпись собирает рисовальщик через t()
export function ganttMoney(estimate: string | null, fact: string | null): GanttMoney {
  const est = estimate === null ? 0n : parseKopecks(estimate);
  if (est === 0n) return { kind: "no_estimate" };
  if (fact === null) return { kind: "no_fact" };
  const spent = parseKopecks(fact);
  // Kopecks are compared and subtracted as bigint; a share of the estimate becomes a number only here.
  const share = (kopecks: bigint) => Number(kopecks) / Number(est);
  return {
    kind: "bar",
    fill: share(spent < est ? spent : est),
    // min(fact - est, est / 2) / est, taken on shares: est / 2 in bigint would drop half a kopeck of an odd estimate.
    over: spent > est ? Math.min(share(spent - est), 0.5) : 0,
    overKopecks: spent > est ? spent - est : null,
  };
}
