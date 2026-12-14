// @vitest-environment node
import { expect, test } from "vitest";

import { t } from "../i18n/t";
import { formatRub } from "../lib/format";
import { type GanttInput, type GanttRow, ganttMoney, ganttTimeline } from "./gantt-geometry";

// The brief example: A 2026-11-02..2026-11-06, B 2026-11-05..2026-11-11, today 2026-11-04 — ten days of axis.
const A: GanttInput = { sectionId: "a", plannedStart: "2026-11-02", plannedEnd: "2026-11-06", readiness: "0.4000" };
const B: GanttInput = { sectionId: "b", plannedStart: "2026-11-05", plannedEnd: "2026-11-11", readiness: null };
const TODAY = "2026-11-04";

function bar(rows: GanttRow[], sectionId: string) {
  const row = rows.find((item) => item.sectionId === sectionId);
  if (row?.kind !== "bar") throw new Error(`${sectionId}: no bar`);
  return row;
}

test("axis spans dates and today", () => {
  const timeline = ganttTimeline([A, B], TODAY);
  expect(timeline.axisStart).toBe("2026-11-02");
  expect(timeline.days).toBe(10);
});

test("row left and width", () => {
  const { rows } = ganttTimeline([A, B], TODAY);
  expect(bar(rows, "a").left).toBeCloseTo(0, 10);
  expect(bar(rows, "a").width).toBeCloseTo(0.5, 10);
  expect(bar(rows, "b").left).toBeCloseTo(0.3, 10);
  expect(bar(rows, "b").width).toBeCloseTo(0.7, 10);
});

test("today marker mid day", () => {
  expect(ganttTimeline([A, B], TODAY).todayX).toBe(0.25);
});

test("today outside range extends axis", () => {
  const later = ganttTimeline([A, B], "2026-11-15");
  expect(later.axisStart).toBe("2026-11-02");
  expect(later.days).toBe(14);
  expect(later.todayX).toBeCloseTo(13.5 / 14, 10);
  // Before the first planned start today opens the axis; the axis crosses the month end.
  const earlier = ganttTimeline([A, B], "2026-10-31");
  expect(earlier.axisStart).toBe("2026-10-31");
  expect(earlier.days).toBe(12);
  expect(earlier.todayX).toBeCloseTo(0.5 / 12, 10);
  expect(bar(earlier.rows, "a").left).toBeCloseTo(2 / 12, 10);
});

test("readiness width", () => {
  const { rows } = ganttTimeline([A, B], TODAY);
  expect(bar(rows, "a").readinessWidth).toBeCloseTo(0.2, 10);
  expect(bar(rows, "b").readinessWidth).toBe(0);
});

test("row without dates is no_dates", () => {
  const none: GanttInput = { sectionId: "none", plannedStart: null, plannedEnd: null, readiness: "0.5000" };
  // One date is not a span: an open end leaves the row without dates, and its start stays out of the axis.
  const open: GanttInput = { sectionId: "open", plannedStart: "2026-10-01", plannedEnd: null, readiness: null };
  const timeline = ganttTimeline([none, A, open, B], TODAY);
  expect(timeline.rows.map((row) => row.sectionId)).toEqual(["none", "a", "open", "b"]);
  expect(timeline.rows[0]).toEqual({ sectionId: "none", kind: "no_dates" });
  expect(timeline.rows[2]).toEqual({ sectionId: "open", kind: "no_dates" });
  expect(timeline.axisStart).toBe("2026-11-02");
  expect(timeline.days).toBe(10);
  expect(bar(timeline.rows, "b").left).toBeCloseTo(0.3, 10);
});

test("money fill within estimate", () => {
  expect(ganttMoney("1000.00", "400.00")).toEqual({ kind: "bar", fill: 0.4, over: 0, overKopecks: null });
  // Strings of another scale go through parseKopecks the same way.
  expect(ganttMoney("1000", "400.5")).toEqual({ kind: "bar", fill: 0.4005, over: 0, overKopecks: null });
});

test("money overspend tail capped at half", () => {
  expect(ganttMoney("1000.00", "1300.00")).toEqual({ kind: "bar", fill: 1, over: 0.3, overKopecks: 30000n });
  const capped = ganttMoney("1000.00", "2000.00");
  expect(capped).toEqual({ kind: "bar", fill: 1, over: 0.5, overKopecks: 100000n });
  // The painter labels the tail with the exact difference, kopecks included.
  if (capped.kind !== "bar" || capped.overKopecks === null) throw new Error("no tail");
  const label = t("gantt.overspend", { amount: formatRub(capped.overKopecks, { kopecks: true }) });
  expect(label.replace(/\s/g, " ")).toBe("перерасход +1 000,00 ₽");
});

test("money label uses exact kopecks", () => {
  // The tail is cut to half of the estimate, the difference is not: 2000.01 - 1000.00 = 1000.01.
  expect(ganttMoney("1000.00", "2000.01")).toEqual({ kind: "bar", fill: 1, over: 0.5, overKopecks: 100001n });
});

test("fact null gives no_fact", () => {
  expect(ganttMoney("1000.00", null)).toEqual({ kind: "no_fact" });
});

test("estimate zero gives no_estimate", () => {
  expect(ganttMoney("0.00", "5.00")).toEqual({ kind: "no_estimate" });
  expect(ganttMoney(null, null)).toEqual({ kind: "no_estimate" });
  expect(ganttMoney(null, "5.00")).toEqual({ kind: "no_estimate" });
});
