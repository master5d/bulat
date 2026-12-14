import { OctagonAlert } from "lucide-react";
import { useState } from "react";

import type { ApiError } from "../api/client";
import type { ApiState } from "../api/use-api";
import { reloadReads, useApi } from "../api/use-api";
import { Table } from "../components/table";
import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import { formatPercent } from "../lib/format";
import { loadBucket } from "./load-bucket";
import { MorningBlock } from "./profit-block";

type Section = { id: string; name: string; position: number };
type LoadDay = { day: string; planned_hours: string; capacity_hours: string; load: string | null; overloaded: boolean };
type SectionsLoad = Record<string, LoadDay[]>;
type Row = { id: string; name: string; loads: (string | null)[] };
type View = "map" | "table";

const DAYS = 7;
// A section without a key in /sections/load has no planned hours: its row is zeros.
const ZERO = "0.0000";

// Calendar days of the shop week: ISO dates in UTC, the browser time zone takes no part.
function weekOf(on: string): string[] {
  const [year, month, day] = on.split("-").map(Number);
  return Array.from({ length: DAYS }, (_, offset) =>
    new Date(Date.UTC(year as number, (month as number) - 1, (day as number) + offset)).toISOString().slice(0, 10),
  );
}

const dayLabel = new Intl.DateTimeFormat("ru-RU", { timeZone: "UTC", weekday: "short", day: "numeric" });

function dayText(iso: string): string {
  return dayLabel.format(new Date(`${iso}T00:00:00Z`));
}

function rowsOf(sections: Section[], load: SectionsLoad, days: string[]): Row[] {
  return sections.map((section) => {
    const byDay = load[section.id];
    const loads = days.map((day) => {
      if (byDay === undefined) return ZERO;
      return byDay.find((item) => item.day === day)?.load ?? null;
    });
    return { id: section.id, name: section.name, loads };
  });
}

// Two requests, one block: the block waits for both and fails if either fails. Retry repeats the failed reads, or both
// when the drawing of the map failed.
function combine(sections: ApiState<Section[]>, load: ApiState<SectionsLoad>, days: string[]): ApiState<Row[]> {
  const error = sections.error ?? load.error;
  const ready = sections.data !== null && load.data !== null;
  return {
    loading: sections.loading || load.loading,
    error,
    data: error === null && ready ? rowsOf(sections.data as Section[], load.data as SectionsLoad, days) : null,
    reload: () => reloadReads([sections, load]),
  };
}

function percentText(load: string | null): string {
  return load === null ? t("load.no_shift") : formatPercent(load);
}

const SEQ_CLASS = {
  100: "bg-seq-100",
  200: "bg-seq-200",
  300: "bg-seq-300",
  450: "bg-seq-450",
  600: "bg-seq-600",
} as const;

function Cell({ sectionId, day, load }: { sectionId: string; day: string; load: string | null }) {
  const bucket = loadBucket(load);
  const base = "flex h-8 items-center justify-center rounded-sm";
  const testId = `load-${sectionId}-${day}`;
  if (bucket.kind === "critical") {
    return (
      <div
        data-testid={testId}
        data-bucket="critical"
        title={percentText(load)}
        className={`${base} flex-col gap-0 bg-status-critical px-0.5 text-dense font-medium text-on-primary`}
      >
        <OctagonAlert aria-hidden="true" className="size-3.5 shrink-0" />
        <span className="leading-none">{t("load.overloaded")}</span>
      </div>
    );
  }
  if (bucket.kind === "seq") {
    return (
      <div
        data-testid={testId}
        data-bucket={`seq-${bucket.step}`}
        title={percentText(load)}
        className={`${base} ${SEQ_CLASS[bucket.step]}`}
      />
    );
  }
  return (
    <div
      data-testid={testId}
      data-bucket="none"
      title={percentText(load)}
      className={`${base} border border-surface-variant`}
    />
  );
}

// A day column is never narrower than 3.75rem (60 px): the overloaded cell holds its word with the paddings, 59 px at
// text-dense, and the sign stands above the word, so neither is cut. The grid then needs 544 px (6rem for the section
// name, seven columns and the gaps); in the two columns of the morning at windows of about 1024–1240 px it has less,
// so the grid scrolls sideways in a region of its own that takes the focus, and the legend stays under it.
function HeatMap({ rows, days }: { rows: Row[]; days: string[] }) {
  return (
    <div className="flex flex-col gap-2">
      <div
        role="region"
        aria-label={t("load.map_label")}
        tabIndex={0}
        className="overflow-x-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      >
        <div className="grid grid-cols-[minmax(6rem,auto)_repeat(7,minmax(3.75rem,1fr))] gap-1 text-dense">
          <span />
          {days.map((day) => (
            <span key={day} className="text-center text-text-secondary">
              {dayText(day)}
            </span>
          ))}
          {rows.map((row) => (
            <div key={row.id} data-testid={`load-row-${row.id}`} className="contents">
              <span className="flex h-8 items-center truncate text-text-primary">{row.name}</span>
              {row.loads.map((load, index) => (
                <Cell key={days[index]} sectionId={row.id} day={days[index] as string} load={load} />
              ))}
            </div>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-dense text-text-secondary">
        <span>{t("load.legend_low")}</span>
        {Object.values(SEQ_CLASS).map((swatch) => (
          <span key={swatch} aria-hidden="true" className={`size-3 rounded-sm ${swatch}`} />
        ))}
        <span>{t("load.legend_high")}</span>
        <span className="ml-2 inline-flex items-center gap-1 text-text-primary">
          <OctagonAlert aria-hidden="true" className="size-3.5 text-status-critical" />
          {t("load.overloaded")}
        </span>
      </div>
    </div>
  );
}

function LoadTable({ rows, days }: { rows: Row[]; days: string[] }) {
  const columns = [
    { key: "section", label: t("load.section") },
    ...days.map((day) => ({ key: day, label: dayText(day), numeric: true })),
  ];
  const tableRows = rows.map((row) => ({
    section: row.name,
    ...Object.fromEntries(days.map((day, index) => [day, percentText(row.loads[index] ?? null)])),
  }));
  return <Table columns={columns} rows={tableRows} caption={t("load.title")} />;
}

type LoadHeatmapProps = {
  on: string | null;
  // Why the shop date is missing, if it failed to load: the block names it in place of the map.
  dateError?: ApiError | null;
};

// The shop week from the shop date: from = on, to = on + 6; rows follow the order of /sections.
// Until the date is known the block waits in the same region, so the region never changes under the reader.
export function LoadHeatmap({ on, dateError = null }: LoadHeatmapProps) {
  const days = on === null ? [] : weekOf(on);
  const sections = useApi<Section[]>(on === null ? null : "/sections", { refresh: true });
  const load = useApi<SectionsLoad>(on === null ? null : `/sections/load?from=${days[0]}&to=${days[DAYS - 1]}`, {
    refresh: true,
  });
  const [view, setView] = useState<View>("map");
  const state: ApiState<Row[]> =
    on === null
      ? { loading: dateError === null, error: dateError, data: null, reload: () => undefined }
      : combine(sections, load, days);
  return (
    <MorningBlock
      title={t("load.title")}
      state={state}
      empty={(rows) => rows.length === 0}
      emptyText={t("load.empty")}
    >
      {(rows) => (
        <div className="flex flex-col gap-3">
          <Tabs
            label={t("load.view_label")}
            items={[
              { id: "map", label: t("load.view_map") },
              { id: "table", label: t("load.view_table") },
            ]}
            value={view}
            onChange={setView}
          />
          {view === "map" ? <HeatMap rows={rows} days={days} /> : <LoadTable rows={rows} days={days} />}
        </div>
      )}
    </MorningBlock>
  );
}
