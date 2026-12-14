import { Button } from "@desops/ui-kit/components/button";
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { useAuth } from "../auth/auth-context";
import { isOffice } from "../auth/roles";
import { ReadinessBlock } from "./readiness-block";
import { useShopDate } from "../app/shop-date";
import { Block } from "../components/block";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { StatusBadge } from "../components/status-badge";
import { Table } from "../components/table";
import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import { formatDateWithYear } from "../lib/format";
import { InquiryStatusBadge } from "./badges";
import { fork } from "./format";
import { type InquiryCreateInput, InquiryHeaderForm } from "./inquiry-header-form";
import type { InquiryHeader, InquiryRow } from "./types";

const FILTERS = ["working", "review", "closed", "all"] as const;
type Filter = (typeof FILTERS)[number];

const EMPTY_HEADER: InquiryCreateInput = {
  number: "",
  inquiry_date: "",
  client_name: "",
  title: "",
  counterparty_id: null,
  legal_entity_id: null,
  reply_due: null,
  note: null,
};

function rowGroups(rows: InquiryRow[]) {
  const working = rows.filter((row) => row.outcome === null);
  return {
    working,
    review: working.filter((row) => row.status === "review"),
    closed: rows.filter((row) => row.outcome !== null),
    all: rows,
  };
}

function rowCells(row: InquiryRow, shopDate: string | null) {
  const overdue = row.outcome === null && row.reply_due !== null && shopDate !== null && row.reply_due < shopDate;
  return {
    number: (
      <Link to={`/inquiries/${row.id}`} className="font-mono text-primary underline underline-offset-2 tabular-nums">
        {row.number}
      </Link>
    ),
    title: row.title,
    client: row.client_name,
    status: (
      <div className="flex flex-col items-start">
        <InquiryStatusBadge row={row} />
        {row.references_changed && <StatusBadge tone="warning" label={t("inquiry.list.references_changed")} />}
      </div>
    ),
    reply_due: row.reply_due === null ? t("inquiry.list.no_reply_due") : (
      <div className="flex flex-col items-start">
        <time dateTime={row.reply_due} className="font-mono tabular-nums">{formatDateWithYear(row.reply_due)}</time>
        {overdue && <StatusBadge tone="critical" label={t("inquiry.list.overdue")} />}
      </div>
    ),
    price_net: row.complete ? (
      <span className="whitespace-nowrap">{fork(row.total_min, row.total_max)}</span>
    ) : (
      <span className="font-sans"><StatusBadge tone="warning" label={t("inquiry.list.incomplete")} /></span>
    ),
  };
}

export function InquiriesPage() {
  const { me } = useAuth();
  const [filter, setFilter] = useState<Filter>("working");
  const [initial, setInitial] = useState<InquiryCreateInput | null>(null);
  const creating = useRef(false);
  const navigate = useNavigate();
  const { on: shopDate } = useShopDate();
  const inquiries = useApi<InquiryRow[]>("/inquiries");
  const groups = rowGroups(inquiries.data ?? []);

  async function create(values: InquiryCreateInput) {
    creating.current = true;
    try {
      const created = await apiFetch<InquiryHeader>("/inquiries", { method: "POST", json: values });
      navigate(`/inquiries/${created.id}`);
    } finally {
      creating.current = false;
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-lg font-semibold text-text-primary">{t("nav.inquiries")}</h1>
        <Button type="button" size="sm" className="ml-auto" onClick={() => setInitial({ ...EMPTY_HEADER, inquiry_date: shopDate ?? "" })}>
          {t("inquiry.list.new")}
        </Button>
      </div>
      {isOffice(me?.role) && <ReadinessBlock />}
      {inquiries.data !== null && (
        <Tabs
          label={t("inquiry.list.filter")}
          items={FILTERS.map((id) => ({ id, label: t("inquiry.list.count", { label: t(`inquiry.list.tab.${id}`), count: groups[id].length }) }))}
          value={filter}
          onChange={setFilter}
        />
      )}
      <Block
        title={t(`inquiry.list.tab.${filter}`)}
        state={inquiries}
        empty={() => groups[filter].length === 0}
        emptyText={t(inquiries.data?.length === 0 ? "inquiry.list.empty" : "inquiry.list.empty_filter")}
      >
        {() => (
          <Table
            caption={t("nav.inquiries")}
            minWidth="min-w-[40rem]"
            columns={[
              { key: "number", label: t("inquiry.list.number") },
              { key: "title", label: t("inquiry.header.title") },
              { key: "client", label: t("inquiry.header.client_name") },
              { key: "status", label: t("inquiry.list.status") },
              { key: "reply_due", label: t("inquiry.header.reply_due") },
              { key: "price_net", label: t("inquiry.list.price_net"), numeric: true },
            ]}
            rows={groups[filter].map((row) => rowCells(row, shopDate))}
          />
        )}
      </Block>
      <Dialog open={initial !== null} onOpenChange={(open) => { if (!open && !creating.current) setInitial(null); }}>
        {initial !== null && (
          <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
            <DialogHeader>
              <DialogTitle>{t("inquiry.list.new")}</DialogTitle>
              <DialogDescription className="sr-only">{t("inquiry.header.description")}</DialogDescription>
            </DialogHeader>
            <InquiryHeaderForm initial={initial} onSubmit={create} submitLabel={t("inquiry.header.create")} />
          </DialogContent>
        )}
      </Dialog>
    </div>
  );
}
