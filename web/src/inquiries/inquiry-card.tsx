import { Button } from "@desops/ui-kit/components/button";
import { Card } from "@desops/ui-kit/components/card";
import { useId, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router";

import { ApiError } from "../api/client";
import { useApi } from "../api/use-api";
import { useAuth } from "../auth/auth-context";
import { isOffice } from "../auth/roles";
import { ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError, decimalText } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { Tabs } from "../components/tabs";
import { TextArea } from "../components/text-area";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { formatDateWithYear } from "../lib/format";
import { InquiryStatusBadge } from "./badges";
import { editable } from "./format";
import { InquiryHeaderForm } from "./inquiry-header-form";
import { MetalBlock } from "./metal-block";
import { OfferStatusBadge } from "./offer-status";
import { OfferTab } from "./offer-tab";
import { type Offer, offersPath } from "./offers-api";
import { OperationsForm } from "./operations-form";
import { PositionsBlock } from "./positions-block";
import { PricePanel } from "./price-panel";
import { canConfirmInquiry, ReviewActions, type RefreshInquiry } from "./review-actions";
import { type InquiryChange, type InquiryUpdateBody, InquiryWriteError, isInquiryStale, saveInquiry,
  updateBody, useInquiryForm } from "./save";
import { type MarkChoice, TonnageForm } from "./tonnage-form";
import type { InquiryCard, OtherLineInput, PositionInput, QuoteOperation, Tariff } from "./types";

export type InquiryBlockProps = { card: InquiryCard; canEdit: boolean; onChanged: () => void };
export type InquiryEdit =
  | { kind: "header" }
  | { kind: "factors" }
  | { kind: "add_position" }
  | { kind: "position"; index: number }
  | { kind: "other"; index: number | null }
  | { kind: "delete_position"; index: number }
  | { kind: "delete_other"; index: number };

type SaveChange = (change: InquiryChange) => Promise<void>;
type Factors = Pick<InquiryUpdateBody, "load_factor" | "urgency_factor">;
const FACTORS = ["load_factor", "urgency_factor"] as const;
const OTHER_KINDS = ["purchased", "subcontract", "logistics"] as const;
const EMPTY_OTHER: OtherLineInput = { kind: "purchased", amount: "", note: null };

function InquiryHeading({ card, onChanged, onEdit, stale, offer }: {
  card: InquiryCard; onChanged: RefreshInquiry; onEdit?: () => void; stale: boolean;
  offer?: Offer;
}) {
  const { inquiry, review } = card;
  return (
    <Card className="gap-3 p-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <h1 className="text-lg font-semibold text-text-primary">
          <span className="font-mono tabular-nums">{inquiry.number}</span>{" "}{inquiry.title}
        </h1>
        <InquiryStatusBadge row={{
          status: card.status ?? inquiry.status,
          outcome: inquiry.outcome ?? null,
          review_note: review?.review_note ?? inquiry.review_note ?? null,
        }} />
        {offer !== undefined && <OfferStatusBadge offer={offer} />}
        {onEdit && <Button type="button" size="sm" variant="ghost" onClick={onEdit}>{t("order.edit")}</Button>}
      </div>
      <dl className="flex flex-wrap gap-x-6 gap-y-2 text-dense">
        <div>
          <dt className="text-text-secondary">{t("inquiry.header.client_name")}</dt>
          <dd>{inquiry.client_name}</dd>
        </div>
        <div>
          <dt className="text-text-secondary">{t("inquiry.header.inquiry_date")}</dt>
          <dd><time dateTime={inquiry.inquiry_date} className="font-mono tabular-nums">{formatDateWithYear(inquiry.inquiry_date)}</time></dd>
        </div>
        <div>
          <dt className="text-text-secondary">{t("inquiry.header.reply_due")}</dt>
          <dd>{inquiry.reply_due == null ? t("inquiry.list.no_reply_due") : (
            <time dateTime={inquiry.reply_due} className="font-mono tabular-nums">{formatDateWithYear(inquiry.reply_due)}</time>
          )}</dd>
        </div>
      </dl>
      {inquiry.note && <p className="whitespace-pre-wrap break-words text-dense">{inquiry.note}</p>}
      {/* Close any open review dialog when the card becomes stale. */}
      <ReviewActions key={stale ? "stale" : "current"} card={card} onChanged={onChanged} disabled={stale} />
    </Card>
  );
}

function FactorsForm({ value, onSubmit }: { value: Factors; onSubmit: (value: Factors) => Promise<void> }) {
  const id = useId();
  const [texts, setTexts] = useState<Factors>(() => ({
    load_factor: value.load_factor, urgency_factor: value.urgency_factor,
  }));
  const { formProps, failure, unplacedReason, sending } = useInquiryForm((fields) => {
    const load_factor = decimalText(texts.load_factor);
    const urgency_factor = decimalText(texts.urgency_factor);
    if (load_factor === "") fields.load_factor = t("field.missing");
    if (urgency_factor === "") fields.urgency_factor = t("field.missing");
    return { load_factor, urgency_factor };
  }, onSubmit, ({ field, position, line }) =>
    position === null && line === null && FACTORS.some((factor) => factor === field) ? field : null);
  return (
    <form {...formProps} className="space-y-3">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      {unplacedReason !== null && <p className="text-sm">{unplacedReason}</p>}
      <fieldset disabled={sending} className="grid min-w-0 gap-3 sm:grid-cols-2">
        {FACTORS.map((field) => (
          <FormField key={field} id={`${id}-${field}`} label={t(`inquiry.card.price.${field}`)} error={failure.fields[field]}>
            {(aria) => <TextInput {...aria} inputMode="decimal" value={texts[field]}
              onChange={(event) => setTexts((previous) => ({ ...previous, [field]: event.target.value }))} />}
          </FormField>
        ))}
      </fieldset>
      <Button type="submit" size="sm" disabled={sending}>{t(sending ? "editor.saving" : "editor.save")}</Button>
    </form>
  );
}

function OtherForm({ value, line, onSubmit }: { value: OtherLineInput; line: number; onSubmit: (value: OtherLineInput) => Promise<void> }) {
  const id = useId();
  const [draft, setDraft] = useState(value);
  const { formProps, failure, unplacedReason, sending } = useInquiryForm((fields): OtherLineInput => {
    const amount = decimalText(draft.amount);
    if (amount === "") fields.amount = t("field.missing");
    return { ...draft, amount, note: draft.note?.trim() ? draft.note : null };
  }, onSubmit, ({ field, position, line: invalidLine }) =>
    position === null && invalidLine === line && ["kind", "amount", "note"].includes(field) ? field : null);
  const fieldProps = (field: keyof OtherLineInput) => ({ id: `${id}-${field}`, error: failure.fields[field] });
  return (
    <form {...formProps} className="space-y-3">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      {unplacedReason !== null && <p className="text-sm">{unplacedReason}</p>}
      <fieldset disabled={sending} className="grid min-w-0 gap-3">
        <FormField {...fieldProps("kind")} label={t("inquiry.edit.kind")}>
          {(aria) => <Select {...aria} value={draft.kind} onChange={(event) => {
            const kind = OTHER_KINDS.find((value) => value === event.target.value);
            if (kind !== undefined) setDraft((previous) => ({ ...previous, kind }));
          }}>
            {OTHER_KINDS.map((kind) => <option key={kind} value={kind}>{t(`cost_kind.${kind}`)}</option>)}
          </Select>}
        </FormField>
        <FormField {...fieldProps("amount")} label={t("inquiry.card.amount")}>
          {(aria) => <TextInput {...aria} inputMode="decimal" value={draft.amount}
            onChange={(event) => setDraft((previous) => ({ ...previous, amount: event.target.value }))} />}
        </FormField>
        <FormField {...fieldProps("note")} label={t("inquiry.edit.other_note")}>
          {(aria) => <TextArea {...aria} value={draft.note ?? ""}
            onChange={(event) => setDraft((previous) => ({ ...previous, note: event.target.value }))} />}
        </FormField>
      </fieldset>
      <Button type="submit" size="sm" disabled={sending}>{t(sending ? "editor.saving" : "editor.save")}</Button>
    </form>
  );
}

function marksFor(card: InquiryCard, index: number): MarkChoice[] {
  const occupied = new Set<string>();
  for (const [row, position] of (card.positions ?? []).entries()) {
    if (row !== index && position.method === "tonnage" && position.mass_source === "parts") {
      for (const mark of position.marks) occupied.add(mark);
    }
  }
  return (card.marks ?? []).map(({ mark, mass_t }) => ({ mark, mass_t, occupied: occupied.has(mark) }));
}

function PositionEditor({ card, value, index, onSubmit }: {
  card: InquiryCard; value: PositionInput; index: number; onSubmit: (value: PositionInput) => Promise<void>;
}) {
  const tonnage = value.method === "tonnage";
  const tariffs = useApi<Tariff[]>(tonnage ? "/settings/tariffs" : null);
  const operations = useApi<QuoteOperation[]>(tonnage ? null : "/settings/operations");
  const inquiryDate = card.inquiry.inquiry_date;
  if (value.method === "operations" && operations.data !== null) {
    return <OperationsForm value={value} operations={operations.data} inquiryDate={inquiryDate}
      position={index + 1} onSubmit={onSubmit} />;
  }
  if (value.method === "tonnage" && tariffs.data !== null) {
    return <TonnageForm value={value} tariffs={tariffs.data.filter(({ valid_from }) => valid_from <= inquiryDate)}
      marks={marksFor(card, index)} position={index + 1} onSubmit={onSubmit} />;
  }
  const failed = [tariffs, operations].filter(({ error }) => error !== null);
  if (failed.length > 0) {
    return <>{failed.map(({ error, reload }, row) => error && <ErrorLine key={row} error={error} onRetry={reload} />)}</>;
  }
  return <p role="status" className="text-sm text-text-secondary">{t("block.loading")}</p>;
}

const NEW_POSITIONS: Record<PositionInput["method"], PositionInput> = {
  tonnage: {
    method: "tonnage", title: "", product_type: "", class_name: "", alt_class_name: null,
    mass_source: "manual", mass_t: null, marks: [],
  },
  operations: {
    method: "operations", title: "", quantity: 1, lines: [], fixture_amount: "0",
    compare_quantities: [], material_mode: "none", material_amount: "0",
  },
};

function replaceAt<T>(items: T[], index: number, value: T): T[] {
  return index === items.length ? [...items, value] : items.map((item, row) => row === index ? value : item);
}

type FormEdit = Exclude<InquiryEdit, { kind: "delete_other" | "delete_position" }>;

function EditDialog({ edit, card, onSave, onClose, sending }: {
  edit: FormEdit; card: InquiryCard; onSave: SaveChange; onClose: () => void; sending: boolean;
}) {
  const [method, setMethod] = useState<PositionInput["method"] | null>(null);
  const positions = card.positions ?? [];
  const otherLines = card.other_lines ?? [];
  const title = edit.kind === "other" && edit.index === null ? "inquiry.edit.add_other" : `inquiry.edit.${edit.kind}` as const;
  const add = edit.kind === "add_position";
  const positionIndex = edit.kind === "position" ? edit.index : positions.length;
  const position = add && method !== null ? NEW_POSITIONS[method] : positions[positionIndex];
  const otherIndex = edit.kind === "other" ? edit.index ?? otherLines.length : otherLines.length;

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !sending) onClose(); }}>
      <DialogContent aria-describedby={undefined} className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader><DialogTitle>{t(title)}</DialogTitle></DialogHeader>
        {edit.kind === "header" && <InquiryHeaderForm initial={card.inquiry} onSubmit={onSave} submitLabel={t("editor.save")} />}
        {edit.kind === "factors" && <FactorsForm value={card.inquiry} onSubmit={onSave} />}
        {edit.kind === "other" && <OtherForm value={otherLines[otherIndex] ?? EMPTY_OTHER} line={otherIndex + 1}
          onSubmit={(value) => onSave({ other_lines: replaceAt(otherLines, otherIndex, value) })} />}
        {add && method === null && <div role="group" aria-label={t("inquiry.edit.method")} className="flex flex-wrap gap-2">
          <Button type="button" size="sm" variant="outline" onClick={() => setMethod("tonnage")}>{t("inquiry.line.tonnage")}</Button>
          <Button type="button" size="sm" variant="outline" onClick={() => setMethod("operations")}>{t("inquiry.card.operations")}</Button>
        </div>}
        {(add || edit.kind === "position") && position !== undefined && <PositionEditor card={card} value={position} index={positionIndex}
          onSubmit={(value) => onSave({ positions: replaceAt(positions, positionIndex, value) })} />}
      </DialogContent>
    </Dialog>
  );
}

export function InquiryCardPage() {
  const { inquiryId = "" } = useParams();
  return <InquiryDetails key={inquiryId} inquiryId={inquiryId} />;
}

function InquiryDetails({ inquiryId }: { inquiryId: string }) {
  const { data, loading, error, reload } = useApi<InquiryCard>(`/inquiries/${encodeURIComponent(inquiryId)}`);
  const offers = useApi<Offer[]>(offersPath(inquiryId));
  const [savedOffers, setSavedOffers] = useState<{ inquiryId: string; data: Offer[] | null }>({ inquiryId, data: null });
  if (savedOffers.inquiryId !== inquiryId || (offers.data !== null && savedOffers.data !== offers.data)) {
    setSavedOffers({ inquiryId, data: offers.data });
  }
  // Keep this inquiry's last successful versions when useApi clears data after a failed reread.
  const lastOffers = offers.data ?? (savedOffers.inquiryId === inquiryId ? savedOffers.data : null);
  const { me } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = searchParams.get("tab") === "offer" ? "offer" : "precalculation";
  const canWrite = isOffice(me?.role);
  const versions = lastOffers?.filter(({ status }) => status !== "replaced")
    .sort((a, b) => b.version - a.version);
  const latestOffer = versions?.find(({ status }) => status !== "draft") ?? versions?.[0];
  const [edit, setEdit] = useState<InquiryEdit | null>(null);
  const [sending, setSending] = useState(false);
  const [refresh, setRefresh] = useState<{ previous: InquiryCard; background: boolean } | null>(null);
  const [writeError, setWriteError] = useState<ApiError | null>(null);
  const [conflict, setConflict] = useState<{ error: ApiError; previous: InquiryCard; beforeReload?: InquiryCard | null } | null>(null);
  const [confirmError, setConfirmError] = useState<ApiError | null>(null);
  const submitting = useRef(false);
  // useApi keeps the previous data while loading and clears it on a failed read.
  const conflictResolved = conflict?.beforeReload !== undefined && data !== null && data !== conflict.beforeReload;
  if (conflictResolved) setConflict(null);
  const stale = conflict !== null && !conflictResolved;
  const card = stale ? conflict.previous : data ?? (refresh?.background ? refresh.previous : null);
  const displayError = error?.status === 404 ? new ApiError(error.status, "inquiry_not_found", error.detail) : error;
  if (displayError !== null && card === null) {
    return <>
      {writeError !== null && <ErrorLine error={writeError} />}
      <ErrorLine error={displayError} onRetry={reload} />
    </>;
  }
  if (card === null) {
    return <p role="status" className="text-sm text-text-secondary">{t("block.loading")}</p>;
  }

  const blocks = { card, canEdit: editable(card) && !stale, onChanged: reloadBlocks };
  const refreshing = !stale && !refresh?.background && (loading || card === refresh?.previous);
  const positions = card.positions ?? [];
  const otherLines = card.other_lines ?? [];
  const dialog = !refreshing && blocks.canEdit ? edit : null;

  function reloadBlocks() {
    setRefresh(null);
    reload();
  }

  function refreshCard(mode?: "background") {
    if (card === null) return;
    setRefresh({ previous: card, background: mode === "background" });
    reload();
  }

  function openEdit(next: InquiryEdit) {
    setWriteError(null);
    setConfirmError(null);
    setEdit(next);
  }

  function reportConflict(error: ApiError) {
    if (card === null) return;
    setConflict({ error, previous: card });
    setWriteError(null);
    setEdit(null);
  }

  function reloadAfterConflict() {
    setConflict((current) => current === null ? null : { ...current, beforeReload: data });
    setRefresh(null);
    reload();
  }

  async function save(change: InquiryChange) {
    if (submitting.current || card === null || !blocks.canEdit) return;
    submitting.current = true;
    setSending(true);
    setConfirmError(null);
    try {
      await saveInquiry(inquiryId, updateBody(card, change));
    } catch (caught) {
      const failed = asApiError(caught);
      if (isInquiryStale(failed)) {
        reportConflict(failed);
        return;
      }
      if (failed.code !== "inquiry_closed" && failed.code !== "inquiry_not_draft") throw failed;
      setWriteError(failed);
    } finally {
      submitting.current = false;
      setSending(false);
    }
    setEdit(null);
    refreshCard();
  }

  const deletingPosition = dialog?.kind === "delete_position" ? positions[dialog.index] : undefined;
  const deletingOther = dialog?.kind === "delete_other" ? otherLines[dialog.index] : undefined;
  const notice = stale ? conflict.error : writeError;
  return (
    <div className="space-y-4">
      {notice !== null && <InquiryWriteError error={notice} onReload={reloadAfterConflict} reloading={loading} />}
      {displayError !== null && <ErrorLine error={displayError} onRetry={stale ? undefined : () => refreshCard("background")} />}
      {/* Keep the review feedback mounted while a refresh hides the stale actions. */}
      <div hidden={refreshing}>
        <InquiryHeading card={card} onChanged={refreshCard} stale={stale} offer={latestOffer}
          onEdit={blocks.canEdit ? () => openEdit({ kind: "header" }) : undefined} />
      </div>
      <Tabs items={[
        { id: "precalculation", label: t("offer.precalculation") },
        { id: "offer", label: t("offer.tab", { count: lastOffers?.length ?? 0 }) },
      ]} value={tab} label={t("offer.tabs")} onChange={(next) => {
        setSearchParams((previous) => {
          const params = new URLSearchParams(previous);
          if (next === "offer") params.set("tab", "offer");
          else params.delete("tab");
          return params;
        });
      }} />
      {tab === "offer" ? (
        <>
          {offers.error !== null && <ErrorLine error={offers.error} onRetry={offers.reload} />}
          {lastOffers !== null ? <OfferTab inquiryId={inquiryId} canWrite={canWrite} canCreate={canWrite && card.inquiry.outcome == null}
            canConfirm={canConfirmInquiry(card, me)}
            inquiryConfirmed={card.inquiry.status === "confirmed"}
            offers={lastOffers} onReload={offers.reload} onAccepted={() => refreshCard("background")} /> :
            offers.error === null && <p role="status" className="text-sm text-text-secondary">{t("block.loading")}</p>}
        </>
      ) : refreshing ? <p role="status" className="text-sm text-text-secondary">{t("block.loading")}</p> : (
        <div className="grid items-start gap-4 min-[900px]:grid-cols-[minmax(0,2fr)_minmax(17rem,1fr)]">
          <div className="min-w-0 space-y-4">
            <PositionsBlock {...blocks} onEdit={openEdit} />
            <MetalBlock key={card.inquiry.id} {...blocks} onStale={reportConflict} />
          </div>
          <aside className="min-w-0 min-[900px]:sticky min-[900px]:top-4 min-[900px]:max-h-[calc(100dvh-2rem)] min-[900px]:overflow-y-auto">
            <PricePanel {...blocks} onEditFactors={() => openEdit({ kind: "factors" })} />
          </aside>
        </div>
      )}
      {dialog?.kind === "delete_position" && deletingPosition !== undefined && <ConfirmDialog open danger
        title={t("inquiry.edit.delete_position")} text={t("inquiry.edit.confirm_position", { title: deletingPosition.title })}
        confirm={t("inquiry.edit.delete_position")} keep={t("inquiry.edit.cancel")}
        sending={sending} error={confirmError} onClose={() => setEdit(null)}
        onConfirm={() => void save({ positions: positions.filter((_, row) => row !== dialog.index) })
          .catch((caught: unknown) => setConfirmError(asApiError(caught)))} />}
      {dialog?.kind === "delete_other" && deletingOther !== undefined && <ConfirmDialog open danger
        title={t("inquiry.edit.delete_other")} text={t("inquiry.edit.confirm_other", { kind: t(`cost_kind.${deletingOther.kind}`) })}
        confirm={t("inquiry.edit.delete_other")} keep={t("inquiry.edit.cancel")}
        sending={sending} error={confirmError} onClose={() => setEdit(null)}
        onConfirm={() => void save({ other_lines: otherLines.filter((_, row) => row !== dialog.index) })
          .catch((caught: unknown) => setConfirmError(asApiError(caught)))} />}
      {dialog !== null && dialog.kind !== "delete_position" && dialog.kind !== "delete_other" && (
        <EditDialog edit={dialog} card={card} onSave={save} onClose={() => setEdit(null)} sending={sending} />
      )}
    </div>
  );
}
