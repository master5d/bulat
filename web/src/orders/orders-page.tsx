import { Button } from "@desops/ui-kit/components/button";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { useApi } from "../api/use-api";
import { useShopDate } from "../app/shop-date";
import { Block } from "../components/block";
import { Select } from "../components/select";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { Table } from "../components/table";
import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import { money, NegativeBadge } from "./economics-block";
import { EconomicsError } from "./economics-error";
import { OrderDeadline } from "./order-meta-block";

export type OrderStatus = "draft" | "active" | "closed";

// A row of /reports/orders (Task 3); without economics (economics_error set) the sums are null.
export type OrderRow = {
  id: string;
  number: string;
  title: string;
  status: OrderStatus;
  client: string;
  price_net: string;
  estimate_total: string | null;
  fact_total: string | null;
  forecast_total: string | null;
  margin_estimate: string | null;
  margin_forecast: string | null;
  going_negative: boolean;
  sections: { section_id: string; name: string; state: string | null; overspent: boolean }[];
  economics_error: string | null;
  ready_by: string | null;
  responsible_name: string | null;
  order_type_name: string | null;
};

type Filter = OrderStatus | "all";
type Sort = "number" | "ready_by";

const FILTERS: Filter[] = ["active", "draft", "closed", "all"];

export const ORDER_TONE: Record<OrderStatus, StatusTone> = {
  active: "good",
  draft: "neutral",
  closed: "neutral",
};

function sum(value: string | null): string {
  return value === null ? "" : money(value);
}

function byDeadline(a: OrderRow, b: OrderRow): number {
  if (a.ready_by == null && b.ready_by != null) return 1;
  if (a.ready_by != null && b.ready_by == null) return -1;
  return (a.ready_by ?? "").localeCompare(b.ready_by ?? "") || a.number.localeCompare(b.number, "ru");
}

function rowCells(row: OrderRow, today: string | null) {
  const base = {
    number: (
      <Link to={`/orders/${row.id}`} className="text-primary underline underline-offset-2">
        {row.number}
      </Link>
    ),
    title: (
      <>
        <div>{row.title}</div>
        {row.order_type_name != null && <div className="text-text-secondary">{row.order_type_name}</div>}
      </>
    ),
    client: row.client,
    status: <StatusBadge tone={ORDER_TONE[row.status]} label={t(`orders.status.${row.status}`)} />,
    ready_by: <OrderDeadline readyBy={row.ready_by ?? null} status={row.status} today={today} />,
    responsible_name: row.responsible_name ?? t("order.meta.no_value"),
    price_net: money(row.price_net),
  };
  // An order without economics says why in words instead of the sums; no zero stands in for a missing number.
  if (row.economics_error !== null) {
    return { ...base, estimate: <EconomicsError code={row.economics_error} />, forecast: "", margin: "" };
  }
  return {
    ...base,
    estimate: sum(row.estimate_total),
    forecast: sum(row.forecast_total),
    margin: (
      <span className="inline-flex items-center justify-end gap-2">
        {row.going_negative && (
          <span className="font-sans">
            <NegativeBadge />
          </span>
        )}
        <span>{sum(row.margin_forecast)}</span>
      </span>
    ),
  };
}

// One /reports/orders request; the status tabs and the going_negative filter from the query string select rows on
// the client by the row fields, the route has no filter parameters.
export function OrdersPage() {
  const [filter, setFilter] = useState<Filter>("active");
  const [sort, setSort] = useState<Sort>("number");
  const { on } = useShopDate();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const onlyNegative = params.get("filter") === "going_negative";
  const orders = useApi<OrderRow[]>("/reports/orders", { refresh: true });

  const select = (list: OrderRow[]) =>
    list.filter((row) => (filter === "all" || row.status === filter) && (!onlyNegative || row.going_negative));

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-lg font-semibold text-text-primary">{t("nav.orders")}</h1>
        <Button size="sm" className="ml-auto" onClick={() => navigate("/orders/new")}>
          {t("orders.new")}
        </Button>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs
          label={t("orders.filter_label")}
          items={FILTERS.map((id) => ({ id, label: t(`orders.tab.${id}`) }))}
          value={filter}
          onChange={setFilter}
        />
        <Select className="w-auto" aria-label={t("orders.sort.label")} value={sort}
          onChange={(event) => setSort(event.currentTarget.value === "ready_by" ? "ready_by" : "number")}>
          <option value="number">{t("orders.sort.number")}</option>
          <option value="ready_by">{t("orders.sort.ready_by")}</option>
        </Select>
      </div>
      {onlyNegative && (
        <p className="flex flex-wrap items-center gap-2 text-sm text-text-primary">
          <span>{t("orders.only_negative")}</span>
          <Link to="/orders" className="text-primary underline underline-offset-2">
            {t("orders.show_all")}
          </Link>
        </p>
      )}
      <Block
        title={t(`orders.tab.${filter}`)}
        state={orders}
        empty={(list) => select(list).length === 0}
        emptyText={t("orders.empty")}
      >
        {(list) => {
          const rows = select(list);
          if (sort === "ready_by") rows.sort(byDeadline);
          return <Table
            caption={t("nav.orders")}
            columns={[
              { key: "number", label: t("orders.col.number") },
              { key: "title", label: t("orders.col.title") },
              { key: "client", label: t("orders.col.client") },
              { key: "status", label: t("orders.col.status") },
              { key: "ready_by", label: t("orders.col.ready_by") },
              { key: "responsible_name", label: t("order.meta.responsible_user_id") },
              { key: "price_net", label: t("orders.col.price_net"), numeric: true },
              { key: "estimate", label: t("orders.col.estimate"), numeric: true },
              { key: "forecast", label: t("orders.col.forecast"), numeric: true },
              { key: "margin", label: t("orders.col.margin"), numeric: true },
            ]}
            rowKeys={rows.map((row) => row.id)}
            rows={rows.map((row) => rowCells(row, on))}
          />;
        }}
      </Block>
    </div>
  );
}
