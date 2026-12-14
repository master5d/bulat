import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { apiFetch, type ApiError } from "../api/client";
import { type Me, useAuth } from "../auth/auth-context";
import { isOffice, isReviewer } from "../auth/roles";
import { ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError, type Failure, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextArea } from "../components/text-area";
import { t } from "../i18n/t";
import { actorLogin } from "./format";
import { OrderDialog } from "./order-dialog";
import type { InquiryCard, InquiryOutcome } from "./types";

const DECLINES = ["client_declined", "shop_declined"] as const;
type Decline = Exclude<InquiryOutcome, "order">;
type Decision = "return" | "close";
type ActionDialog = Decision | "reopen" | "recalculate";
type ReviewRequest =
  | { action: "submit" | "reopen"; json?: undefined }
  | { action: "confirm"; json: { fingerprint: string } }
  | { action: "return"; json: { note: string } }
  | { action: "close"; json: { outcome: Decline; reason: string } };

function DecisionDialog({ kind, busy, error, onClose, onSend }: {
  kind: Decision;
  busy: boolean;
  error: ApiError | null;
  onClose: () => void;
  onSend: (request: ReviewRequest) => void;
}) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [text, setText] = useState("");
  const [outcome, setOutcome] = useState<Decline | "">("");
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);
  const closing = kind === "close";

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const reason = text.trim();
    const fields: Record<string, string> = {};
    if (!reason) fields.text = t("field.missing");
    if (closing && outcome === "") fields.outcome = t("field.missing");
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    setFailure(NO_FAILURE);
    if (closing && outcome !== "") onSend({ action: "close", json: { outcome, reason } });
    if (!closing) onSend({ action: "return", json: { note: reason } });
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader><DialogTitle>{t(`inquiry.action.${kind}`)}</DialogTitle></DialogHeader>
        <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
          {error !== null && <ErrorLine error={error} />}
          {closing && <FormField id={`${id}-outcome`} label={t("inquiry.action.outcome")}
            error={failure.fields.outcome}>
            {(aria) => <Select {...aria} required disabled={busy} value={outcome}
              onChange={(event) => setOutcome(DECLINES.find((value) => value === event.target.value) ?? "")}>
              <option value="">{t("order_form.choose")}</option>
              {DECLINES.map((value) => <option key={value} value={value}>{t(`inquiry.status.${value}`)}</option>)}
            </Select>}
          </FormField>}
          <FormField id={`${id}-text`} label={t(closing ? "inquiry.action.reason" : "inquiry.action.note")}
            error={failure.fields.text}>
            {(aria) => <TextArea {...aria} required disabled={busy} value={text}
              onChange={(event) => setText(event.target.value)} />}
          </FormField>
          <div className="flex justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={onClose}>{t("inquiry.edit.cancel")}</Button>
            <Button type="submit" size="sm" disabled={busy}>
              {t(busy ? "common.sending" : closing ? "inquiry.action.close_submit" : "inquiry.action.return")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export type RefreshInquiry = (mode?: "background") => void;

export function canConfirmInquiry(card: InquiryCard, me: Pick<Me, "role" | "login"> | null | undefined): boolean;
export function canConfirmInquiry(card: InquiryCard, me: Pick<Me, "role" | "login"> | null | undefined): boolean {
  if (me == null || !isReviewer(me.role) || card.inquiry.outcome != null) return false;
  const status = card.status ?? card.inquiry.status;
  const lastEditor = actorLogin(card.review?.last_edited_by ?? card.inquiry.last_edited_by);
  return status !== "review" || me.role === "owner" || lastEditor === null || lastEditor !== me.login;
}

export function ReviewActions({ card, onChanged, disabled }: {
  card: InquiryCard; onChanged: RefreshInquiry; disabled: boolean;
}) {
  const { me } = useAuth();
  const navigate = useNavigate();
  const reasonId = useId();
  const inFlight = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [dialog, setDialog] = useState<ActionDialog | null>(null);
  const { inquiry } = card;
  if (inquiry.outcome != null || !isOffice(me?.role)) return null;

  const status = card.status ?? inquiry.status;
  const canReview = status === "review" && isReviewer(me?.role);
  const canConfirm = canConfirmInquiry(card, me);
  let blockedReason: string | undefined;
  if (status === "draft") {
    if (!card.positions?.length) blockedReason = t("inquiry.action.empty");
    else if (card.quote?.complete !== true) blockedReason = t("errors.inquiry_incomplete");
  }
  if (canReview && !canConfirm) blockedReason = t("errors.self_confirm_forbidden");

  async function send({ action, json }: ReviewRequest) {
    if (disabled || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/inquiries/${encodeURIComponent(inquiry.id)}/${action}`, { method: "POST", json });
      setDialog(null);
      onChanged();
    } catch (caught) {
      const failure = asApiError(caught);
      setError(failure);
      if (failure.code === "inquiry_fingerprint_mismatch") onChanged();
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  function open(next: ActionDialog) {
    if (disabled || inFlight.current) return;
    setError(null);
    setDialog(next);
  }

  function close() {
    if (inFlight.current) return;
    setError(null);
    setDialog(null);
  }

  return (
    <fieldset className="min-w-0 space-y-2" disabled={disabled} onClickCapture={(event) => {
      // A fast response can re-enable a button before the second click of the same gesture.
      if (event.detail > 1 && event.target instanceof Element && event.target.closest("button") !== null) {
        event.preventDefault();
        event.stopPropagation();
      }
    }}>
      <div className="flex flex-wrap gap-2">
        {status === "draft" && <Button type="button" size="sm" disabled={busy || blockedReason !== undefined}
          aria-describedby={blockedReason === undefined ? undefined : reasonId}
          onClick={() => void send({ action: "submit" })}>{t("inquiry.action.submit")}</Button>}
        {canReview && <>
          <Button type="button" size="sm" disabled={busy || !canConfirm}
            aria-describedby={canConfirm ? undefined : reasonId}
            onClick={() => void send({ action: "confirm", json: { fingerprint: card.fingerprint } })}>
            {t("inquiry.action.confirm")}
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => open("return")}>
            {t("inquiry.action.return")}
          </Button>
        </>}
        {status === "confirmed" && <>
          <OrderDialog card={card} onQuoteChanged={() => onChanged("background")}
            onCreated={(order) => navigate(`/orders/${encodeURIComponent(order.id)}`)} />
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => open("reopen")}>
            {t("inquiry.action.reopen")}
          </Button>
          {card.references_changed && <Button type="button" size="sm" variant="outline" disabled={busy}
            onClick={() => open("recalculate")}>{t("inquiry.action.recalculate")}</Button>}
        </>}
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => open("close")}>
          {t("inquiry.action.close")}
        </Button>
      </div>
      {blockedReason !== undefined && <p id={reasonId} className="text-dense text-text-secondary">{blockedReason}</p>}
      {dialog === null && error !== null && <ErrorLine error={error} />}
      {(dialog === "return" || dialog === "close") && <DecisionDialog kind={dialog} busy={busy} error={error}
        onClose={close} onSend={(request) => void send(request)} />}
      {(dialog === "reopen" || dialog === "recalculate") && <ConfirmDialog open title={t(`inquiry.action.${dialog}`)}
        text={t("inquiry.action.reopen_text")} confirm={t(`inquiry.action.${dialog}`)} keep={t("inquiry.edit.cancel")}
        sending={busy} error={error} onClose={close} onConfirm={() => void send({ action: "reopen" })} />}
    </fieldset>
  );
}
