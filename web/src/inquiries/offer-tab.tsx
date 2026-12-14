import { Button } from "@desops/ui-kit/components/button";
import { Card } from "@desops/ui-kit/components/card";
import { useCallback, useId, useRef, useState } from "react";

import { apiFetch, type ApiError } from "../api/client";
import { ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { asApiError } from "../components/field-error";
import { t } from "../i18n/t";
import { formatDateWithYear, formatPercent, formatRub, parseKopecks } from "../lib/format";
import { shopDay } from "../worker/shop-day";
import { OfferActions } from "./offer-actions";
import { OfferForm } from "./offer-form";
import { OfferStatusBadge } from "./offer-status";
import { type Offer, offersPath } from "./offers-api";
import { useShopTimezone } from "./shop-timezone";

type OfferTabProps = {
  inquiryId: string;
  canWrite: boolean;
  canCreate?: boolean;
  canConfirm?: boolean;
  inquiryConfirmed?: boolean;
  offers: Offer[];
  onReload: () => void;
  onAccepted?: () => void;
};

function money(value: string | null): string {
  return value === null ? t("offer.no_value") : formatRub(parseKopecks(value), { kopecks: true });
}

function versionLabel(offer: Offer): string {
  return t("offer.version", { number: offer.number, version: offer.version });
}

export function OfferTab({ inquiryId, offers, canWrite, canCreate = canWrite, canConfirm = canCreate, inquiryConfirmed = false, onReload, onAccepted }: OfferTabProps) {
  const shop = useShopTimezone(offers.some((offer) => offer.issued_at !== null));
  const [selection, setSelection] = useState<{ inquiryId: string; offerId: string } | null>(null);
  const creating = useRef(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const staleReasonId = useId();
  const [stale, setStale] = useState<{ offerId: string; error: ApiError } | null>(null);
  const [recreating, setRecreating] = useState(false);
  const [blockedDraftId, setBlockedDraftId] = useState<string | null>(null);
  const versions = [...offers].sort((a, b) => b.version - a.version);
  const selected = versions.find(({ id }) => selection?.inquiryId === inquiryId && id === selection.offerId) ?? versions[0];
  const draft = versions.find(({ status }) => status === "draft");

  const selectedId = selected?.id;
  const staleError = selected?.status === "draft" && stale?.offerId === selected.id ? stale.error : null;
  const reportIssueBlocked = useCallback((blocked: boolean) => {
    setBlockedDraftId(blocked ? selectedId ?? null : null);
  }, [selectedId]);

  function reportStale(failed: ApiError) {
    if (selectedId !== undefined) setStale({ offerId: selectedId, error: failed });
  }

  async function createVersion(recreate = false) {
    if (!canCreate || creating.current || (recreate ? staleError === null || !inquiryConfirmed : draft !== undefined)) return;
    creating.current = true;
    setSending(true);
    setError(null);
    try {
      const created = await apiFetch<Offer>(offersPath(inquiryId), { method: "POST", json: { vat_rate: null } });
      setRecreating(false);
      setStale(null);
      setSelection({ inquiryId, offerId: created.id });
      onReload();
    } catch (caught) {
      const failed = asApiError(caught);
      setError(failed);
      if (failed.code === "offer_draft_exists") onReload();
    } finally {
      creating.current = false;
      setSending(false);
    }
  }

  const newVersion = canCreate && draft === undefined && <Button type="button" size="sm" disabled={sending}
    onClick={(event) => { if (event.detail <= 1) void createVersion(); }}>{t("offer.form.new_version")}</Button>;
  if (selected === undefined) return <div className="min-w-0 space-y-3">
    <p className="text-sm text-text-secondary">{t("offer.empty")}</p>
    {error !== null && <ErrorLine error={error} />}
    {newVersion}
  </div>;

  const fields = [
    { key: "price_net", value: money(selected.price_net) },
    { key: "vat_rate", value: selected.vat_rate === null ? t("offer.no_value") : formatPercent(selected.vat_rate) },
    { key: "vat_amount", value: money(selected.vat_amount) },
    { key: "price_gross", value: money(selected.price_gross) },
    { key: "lead_time", value: selected.lead_time ?? t("offer.no_value") },
    { key: "valid_until", value: selected.valid_until === null ? t("offer.no_value") : formatDateWithYear(selected.valid_until) },
    { key: "note", value: selected.note ?? t("offer.no_value") },
  ] as const;

  return (
    <div className="grid min-w-0 items-start gap-4 min-[900px]:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
      <Card className="min-w-0 space-y-3 p-4">
        <h2 className="text-sm font-semibold">{t("offer.versions")}</h2>
        <ul aria-label={t("offer.versions")} className="min-w-0 space-y-2">
          {versions.map((offer) => (
            <li key={offer.id} className="min-w-0">
              <button type="button"
                aria-pressed={offer.id === selected.id}
                className={`min-h-8 w-full min-w-0 rounded-md px-3 py-2 text-left text-dense text-text-primary whitespace-normal focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary ${offer.id === selected.id ? "bg-accent" : "hover:bg-surface-variant"}`}
                onClick={() => {
                  if (offer.id !== selected.id) setError(null);
                  setSelection({ inquiryId, offerId: offer.id });
                }}>
                <span className="flex min-w-0 flex-col items-start gap-1 break-words">
                  <span className="font-mono tabular-nums">{versionLabel(offer)}</span>
                  {offer.issued_at === null ? <span>{t("offer.no_value")}</span> : shop.loading ? (
                    <span><span aria-hidden="true">…</span><span className="sr-only">{t("offer.date_loading")}</span></span>
                  ) : shop.timezone === null ? <span>{t("offer.no_value")}</span> : (
                    <time dateTime={offer.issued_at} className="font-mono tabular-nums">
                      {formatDateWithYear(shopDay(shop.timezone, Date.parse(offer.issued_at)))}
                    </time>
                  )}
                  <span className="font-mono tabular-nums">{money(offer.price_gross)}</span>
                  <OfferStatusBadge offer={offer} />
                </span>
              </button>
            </li>
          ))}
        </ul>
        {shop.error !== null && <ErrorLine error={shop.error} onRetry={shop.reload} />}
        {error !== null && !recreating && <ErrorLine error={error} />}
        {newVersion}
      </Card>
      <section aria-label={t("offer.selected")} className="min-w-0">
        <Card className="min-w-0 space-y-3 p-4">
          <h2 className="break-words font-mono text-sm font-semibold tabular-nums">{versionLabel(selected)}</h2>
          <OfferStatusBadge offer={selected} />
          {selected.status === "draft" && canWrite ? <OfferForm key={selected.id} offer={selected} onSaved={onReload}
            onIssueBlockedChange={reportIssueBlocked} onStale={reportStale} /> : <>
          <dl className="grid min-w-0 gap-3 text-dense sm:grid-cols-2">
            {fields.map(({ key, value }) => (
              <div key={key} className="min-w-0">
                <dt className="text-text-secondary">{t(`offer.${key}`)}</dt>
                <dd className={`whitespace-pre-wrap break-words ${key.startsWith("price_") || key.startsWith("vat_") ? "font-mono tabular-nums" : ""}`}>{value}</dd>
              </div>
            ))}
          </dl>
          <div className="min-w-0 text-dense">
            <h3 className="font-semibold">{t("offer.payment_terms")}</h3>
            {selected.payment_terms.length === 0 ? <p>{t("offer.no_value")}</p> : (
              <ol className="space-y-1">
                {selected.payment_terms.map((stage, index) => <li key={index}>
                  {t("offer.payment_stage", { share: stage.share.replace(/\.00$/, ""), days: stage.days })}
                </li>)}
              </ol>
            )}
          </div>
          </>}
        </Card>
        {canWrite && <div className="mt-3 space-y-2">
          <OfferActions key={selected.id} offer={selected} issueBlocked={blockedDraftId === selected.id}
            staleReasonId={staleError === null ? undefined : staleReasonId} onStale={reportStale}
            onRequisitesSaved={onReload}
            onChanged={(action) => {
              onReload();
              if (action === "accept") onAccepted?.();
            }} />
          {staleError !== null && <>
            <div id={staleReasonId}><ErrorLine error={staleError} /></div>
            {canConfirm && !inquiryConfirmed && <p className="text-sm text-text-secondary">{t("offer.form.reconfirm")}</p>}
            {canCreate && inquiryConfirmed && <Button type="button" size="sm" disabled={sending} onClick={() => {
              setError(null);
              setRecreating(true);
            }}>{t("offer.form.recreate")}</Button>}
          </>}
        </div>}
        {recreating && inquiryConfirmed && staleError !== null && <ConfirmDialog open title={t("offer.form.recreate")}
          text={t("offer.form.recreate_text")} confirm={t("offer.form.recreate")} keep={t("inquiry.edit.cancel")}
          sending={sending} error={error} onConfirm={() => void createVersion(true)} onClose={() => {
            setRecreating(false);
            setError(null);
          }} />}
      </section>
    </div>
  );
}
