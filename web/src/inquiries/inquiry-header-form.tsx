import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { type ApiState, useApi } from "../api/use-api";
import { ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextArea } from "../components/text-area";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";
import type { InquiryHeader } from "./types";

export type InquiryCreateInput = Pick<
  InquiryHeader,
  "number" | "inquiry_date" | "client_name" | "title" | "counterparty_id" | "legal_entity_id" | "reply_due" | "note"
>;

type Field = keyof InquiryCreateInput;
type Choice = "counterparty_id" | "legal_entity_id";
type TextField = Exclude<Field, Choice | "note">;
type Named = { id: string; name: string };

const REQUIRED = ["number", "title", "client_name", "inquiry_date"] as const;
const FIELDS: readonly string[] = [...REQUIRED, "counterparty_id", "legal_entity_id", "reply_due", "note"];

function headerFailure(caught: unknown): Failure {
  const failure = failureOf(caught, (field) => FIELDS.includes(field));
  const error = failure.form;
  if (error?.code !== "inquiry_invalid" || error.detail === null || typeof error.detail !== "object") return failure;

  const { position, line, field, reason } = error.detail as Record<string, unknown>;
  if (position != null || line != null || typeof field !== "string" || !FIELDS.includes(field) || typeof reason !== "string") {
    return failure;
  }
  const key = `inquiry.header.reason.${reason}`;
  return { fields: { [field]: hasKey(key) ? t(key) : t("inquiry.header.reason.unknown", { reason }) }, form: null };
}

type Props = {
  initial: InquiryCreateInput;
  onSubmit: (values: InquiryCreateInput) => Promise<void>;
  submitLabel: string;
};

export function InquiryHeaderForm({ initial, onSubmit, submitLabel }: Props) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const submitting = useRef(false);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [values, setValues] = useState<InquiryCreateInput>(() => ({
    number: initial.number,
    inquiry_date: initial.inquiry_date,
    client_name: initial.client_name,
    title: initial.title,
    counterparty_id: initial.counterparty_id,
    legal_entity_id: initial.legal_entity_id,
    reply_due: initial.reply_due,
    note: initial.note,
  }));
  const counterparties = useApi<Named[]>("/counterparties");
  const entities = useApi<Named[]>("/legal-entities");
  useFocusFirstInvalid(formRef, failure);

  function change(field: Field, value: string | null) {
    setValues((previous) => ({ ...previous, [field]: value }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;

    const fields: Record<string, string> = {};
    for (const field of REQUIRED) {
      if (values[field].trim() === "") fields[field] = t("field.missing");
    }
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }

    submitting.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await onSubmit({
        ...values,
        number: values.number.trim(),
        title: values.title.trim(),
        client_name: values.client_name.trim(),
        note: values.note?.trim() ? values.note : null,
      });
    } catch (caught) {
      setFailure(headerFailure(caught));
    } finally {
      submitting.current = false;
      setSending(false);
    }
  }

  const fieldProps = (field: Field) => ({
    id: `${id}-${field}`,
    label: t(`inquiry.header.${field}`),
    error: failure.fields[field],
  });
  const text = (field: TextField, props: { type?: "date"; required?: boolean; maxLength?: number }) => (
    <FormField {...fieldProps(field)}>
      {(aria) => (
        <TextInput
          {...aria}
          {...props}
          value={values[field] ?? ""}
          onChange={(event) => change(field, field === "reply_due" ? event.target.value || null : event.target.value)}
        />
      )}
    </FormField>
  );
  const choice = (field: Choice, directory: ApiState<Named[]>) => {
    const directoryErrorId = `${id}-${field}-directory-error`;
    return (
      <FormField {...fieldProps(field)} hint={directory.loading ? t("inquiry.header.directory_loading") : undefined}>
        {(aria) => (
          <>
            <Select
              {...aria}
              aria-describedby={[aria["aria-describedby"], directory.error !== null && directoryErrorId].filter(Boolean).join(" ") || undefined}
              disabled={directory.loading || directory.data === null}
              value={values[field] ?? ""}
              onChange={(event) => change(field, event.target.value || null)}
            >
              <option value="">{t("inquiry.header.no_selection")}</option>
              {directory.data?.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
            </Select>
            {directory.error !== null && (
              <div id={directoryErrorId}><ErrorLine error={directory.error} onRetry={directory.reload} /></div>
            )}
          </>
        )}
      </FormField>
    );
  };

  return (
    <form ref={formRef} onSubmit={submit} noValidate className="flex flex-col gap-4">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <fieldset disabled={sending} className="grid min-w-0 gap-3 sm:grid-cols-2">
        {text("number", { required: true, maxLength: 32 })}
        {text("inquiry_date", { type: "date", required: true })}
        {text("title", { required: true, maxLength: 255 })}
        {text("client_name", { required: true, maxLength: 255 })}
        {choice("counterparty_id", counterparties)}
        {choice("legal_entity_id", entities)}
        {text("reply_due", { type: "date" })}
        <div className="sm:col-span-2">
          <FormField {...fieldProps("note")}>
            {(aria) => <TextArea {...aria} value={values.note ?? ""} onChange={(event) => change("note", event.target.value)} />}
          </FormField>
        </div>
      </fieldset>
      <div>
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("editor.saving") : submitLabel}
        </Button>
      </div>
    </form>
  );
}
