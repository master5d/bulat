import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, ErrorLine } from "../components/block";
import {
  asApiError,
  type Failure,
  failureOf,
  NO_FAILURE,
  rowPaths,
  useFocusFirstInvalid,
} from "../components/field-error";
import { FormField } from "../components/form-field";
import { Table } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { percentShare, percentText } from "../lib/percent";
import { money } from "./economics-block";

// A row of GET /orders/{id}/payment-stages; PaymentStageInput of the PUT is {name, share, due_date}.
type StageRow = { id: string; position: number; name: string; share: string; due_date: string | null; amount: string };
// The editable text of a stage, the share in percent (30 for 0.30); the id tells a saved stage (it can be invoiced) from a new one and is not sent.
type Draft = { id: string | null; name: string; share: string; due_date: string };
type Editable = "name" | "share" | "due_date";

const EDITABLE: readonly string[] = ["name", "share", "due_date"];

function draftOf(stage: StageRow): Draft {
  return { id: stage.id, name: stage.name, share: percentText(stage.share), due_date: stage.due_date ?? "" };
}

// The PUT body: id, position and amount of the read stages are taken off; the typed percent goes as the share (30 →
// "0.3"). The order of the array is the order of the stages; the sum of the shares is the server's check
// (shares_must_sum_to_one). A percent with more than two places is an error at its cell before the send.
function bodyOf(rows: Draft[]) {
  const fields: Record<string, string> = {};
  const body = rows.map((row, index) => {
    const { share, error } = percentShare(row.share);
    if (error !== undefined) fields[`${index}.share`] = error;
    return { name: row.name.trim(), share, due_date: row.due_date === "" ? null : row.due_date };
  });
  return { body, fields };
}

// Widths of the cell controls: a full-width input in an auto-layout table would take its own default width.
const WIDTH: Record<"decimal" | "text" | "date", string> = {
  decimal: "h-8 w-24 text-right",
  text: "h-8 w-56",
  date: "h-8 w-36",
};
// Column length of payment_stages.name: a longer text would fail in the database without a field.
const NAME_MAX = 255;

type FormProps = { orderId: string; stages: StageRow[]; saved: boolean; onEdit: () => void; onSaved: () => void };

function StagesForm({ orderId, stages, saved, onEdit, onSaved }: FormProps) {
  const id = useId();
  const navigate = useNavigate();
  const formRef = useRef<HTMLFormElement>(null);
  const [start] = useState<Draft[]>(() => stages.map(draftOf));
  const [rows, setRows] = useState<Draft[]>(start);
  const [sending, setSending] = useState(false);
  const [invoicing, setInvoicing] = useState<string | null>(null);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  // An invoice is made from the saved stage at the server's amount: while the form differs from the read, the amounts
  // are not shown and the invoice buttons wait for the save.
  const dirty = JSON.stringify(rows) !== JSON.stringify(start);
  const amounts = new Map(stages.map((stage) => [stage.id, stage.amount]));

  function change(index: number, patch: Partial<Draft>) {
    setRows((previous) => previous.map((row, at) => (at === index ? { ...row, ...patch } : row)));
    onEdit();
  }

  function add() {
    setRows((previous) => [...previous, { id: null, name: "", share: "", due_date: "" }]);
    onEdit();
  }

  function remove(index: number) {
    setRows((previous) => previous.filter((_, at) => at !== index));
    onEdit();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const { body, fields } = bodyOf(rows);
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(`/orders/${orderId}/payment-stages`, { method: "PUT", json: body });
      onSaved();
    } catch (caught) {
      setFailure(failureOf(caught, rowPaths(rows.length, EDITABLE)));
    } finally {
      setSending(false);
    }
  }

  // The invoice of a stage: POST /orders/{id}/invoices with the stage only; after 201 the card opens on its invoices.
  async function invoice(stageId: string) {
    if (invoicing !== null) return;
    setInvoicing(stageId);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(`/orders/${orderId}/invoices`, { method: "POST", json: { payment_stage_id: stageId } });
      navigate(`/orders/${orderId}?tab=invoices`);
    } catch (caught) {
      setFailure({ fields: {}, form: asApiError(caught) });
      setInvoicing(null);
    }
  }

  const label = (column: string, index: number) => t("editor.cell", { column, row: index + 1 });
  const cell = (index: number, field: Editable) => ({
    id: `${id}-${index}-${field}`,
    error: failure.fields[`${index}.${field}`],
  });
  const textCell = (row: Draft, index: number, field: Editable, kind: "decimal" | "text" | "date") => (
    <FormField {...cell(index, field)}>
      {(aria) => (
        <TextInput
          {...aria}
          aria-label={label(t(`stages_editor.${field}`), index)}
          type={kind === "date" ? "date" : "text"}
          inputMode={kind === "decimal" ? "decimal" : undefined}
          maxLength={field === "name" ? NAME_MAX : undefined}
          className={WIDTH[kind]}
          value={row[field]}
          onChange={(event) => change(index, { [field]: event.target.value })}
        />
      )}
    </FormField>
  );

  return (
    <form ref={formRef} noValidate onSubmit={submit} className="flex flex-col gap-3">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      {rows.length === 0 ? (
        <p className="text-sm text-text-secondary">{t("editor.empty")}</p>
      ) : (
        <Table
          caption={t("stages_editor.title")}
          columns={[
            { key: "name", label: t("stages_editor.name") },
            { key: "share", label: t("stages_editor.share"), numeric: true },
            { key: "due_date", label: t("stages_editor.due_date") },
            { key: "amount", label: t("stages_editor.amount"), numeric: true },
            { key: "actions", label: t("editor.actions") },
          ]}
          rows={rows.map((row, index) => {
            const stageId = row.id;
            const amount = !dirty && stageId !== null ? amounts.get(stageId) : undefined;
            return {
              name: textCell(row, index, "name", "text"),
              share: textCell(row, index, "share", "decimal"),
              due_date: textCell(row, index, "due_date", "date"),
              amount:
                amount === undefined ? (
                  <span className="font-sans text-text-secondary">{t("stages_editor.amount_pending")}</span>
                ) : (
                  money(amount)
                ),
              actions: (
                <div className="flex flex-wrap gap-1">
                  {stageId !== null && (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={dirty || sending || invoicing !== null}
                      aria-label={t("stages_editor.invoice_for", { name: row.name })}
                      onClick={() => void invoice(stageId)}
                    >
                      {invoicing === stageId ? t("stages_editor.invoicing") : t("stages_editor.invoice")}
                    </Button>
                  )}
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    aria-label={t("editor.remove_row", { row: index + 1 })}
                    onClick={() => remove(index)}
                  >
                    {t("editor.remove")}
                  </Button>
                </div>
              ),
            };
          })}
        />
      )}
      <p className="text-sm text-text-secondary">{t("stages_editor.share_hint")}</p>
      {dirty && start.length > 0 && <p className="text-sm text-text-secondary">{t("stages_editor.save_first")}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" onClick={add}>
          {t("editor.add")}
        </Button>
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("editor.saving") : t("editor.save")}
        </Button>
        {saved && (
          <p role="status" className="text-sm text-text-primary">
            {t("editor.saved")}
          </p>
        )}
      </div>
    </form>
  );
}

// The payment stages of the order: reads GET /orders/{id}/payment-stages and sends the array back by PUT as
// {name, share, due_date}. A saved stage gets its invoice button.
export function PaymentStagesEditor({ orderId }: { orderId: string }) {
  const stages = useApi<StageRow[]>(`/orders/${orderId}/payment-stages`);
  const [saved, setSaved] = useState(false);
  const title = t("stages_editor.title");
  // While a read is under way the block says so: after a save the form starts again from the new read.
  return (
    <section aria-label={title} className="min-w-0">
      <Block title={title} state={stages} empty={() => false} emptyText={t("editor.empty")}>
        {(data) => (
          <StagesForm
            orderId={orderId}
            stages={data}
            saved={saved}
            onEdit={() => setSaved(false)}
            onSaved={() => {
              setSaved(true);
              stages.reload();
            }}
          />
        )}
      </Block>
    </section>
  );
}
