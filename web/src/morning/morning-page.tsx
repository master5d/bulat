import { TriangleAlert } from "lucide-react";
import { Link } from "react-router";

import type { ApiError } from "../api/client";
import { type ApiState, useApi } from "../api/use-api";
import { useAuth } from "../auth/auth-context";
import { BlockFrame } from "../components/block";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { Table } from "../components/table";
import { useShopDate } from "../app/shop-date";
import { DecisionActions } from "../decisions/decision-actions";
import { hasKey, t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { money, NegativeBadge } from "../orders/economics-block";
import { EconomicsError } from "../orders/economics-error";
import type { OrderRow } from "../orders/orders-page";
import { LoadHeatmap } from "./load-heatmap";
import { SetupChecklist } from "./setup-checklist";
import { type MoneyProfit, type Morning, MorningBlock, ProfitBlock, rubles } from "./profit-block";
import { TilesBlock } from "./tiles-block";

// The morning queue shows at most five pending decisions; the rest are one link away.
const QUEUE_SIZE = 5;
// The morning shows at most five active orders, in the server order; the rest are one link away.
const ORDERS_SIZE = 5;

function QueueBlock({ morning }: { morning: ApiState<Morning> }) {
  return (
    <MorningBlock title={t("queue.title")} state={morning}>
      {({ pending }) => (
        <div className="flex flex-col gap-3">
          {pending.length === 0 ? (
            <p className="text-sm text-text-secondary">{t("queue.empty")}</p>
          ) : (
            <ul className="divide-y divide-surface-variant">
              {pending.slice(0, QUEUE_SIZE).map((item) => (
                <li key={item.id} className="flex flex-col gap-1 py-3 first:pt-0">
                  <span className="text-sm font-medium text-text-primary">{item.title}</span>
                  <span className="text-sm text-text-primary">{item.reason}</span>
                  <span className="text-sm text-text-secondary">
                    {t("queue.until", { date: formatDate(item.expires_at.slice(0, 10)) })}
                  </span>
                  {/* Approve, reject, open: the decision opens on the decisions page, marked and in focus. */}
                  <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
                    <DecisionActions decision={item} onDone={morning.reload} />
                    <Link
                      to={`/decisions?id=${encodeURIComponent(item.id)}`}
                      className="inline-flex h-8 items-center text-sm text-primary underline underline-offset-2"
                    >
                      {t("queue.open")}
                    </Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
          <Link to="/decisions" className="text-sm text-primary underline underline-offset-2">
            {t("queue.all")}
          </Link>
        </div>
      )}
    </MorningBlock>
  );
}

const PRIORITY_TONES = { green: "good", yellow: "warning", red: "critical", none: "neutral" } as const satisfies Record<string, StatusTone>;

type MorningOrder = OrderRow & {
  priority?: { zone: keyof typeof PRIORITY_TONES; reason: string; section: string | null };
};

function isActive(row: MorningOrder): boolean {
  return row.status === "active";
}

function stateText(state: string | null): string {
  if (state === null) return t("morning.orders.state_unknown");
  const key = `economics.state.${state}`;
  return hasKey(key) ? t(key) : state;
}

// The mini track of an order: its sections in the server order, each with its state in words. An overspent section
// adds the critical status, icon and word together, so color never speaks alone.
function SectionTrack({ sections }: { sections: OrderRow["sections"] }) {
  return (
    <ul className="flex flex-wrap gap-x-3 gap-y-1">
      {sections.map((section) => (
        <li key={section.section_id} className="inline-flex flex-wrap items-center gap-x-2">
          <span>{t("morning.orders.section", { name: section.name, state: stateText(section.state) })}</span>
          {section.overspent && <StatusBadge tone="critical" label={t("gantt.legend_overspend")} />}
        </li>
      ))}
    </ul>
  );
}

// The margin by the estimate, then by the forecast: two server sums in money, no percent and no division on the
// client. An order without economics says why in words instead of the sums.
function OrderMargin({ row }: { row: OrderRow }) {
  if (row.economics_error !== null) return <EconomicsError code={row.economics_error} />;
  const estimate = row.margin_estimate === null ? t("economics.no_estimate") : money(row.margin_estimate);
  const forecast = row.margin_forecast === null ? t("economics.no_forecast") : money(row.margin_forecast);
  return (
    <span className="inline-flex flex-wrap items-center justify-end gap-x-2 gap-y-1">
      <span>{t("morning.orders.margin_value", { estimate, forecast })}</span>
      {row.going_negative && (
        <span className="font-sans">
          <NegativeBadge />
        </span>
      )}
    </span>
  );
}

// Active orders with the margin by the estimate against the forecast and the mini track of the sections. The block
// reads /reports/orders by itself, so its failure stays in it.
function OrdersSlot() {
  const orders = useApi<MorningOrder[]>("/reports/orders?with_priority=true", { refresh: true });
  return (
    <MorningBlock
      title={t("morning.orders.title")}
      state={orders}
      empty={(list) => !list.some(isActive)}
      emptyText={t("morning.orders.empty")}
    >
      {(list) => {
        const active = list.filter(isActive);
        return (
          <div className="flex flex-col gap-3">
            <Table
              caption={t("morning.orders.title")}
              columns={[
                { key: "order", label: t("morning.orders.order") },
                { key: "sections", label: t("morning.orders.sections") },
                { key: "margin", label: t("morning.orders.margin"), numeric: true },
              ]}
              rows={active.slice(0, ORDERS_SIZE).map((row) => ({
                order: (
                  <div className="flex flex-col items-start gap-1">
                    <span className="inline-flex flex-wrap items-baseline gap-x-2">
                      <Link to={`/orders/${row.id}`} className="text-primary underline underline-offset-2">
                        {row.number}
                      </Link>
                      <span>{row.title}</span>
                    </span>
                    {row.priority && (
                      <>
                        <StatusBadge tone={PRIORITY_TONES[row.priority.zone]} label={t(`morning.priority.${row.priority.zone}`)} />
                        <span className="text-sm">{row.priority.reason}</span>
                        {row.priority.section && (
                          <span className="text-sm text-text-secondary">
                            {t("morning.priority.calendar", { section: row.priority.section })}
                          </span>
                        )}
                      </>
                    )}
                  </div>
                ),
                sections: <SectionTrack sections={row.sections} />,
                margin: <OrderMargin row={row} />,
              }))}
            />
            {active.length > ORDERS_SIZE && (
              <Link to="/orders" className="text-sm text-primary underline underline-offset-2">
                {t("morning.orders.all")}
              </Link>
            )}
          </div>
        );
      }}
    </MorningBlock>
  );
}

function OverdueBlock({ morning }: { morning: ApiState<Morning> }) {
  return (
    <MorningBlock
      title={t("overdue.title")}
      state={morning}
      empty={({ overdue }) => overdue.length === 0}
      emptyText={t("overdue.empty")}
    >
      {({ overdue }) => (
        <Table
          caption={t("overdue.title")}
          columns={[
            { key: "invoice", label: t("overdue.invoice") },
            { key: "order", label: t("overdue.order") },
            { key: "outstanding", label: t("overdue.outstanding"), numeric: true },
            { key: "days", label: t("overdue.days"), numeric: true },
          ]}
          rows={overdue.map((item) => ({
            invoice: item.number,
            order: item.order_number,
            outstanding: rubles(item.outstanding),
            days: item.days_overdue,
          }))}
        />
      )}
    </MorningBlock>
  );
}

// The week of load starts at the shop date; until it is known the block waits, and its failure stays local.
function LoadSlot() {
  const { on, error } = useShopDate();
  return <LoadHeatmap on={on} dateError={error} />;
}

// A fresh install (install.sh --empty) has no shop: /reports/morning answers 404 not_found, and so would every block.
// One line stands in for them all: the owner gets the way to the shop form, any other role is told who sets it.
function NoShop() {
  const { me } = useAuth();
  const owner = me?.role === "owner";
  return (
    <BlockFrame title={t("nav.morning")}>
      <p role="alert" className="flex flex-wrap items-center gap-2 text-sm text-text-primary">
        <TriangleAlert aria-hidden="true" className="size-4 shrink-0 text-status-warning" />
        <span>{t(owner ? "morning.no_shop" : "morning.no_shop_ask_owner")}</span>
        {owner && (
          <Link to="/settings?tab=shop" className="text-primary underline underline-offset-2">
            {t("morning.to_shop_settings")}
          </Link>
        )}
      </p>
    </BlockFrame>
  );
}

function noShop(error: ApiError | null): boolean {
  return error !== null && error.status === 404 && error.code === "not_found";
}

// Variant B: month profit on top, five tiles in a row, the decision queue on the left; on the right the active
// orders, under them the load of the sections and the debts. Every block owns its request state, so one failure
// leaves the others standing.
export function MorningPage() {
  const morning = useApi<Morning>("/reports/morning", { refresh: true });
  const profit = useApi<MoneyProfit>("/money/profit", { refresh: true });
  // The checklist reads its own route, so it stands over the no-shop line too: that is where a fresh install needs it.
  if (noShop(morning.error)) {
    return (
      <div className="flex flex-col gap-4">
        <NoShop />
        <SetupChecklist />
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      <SetupChecklist />
      <ProfitBlock morning={morning} profit={profit} />
      <TilesBlock morning={morning} />
      <div className="grid gap-4 lg:grid-cols-2">
        <QueueBlock morning={morning} />
        <div className="flex min-w-0 flex-col gap-4">
          <OrdersSlot />
          <LoadSlot />
          <OverdueBlock morning={morning} />
        </div>
      </div>
    </div>
  );
}
