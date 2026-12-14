import { Button } from "@desops/ui-kit/components/button";
import { TriangleAlert } from "lucide-react";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";

import { ApiError, apiFetch, errorText } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextArea } from "../components/text-area";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { TaxIdForm } from "./tax-id-form";

// План 40, задача 3: адрес нужен для КП, контакты (лицо, телефон, примечание) — необязательны и в документы не идут.
const FIELDS = ["address", "contact_name", "phone", "note"] as const;
type Field = (typeof FIELDS)[number];
type Values = Record<Field, string>;
const LIMITS: Record<Field, number> = { address: 255, contact_name: 255, phone: 255, note: 2000 };

export type Counterparty = {
  id: string;
  name: string;
  tax_id: string | null;
  tax_branch_code?: string | null;
  requisites: Partial<Values>;
};

function isField(value: unknown): value is Field {
  return FIELDS.some((field) => field === value);
}

function valuesOf(counterparty: Counterparty): Values {
  return {
    address: counterparty.requisites.address ?? "",
    contact_name: counterparty.requisites.contact_name ?? "",
    phone: counterparty.requisites.phone ?? "",
    note: counterparty.requisites.note ?? "",
  };
}

// The phone is free text; the tel: link takes the leading number part (before words like «доб.»),
// keeps only its digits and a leading plus; without digits there is no link.
export function telHref(phone: string): string | null {
  const head = /^[\s\d+()\-.]*/.exec(phone.trim())?.[0] ?? "";
  const digits = head.replace(/[^\d+]/g, "").replace(/(?!^)\+/g, "");
  return /\d/.test(digits) ? `tel:${digits}` : null;
}

function failureFrom(caught: unknown): Failure {
  const failure = failureOf(caught, isField);
  const error = failure.form;
  if (error?.status !== 422 || error.code !== "requisites_invalid") return failure;
  if (error.detail === null || typeof error.detail !== "object") return failure;
  const { field, reason } = error.detail as { field?: unknown; reason?: unknown };
  if (!isField(field)) return failure;
  const message = reason === "too_long" ? errorText(new ApiError(error.status, reason, error.detail)) : t("field.invalid");
  return { fields: { [field]: message }, form: null };
}

function Contacts({ counterparty }: { counterparty: Counterparty }) {
  const contact = counterparty.requisites.contact_name ?? "";
  const phone = counterparty.requisites.phone ?? "";
  const href = phone === "" ? null : telHref(phone);
  return (
    <div className="flex flex-col gap-1 break-words text-sm">
      {counterparty.tax_id
        ? <p className="text-text-secondary">{t("settings.requisites.tax_id")}: {counterparty.tax_id}</p>
        : <p className="flex items-start gap-2 text-text-primary">
          <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-status-warning" />
          <span>{t("settings.requisites.tax_id_missing")}</span>
        </p>}
      {contact !== "" && <p className="text-text-primary">{t("settings.counterparties.contact_name")}: {contact}</p>}
      {phone !== "" && <p className="text-text-primary">
        {t("settings.counterparties.phone")}:{" "}
        {href === null ? phone : <a href={href} className="text-primary underline underline-offset-2">{phone}</a>}
      </p>}
    </div>
  );
}

function CounterpartyForm({ counterparty, onSaved }: { counterparty: Counterparty; onSaved: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const edited = useRef(false);
  const [values, setValues] = useState(() => valuesOf(counterparty));
  const [sending, setSending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [unchanged, setUnchanged] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  useEffect(() => {
    if (!edited.current && !busy.current) setValues(valuesOf(counterparty));
  }, [counterparty]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current) return;
    setSaved(false);
    setUnchanged(false);
    const trimmed = Object.fromEntries(FIELDS.map((field) => [field, values[field].trim()])) as Values;
    const fields: Record<string, string> = {};
    for (const field of FIELDS) {
      if (trimmed[field].length > LIMITS[field]) fields[field] = t("settings.counterparties.too_long", { max: LIMITS[field] });
    }
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    // Only the fields changed against the last server copy go out: the server merges, so an address changed
    // elsewhere (the offer screen) is not overwritten by this form. An empty string erases the stored value.
    const stored = valuesOf(counterparty);
    const changed = Object.fromEntries(FIELDS.filter((field) => trimmed[field] !== stored[field].trim())
      .map((field) => [field, trimmed[field]]));
    setFailure(NO_FAILURE);
    if (Object.keys(changed).length === 0) {
      edited.current = false;
      setUnchanged(true);
      return;
    }
    setUnchanged(false);
    busy.current = true;
    setSending(true);
    try {
      await apiFetch(`/counterparties/${encodeURIComponent(counterparty.id)}/requisites`, { method: "PUT", json: changed });
      edited.current = false;
      setSaved(true);
      onSaved();
    } catch (caught) {
      setFailure(failureFrom(caught));
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  return (
    <BlockFrame title={counterparty.name}>
      <div className="flex min-w-0 flex-col gap-4">
        <Contacts counterparty={counterparty} />
        <form ref={formRef} noValidate aria-label={counterparty.name} onSubmit={submit} className="flex min-w-0 flex-col gap-4">
          {failure.form !== null && <ErrorLine error={failure.form} />}
          <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2">
            {FIELDS.map((field) => (
              <FormField
                key={field}
                id={`${id}-${field}`}
                label={t(`settings.counterparties.${field}`)}
                hint={field === "phone" ? t("settings.counterparties.phone_hint") : undefined}
                error={failure.fields[field]}
              >
                {(aria) => field === "note"
                  ? <TextArea {...aria} className="min-w-0 w-full" disabled={sending} value={values.note}
                    onChange={(event) => {
                      edited.current = true;
                      setSaved(false);
                      setUnchanged(false);
                      setValues((previous) => ({ ...previous, note: event.target.value }));
                    }} />
                  : <TextInput {...aria} type={field === "phone" ? "tel" : "text"} className="min-w-0 w-full" disabled={sending}
                    value={values[field]}
                    onChange={(event) => {
                      edited.current = true;
                      setSaved(false);
                      setUnchanged(false);
                      setValues((previous) => ({ ...previous, [field]: event.target.value }));
                    }} />}
              </FormField>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" size="sm" disabled={sending}>
              {sending ? t("editor.saving") : t("settings.requisites.save")}
            </Button>
            {saved && <p role="status" className="text-sm text-text-primary">{t("editor.saved")}</p>}
            {unchanged && <p role="status" className="text-sm text-text-primary">{t("settings.counterparties.no_changes")}</p>}
          </div>
        </form>
        <TaxIdForm path={`/counterparties/${encodeURIComponent(counterparty.id)}/tax-id`}
          label={t("settings.tax_id.form", { name: counterparty.name })} taxId={counterparty.tax_id}
          branchCode={counterparty.tax_branch_code ?? null} onSaved={onSaved} />
      </div>
    </BlockFrame>
  );
}

export function CounterpartiesBlock() {
  const counterparties = useApi<Counterparty[]>("/counterparties");
  // Keep mounted forms, including drafts, during reloads and a failed refresh.
  const [snapshot, setSnapshot] = useState<Counterparty[] | null>(null);
  useEffect(() => {
    if (counterparties.data !== null) setSnapshot(counterparties.data);
  }, [counterparties.data]);
  const rows = counterparties.data ?? snapshot ?? [];

  if (rows.length === 0) {
    return (
      <Block
        title={t("settings.counterparties.title")}
        state={counterparties}
        empty={() => true}
        emptyText={t("settings.counterparties.none")}
      >
        {() => null}
      </Block>
    );
  }
  return (
    <section aria-label={t("settings.counterparties.title")} className="flex min-w-0 flex-col gap-4 break-words">
      <h2 className="text-base font-semibold text-text-primary">{t("settings.counterparties.title")}</h2>
      {counterparties.error !== null && <ErrorLine error={counterparties.error} onRetry={counterparties.reload} />}
      {rows.map((row) => <CounterpartyForm key={row.id} counterparty={row} onSaved={counterparties.reload} />)}
    </section>
  );
}
