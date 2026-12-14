import type { MessageKey } from "../i18n/ru";
import { t } from "../i18n/t";
import type { IntakeSummary as Summary } from "./types";

type Counter = { key: MessageKey; value: number };

// One line of counters of the view; the digits are mono like every table of the cockpit.
export function IntakeSummary({ summary }: { summary: Summary }) {
  const counters: Counter[] = [
    { key: "intake.summary.pages", value: summary.pages },
    { key: "intake.summary.unread_pages", value: summary.unread_pages.length },
    { key: "intake.summary.tables", value: summary.tables },
    { key: "intake.summary.rows", value: summary.rows },
    { key: "intake.summary.flagged_rows", value: summary.flagged_rows },
    { key: "intake.summary.blocking", value: summary.blocking },
    { key: "intake.summary.unknown_tables", value: summary.unknown_tables },
    { key: "intake.summary.waiting_model", value: summary.waiting_model },
    { key: "intake.summary.model_failed", value: summary.model_failed },
  ];
  const skipped = summary.skipped_no_volume ?? 0;
  if (skipped > 0) counters.push({ key: "intake.summary.skipped_no_volume", value: skipped });
  const extent = summary.step_extent_mm;
  return (
    <>
      <dl aria-label={t("intake.summary.label")} className="flex flex-wrap gap-x-6 gap-y-2 text-dense">
        {counters.map(({ key, value }) => (
          <div key={key}>
            <dt className="text-text-secondary">{t(key)}</dt>
            <dd className="font-mono tabular-nums">{value}</dd>
          </div>
        ))}
        {summary.step_unit ? (
          <div>
            <dt className="text-text-secondary">{t("intake.summary.step_unit")}</dt>
            <dd className="font-mono tabular-nums">{summary.step_unit}</dd>
          </div>
        ) : null}
        {extent != null && extent > 0 ? (
          <div>
            <dt className="text-text-secondary">{t("intake.summary.step_extent")}</dt>
            <dd className="font-mono tabular-nums">{extent}</dd>
          </div>
        ) : null}
      </dl>
      {summary.rows === 0 && skipped > 0 ? (
        <p className="text-dense text-text-secondary">{t("intake.summary.no_rows_skipped")}</p>
      ) : null}
    </>
  );
}
