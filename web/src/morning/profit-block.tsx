import { TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import type { ApiState } from "../api/use-api";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { hasKey, t, tp } from "../i18n/t";
import { formatDate, formatRub, parseKopecks } from "../lib/format";

export type MorningPending = { id: string; action: string; title: string; reason: string; expires_at: string };

export type Morning = {
  on: string;
  profit: {
    method: string;
    period: { start: string; end: string };
    operating_profit: string;
    base_per_month: string | null;
    base_status: "full" | "partial" | "none";
  };
  tiles: { in_work: number; going_negative: number; pending_decisions: number; owed: string; owed_overdue: string };
  unallocated: { count: number; in: string; out: string };
  pending: MorningPending[];
  overdue: { invoice_id: string; number: string; order_number: string; outstanding: string; days_overdue: number }[];
};

export type MoneyProfit = {
  rolling: { per_month: string };
  comparable: { month: { operating_profit: string } } | null;
};

type MorningBlockProps<T> = {
  title: string;
  state: ApiState<T>;
  empty?: (data: T) => boolean;
  emptyText?: string;
  children: (data: T) => ReactNode;
};

// A block of the morning screen: a named region that loads and fails by itself. no_effective_rate is not a dead
// end: the words come with a link to the section settings, where the rate is set.
export function MorningBlock<T>({ title, state, empty = () => false, emptyText, children }: MorningBlockProps<T>) {
  return (
    <section aria-label={title} className="min-w-0">
      {state.error?.code === "no_effective_rate" ? (
        <BlockFrame title={title}>
          <p role="alert" className="flex flex-wrap items-center gap-2 text-sm text-text-primary">
            <TriangleAlert aria-hidden="true" className="size-4 shrink-0 text-status-warning" />
            <span>{t("errors.no_effective_rate")}</span>
            <Link to="/settings?tab=sections" className="text-primary underline underline-offset-2">
              {t("morning.to_settings")}
            </Link>
          </p>
        </BlockFrame>
      ) : (
        <Block title={title} state={state} empty={empty} emptyText={emptyText ?? t("block.empty")}>
          {children}
        </Block>
      )}
    </section>
  );
}

export function rubles(value: string): string {
  return formatRub(parseKopecks(value), { kopecks: false });
}

function methodText(method: string): string {
  const key = `profit.method.${method}`;
  return hasKey(key) ? t(key) : t("profit.method_unknown", { method });
}

// The /money/profit line is secondary: its failure is shown in place and does not hide the month profit.
function RollingLine({ profit }: { profit: ApiState<MoneyProfit> }) {
  if (profit.error !== null) return <ErrorLine error={profit.error} onRetry={profit.reload} />;
  if (profit.data === null) return null;
  const { rolling, comparable } = profit.data;
  return (
    <>
      <p className="text-sm text-text-secondary">{t("profit.rolling", { amount: rubles(rolling.per_month) })}</p>
      {comparable !== null && (
        <p className="text-sm text-text-secondary">
          {t("profit.comparable", { amount: rubles(comparable.month.operating_profit) })}
        </p>
      )}
    </>
  );
}

export function ProfitBlock({ morning, profit }: { morning: ApiState<Morning>; profit: ApiState<MoneyProfit> }) {
  return (
    <MorningBlock title={t("profit.title")} state={morning}>
      {({ profit: month, unallocated }) => (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <span className="font-mono text-2xl font-semibold tabular-nums text-text-primary">
              {rubles(month.operating_profit)}
            </span>
            <span className="text-sm text-text-secondary">{methodText(month.method)}</span>
            <span className="text-sm text-text-secondary">
              {t("profit.period_label")}{" "}
              <span className="text-text-primary">{`${formatDate(month.period.start)}–${formatDate(month.period.end)}`}</span>
            </span>
          </div>
          {month.base_status === "none" || month.base_per_month === null ? (
            <p className="text-sm text-text-primary">{t("profit.base_none")}</p>
          ) : (
            <p className="text-sm text-text-primary">
              {t("profit.base", { amount: rubles(month.base_per_month) })}
              {month.base_status === "partial" && <span className="text-text-secondary"> {t("profit.base_partial")}</span>}
            </p>
          )}
          <RollingLine profit={profit} />
          {unallocated.count > 0 && (
            <p className="flex items-center gap-2 text-sm text-text-primary">
              <TriangleAlert aria-hidden="true" className="size-4 shrink-0 text-status-warning" />
              <Link to="/money?tab=operations&status=unallocated" className="text-primary underline underline-offset-2">
                {tp("morning.unallocated", unallocated.count)}
              </Link>
            </p>
          )}
        </div>
      )}
    </MorningBlock>
  );
}
