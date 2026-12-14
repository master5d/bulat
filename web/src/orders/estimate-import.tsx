import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useState } from "react";

import { apiFetch } from "../api/client";
import { BlockFrame, ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t, tp } from "../i18n/t";

// The reply of POST /orders/{id}/estimate-import: how many plan rows and cost lines the estimate gave.
type ImportResult = { sections: number; cost_lines: number };

// The estimate template is an open route of the core: a plain link, no token needed.
const TEMPLATE_HREF = "/api/v1/templates/estimate.xlsx";

// Choose a file, send it as multipart (field "file"), then the result in words or the error of the form. The import
// replaces the plan and the cost lines of the order, so the caller reads them again (onImported).
export function EstimateImport({ orderId, onImported }: { orderId: string; onImported: () => void }) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [result, setResult] = useState<ImportResult | null>(null);
  const title = t("estimate.title");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (file === null || sending) return;
    setSending(true);
    setFailure(NO_FAILURE);
    setResult(null);
    const body = new FormData();
    body.append("file", file);
    try {
      setResult(await apiFetch<ImportResult>(`/orders/${orderId}/estimate-import`, { method: "POST", body }));
      onImported();
    } catch (caught) {
      setFailure(failureOf(caught, (path) => path === "file"));
    } finally {
      setSending(false);
    }
  }

  return (
    <section aria-label={title} className="min-w-0">
      <BlockFrame title={title}>
        <form noValidate onSubmit={submit} className="flex flex-col gap-3">
          {failure.form !== null && <ErrorLine error={failure.form} />}
          <FormField
            id={`${id}-file`}
            label={t("estimate.file")}
            hint={t("estimate.replaces")}
            error={failure.fields.file}
          >
            {(aria) => (
              <TextInput
                {...aria}
                type="file"
                accept=".xlsx,.csv"
                onChange={(event) => {
                  setFile(event.target.files?.[0] ?? null);
                  setResult(null);
                }}
              />
            )}
          </FormField>
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" size="sm" disabled={file === null || sending}>
              {sending ? t("estimate.sending") : t("estimate.submit")}
            </Button>
            <a href={TEMPLATE_HREF} download className="text-sm text-primary underline underline-offset-2">
              {t("estimate.template")}
            </a>
          </div>
          {result !== null && (
            <p role="status" className="text-sm text-text-primary">
              {t("estimate.done", {
                sections: tp("estimate.sections", result.sections),
                cost_lines: tp("estimate.cost_lines", result.cost_lines),
              })}
            </p>
          )}
        </form>
      </BlockFrame>
    </section>
  );
}
