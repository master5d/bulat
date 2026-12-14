import { Button } from "@desops/ui-kit/components/button";
import { TriangleAlert } from "lucide-react";
import { type FormEvent, type MouseEvent, useId, useRef, useState } from "react";
import { Link } from "react-router";

import { apiFetch, type ApiError } from "../api/client";
import { ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError, type Failure, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextArea } from "../components/text-area";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";
import { CounterpartyAddressForm } from "./counterparty-address-form";
import { type Offer, offerPath } from "./offers-api";

type Action = "issue" | "send" | "accept" | "decline";
type Request = { action: "issue"; json?: undefined }
  | { action: "send"; json: { note?: string } }
  | { action: "accept"; json: { number: string } }
  | { action: "decline"; json: { reason: string } };

function missingText(code: string): string {
  const key = `offer.missing.${code}`;
  if (hasKey(key)) return t(key);
  for (const prefix of ["legal", "counterparty"] as const) {
    if (!code.startsWith(`${prefix}.`)) continue;
    const field = code.slice(prefix.length + 1);
    const fieldKey = `offer.missing.field.${field}`;
    return t(`offer.missing.${prefix}`, { field: hasKey(fieldKey) ? t(fieldKey) : field });
  }
  return t("offer.missing.unknown", { code });
}

function warningText(code: string): string {
  const key = `offer.warning.${code}`;
  return hasKey(key) ? t(key) : t("offer.warning.unknown", { code });
}

function existingOrder(error: ApiError | null): string | null {
  if (error?.code !== "offer_already_accepted" || error.detail === null || typeof error.detail !== "object") return null;
  const id = (error.detail as { order_id?: unknown }).order_id;
  return typeof id === "string" && id !== "" ? id : null;
}

function OrderLink({ id }: { id: string }) {
  return <Link className="break-words text-sm text-primary underline" to={`/orders/${encodeURIComponent(id)}`}>
    {t("offer.action.open_order")}
  </Link>;
}

// React state may not commit before the second event; also ignore the second click of a fast double-click.
function stopRepeatedClick(event: MouseEvent<HTMLElement>) {
  if (event.detail > 1 && event.target instanceof Element && event.target.closest("button") !== null) {
    event.preventDefault();
    event.stopPropagation();
  }
}

function ActionDialog({ action, busy, error, onClose, onSend }: {
  action: Exclude<Action, "issue">;
  busy: boolean;
  error: ApiError | null;
  onClose: () => void;
  onSend: (request: Request) => void;
}) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [value, setValue] = useState("");
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);
  const field = action === "accept" ? "number" : action === "decline" ? "reason" : "note";
  const orderId = existingOrder(error);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const text = value.trim();
    if (action !== "send" && text === "") {
      setFailure({ fields: { [field]: t("field.missing") }, form: null });
      return;
    }
    setFailure(NO_FAILURE);
    if (action === "accept") onSend({ action, json: { number: text } });
    else if (action === "decline") onSend({ action, json: { reason: text } });
    else onSend({ action, json: text === "" ? {} : { note: text } });
  }

  return <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
    <DialogContent aria-describedby={undefined} onClickCapture={stopRepeatedClick}>
      <DialogHeader><DialogTitle>{t(`offer.action.${action}`)}</DialogTitle></DialogHeader>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        {error !== null && <ErrorLine error={error} />}
        {orderId !== null && <OrderLink id={orderId} />}
        <FormField id={id} label={t(`offer.action.${field}`)} error={failure.fields[field]}
          hint={action === "accept" ? t("offer.action.accept_hint") : undefined}>
          {(aria) => action === "accept" ? <TextInput {...aria} required disabled={busy} value={value}
            onChange={(event) => setValue(event.target.value)} /> :
            <TextArea {...aria} required={action === "decline"} disabled={busy} value={value}
              onChange={(event) => setValue(event.target.value)} />}
        </FormField>
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={onClose}>{t("inquiry.edit.cancel")}</Button>
          <Button type="submit" size="sm" disabled={busy}>{t(busy ? "common.sending" : `offer.action.${action}`)}</Button>
        </div>
      </form>
    </DialogContent>
  </Dialog>;
}

function documentFilename(header: string | null, fallback: string): string {
  const encoded = header?.match(/filename\*\s*=\s*UTF-8''([^;]+)/i)?.[1];
  if (encoded !== undefined) {
    try { return decodeURIComponent(encoded.trim()); } catch { /* Try the plain filename next. */ }
  }
  return header?.match(/filename\s*=\s*(?:"([^"]+)"|([^;]+))/i)?.slice(1).find(Boolean)?.trim() || fallback;
}

async function download(offer: Offer, kind: "client" | "internal", format: "pdf" | "xlsx") {
  let filename = `offer-${offer.number}-v${offer.version}.${format}`;
  const blob = await apiFetch<Blob>(`${offerPath(offer.id)}/document?kind=${kind}&format=${format}`, {
    method: "GET", responseType: "blob",
    onResponse: (response) => { filename = documentFilename(response.headers.get("Content-Disposition"), filename); },
  });
  const link = document.createElement("a");
  const url = URL.createObjectURL(blob);
  link.href = url;
  link.download = filename;
  try {
    document.body.append(link);
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export function OfferActions({ offer, issueBlocked = false, staleReasonId, onChanged, onStale, onRequisitesSaved }: {
  offer: Offer;
  issueBlocked?: boolean;
  staleReasonId?: string;
  onChanged: (action: Action) => void;
  onStale?: (error: ApiError) => void;
  onRequisitesSaved?: () => void;
}) {
  const reasonId = useId();
  const expiryId = useId();
  const inFlight = useRef(false);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<Action | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [createdOrder, setCreatedOrder] = useState<string | null>(null);
  const active = offer.status === "issued" || offer.status === "sent";
  const canDownload = active || offer.status === "accepted" || offer.status === "declined";
  const orderId = createdOrder ?? offer.order_id;
  const missing = offer.missing.length > 0;
  const warnings = offer.warnings ?? [];
  const issueDisabled = issueBlocked || missing || staleReasonId !== undefined;
  const issueDescription = [issueBlocked || missing ? reasonId : undefined, staleReasonId].filter(Boolean).join(" ");

  async function run(action: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try { await action(); }
    catch (caught) {
      const failed = asApiError(caught);
      if (failed.code === "offer_stale" && dialog === "issue" && onStale !== undefined) {
        setDialog(null);
        onStale(failed);
      } else setError(failed);
    }
    finally { inFlight.current = false; setBusy(false); }
  }

  function send(request: Request) {
    if (request.action === "issue" && issueDisabled) return;
    if (offer.expired && (request.action === "send" || request.action === "accept")) return;
    void run(async () => {
      const result = await apiFetch<Offer | { offer: Offer; order_id: string }>(`${offerPath(offer.id)}/${request.action}`, {
        method: "POST", json: request.json,
      });
      if (request.action === "accept" && "offer" in result) setCreatedOrder(result.order_id);
      setDialog(null);
      onChanged(request.action);
    });
  }

  function open(action: Action) {
    if (inFlight.current) return;
    setError(null);
    setDialog(action);
  }

  function close() {
    if (inFlight.current) return;
    setError(null);
    setDialog(null);
  }

  return <div className="min-w-0 space-y-2" onClickCapture={stopRepeatedClick}>
    <div className="flex flex-wrap gap-2">
      {offer.status === "draft" && <Button type="button" size="sm" disabled={busy || issueDisabled}
        aria-describedby={issueDescription || undefined} onClick={() => open("issue")}>
        {t("offer.action.issue")}
      </Button>}
      {canDownload && <>
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void run(() => download(offer, "client", "pdf"))}>
          {t("offer.action.download_client_pdf")}
        </Button>
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void run(() => download(offer, "internal", "pdf"))}>
          {t("offer.action.download_internal_pdf")}
        </Button>
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void run(() => download(offer, "internal", "xlsx"))}>
          {t("offer.action.download_xlsx")}
        </Button>
      </>}
      {active && <>
        {offer.status === "issued" && <Button type="button" size="sm" variant="outline" disabled={busy || offer.expired}
          aria-describedby={offer.expired ? expiryId : undefined} onClick={() => open("send")}>
          {t("offer.action.send")}
        </Button>}
        <Button type="button" size="sm" disabled={busy || offer.expired}
          aria-describedby={offer.expired ? expiryId : undefined} onClick={() => open("accept")}>{t("offer.action.accept")}</Button>
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => open("decline")}>{t("offer.action.decline")}</Button>
      </>}
    </div>
    {offer.status === "draft" && (issueBlocked || missing) && <div id={reasonId} className="space-y-1 break-words text-dense text-text-secondary">
      {issueBlocked && <p>{t("offer.action.save_before_issue")}</p>}
      {missing && <ul>{offer.missing.map((code) => <li key={code}>{missingText(code)}</li>)}</ul>}
    </div>}
    {offer.status === "draft" && warnings.length > 0 &&
      <ul aria-label={t("offer.warning.title")} className="space-y-1 break-words text-dense text-text-primary">
        {warnings.map((code) => <li key={code} className="flex items-start gap-2">
          <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-status-warning" />
          <span>{warningText(code)}</span>
        </li>)}
      </ul>}
    {offer.status === "draft" && offer.missing.includes("counterparty.address") && offer.counterparty_id &&
      <CounterpartyAddressForm key={offer.counterparty_id} counterpartyId={offer.counterparty_id}
        onSaved={() => onRequisitesSaved?.()} />}
    {active && offer.expired && <p id={expiryId} className="text-dense text-text-secondary">
      {t("offer.action.expired")}
    </p>}
    {dialog === null && error !== null && <ErrorLine error={error} />}
    {orderId !== null && <OrderLink id={orderId} />}
    {dialog === "issue" && <ConfirmDialog open title={t("offer.action.issue")} text={t("offer.action.issue_text")}
      confirm={t("offer.action.issue")} keep={t("inquiry.edit.cancel")} sending={busy} error={error}
      onConfirm={() => send({ action: "issue" })} onClose={close} />}
    {dialog !== null && dialog !== "issue" && <ActionDialog key={dialog} action={dialog} busy={busy} error={error}
      onClose={close} onSend={send} />}
  </div>;
}
