import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";
import { Link } from "react-router";

import { type ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError, type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { Table, type TableColumn, type TableRow } from "../components/table";
import { TextArea } from "../components/text-area";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";
import { formatDate, parseKopecks } from "../lib/format";
import { money } from "../orders/economics-block";
import type { Order } from "../orders/order-card";

export type ElbaBillInfo = {
  status: string;
  paid: string | null;
  number: string | null;
  synced_at: string | null;
};

// A row of GET /invoices: the invoice columns plus paid, outstanding, payment_state and the day of the last reminder.
// Money stays strings ("450000.00").
export type Invoice = {
  id: string;
  legal_entity_id: string;
  counterparty_id: string;
  order_id: string;
  payment_stage_id: string | null;
  number: string;
  issued_on: string;
  due_date: string | null;
  amount: string;
  vat_amount: string;
  status: "draft" | "issued" | "cancelled";
  created_at: string;
  paid: string;
  outstanding: string;
  payment_state: string;
  last_reminder_on: string | null;
  elba?: ElbaBillInfo | null;
};

// Payment of an issued invoice: money still expected is a risk, paid is good, an overpayment needs a look.
const PAYMENT_TONE: Record<string, StatusTone> = {
  unpaid: "warning",
  partial: "warning",
  paid: "good",
  overpaid: "serious",
};

// The steps the server takes for an invoice (services/invoices.py, services/outbox.py): issue a draft; remind about an
// issued one with something left to pay; cancel a draft or an issued one that has no payments yet.
function canIssue(invoice: Invoice): boolean {
  return invoice.status === "draft";
}

function canRemind(invoice: Invoice): boolean {
  return invoice.status === "issued" && parseKopecks(invoice.outstanding) > 0n;
}

function canCancel(invoice: Invoice): boolean {
  return invoice.status !== "cancelled" && parseKopecks(invoice.paid) === 0n;
}

const ELBA_TONE: Record<string, StatusTone> = {
  notPaid: "warning",
  partiallyPaid: "warning",
  paid: "good",
  overdue: "serious",
  rejected: "critical",
};

function canExport(invoice: Invoice): boolean {
  return invoice.status === "issued" && !invoice.elba;
}

function canAct(invoice: Invoice): boolean {
  return invoice.status === "issued" && Boolean(invoice.elba);
}

function canUpd(invoice: Invoice): boolean {
  return invoice.status === "issued" && Boolean(invoice.elba);
}

function ElbaStatus({ invoice }: { invoice: Invoice }) {
  if (!invoice.elba) {
    return <StatusBadge tone="neutral" label={t("money.elba.not_exported")} />;
  }
  const key = `money.elba.status.${invoice.elba.status}`;
  const label = hasKey(key) ? t(key) : t("money.elba.status_unknown", { status: invoice.elba.status });
  const tone = ELBA_TONE[invoice.elba.status] ?? "neutral";
  const hasPaid = invoice.elba.paid !== null && parseKopecks(invoice.elba.paid) > 0n;

  return (
    <div className="flex flex-col gap-1 items-start">
      <StatusBadge tone={tone} label={label} />
      {hasPaid && (
        <span className="text-dense text-text-secondary whitespace-nowrap">
          {t("money.elba.paid_amount", { amount: money(invoice.elba.paid!) })}
        </span>
      )}
    </div>
  );
}

function InvoiceStatus({ invoice }: { invoice: Invoice }) {
  if (invoice.status !== "issued") {
    return <StatusBadge tone="neutral" label={t(`money.invoice_status.${invoice.status}`)} />;
  }
  const key = `money.payment_state.${invoice.payment_state}`;
  const label = hasKey(key) ? t(key) : t("money.payment_state_unknown", { state: invoice.payment_state });
  return <StatusBadge tone={PAYMENT_TONE[invoice.payment_state] ?? "neutral"} label={label} />;
}

function OrderLink({ orderId, orders }: { orderId: string; orders: Order[] | null }) {
  const order = orders?.find((item) => item.id === orderId);
  return (
    <Link to={`/orders/${orderId}?tab=invoices`} className="text-primary underline underline-offset-2">
      {order?.number ?? t("money.invoices.order_unknown")}
    </Link>
  );
}

function Day({ value, missing }: { value: string | null; missing: string }) {
  if (value === null) return <span className="text-text-secondary">{missing}</span>;
  return <span className="whitespace-nowrap tabular-nums">{formatDate(value)}</span>;
}

const SUBJECT_MAX = 255;
const BODY_MAX = 4000;
// The fields of ReminderInput the form shows; a 422 at any other place goes above the form.
const REMINDER_FIELDS = new Set(["subject", "body"]);

type ReminderProps = { invoice: Invoice; onClose: () => void; onQueued: () => void };

// A payment reminder is put into the outbox as written: the dialog fills in a subject and a text with the number, the
// day and the amount left, the user edits them, the server queues them. Nothing is delivered from the cockpit.
function ReminderDialog({ invoice, onClose, onQueued }: ReminderProps) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [subject, setSubject] = useState(() => t("money.reminder.subject_default", { number: invoice.number }));
  const [body, setBody] = useState(() =>
    t("money.reminder.body_default", {
      number: invoice.number,
      date: formatDate(invoice.issued_on),
      amount: money(invoice.outstanding),
    }),
  );
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);
  const blank = subject.trim() === "" || body.trim() === "";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending || blank) return;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(`/invoices/${invoice.id}/reminders`, { method: "POST", json: { subject, body } });
      onQueued();
    } catch (caught) {
      setFailure(failureOf(caught, (path) => REMINDER_FIELDS.has(path)));
      setSending(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => (open || sending ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("money.reminder.title", { number: invoice.number })}</DialogTitle>
          <DialogDescription>{t("money.reminder.text")}</DialogDescription>
        </DialogHeader>
        <form ref={formRef} noValidate onSubmit={submit} className="flex flex-col gap-3">
          {failure.form !== null && <ErrorLine error={failure.form} />}
          <FormField id={`${id}-subject`} label={t("money.reminder.subject")} error={failure.fields.subject}>
            {(aria) => (
              <TextInput
                {...aria}
                required
                maxLength={SUBJECT_MAX}
                value={subject}
                onChange={(event) => setSubject(event.target.value)}
              />
            )}
          </FormField>
          <FormField id={`${id}-body`} label={t("money.reminder.body")} error={failure.fields.body}>
            {(aria) => (
              <TextArea
                {...aria}
                required
                rows={6}
                maxLength={BODY_MAX}
                value={body}
                onChange={(event) => setBody(event.target.value)}
              />
            )}
          </FormField>
          <div className="flex justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={onClose}>
              {t("money.reminder.cancel")}
            </Button>
            <Button type="submit" size="sm" disabled={sending || blank}>
              {sending ? t("common.sending") : t("money.reminder.send")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// Client invoices: on the money screen all of them, on the order card those of the order (?order_id=). Issue for a
// draft, a reminder for an issued invoice with something left to pay, cancel after a confirmation.
export function InvoicesTab({ orderId }: { orderId?: string }) {
  const integrations = useApi<{ elba: boolean }>("/integrations");
  const elbaEnabled = integrations.data?.elba === true;
  const invoices = useApi<Invoice[]>(
    orderId === undefined ? "/invoices" : `/invoices?order_id=${encodeURIComponent(orderId)}`,
  );
  // The order column is for the list of all invoices; the order card is the order itself.
  const orders = useApi<Order[]>(orderId === undefined ? "/orders" : null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reminding, setReminding] = useState<Invoice | null>(null);
  const [cancelling, setCancelling] = useState<Invoice | null>(null);
  const [cancelError, setCancelError] = useState<ApiError | null>(null);

  async function issue(invoice: Invoice) {
    if (busy) return;
    setBusy(true);
    setFailure(null);
    setNotice(null);
    try {
      await apiFetch(`/invoices/${invoice.id}/issue`, { method: "POST" });
      invoices.reload();
    } catch (caught) {
      setFailure(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  async function cancel(invoice: Invoice) {
    if (busy) return;
    setBusy(true);
    setCancelError(null);
    try {
      await apiFetch(`/invoices/${invoice.id}/cancel`, { method: "POST" });
      setCancelling(null);
      invoices.reload();
    } catch (caught) {
      setCancelError(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  async function exportInvoice(invoice: Invoice) {
    if (busy) return;
    setBusy(true);
    setFailure(null);
    setNotice(null);
    try {
      await apiFetch(`/invoices/${invoice.id}/export`, { method: "POST" });
      invoices.reload();
    } catch (caught) {
      setFailure(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  async function createAct(invoice: Invoice) {
    if (busy) return;
    setBusy(true);
    setFailure(null);
    setNotice(null);
    try {
      await apiFetch(`/invoices/${invoice.id}/act`, { method: "POST" });
      invoices.reload();
    } catch (caught) {
      setFailure(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  async function createUpd(invoice: Invoice) {
    if (busy) return;
    setBusy(true);
    setFailure(null);
    setNotice(null);
    try {
      await apiFetch(`/invoices/${invoice.id}/upd`, { method: "POST" });
      invoices.reload();
    } catch (caught) {
      setFailure(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  function startReminder(invoice: Invoice) {
    setFailure(null);
    setNotice(null);
    setReminding(invoice);
  }

  function startCancel(invoice: Invoice) {
    setFailure(null);
    setNotice(null);
    setCancelError(null);
    setCancelling(invoice);
  }

  const columns: TableColumn[] = [
    { key: "number", label: t("money.invoices.number") },
    ...(orderId === undefined ? [{ key: "order", label: t("money.invoices.order") }] : []),
    { key: "issued_on", label: t("money.invoices.issued_on") },
    { key: "due_date", label: t("money.invoices.due_date") },
    { key: "amount", label: t("money.invoices.amount"), numeric: true },
    { key: "paid", label: t("money.invoices.paid"), numeric: true },
    { key: "outstanding", label: t("money.invoices.outstanding"), numeric: true },
    { key: "status", label: t("money.invoices.status") },
    { key: "reminded", label: t("money.invoices.reminded") },
    ...(elbaEnabled ? [{ key: "elba", label: t("money.invoices.elba") }] : []),
    { key: "actions", label: t("money.invoices.actions") },
  ];

  function rowOf(invoice: Invoice): TableRow {
    const named = { number: invoice.number };
    return {
      number: <span className="font-mono tabular-nums">{invoice.number}</span>,
      order: <OrderLink orderId={invoice.order_id} orders={orders.data} />,
      issued_on: <Day value={invoice.issued_on} missing="" />,
      due_date: <Day value={invoice.due_date} missing={t("money.invoices.no_due")} />,
      amount: money(invoice.amount),
      paid: money(invoice.paid),
      outstanding: money(invoice.outstanding),
      status: <InvoiceStatus invoice={invoice} />,
      reminded: <Day value={invoice.last_reminder_on} missing={t("money.invoices.never_reminded")} />,
      ...(elbaEnabled ? { elba: <ElbaStatus invoice={invoice} /> } : {}),
      actions: (
        <div className="flex flex-wrap gap-2">
          {canIssue(invoice) && (
            <Button
              type="button"
              size="sm"
              disabled={busy}
              aria-label={t("money.invoices.issue_for", named)}
              onClick={() => void issue(invoice)}
            >
              {t("money.invoices.issue")}
            </Button>
          )}
          {canRemind(invoice) && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              aria-label={t("money.invoices.remind_for", named)}
              onClick={() => startReminder(invoice)}
            >
              {t("money.invoices.remind")}
            </Button>
          )}
          {canCancel(invoice) && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={busy}
              aria-label={t("money.invoices.cancel_for", named)}
              onClick={() => startCancel(invoice)}
            >
              {t("money.invoices.cancel")}
            </Button>
          )}
          {elbaEnabled && canExport(invoice) && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              aria-label={t("money.invoices.export_for", named)}
              onClick={() => void exportInvoice(invoice)}
            >
              {t("money.invoices.export")}
            </Button>
          )}
          {elbaEnabled && canAct(invoice) && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              aria-label={t("money.invoices.act_for", named)}
              onClick={() => void createAct(invoice)}
            >
              {t("money.invoices.act")}
            </Button>
          )}
          {elbaEnabled && canUpd(invoice) && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              aria-label={t("money.invoices.upd_for", named)}
              onClick={() => void createUpd(invoice)}
            >
              {t("money.invoices.upd")}
            </Button>
          )}
        </div>
      ),
    };
  }

  return (
    <div className="flex flex-col gap-4">
      {failure !== null && <ErrorLine error={failure} />}
      {notice !== null && (
        <div role="status">
          <StatusBadge tone="good" label={notice} />
        </div>
      )}
      <Block
        title={t("money.invoices.title")}
        state={invoices}
        empty={(data) => data.length === 0}
        emptyText={t("money.invoices.empty")}
      >
        {(data) => <Table caption={t("money.invoices.title")} columns={columns} rows={data.map(rowOf)} />}
      </Block>
      {reminding !== null && (
        <ReminderDialog
          invoice={reminding}
          onClose={() => setReminding(null)}
          onQueued={() => {
            setReminding(null);
            setNotice(t("money.reminder.queued", { number: reminding.number }));
            invoices.reload();
          }}
        />
      )}
      {cancelling !== null && (
        <ConfirmDialog
          open
          danger
          title={t("money.cancel.title", { number: cancelling.number })}
          text={t("money.cancel.text")}
          confirm={t("money.cancel.confirm")}
          keep={t("money.cancel.keep")}
          sending={busy}
          error={cancelError}
          onConfirm={() => void cancel(cancelling)}
          onClose={() => setCancelling(null)}
        />
      )}
    </div>
  );
}
