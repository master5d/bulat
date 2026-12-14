import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";

import { apiFetch, errorText } from "../api/client";
import { ErrorLine } from "../components/block";
import { asApiError, type Failure, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";

// План 40, задача 4: ИНН и КПП правятся отдельной формой (PUT …/tax-id); пустое поле стирает значение.
// Формат проверяет и браузер (быстрый отказ у поля), и сервер (контрольные цифры ИНН, правила КПП юрлица).
type Field = "tax_id" | "tax_branch_code";
const SERVER_FIELD: Record<string, Field> = { invalid_tax_id: "tax_id", invalid_tax_branch_code: "tax_branch_code" };

function localErrors(taxId: string, branchCode: string): Record<string, string> {
  const errors: Record<string, string> = {};
  if (taxId !== "" && !/^(\d{10}|\d{12})$/.test(taxId)) errors.tax_id = t("settings.tax_id.format");
  if (branchCode !== "" && !/^\d{4}[0-9A-Z]{2}\d{3}$/.test(branchCode)) errors.tax_branch_code = t("settings.tax_id.kpp_format");
  return errors;
}

export function TaxIdForm({ path, label, taxId, branchCode, onSaved }: {
  path: string;
  label: string;
  taxId: string | null;
  branchCode: string | null;
  onSaved: () => void;
}) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const edited = useRef(false);
  const [values, setValues] = useState({ tax_id: taxId ?? "", tax_branch_code: branchCode ?? "" });
  const [sending, setSending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  useEffect(() => {
    if (!edited.current && !busy.current) setValues({ tax_id: taxId ?? "", tax_branch_code: branchCode ?? "" });
  }, [taxId, branchCode]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current) return;
    setSaved(false);
    const json = { tax_id: values.tax_id.trim(), tax_branch_code: values.tax_branch_code.trim().toUpperCase() };
    const fields = localErrors(json.tax_id, json.tax_branch_code);
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    busy.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(path, { method: "PUT", json });
      edited.current = false;
      setSaved(true);
      onSaved();
    } catch (caught) {
      const error = asApiError(caught);
      const field = error.status === 422 ? SERVER_FIELD[error.code] : undefined;
      setFailure(field === undefined ? { fields: {}, form: error } : { fields: { [field]: errorText(error) }, form: null });
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  return (
    <form ref={formRef} noValidate aria-label={label} onSubmit={submit} className="flex min-w-0 flex-col gap-3">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2">
        {(["tax_id", "tax_branch_code"] as const).map((field) => (
          <FormField key={field} id={`${id}-${field}`} label={t(`settings.tax_id.${field}`)}
            hint={field === "tax_id" ? t("settings.tax_id.hint") : undefined} error={failure.fields[field]}>
            {(aria) => (
              <TextInput {...aria} type="text" inputMode={field === "tax_id" ? "numeric" : undefined}
                className="min-w-0 w-full" disabled={sending} value={values[field]}
                onChange={(event) => {
                  edited.current = true;
                  setSaved(false);
                  setValues((previous) => ({ ...previous, [field]: event.target.value }));
                }} />
            )}
          </FormField>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" variant="outline" disabled={sending}>
          {sending ? t("editor.saving") : t("settings.tax_id.save")}
        </Button>
        {saved && <p role="status" className="text-sm text-text-primary">{t("editor.saved")}</p>}
      </div>
    </form>
  );
}
