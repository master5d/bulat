import { Button } from "@desops/ui-kit/components/button";
import { TriangleAlert } from "lucide-react";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";

import { ApiError, apiFetch, errorText } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { CounterpartiesBlock } from "./counterparties-block";
import { TaxIdForm } from "./tax-id-form";

const FIELDS = ["address", "bank_name", "bank_account", "bik", "signer_name", "signer_title"] as const;
type Field = (typeof FIELDS)[number];
type Requisites = Record<Field, string>;
type LegalEntity = {
  id: string;
  name: string;
  // План 40: ИНН необязателен — без него юрлицо работает, документы печатают «не указан».
  tax_id: string | null;
  tax_branch_code?: string | null;
  archived_at: string | null;
  requisites: Partial<Requisites>;
};

function isField(value: unknown): value is Field {
  return FIELDS.some((field) => field === value);
}

function valuesOf(entity: LegalEntity): Requisites {
  return {
    address: entity.requisites.address ?? "",
    bank_name: entity.requisites.bank_name ?? "",
    bank_account: entity.requisites.bank_account ?? "",
    bik: entity.requisites.bik ?? "",
    signer_name: entity.requisites.signer_name ?? "",
    signer_title: entity.requisites.signer_title ?? "",
  };
}

function invalidFields(values: Requisites): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const field of FIELDS) {
    const value = field === "bik" || field === "bank_account" ? values[field].trim() : values[field];
    if (value === "") continue;
    if (field === "bik") {
      if (!/^\d{9}$/.test(value)) errors[field] = t("errors.invalid_bik");
    } else if (field === "bank_account") {
      if (!/^\d{20}$/.test(value)) errors[field] = t("errors.invalid_bank_account");
    } else if (value.length > 255) errors[field] = t("errors.too_long");
  }
  return errors;
}

function requisitesFailure(caught: unknown): Failure {
  const failure = failureOf(caught, isField);
  const error = failure.form;
  if (error?.status !== 422 || error.code !== "requisites_invalid") return failure;
  if (error.detail === null || typeof error.detail !== "object") return failure;
  const { field, reason } = error.detail as { field?: unknown; reason?: unknown };
  if (!isField(field)) return failure;
  const message = reason === "invalid_bik" || reason === "invalid_bank_account" || reason === "too_long"
    ? errorText(new ApiError(error.status, reason, error.detail))
    : t("field.invalid");
  return { fields: { [field]: message }, form: null };
}

function RequisitesForm({ entity, onSaved }: { entity: LegalEntity; onSaved: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const edited = useRef(false);
  const [values, setValues] = useState(() => valuesOf(entity));
  const [sending, setSending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  // A list refresh updates a saved form, but never overwrites another entity's draft.
  useEffect(() => {
    if (!edited.current && !busy.current) setValues(valuesOf(entity));
  }, [entity]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current) return;
    setSaved(false);
    const fields = invalidFields(values);
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    busy.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(`/legal-entities/${entity.id}/requisites`, {
        method: "PUT",
        json: { ...values, bik: values.bik.trim(), bank_account: values.bank_account.trim() },
      });
      edited.current = false;
      setSaved(true);
      onSaved();
    } catch (caught) {
      setFailure(requisitesFailure(caught));
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  return (
    <BlockFrame title={entity.name}>
      <form ref={formRef} noValidate aria-label={entity.name} onSubmit={submit} className="flex min-w-0 flex-col gap-4">
        {failure.form !== null && <ErrorLine error={failure.form} />}
        {entity.tax_id
          ? <p className="break-words text-sm text-text-secondary">{t("settings.requisites.tax_id")}: {entity.tax_id}</p>
          : <p className="flex items-start gap-2 break-words text-sm text-text-primary">
            <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-status-warning" />
            <span>{t("settings.requisites.tax_id_missing")}</span>
          </p>}
        <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2">
          {FIELDS.map((field) => (
            <FormField
              key={field}
              id={`${id}-${field}`}
              label={t(`settings.requisites.${field}`)}
              hint={field === "bik" ? t("settings.requisites.bik_hint") : field === "bank_account" ? t("settings.requisites.account_hint") : undefined}
              error={failure.fields[field]}
            >
              {(aria) => (
                <TextInput
                  {...aria}
                  type="text"
                  className="min-w-0 w-full"
                  inputMode={field === "bik" || field === "bank_account" ? "numeric" : undefined}
                  disabled={sending}
                  value={values[field]}
                  onChange={(event) => {
                    edited.current = true;
                    setSaved(false);
                    setValues((previous) => ({ ...previous, [field]: event.target.value }));
                  }}
                />
              )}
            </FormField>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={sending}>
            {sending ? t("editor.saving") : t("settings.requisites.save")}
          </Button>
          {saved && <p role="status" className="text-sm text-text-primary">{t("editor.saved")}</p>}
        </div>
      </form>
      <div className="mt-4 border-t border-surface-variant pt-4">
        <TaxIdForm path={`/legal-entities/${entity.id}/tax-id`} label={t("settings.tax_id.form", { name: entity.name })}
          taxId={entity.tax_id} branchCode={entity.tax_branch_code ?? null} onSaved={onSaved} />
      </div>
    </BlockFrame>
  );
}

export function RequisitesTab() {
  const entities = useApi<LegalEntity[]>("/legal-entities");
  // Keep mounted forms, including drafts, during reloads and a failed refresh.
  const [snapshot, setSnapshot] = useState<LegalEntity[] | null>(null);
  useEffect(() => {
    if (entities.data !== null) setSnapshot(entities.data);
  }, [entities.data]);
  const active = (entities.data ?? snapshot)?.filter((entity) => entity.archived_at === null) ?? [];

  const legal = active.length === 0
    ? (
      <Block
        title={t("settings.requisites.title")}
        state={entities}
        empty={() => true}
        emptyText={t("settings.requisites.none")}
      >
        {() => null}
      </Block>
    )
    : (
      <div className="flex min-w-0 flex-col gap-4 break-words">
        {entities.error !== null && <ErrorLine error={entities.error} onRetry={entities.reload} />}
        {active.map((entity) => <RequisitesForm key={entity.id} entity={entity} onSaved={entities.reload} />)}
      </div>
    );
  return (
    <div className="flex min-w-0 flex-col gap-6">
      {legal}
      <CounterpartiesBlock />
    </div>
  );
}
