import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { type ApiState, useApi } from "../api/use-api";
import { ErrorLine } from "../components/block";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { type Failure, failureOf, NO_FAILURE, rowPaths, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { t } from "../i18n/t";
import { formatDate, formatRub, parseKopecks } from "../lib/format";
import { money } from "../orders/economics-block";
import type { Order } from "../orders/order-card";
import { allowsInvoice, allowsOrder, categoryLabel, MONEY_CATEGORIES, type MoneyCategory } from "./categories";
import type { Invoice } from "./invoices-tab";

// A line of the allocation of an operation (money_allocations).
export type Allocation = {
  id: string;
  operation_id: string;
  amount: string;
  category: string;
  order_id: string | null;
  invoice_id: string | null;
  method: string;
  rule: string | null;
};

// A row of GET /operations: the amount is always positive, the direction carries the sign.
export type Operation = {
  id: string;
  account_id: string;
  statement_id: string;
  external_id: string | null;
  day: string;
  direction: "in" | "out";
  amount: string;
  vat_amount: string | null;
  counterparty_name: string | null;
  counterparty_tax_id: string | null;
  counterparty_account: string | null;
  purpose: string | null;
  created_at: string;
  status: "allocated" | "unallocated";
  allocations: Allocation[];
};

// The sign is text, not only color: "−15 000,00 ₽" for money out, "+450 000,00 ₽" for money in.
export function signedAmount(operation: Pick<Operation, "direction" | "amount">): string {
  const kopecks = parseKopecks(operation.amount);
  return operation.direction === "out"
    ? formatRub(-kopecks, { kopecks: true })
    : `+${formatRub(kopecks, { kopecks: true })}`;
}

// The words that name one operation in buttons and dialog titles: its day and its signed amount.
export function operationParams(operation: Operation): { day: string; amount: string } {
  return { day: formatDate(operation.day), amount: signedAmount(operation) };
}

type Draft = { category: MoneyCategory | ""; order_id: string; invoice_id: string };

const EMPTY: Draft = { category: "", order_id: "", invoice_id: "" };
// The places of the one line the form shows; a 422 at any other place goes above the form.
const SHOWN = rowPaths(1, ["category", "order_id", "invoice_id"]);

function categoryOf(value: string): MoneyCategory | "" {
  return MONEY_CATEGORIES.find((category) => category === value) ?? "";
}

// The PUT body: one line on the whole amount of the operation, the amount exactly as /operations gave it (no
// arithmetic on the client). order_id and invoice_id go only when chosen: the route refuses unknown fields.
function bodyOf(operation: Operation, draft: Draft) {
  const line: { amount: string; category: string; order_id?: string; invoice_id?: string } = {
    amount: operation.amount,
    category: draft.category,
  };
  if (draft.order_id !== "") line.order_id = draft.order_id;
  if (draft.invoice_id !== "") line.invoice_id = draft.invoice_id;
  return [line];
}

// The invoices a client receipt can pay: issued and with something left to pay (the server refuses a draft or a
// cancelled one with invoice_not_payable), of the chosen order when there is one.
function payable(invoices: Invoice[], orderId: string): Invoice[] {
  return invoices.filter(
    (invoice) =>
      invoice.status === "issued" &&
      parseKopecks(invoice.outstanding) > 0n &&
      (orderId === "" || invoice.order_id === orderId),
  );
}

function Loading() {
  return (
    <p role="status" className="text-sm text-text-secondary">
      {t("block.loading")}
    </p>
  );
}

type FieldProps = { id: string; value: string; error: string | undefined; onChange: (value: string) => void };

function OrderField({ orders, ...field }: FieldProps & { orders: ApiState<Order[]> }) {
  const list = orders.data;
  if (orders.error !== null) return <ErrorLine error={orders.error} onRetry={orders.reload} />;
  if (list === null) return <Loading />;
  return (
    <FormField id={field.id} label={t("money.allocate.order")} error={field.error}>
      {(aria) => (
        <Select {...aria} value={field.value} onChange={(event) => field.onChange(event.target.value)}>
          <option value="">{t("money.allocate.no_order")}</option>
          {list.map((order) => (
            <option key={order.id} value={order.id}>
              {t("order.heading", { number: order.number, title: order.title })}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  );
}

function InvoiceField({ invoices, ...field }: FieldProps & { invoices: Invoice[] }) {
  return (
    <FormField
      id={field.id}
      label={t("money.allocate.invoice")}
      hint={invoices.length === 0 ? t("money.allocate.no_open_invoices") : t("money.allocate.invoice_hint")}
      error={field.error}
    >
      {(aria) => (
        <Select {...aria} value={field.value} onChange={(event) => field.onChange(event.target.value)}>
          <option value="">{t("money.allocate.no_invoice")}</option>
          {invoices.map((invoice) => (
            <option key={invoice.id} value={invoice.id}>
              {t("money.allocate.invoice_option", {
                number: invoice.number,
                date: formatDate(invoice.issued_on),
                outstanding: money(invoice.outstanding),
              })}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  );
}

type AllocateProps = { operation: Operation; orders: ApiState<Order[]>; onClose: () => void; onDone: () => void };

// Manual allocation of one operation by one line on its whole amount (splitting is in BACKLOG): a category, an order
// for the five order categories, and for a client receipt also an invoice. The server stays the judge: its 422 lands
// at the field or above the form in words by code.
export function AllocateDialog({ operation, orders, onClose, onDone }: AllocateProps) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);
  const invoices = useApi<Invoice[]>(allowsInvoice(draft.category) ? "/invoices" : null);
  const all = invoices.data ?? [];

  function setCategory(value: string) {
    const category = categoryOf(value);
    setDraft((previous) => ({
      category,
      order_id: allowsOrder(category) ? previous.order_id : "",
      invoice_id: allowsInvoice(category) ? previous.invoice_id : "",
    }));
  }

  // Another order drops an invoice of a different order (the server would refuse the pair: invoice_order_mismatch).
  function setOrder(orderId: string) {
    setDraft((previous) => {
      const invoice = all.find((item) => item.id === previous.invoice_id);
      return { ...previous, order_id: orderId, invoice_id: invoice?.order_id === orderId ? previous.invoice_id : "" };
    });
  }

  // An invoice brings its own order along.
  function setInvoice(invoiceId: string) {
    const invoice = all.find((item) => item.id === invoiceId);
    setDraft((previous) => ({ ...previous, invoice_id: invoiceId, order_id: invoice?.order_id ?? previous.order_id }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending || draft.category === "") return;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(`/operations/${operation.id}/allocation`, { method: "PUT", json: bodyOf(operation, draft) });
      onDone();
    } catch (caught) {
      setFailure(failureOf(caught, SHOWN));
      setSending(false);
    }
  }

  const params = operationParams(operation);
  return (
    <Dialog open onOpenChange={(open) => (open || sending ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("money.allocate.title", params)}</DialogTitle>
          <DialogDescription>{t("money.allocate.text")}</DialogDescription>
        </DialogHeader>
        <form ref={formRef} noValidate onSubmit={submit} className="flex flex-col gap-3">
          {failure.form !== null && <ErrorLine error={failure.form} />}
          <FormField id={`${id}-category`} label={t("money.allocate.category")} error={failure.fields["0.category"]}>
            {(aria) => (
              <Select {...aria} required value={draft.category} onChange={(event) => setCategory(event.target.value)}>
                <option value="">{t("money.allocate.choose")}</option>
                {MONEY_CATEGORIES.map((category) => (
                  <option key={category} value={category}>
                    {categoryLabel(category)}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
          {allowsOrder(draft.category) && (
            <OrderField
              id={`${id}-order`}
              orders={orders}
              value={draft.order_id}
              error={failure.fields["0.order_id"]}
              onChange={setOrder}
            />
          )}
          {allowsInvoice(draft.category) &&
            (invoices.error !== null ? (
              <ErrorLine error={invoices.error} onRetry={invoices.reload} />
            ) : invoices.data === null ? (
              <Loading />
            ) : (
              <InvoiceField
                id={`${id}-invoice`}
                invoices={payable(invoices.data, draft.order_id)}
                value={draft.invoice_id}
                error={failure.fields["0.invoice_id"]}
                onChange={setInvoice}
              />
            ))}
          <div className="flex justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={onClose}>
              {t("money.allocate.cancel")}
            </Button>
            <Button type="submit" size="sm" disabled={sending || draft.category === ""}>
              {sending ? t("money.allocate.sending") : t("money.allocate.submit")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
