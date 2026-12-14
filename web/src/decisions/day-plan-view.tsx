import { useApi } from "../api/use-api";
import { t } from "../i18n/t";
import { formatDate, formatHours } from "../lib/format";
import type { OrderOption, SectionOption, WorkerOption } from "../tasks/task-form";

export type DayPlanItem = {
  worker_id: string;
  section_id: string;
  order_id: string | null;
  text: string;
  norm_hours: string | number;
  rationale: string;
  text_source: "model" | "template";
};
export type DayPlanPayload = { date: string; items: DayPlanItem[] };

// Hours as hundredths, so the total adds without float drift.
function hundredths(value: string): number {
  const [whole = "0", fraction = ""] = value.split(".");
  return Number(whole) * 100 + Number(`${fraction}00`.slice(0, 2));
}

function hoursText(value: string): string {
  try {
    return formatHours(value);
  } catch {
    return value;
  }
}

// The readable form of a task.plan_day decision: who does what, for how long, and why.
export function DayPlanView({ payload }: { payload: DayPlanPayload }) {
  const workers = useApi<WorkerOption[]>("/workers");
  const sections = useApi<SectionOption[]>("/sections");
  const orders = useApi<OrderOption[]>("/orders");
  const workerName = new Map((workers.data ?? []).map((w) => [w.id, w.full_name]));
  const sectionName = new Map((sections.data ?? []).map((s) => [s.id, s.name]));
  const orderTitle = new Map((orders.data ?? []).map((o) => [o.id, `${o.number} ${o.title}`]));
  const items = Array.isArray(payload?.items) ? payload.items : [];
  const total = items.reduce((sum, item) => sum + hundredths(String(item.norm_hours)), 0);
  const totalText = `${Math.floor(total / 100)}.${String(total % 100).padStart(2, "0")}`;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm text-text-primary">
        <caption className="pb-1 text-left text-text-secondary">
          {t("decisions.dayplan.caption", { date: formatDate(String(payload.date)) })}
        </caption>
        <thead>
          <tr className="text-text-secondary">
            <th scope="col">{t("decisions.dayplan.worker")}</th>
            <th scope="col">{t("decisions.dayplan.section")}</th>
            <th scope="col">{t("decisions.dayplan.order")}</th>
            <th scope="col">{t("decisions.dayplan.text")}</th>
            <th scope="col">{t("decisions.dayplan.hours")}</th>
            <th scope="col">{t("decisions.dayplan.why")}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => (
            <tr key={index} className="align-top">
              <td>{workerName.get(item.worker_id) ?? t("decisions.dayplan.unknown_worker")}</td>
              <td>{sectionName.get(item.section_id) ?? t("decisions.dayplan.unknown_section")}</td>
              <td>
                {item.order_id === null
                  ? t("decisions.dayplan.no_order")
                  : (orderTitle.get(item.order_id) ?? t("decisions.dayplan.unknown_order"))}
              </td>
              <td>
                {item.text}
                {item.text_source === "template" && (
                  <span className="block text-text-secondary">{t("decisions.dayplan.template")}</span>
                )}
              </td>
              <td>{hoursText(String(item.norm_hours))}</td>
              <td>{item.rationale}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="pt-1 font-medium">{t("decisions.dayplan.total", { hours: hoursText(totalText) })}</p>
    </div>
  );
}
