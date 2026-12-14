import { buttonVariants } from "@desops/ui-kit/components/button";
import { type ReactNode, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { type ApiState, useApi } from "../api/use-api";
import { useShopDate } from "../app/shop-date";
import { useAuth } from "../auth/auth-context";
import { isOffice } from "../auth/roles";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { StatusBadge } from "../components/status-badge";
import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import { LedgerTab } from "../ledger/ledger-tab";
import { MaterialsTab } from "../materials/materials-tab";
import { InvoicesTab } from "../money/invoices-tab";
import { EconomicsBlock, money } from "./economics-block";
import { FeedBlock } from "./feed-block";
import { OrderMetaBlock } from "./order-meta-block";
import { ORDER_TONE, type OrderStatus } from "./orders-page";
import { SectionGantt } from "./section-gantt";

export type Order = {
  id: string;
  number: string;
  legal_entity_id: string;
  counterparty_id: string;
  title: string;
  mass_t: string | null;
  price_net: string;
  vat_rate: string;
  status: OrderStatus;
  estimate_date: string;
  inquiry_id: string | null;
  inquiry_metal_mode: "shop" | "customer" | null;
  ready_by: string | null;
  responsible_user_id: string | null;
  responsible_name: string | null;
  order_type_id: string | null;
  order_type_name: string | null;
};

type Counterparty = { id: string; name: string };
type Tab = "economics" | "sections" | "materials" | "ledger" | "feed" | "invoices";

const TABS: Tab[] = ["economics", "sections", "materials", "ledger", "feed", "invoices"];

// The first tab of the card comes from ?tab= (one of TABS); anything else, or nothing, opens the economics.
function tabOf(value: string | null): Tab {
  return TABS.find((id) => id === value) ?? "economics";
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="text-sm text-text-secondary">{label}</dt>
      <dd className="text-sm text-text-primary">{children}</dd>
    </div>
  );
}

// The client name comes from /counterparties: while it loads or when it fails the field says so, never stays blank.
function ClientName({ id, state }: { id: string; state: ApiState<Counterparty[]> }) {
  if (state.error !== null) return <ErrorLine error={state.error} onRetry={state.reload} />;
  if (state.data === null) {
    return (
      <span role="status" className="text-text-secondary">
        {t("block.loading")}
      </span>
    );
  }
  return <>{state.data.find((item) => item.id === id)?.name ?? t("errors.not_found")}</>;
}

function Header({ orderId }: { orderId: string }) {
  const order = useApi<Order>(`/orders/${orderId}`);
  const counterparties = useApi<Counterparty[]>("/counterparties");
  const role = useAuth().me?.role;
  // The owner, staff and technologist can edit orders that are still open.
  const canEdit = isOffice(role) && order.data !== null && order.data.status !== "closed";
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-lg font-semibold text-text-primary">
          {order.data === null
            ? t("screen.order_card")
            : t("order.heading", { number: order.data.number, title: order.data.title })}
        </h1>
        <div className="ml-auto flex items-center gap-2">
          {canEdit && (
            <Link
              to={`/orders/${orderId}/edit`}
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              {t("order.edit")}
            </Link>
          )}
          <Link
            to={`/orders/${orderId}/route-sheet`}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            {t("order.route_sheet")}
          </Link>
        </div>
      </div>
      <Block title={t("order.summary")} state={order} empty={() => false} emptyText={t("block.empty")}>
        {(data) => (<>
          <dl className="grid grid-cols-3 gap-4">
            <Field label={t("order.client")}>
              <ClientName id={data.counterparty_id} state={counterparties} />
            </Field>
            <Field label={t("order.status")}>
              <StatusBadge tone={ORDER_TONE[data.status]} label={t(`orders.status.${data.status}`)} />
            </Field>
            <Field label={t("order.price_net")}>
              <span className="font-mono tabular-nums">{money(data.price_net)}</span>
            </Field>
          </dl>
          {data.inquiry_id != null && <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-dense">
            <Link to={`/inquiries/${encodeURIComponent(data.inquiry_id)}`} className="text-primary underline underline-offset-2">
              {t("order.from_inquiry")}
            </Link>
            {data.inquiry_metal_mode === "customer" && <span>{t("order.inquiry_customer_metal")}</span>}
          </div>}
        </>)}
      </Block>
      {order.data !== null && <OrderMetaBlock order={order.data} canEdit={isOffice(role)} />}
    </>
  );
}

// The economics waits for the shop date; if the date cannot be had, the server takes its own today.
function EconomicsSlot({ orderId }: { orderId: string }) {
  const { on, error } = useShopDate();
  if (on === null && error === null) {
    return (
      <BlockFrame title={t("economics.title")}>
        <p role="status" className="text-sm text-text-secondary">
          {t("block.loading")}
        </p>
      </BlockFrame>
    );
  }
  return <EconomicsBlock orderId={orderId} on={on} />;
}

// Variant A of the sketch: the order header on top, then the tabs; every tab block loads and fails by itself.
export function OrderCard() {
  const { orderId = "" } = useParams();
  const [params] = useSearchParams();
  const [tab, setTab] = useState<Tab>(() => tabOf(params.get("tab")));
  return (
    <div className="flex flex-col gap-4">
      <Header key={orderId} orderId={orderId} />
      <Tabs
        label={t("order.tabs_label")}
        items={TABS.map((id) => ({ id, label: t(`order.tab.${id}`) }))}
        value={tab}
        onChange={setTab}
      />
      {tab === "economics" && <EconomicsSlot orderId={orderId} />}
      {tab === "sections" && <SectionGantt orderId={orderId} />}
      {tab === "materials" && <MaterialsTab orderId={orderId} />}
      {tab === "ledger" && <LedgerTab orderId={orderId} />}
      {tab === "feed" && <FeedBlock orderId={orderId} />}
      {tab === "invoices" && <InvoicesTab orderId={orderId} />}
    </div>
  );
}
