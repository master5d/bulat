import { Link } from "react-router";

import { StatusBadge } from "../components/status-badge";
import { Table } from "../components/table";
import { t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { money } from "../orders/economics-block";
import { type DealCard, dealHref, formatPaidShare, STAGE_TONE } from "./types";

function rowCells(deal: DealCard) {
  return {
    number: (
      <Link to={dealHref(deal)} className="text-text-primary underline underline-offset-2">
        {deal.number}
      </Link>
    ),
    title: deal.title,
    counterparty: deal.counterparty_name ?? t("deals.no_value"),
    stage: <StatusBadge tone={STAGE_TONE[deal.stage]} label={t(`deals.stage.${deal.stage}`)} />,
    amount: deal.amount === null ? t("deals.no_value") : money(deal.amount),
    paid: formatPaidShare(deal.paid_share),
    ready_by:
      deal.ready_by === null ? (
        t("deals.no_value")
      ) : (
        <time dateTime={deal.ready_by} className="whitespace-nowrap tabular-nums">
          {formatDate(deal.ready_by)}
        </time>
      ),
    responsible: deal.responsible_name ?? t("deals.no_value"),
    type: deal.order_type_name ?? t("deals.no_value"),
  };
}

export function DealsList({ deals }: { deals: DealCard[] }) {
  return (
    <Table
      caption={t("nav.deals")}
      columns={[
        { key: "number", label: t("deals.col.number") },
        { key: "title", label: t("deals.col.title") },
        { key: "counterparty", label: t("deals.col.counterparty") },
        { key: "stage", label: t("deals.col.stage") },
        { key: "amount", label: t("deals.col.amount"), numeric: true },
        { key: "paid", label: t("deals.col.paid"), numeric: true },
        { key: "ready_by", label: t("deals.col.ready_by") },
        { key: "responsible", label: t("deals.col.responsible") },
        { key: "type", label: t("deals.col.type") },
      ]}
      rowKeys={deals.map((deal) => `${deal.kind}:${deal.id}`)}
      rows={deals.map(rowCells)}
    />
  );
}
