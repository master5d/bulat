import { useEffect, useId, useState } from "react";
import { Link } from "react-router";

import { useApi } from "../api/use-api";
import { useShopDate } from "../app/shop-date";
import { useAuth } from "../auth/auth-context";
import { Block, ErrorLine } from "../components/block";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { formatHours, formatPercent, formatRub, parseKopecks } from "../lib/format";
import type { SectionOption, WorkerOption } from "./task-form";
import { addDays, reportPath, type TasksReport, weekStart } from "./tasks-api";

export function TasksReportPage() {
  const id = useId();
  const { on: shopToday, error: shopDateError } = useShopDate();
  const { me } = useAuth();
  const owner = me?.role === "owner";
  const [workerId, setWorkerId] = useState("");
  const [sectionId, setSectionId] = useState("");
  const [from, setFrom] = useState<string | null>(null);
  const [to, setTo] = useState<string | null>(null);

  useEffect(() => {
    if (shopToday !== null && from === null) {
      const start = weekStart(shopToday);
      setFrom(start);
      setTo(addDays(start, 6));
    }
  }, [shopToday, from]);

  const path = from !== null && to !== null && from <= to
      ? reportPath(from, to, { workerId: workerId || null, sectionId: sectionId || null })
      : null;
  const rangeInvalid = from !== null && to !== null && from > to;
  const workers = useApi<WorkerOption[]>("/workers");
  const sections = useApi<SectionOption[]>("/sections");
  const report = useApi<TasksReport>(path, { refresh: true });
  const current = report.data !== null && report.dataPath === path ? report.data : null;

  const emptyText = rangeInvalid ? t("tasks.report.range_invalid") : t("tasks.report.empty");
  const state = {
    ...report,
    data: current,
    loading: from === null || (report.loading && current === null),
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <h1 className="text-lg font-semibold text-text-primary">{t("tasks.report.title")}</h1>
        <FormField id={`${id}-from`} label={t("tasks.report.from")} error={undefined}>
          {(aria) => (
            <TextInput
              {...aria}
              type="date"
              className="h-8 w-40"
              value={from ?? ""}
              onChange={(event) => {
                if (event.target.value) setFrom(event.target.value);
              }}
            />
          )}
        </FormField>
        <FormField id={`${id}-to`} label={t("tasks.report.to")} error={undefined}>
          {(aria) => (
            <TextInput
              {...aria}
              type="date"
              className="h-8 w-40"
              value={to ?? ""}
              onChange={(event) => {
                if (event.target.value) setTo(event.target.value);
              }}
            />
          )}
        </FormField>
        <FormField id={`${id}-worker`} label={t("tasks.report.worker_filter")} error={undefined}>
          {(aria) => (
            <Select {...aria} className="h-8 w-48" value={workerId} onChange={(event) => setWorkerId(event.target.value)}>
              <option value="">{t("tasks.report.worker_all")}</option>
              {(workers.data ?? []).map((w) => (
                <option key={w.id} value={w.id}>{w.full_name}</option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField id={`${id}-section`} label={t("tasks.section_filter")} error={undefined}>
          {(aria) => (
            <Select {...aria} className="h-8 w-48" value={sectionId} onChange={(event) => setSectionId(event.target.value)}>
              <option value="">{t("tasks.section_all")}</option>
              {(sections.data ?? []).map((x) => (
                <option key={x.id} value={x.id}>{x.name}</option>
              ))}
            </Select>
          )}
        </FormField>
        <Link className="ml-auto text-sm text-text-link underline" to="/tasks">
          {t("tasks.report.back")}
        </Link>
      </div>

      {shopDateError !== null && <ErrorLine error={shopDateError} />}

      <Block
        title={t("tasks.report.counts")}
        state={state}
        empty={() => false}
        emptyText={emptyText}
      >
        {(data) => (
          <ul className="flex flex-wrap gap-6 text-sm text-text-primary">
            <li>{t("tasks.report.issued", { count: String(data.counts.issued) })}</li>
            <li>{t("tasks.report.accepted", { count: String(data.counts.accepted) })}</li>
            <li>{t("tasks.report.cancelled", { count: String(data.counts.cancelled) })}</li>
            <li>{t("tasks.report.blocked", { count: String(data.counts.blocked) })}</li>
          </ul>
        )}
      </Block>

      <Block
        title={t("tasks.report.workers")}
        state={state}
        empty={(data) => data.workers.length === 0}
        emptyText={t("tasks.report.no_workers")}
      >
        {(data) => (
          <>
            {data.workers.some((w) => w.awaiting_hours === null) && (
              <p className="mb-3 text-sm text-text-secondary">
                {t("tasks.report.shift_start_hint")}
                {owner && (
                  <>
                    {" "}
                    <Link className="text-text-link underline" to="/settings">{t("tasks.report.shift_start_link")}</Link>
                  </>
                )}
              </p>
            )}
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-text-secondary">
                  <th scope="col">{t("tasks.report.worker")}</th>
                  <th scope="col">{t("tasks.report.worked")}</th>
                  <th scope="col">{t("tasks.report.idle")}</th>
                  <th scope="col">{t("tasks.report.awaiting")}</th>
                  <th scope="col">{t("tasks.report.norm")}</th>
                  <th scope="col">{t("tasks.report.fact")}</th>
                </tr>
              </thead>
              <tbody>
                {data.workers.map((w) => (
                  <tr key={w.worker_id}>
                    <th scope="row" className="text-left font-normal">{w.worker_name}</th>
                    <td className="font-mono tabular-nums">{formatHours(w.worked_hours)}</td>
                    <td className="font-mono tabular-nums">{formatHours(w.idle_hours)}</td>
                    <td className="font-mono tabular-nums">
                      {w.awaiting_hours === null ? "—" : formatHours(w.awaiting_hours)}
                    </td>
                    <td className="font-mono tabular-nums">{formatHours(w.norm_hours)}</td>
                    <td className="font-mono tabular-nums">{formatHours(w.fact_hours)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </Block>

      <Block
        title={t("tasks.report.reasons")}
        state={state}
        empty={(data) => data.reasons.length === 0}
        emptyText={t("tasks.report.no_reasons")}
      >
        {(data) => (
          <ul className="flex flex-col gap-1 text-sm">
            {data.reasons.map((r) => (
              <li key={r.reason_id} className="flex gap-3">
                <span>{r.name}</span>
                <span className="font-mono tabular-nums">{r.count}</span>
                <span className="font-mono tabular-nums text-text-secondary">{formatPercent(r.share)}</span>
              </li>
            ))}
          </ul>
        )}
      </Block>

      <Block
        title={t("tasks.report.no_order")}
        state={state}
        empty={() => false}
        emptyText={emptyText}
      >
        {(data) => (
          <>
            <p className="text-sm text-text-primary">
              {t("tasks.report.no_order_hours")}{" "}
              <span className="font-mono tabular-nums">{formatHours(data.no_order.hours)}</span>
            </p>
            {data.no_order.wages !== null && (
              <p className="text-sm text-text-primary">
                {t("tasks.report.no_order_wages")}{" "}
                <span className="font-mono tabular-nums">
                  {formatRub(parseKopecks(data.no_order.wages), { kopecks: false })}
                </span>
              </p>
            )}
          </>
        )}
      </Block>
    </div>
  );
}
