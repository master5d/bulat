import { Link } from "react-router";

import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { type DealCard, type DealStage, dealHref, formatDealAmount, formatPaidShare, STAGE_TONE } from "./types";

function CardItem({ deal }: { deal: DealCard }) {
  return (
    <Link
      to={dealHref(deal)}
      className="block rounded-md border border-surface-variant bg-surface p-3 text-sm text-text-primary hover:bg-surface-variant focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
    >
      <div className="font-mono text-dense font-medium text-text-primary">{deal.number}</div>
      <div className="mt-1 font-medium text-text-primary">{deal.title}</div>
      <div className="mt-0.5 text-dense text-text-secondary">{deal.counterparty_name ?? t("deals.no_value")}</div>
      <dl className="mt-2 grid grid-cols-2 gap-x-2 gap-y-1 text-dense">
        <div className="col-span-2 min-w-0">
          <dt className="text-text-secondary">{t("deals.field.amount")}</dt>
          <dd className="min-w-0 break-words font-mono tabular-nums text-text-primary">{formatDealAmount(deal.amount)}</dd>
        </div>
        <div className="col-span-2 min-w-0">
          <dt className="text-text-secondary">{t("deals.field.paid")}</dt>
          <dd className="font-mono tabular-nums text-text-primary">{formatPaidShare(deal.paid_share)}</dd>
        </div>
        <div>
          <dt className="text-text-secondary">{t("deals.field.ready_by")}</dt>
          <dd className="text-text-primary">
            {deal.ready_by === null ? (
              t("deals.no_value")
            ) : (
              <time dateTime={deal.ready_by} className="whitespace-nowrap tabular-nums">
                {formatDate(deal.ready_by)}
              </time>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-text-secondary">{t("deals.field.responsible")}</dt>
          <dd className="text-text-primary">{deal.responsible_name ?? t("deals.no_value")}</dd>
        </div>
        <div className="col-span-2">
          <dt className="text-text-secondary">{t("deals.field.type")}</dt>
          <dd className="text-text-primary">{deal.order_type_name ?? t("deals.no_value")}</dd>
        </div>
      </dl>
    </Link>
  );
}

export function DealsBoard({ stages, deals }: { stages: DealStage[]; deals: DealCard[] }) {
  const byStage = new Map<DealStage, DealCard[]>();
  for (const stage of stages) byStage.set(stage, []);
  for (const deal of deals) {
    const list = byStage.get(deal.stage);
    if (list !== undefined) list.push(deal);
  }

  return (
    <div data-testid="deals-board" className="min-w-0 overflow-x-auto pb-2">
      <div className="flex gap-3">
        {stages.map((stage) => {
          const cards = byStage.get(stage) ?? [];
          const label = t(`deals.stage.${stage}`);
          return (
            <section
              key={stage}
              data-stage={stage}
              aria-label={label}
              className="flex w-64 min-w-64 shrink-0 flex-col gap-2 rounded-md border border-surface-variant bg-background p-3"
            >
              <div className="flex items-center justify-between gap-2">
                <StatusBadge tone={STAGE_TONE[stage]} label={label} />
                <span
                  data-testid={`stage-count-${stage}`}
                  className="font-mono text-dense tabular-nums text-text-secondary"
                >
                  {cards.length}
                </span>
              </div>
              <div className="flex flex-col gap-2">
                {cards.map((deal) => (
                  <CardItem key={`${deal.kind}:${deal.id}`} deal={deal} />
                ))}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
