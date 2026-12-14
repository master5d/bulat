import { Button } from "@desops/ui-kit/components/button";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { type ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { asApiError } from "../components/field-error";
import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { CostLinesEditor } from "./cost-lines-editor";
import { EstimateImport } from "./estimate-import";
import type { Order } from "./order-card";
import { ORDER_TONE, type OrderStatus } from "./orders-page";
import { PaymentStagesEditor } from "./payment-stages-editor";
import { SectionsEditor } from "./sections-editor";

// The moves the server allows: draft → active → closed; a closed order moves nowhere.
const NEXT: Record<OrderStatus, OrderStatus | null> = { draft: "active", active: "closed", closed: null };

// The status of the order and the button of its next move. Neither move can be undone (an order in work does not go
// back to a draft, a closed order moves nowhere), so both ask first: without the confirmation in the dialog no POST
// leaves. A refusal of the server stays in the dialog, in words by code.
function StatusActions({ order, onChanged }: { order: Order; onChanged: () => void }) {
  // The move that waits for its confirmation, if any.
  const [asking, setAsking] = useState<OrderStatus | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const next = NEXT[order.status];

  function ask(status: OrderStatus) {
    setError(null);
    setAsking(status);
  }

  async function move(status: OrderStatus) {
    if (sending) return;
    setSending(true);
    setError(null);
    try {
      await apiFetch(`/orders/${order.id}/status`, { method: "POST", json: { status } });
      setAsking(null);
      onChanged();
    } catch (caught) {
      setError(asApiError(caught));
    } finally {
      setSending(false);
    }
  }

  const activating = asking === "active";
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge tone={ORDER_TONE[order.status]} label={t(`orders.status.${order.status}`)} />
        {next === "active" && (
          <Button type="button" size="sm" disabled={sending} onClick={() => ask("active")}>
            {t("order_status.to_active")}
          </Button>
        )}
        {next === "closed" && (
          <Button type="button" size="sm" variant="outline" disabled={sending} onClick={() => ask("closed")}>
            {t("order_status.to_closed")}
          </Button>
        )}
      </div>
      {next === null && <p className="text-sm text-text-secondary">{t("order_status.closed_note")}</p>}
      {asking !== null && (
        <ConfirmDialog
          open
          title={t(activating ? "order_status.activate_title" : "order_status.confirm_title", { number: order.number })}
          text={t(activating ? "order_status.activate_text" : "order_status.confirm_text")}
          confirm={t(activating ? "order_status.activate_confirm" : "order_status.confirm")}
          keep={t("order_status.cancel")}
          sending={sending}
          error={error}
          onConfirm={() => void move(asking)}
          onClose={() => setAsking(null)}
        />
      )}
    </div>
  );
}

// /orders/:orderId/edit: the status, the estimate import and three editors, each reading its own GET and sending its
// array back by PUT. The server stays the judge: a closed order is refused by it (order_closed above the form).
export function OrderEdit() {
  const { orderId = "" } = useParams();
  const order = useApi<Order>(`/orders/${orderId}`);
  // The import replaces the plan and the cost lines: their editors start again from a new read.
  const [imports, setImports] = useState(0);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-lg font-semibold text-text-primary">
          {order.data === null
            ? t("screen.order_edit")
            : t("order_edit.heading", { number: order.data.number, title: order.data.title })}
        </h1>
        <Link to={`/orders/${orderId}`} className="ml-auto text-sm text-primary underline underline-offset-2">
          {t("order_edit.back")}
        </Link>
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Block title={t("order_status.title")} state={order} empty={() => false} emptyText={t("block.empty")}>
          {(data) => <StatusActions order={data} onChanged={order.reload} />}
        </Block>
        <EstimateImport orderId={orderId} onImported={() => setImports((count) => count + 1)} />
      </div>
      <SectionsEditor key={`sections-${imports}`} orderId={orderId} />
      <CostLinesEditor key={`cost-lines-${imports}`} orderId={orderId} />
      <PaymentStagesEditor orderId={orderId} />
    </div>
  );
}
