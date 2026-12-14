import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useLayoutEffect, useRef, useState } from "react";

import { apiFetch, type ApiError, errorText } from "../api/client";
import { ErrorLine } from "../components/block";
import { asApiError, decimalText, type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextArea } from "../components/text-area";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { formatRub, parseKopecks } from "../lib/format";
import { percentShare, percentText } from "../lib/percent";
import { type Offer, offerPath } from "./offers-api";

const FIELDS = ["price_net", "vat_rate", "valid_until", "lead_time", "note"] as const;
type Field = typeof FIELDS[number];
type Values = Record<Field, string> & { stages: { key: number; share: string; days: string }[] };

function valuesOf(offer: Offer): Values {
  return {
    price_net: offer.price_net ?? "", vat_rate: offer.vat_rate === null ? "" : percentText(offer.vat_rate), valid_until: offer.valid_until ?? "",
    lead_time: offer.lead_time ?? "", note: offer.note ?? "",
    stages: offer.payment_terms.map((stage, key) => ({ key, share: stage.share, days: String(stage.days) })),
  };
}

// Only the share hint is summed; stage amounts and API prices are never calculated here.
function shareTotal(stages: Values["stages"]): string {
  let total = 0n;
  for (const stage of stages) {
    const text = decimalText(stage.share);
    if (!/^\d+(?:\.\d{1,2})?$/.test(text)) return t("offer.no_value");
    const [whole, fraction = ""] = text.split(".");
    total += BigInt(whole!) * 100n + BigInt(fraction.padEnd(2, "0"));
  }
  const fraction = String(total % 100n).padStart(2, "0").replace(/0+$/, "");
  return `${total / 100n}${fraction ? `.${fraction}` : ""}`;
}

function validShare(text: string): boolean {
  if (!/^\d+(?:\.\d+)?$/.test(text)) return false;
  const [whole, fraction = ""] = text.split(".");
  const integer = BigInt(whole!);
  const fractional = /[1-9]/.test(fraction);
  return (integer > 0n || fractional) && (integer < 100n || (integer === 100n && !fractional));
}

type OfferFormProps = {
  offer: Offer;
  onSaved: () => void;
  onIssueBlockedChange?: (blocked: boolean) => void;
  onStale?: (error: ApiError) => void;
};

export function OfferForm(props: OfferFormProps) {
  if (props.offer.status !== "draft") return null;
  return <DraftForm key={props.offer.id} {...props} />;
}

function DraftForm({ offer, onSaved, onIssueBlockedChange, onStale }: OfferFormProps) {
  const id = useId();
  const ref = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const [sending, setSending] = useState(false);
  // A parent refresh must not replace edits or silently advance their revision.
  const [baseline, setBaseline] = useState(offer);
  const [values, setValues] = useState(() => valuesOf(offer));
  const nextStage = useRef(offer.payment_terms.length);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [stale, setStale] = useState(false);
  useFocusFirstInvalid(ref, failure);
  const original = valuesOf(baseline);
  const dirty = FIELDS.some((field) => values[field] !== original[field])
    || values.stages.length !== original.stages.length
    || values.stages.some((stage, index) => stage.share !== original.stages[index]?.share || stage.days !== original.stages[index]?.days);
  const issueBlocked = dirty || sending;
  useLayoutEffect(() => { onIssueBlockedChange?.(issueBlocked); }, [issueBlocked, onIssueBlockedChange]);

  function adopt(fresh: Offer) {
    setBaseline(fresh);
    setValues(valuesOf(fresh));
    nextStage.current = fresh.payment_terms.length;
    setFailure(NO_FAILURE);
    setStale(false);
  }

  async function reread() {
    if (busy.current) return;
    busy.current = true;
    setSending(true);
    try {
      adopt(await apiFetch<Offer>(offerPath(baseline.id)));
      onSaved();
    } catch (caught) {
      setFailure({ fields: {}, form: asApiError(caught) });
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current) return;
    const body: Record<string, unknown> = { revision: baseline.revision };
    const fields: Failure["fields"] = {};
    for (const field of FIELDS) {
      if (field === "vat_rate") {
        // The rate is edited in percent and goes as the share (22 → "0.22"); an untouched rate is not sent.
        const rate = percentShare(values.vat_rate);
        if (rate.error !== undefined) fields.vat_rate = rate.error;
        else if (rate.share !== percentShare(original.vat_rate).share) body.vat_rate = rate.share === "" ? null : rate.share;
        continue;
      }
      const text = field === "price_net" ? decimalText(values[field]) : values[field].trim();
      const value = text === "" ? null : text;
      if (value !== baseline[field]) body[field] = value;
    }
    const payment_terms = values.stages.map(({ share, days }, index) => {
      const normalizedShare = decimalText(share);
      if (!validShare(normalizedShare)) fields[`payment_terms.${index}.share`] = t("field.invalid");
      if (!/^\d+$/.test(days) || !Number.isSafeInteger(Number(days))) {
        fields[`payment_terms.${index}.days`] = t("field.invalid");
      }
      return { share: normalizedShare, days: Number(days) };
    });
    if (JSON.stringify(payment_terms) !== JSON.stringify(baseline.payment_terms)) body.payment_terms = payment_terms;
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    busy.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      adopt(await apiFetch<Offer>(offerPath(baseline.id), { method: "PUT", json: body }));
      onSaved();
    } catch (caught) {
      const failed = failureOf(caught, (path) => FIELDS.some((field) => field === path) || path === "payment_terms"
        || values.stages.some((_, index) => path === `payment_terms.${index}.share` || path === `payment_terms.${index}.days`));
      const error = failed.form;
      if (error?.code === "offer_stale" && onStale !== undefined) {
        onStale(error);
        return;
      }
      const field = error?.code === "offer_terms_invalid" ? "payment_terms"
        : error?.code === "price_outside_quote" || error?.code === "invalid_price" ? "price_net"
        : error?.code === "invalid_vat_rate" ? "vat_rate" : null;
      setFailure(field !== null && error !== null ? { fields: { [field]: errorText(error) }, form: null } : failed);
      if (error?.status === 409) setStale(true);
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  if (baseline.status !== "draft") return null;
  const total = shareTotal(values.stages);
  const totals = (["vat_amount", "price_gross"] as const).filter((field) => baseline[field] !== null);
  return <form ref={ref} noValidate onSubmit={submit} className="min-w-0 space-y-3">
    {totals.length > 0 && <dl className="grid min-w-0 gap-3 text-dense sm:grid-cols-2">
      {totals.map((field) => <div key={field} className="min-w-0">
        <dt className="text-text-secondary">{t(`offer.${field}`)}</dt>
        <dd className="break-words font-mono tabular-nums">{formatRub(parseKopecks(baseline[field]!), { kopecks: true })}</dd>
      </div>)}
    </dl>}
    {failure.form !== null && <ErrorLine error={failure.form} />}
    {stale && <Button type="button" size="sm" variant="outline" disabled={sending} onClick={() => void reread()}>
      {t("offer.form.reread")}
    </Button>}
    <fieldset disabled={sending} className="grid min-w-0 gap-3 sm:grid-cols-2">
      {FIELDS.map((field) => <FormField key={field} id={`${id}-${field}`} label={t(`offer.${field}`)}
        hint={field === "vat_rate" ? t("order_form.vat_rate_hint") : undefined} error={failure.fields[field]}>
        {(aria) => field === "note" ? <TextArea {...aria} value={values[field]}
          onChange={(event) => setValues((current) => ({ ...current, [field]: event.target.value }))} />
          : <TextInput {...aria} type={field === "valid_until" ? "date" : "text"}
            inputMode={field === "price_net" || field === "vat_rate" ? "decimal" : undefined}
            value={values[field]} onChange={(event) => setValues((current) => ({ ...current, [field]: event.target.value }))} />}
      </FormField>)}
    </fieldset>
    <fieldset disabled={sending} className="min-w-0 space-y-3">
      <legend className="text-sm font-medium">{t("offer.payment_terms")}</legend>
      <FormField id={`${id}-terms`} error={failure.fields.payment_terms}>
        {(aria) => <div {...aria} role="group" aria-label={t("offer.payment_terms")} tabIndex={-1} className="min-w-0 space-y-3">
          {values.stages.map((stage, index) => <div key={stage.key} className="grid min-w-0 items-start gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]">
            {(["share", "days"] as const).map((field) => <FormField key={field} id={`${id}-stage-${stage.key}-${field}`}
              label={t(`offer.form.${field}`)} error={failure.fields[`payment_terms.${index}.${field}`]}>
              {(control) => <TextInput {...control} inputMode={field === "share" ? "decimal" : "numeric"} value={stage[field]}
                aria-describedby={[control["aria-describedby"], field === "share" ? `${id}-share-total` : undefined].filter(Boolean).join(" ") || undefined}
                onChange={(event) => setValues((current) => ({ ...current,
                  stages: current.stages.map((row) => row.key === stage.key ? { ...row, [field]: event.target.value } : row) }))} />}
            </FormField>)}
            <Button type="button" size="sm" variant="outline" onClick={() => {
              setValues((current) => ({ ...current, stages: current.stages.filter((row) => row.key !== stage.key) }));
              setFailure((current) => ({ ...current, fields: Object.fromEntries(
                Object.entries(current.fields).filter(([path]) => path !== "payment_terms" && !path.startsWith("payment_terms.")),
              ) }));
            }}>{t("offer.form.remove_stage")}</Button>
          </div>)}
        </div>}
      </FormField>
      <p id={`${id}-share-total`} className="text-sm text-text-secondary">{t(total === "100" ? "offer.form.total_ok" : "offer.form.total_hint", { total })}</p>
      <Button type="button" size="sm" variant="outline" onClick={() => {
        const key = nextStage.current++;
        setValues((current) => ({ ...current, stages: [...current.stages, { key, share: "", days: "0" }] }));
      }}>{t("offer.form.add_stage")}</Button>
    </fieldset>
    <Button type="submit" size="sm" disabled={sending} onClick={(event) => { if (event.detail > 1) event.preventDefault(); }}>
      {t(sending ? "editor.saving" : "editor.save")}
    </Button>
  </form>;
}
