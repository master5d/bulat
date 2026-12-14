import { type ApiState, useApi } from "../api/use-api";
import { Block } from "../components/block";
import { t } from "../i18n/t";
import { formatDate, formatPercent } from "../lib/format";

// A row of GET /accounts/{account_id}/statements; the server sends the newest first.
export type Statement = {
  id: string;
  account_id: string;
  period_start: string;
  period_end: string;
  source_doc: string | null;
  created_at: string;
};

// The six counters of the allocation report in the order of the server (REPORT_KEYS, services/allocation.py).
export const REPORT_KEYS = ["by_rules", "by_agent", "manual", "queue", "proposed", "agent_approved"] as const;
export type ReportKey = (typeof REPORT_KEYS)[number];

// GET /statements/{id}/report; POST /allocation/run answers with the same counters and statement_id null.
export type AllocationReport = Record<ReportKey, number> & {
  statement_id: string | null;
  total: number;
  shares: Record<ReportKey, string>;
};

export function periodText(statement: Pick<Statement, "period_start" | "period_end">): string {
  return t("money.period", { start: formatDate(statement.period_start), end: formatDate(statement.period_end) });
}

// Six tiles of one width (variance 2): six in a row with dividers on a wide screen, three or two in a row with gaps on
// a narrower one, no nested cards. A share is the ratio string of the server ("0.2500") shown by formatPercent; total is
// the denominator of the shares and is named under the tiles.
export function StatementReportTiles({ report }: { report: AllocationReport }) {
  return (
    <div className="flex flex-col gap-3">
      <dl className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3 lg:grid-cols-6 lg:gap-0 lg:divide-x lg:divide-surface-variant">
        {REPORT_KEYS.map((key) => (
          <div key={key} className="flex min-w-0 flex-col gap-1 lg:px-3 lg:first:pl-0 lg:last:pr-0">
            <dt className="text-sm text-text-secondary">{t(`money.report.${key}`)}</dt>
            <dd className="font-mono text-xl font-semibold tabular-nums text-text-primary">{report[key]}</dd>
            <dd className="font-mono text-sm tabular-nums text-text-secondary">
              {formatPercent(report.shares[key])}
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-text-secondary">{t("money.report.total", { count: report.total })}</p>
    </div>
  );
}

export function StatementReport({
  statement,
  report: givenReport,
}: {
  statement: Statement;
  report?: AllocationReport;
}) {
  const loaded = useApi<AllocationReport>(givenReport ? null : `/statements/${statement.id}/report`);
  const reportState: ApiState<AllocationReport> = givenReport
    ? { loading: false, error: null, data: givenReport, reload: () => {} }
    : loaded;
  const title = t("money.report.title", { period: periodText(statement) });
  return (
    <section aria-label={title} className="min-w-0">
      <Block title={title} state={reportState} empty={() => false} emptyText={t("block.empty")}>
        {(data) => <StatementReportTiles report={data} />}
      </Block>
    </section>
  );
}
