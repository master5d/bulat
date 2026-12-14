import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";
import { Link } from "react-router";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, ErrorLine } from "../components/block";
import {
  decimalText,
  type Failure,
  failureOf,
  NO_FAILURE,
  rowPaths,
  useFocusFirstInvalid,
} from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { StatusBadge } from "../components/status-badge";
import { Table } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { formatRub, parseKopecks } from "../lib/format";

export type CostKind = "materials" | "purchased" | "subcontract" | "logistics";

// CostKind of the server (bulat.domain.CostKind), in its order: the only choices of the kind list.
export const COST_KINDS: readonly CostKind[] = ["materials", "purchased", "subcontract", "logistics"];

// A row of GET /orders/{id}/cost-lines; CostLineInput of the PUT is kind and amount only.
type CostLineRow = { id: string; kind: CostKind; amount: string; note: string | null; source: "manual" | "cutting" };
type Draft = { kind: CostKind; amount: string };
type Editable = keyof Draft;

const EDITABLE: readonly string[] = ["kind", "amount"];

// The PUT body: id and note of the read lines are taken off; the server keeps no note on a line it replaces.
function bodyOf(rows: Draft[]) {
  return rows.map((row) => ({ kind: row.kind, amount: decimalText(row.amount) }));
}

type FormProps = { orderId: string; lines: CostLineRow[]; saved: boolean; onEdit: () => void; onSaved: () => void };

function CuttingLine({ orderId, line }: { orderId: string; line: CostLineRow }) {
  const amount = formatRub(parseKopecks(line.amount), { kopecks: true });
  const note = line.note ?? t("cost_lines_editor.cutting_variant_unknown");
  return (
    <p className="text-sm text-text-primary">
      {t("cost_lines_editor.cutting_summary_start", { note, amount })}
      <Link to={`/orders/${orderId}?tab=materials`} className="text-primary underline underline-offset-2">
        {t("cost_lines_editor.cutting_link")}
      </Link>
      {t("cost_lines_editor.cutting_summary_end")}
    </p>
  );
}

function CostLinesForm({ orderId, lines, saved, onEdit, onSaved }: FormProps) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [rows, setRows] = useState<Draft[]>(() => lines.map((line) => ({ kind: line.kind, amount: line.amount })));
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);
  // PUT takes no note, so saving drops the notes the lines have: said before it happens, not after.
  const notes = lines.some((line) => line.note !== null && line.note !== "");

  function change(index: number, patch: Partial<Draft>) {
    setRows((previous) => previous.map((row, at) => (at === index ? { ...row, ...patch } : row)));
    onEdit();
  }

  function add() {
    setRows((previous) => [...previous, { kind: COST_KINDS[0] as CostKind, amount: "" }]);
    onEdit();
  }

  function remove(index: number) {
    setRows((previous) => previous.filter((_, at) => at !== index));
    onEdit();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(`/orders/${orderId}/cost-lines`, { method: "PUT", json: bodyOf(rows) });
      onSaved();
    } catch (caught) {
      setFailure(failureOf(caught, rowPaths(rows.length, EDITABLE)));
    } finally {
      setSending(false);
    }
  }

  const label = (column: string, index: number) => t("editor.cell", { column, row: index + 1 });
  const cell = (index: number, field: Editable) => ({
    id: `${id}-${index}-${field}`,
    error: failure.fields[`${index}.${field}`],
  });

  return (
    <form ref={formRef} noValidate onSubmit={submit} className="flex flex-col gap-3">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      {notes && <StatusBadge tone="warning" label={t("cost_lines_editor.notes_dropped")} />}
      {rows.length === 0 ? (
        <p className="text-sm text-text-secondary">{t("editor.empty")}</p>
      ) : (
        <Table
          caption={t("cost_lines_editor.title")}
          columns={[
            { key: "kind", label: t("cost_lines_editor.kind") },
            { key: "amount", label: t("cost_lines_editor.amount"), numeric: true },
            { key: "actions", label: t("editor.actions") },
          ]}
          rows={rows.map((row, index) => ({
            kind: (
              <FormField {...cell(index, "kind")}>
                {(aria) => (
                  <Select
                    {...aria}
                    aria-label={label(t("cost_lines_editor.kind"), index)}
                    className="h-8 w-48"
                    value={row.kind}
                    onChange={(event) => change(index, { kind: event.target.value as CostKind })}
                  >
                    {COST_KINDS.map((kind) => (
                      <option key={kind} value={kind}>
                        {t(`cost_kind.${kind}`)}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            ),
            amount: (
              <FormField {...cell(index, "amount")}>
                {(aria) => (
                  <TextInput
                    {...aria}
                    aria-label={label(t("cost_lines_editor.amount"), index)}
                    inputMode="decimal"
                    className="h-8 w-36 text-right"
                    value={row.amount}
                    onChange={(event) => change(index, { amount: event.target.value })}
                  />
                )}
              </FormField>
            ),
            actions: (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                aria-label={t("editor.remove_row", { row: index + 1 })}
                onClick={() => remove(index)}
              >
                {t("editor.remove")}
              </Button>
            ),
          }))}
        />
      )}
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

// The estimate cost lines of the order: reads GET /orders/{id}/cost-lines and sends the array back by PUT as
// {kind, amount}; the kind is chosen from CostKind only.
export function CostLinesEditor({ orderId }: { orderId: string }) {
  const lines = useApi<CostLineRow[]>(`/orders/${orderId}/cost-lines`);
  const [saved, setSaved] = useState(false);
  const title = t("cost_lines_editor.title");
  // While a read is under way the block says so: after a save the form starts again from the new read.
  return (
    <section aria-label={title} className="min-w-0">
      <Block title={title} state={lines} empty={() => false} emptyText={t("editor.empty")}>
        {(data) => {
          const cutting = data.find((line) => line.source === "cutting");
          return (
            <div className="flex flex-col gap-3">
              {cutting !== undefined && <CuttingLine orderId={orderId} line={cutting} />}
              <CostLinesForm
                orderId={orderId}
                // The cutting line is kept by the server through a PUT; sent back it would be added again as a manual one.
                lines={data.filter((line) => line.source !== "cutting")}
                saved={saved}
                onEdit={() => setSaved(false)}
                onSaved={() => {
                  setSaved(true);
                  lines.reload();
                }}
              />
            </div>
          );
        }}
      </Block>
    </section>
  );
}
