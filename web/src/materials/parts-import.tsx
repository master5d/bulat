import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { type ApiError, apiFetch } from "../api/client";
import { ErrorLine } from "../components/block";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";

type ImportResult = { parts: number };
type RowError = { row: number; code: string };

const TEMPLATE_HREF = "/api/v1/templates/parts.xlsx";
const ROW_ERROR_LIMIT = 20;

function rowErrorsOf(error: ApiError): RowError[] | null {
  if (error.code !== "parts_import_error" || error.detail === null || typeof error.detail !== "object") return null;
  const rows = (error.detail as { rows?: unknown }).rows;
  if (!Array.isArray(rows)) return null;
  return rows.filter(
    (item): item is RowError =>
      item !== null &&
      typeof item === "object" &&
      typeof (item as { row?: unknown }).row === "number" &&
      typeof (item as { code?: unknown }).code === "string",
  );
}

function rowReason(code: string): string {
  const key = `materials.row_error.${code}`;
  return hasKey(key) ? t(key) : t("errors.unknown", { code });
}

export function PartsImport({ basePath, onImported, onSendingChange }: {
  basePath: string;
  onImported: () => void;
  onSendingChange?: (sending: boolean) => void;
}) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState(false);
  const pending = useRef(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [rows, setRows] = useState<RowError[] | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (file === null || pending.current) return;
    const body = new FormData();
    body.append("file", file);
    pending.current = true;
    setSending(true);
    setError(null);
    setRows(null);
    setResult(null);
    try {
      onSendingChange?.(true);
      const imported = await apiFetch<ImportResult>(`${basePath}/parts-import`, { method: "POST", body });
      setResult(imported);
      onImported();
    } catch (caught) {
      const failure = asApiError(caught);
      const nextRows = rowErrorsOf(failure);
      if (nextRows !== null) setRows(nextRows);
      else setError(failure);
    } finally {
      pending.current = false;
      setSending(false);
      onSendingChange?.(false);
    }
  }

  return (
    <form noValidate onSubmit={submit} className="flex flex-col gap-3">
      {error !== null && <ErrorLine error={error} />}
      <FormField
        id={`${id}-file`}
        label={t("materials.import.file")}
        hint={t("materials.import.replaces")}
        error={undefined}
      >
        {(aria) => (
          <TextInput
            {...aria}
            type="file"
            accept=".xlsx"
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              setError(null);
              setRows(null);
              setResult(null);
            }}
          />
        )}
      </FormField>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" disabled={file === null || sending}>
          {sending ? t("materials.import.sending") : t("materials.import.submit")}
        </Button>
        <a href={TEMPLATE_HREF} download className="text-sm text-primary underline underline-offset-2">
          {t("materials.import.template")}
        </a>
      </div>
      {result !== null && (
        <p role="status" className="text-sm text-text-primary">
          {t("materials.import.done", { parts: result.parts })}
        </p>
      )}
      {rows !== null && (
        <div className="flex flex-col gap-1">
          <ul aria-label={t("materials.import.row_errors")} className="list-disc pl-5 text-sm text-text-primary">
            {rows.slice(0, ROW_ERROR_LIMIT).map((item, index) => (
              <li key={`${item.row}-${item.code}-${index}`}>
                {t("materials.import.row_error", {
                  row: item.row === 0 ? t("materials.import.header") : String(item.row),
                  reason: rowReason(item.code),
                })}
              </li>
            ))}
          </ul>
          {rows.length > ROW_ERROR_LIMIT && (
            <p className="text-sm text-text-secondary">
              {t("materials.import.more_errors", { count: rows.length - ROW_ERROR_LIMIT })}
            </p>
          )}
        </div>
      )}
    </form>
  );
}
