import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { type ApiState, reloadReads, useApi } from "../api/use-api";
import { Block, type BlockState, ErrorLine } from "../components/block";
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

// A row of GET /orders/{id}/sections: the fields of OrderSectionInput plus completed_at, which is read-only.
type PlanRow = {
  section_id: string;
  position: number;
  norm_hours: string;
  planned_rate: string | null;
  planned_quantity: string | null;
  unit: string | null;
  planned_start: string | null;
  planned_end: string | null;
  completed_at: string | null;
};
type ShopSection = { id: string; name: string; position: number };
type Data = { plan: PlanRow[]; shop: ShopSection[] };

// The editable text of a row: null shows as "" in its input and "" goes back as null. position is kept as read.
type Draft = {
  section_id: string;
  position: number;
  norm_hours: string;
  planned_rate: string;
  planned_quantity: string;
  unit: string;
  planned_start: string;
  planned_end: string;
  done: boolean;
};
type Editable = "section_id" | "norm_hours" | "planned_rate" | "planned_quantity" | "unit" | "planned_start" | "planned_end";
type TextField = Exclude<Editable, "section_id">;

const EDITABLE: readonly string[] = [
  "section_id",
  "norm_hours",
  "planned_rate",
  "planned_quantity",
  "unit",
  "planned_start",
  "planned_end",
];

function draftOf(row: PlanRow): Draft {
  return {
    section_id: row.section_id,
    position: row.position,
    norm_hours: row.norm_hours,
    planned_rate: row.planned_rate ?? "",
    planned_quantity: row.planned_quantity ?? "",
    unit: row.unit ?? "",
    planned_start: row.planned_start ?? "",
    planned_end: row.planned_end ?? "",
    done: row.completed_at !== null,
  };
}

function orNull(text: string): string | null {
  return text === "" ? null : text;
}

// The PUT body: the read fields under their own names, completed_at taken off (the server keeps it by section).
function bodyOf(rows: Draft[]) {
  return rows.map((row) => ({
    section_id: row.section_id,
    position: row.position,
    norm_hours: decimalText(row.norm_hours),
    planned_rate: orNull(decimalText(row.planned_rate)),
    planned_quantity: orNull(decimalText(row.planned_quantity)),
    unit: orNull(row.unit.trim()),
    planned_start: orNull(row.planned_start),
    planned_end: orNull(row.planned_end),
  }));
}

// Widths of the cell controls: a full-width input in an auto-layout table would take its own default width.
const WIDTH: Record<"decimal" | "text" | "date", string> = {
  decimal: "h-8 w-24 text-right",
  text: "h-8 w-16",
  date: "h-8 w-36",
};
// Column length of order_sections.unit: a longer text would fail in the database without a field.
const UNIT_MAX = 16;

// Two reads, one block. While a read is under way the block says so: after a save the form starts again from the
// new read instead of keeping its own copy. Retry repeats the failed reads, or both when the drawing failed.
function combine(plan: ApiState<PlanRow[]>, shop: ApiState<ShopSection[]>): BlockState<Data> {
  const error = plan.error ?? shop.error;
  const data = error === null && plan.data !== null && shop.data !== null ? { plan: plan.data, shop: shop.data } : null;
  return {
    loading: error === null && (data === null || plan.loading || shop.loading),
    error,
    data,
    reload: () => reloadReads([plan, shop]),
  };
}

type FormProps = Data & { orderId: string; saved: boolean; onEdit: () => void; onSaved: () => void };

function SectionsForm({ orderId, plan, shop, saved, onEdit, onSaved }: FormProps) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [rows, setRows] = useState<Draft[]>(() => plan.map(draftOf));
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  const known = new Set(shop.map((section) => section.id));
  const free = shop.filter((section) => !rows.some((row) => row.section_id === section.id));

  function change(index: number, patch: Partial<Draft>) {
    setRows((previous) => previous.map((row, at) => (at === index ? { ...row, ...patch } : row)));
    onEdit();
  }

  // A new row takes the first shop section the plan does not have yet: the server refuses a section twice.
  function add() {
    const section = free[0];
    if (section === undefined) return;
    const position = rows.reduce((top, row) => Math.max(top, row.position), 0) + 1;
    setRows((previous) => [
      ...previous,
      {
        section_id: section.id,
        position,
        norm_hours: "",
        planned_rate: "",
        planned_quantity: "",
        unit: "",
        planned_start: "",
        planned_end: "",
        done: false,
      },
    ]);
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
      await apiFetch(`/orders/${orderId}/sections`, { method: "PUT", json: bodyOf(rows) });
      onSaved();
    } catch (caught) {
      // A 422 path of the array body ("0.planned_end") goes to its cell; any other one goes above the form.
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
  const textCell = (row: Draft, index: number, field: TextField, kind: "decimal" | "text" | "date") => (
    <FormField {...cell(index, field)}>
      {(aria) => (
        <TextInput
          {...aria}
          aria-label={label(t(`sections_editor.${field}`), index)}
          type={kind === "date" ? "date" : "text"}
          inputMode={kind === "decimal" ? "decimal" : undefined}
          maxLength={field === "unit" ? UNIT_MAX : undefined}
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
      {shop.length === 0 && <p className="text-sm text-text-secondary">{t("sections_editor.no_shop_sections")}</p>}
      {rows.length === 0 ? (
        <p className="text-sm text-text-secondary">{t("editor.empty")}</p>
      ) : (
        <Table
          caption={t("sections_editor.title")}
          columns={[
            { key: "section", label: t("sections_editor.section") },
            { key: "norm_hours", label: t("sections_editor.norm_hours"), numeric: true },
            { key: "planned_rate", label: t("sections_editor.planned_rate"), numeric: true },
            { key: "planned_quantity", label: t("sections_editor.planned_quantity"), numeric: true },
            { key: "unit", label: t("sections_editor.unit") },
            { key: "planned_start", label: t("sections_editor.planned_start") },
            { key: "planned_end", label: t("sections_editor.planned_end") },
            { key: "state", label: t("sections_editor.state") },
            { key: "actions", label: t("editor.actions") },
          ]}
          rows={rows.map((row, index) => ({
            section: (
              <FormField {...cell(index, "section_id")}>
                {(aria) => (
                  <Select
                    {...aria}
                    aria-label={label(t("sections_editor.section"), index)}
                    className="h-8 w-40"
                    value={row.section_id}
                    onChange={(event) => change(index, { section_id: event.target.value })}
                  >
                    {!known.has(row.section_id) && (
                      <option value={row.section_id}>{t("sections_editor.section_unknown", { id: row.section_id })}</option>
                    )}
                    {shop.map((section) => (
                      <option key={section.id} value={section.id}>
                        {section.name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            ),
            norm_hours: textCell(row, index, "norm_hours", "decimal"),
            planned_rate: textCell(row, index, "planned_rate", "decimal"),
            planned_quantity: textCell(row, index, "planned_quantity", "decimal"),
            unit: textCell(row, index, "unit", "text"),
            planned_start: textCell(row, index, "planned_start", "date"),
            planned_end: textCell(row, index, "planned_end", "date"),
            state: row.done ? (
              <StatusBadge tone="good" label={t("sections_editor.done")} />
            ) : (
              <StatusBadge tone="neutral" label={t("sections_editor.not_done")} />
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
      <p className="text-sm text-text-secondary">{t("sections_editor.rate_hint")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" disabled={free.length === 0} onClick={add}>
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

// The plan of the order by section: reads GET /orders/{id}/sections and sends the array back by PUT under the same
// names, without completed_at. Section names and choices come from /sections.
export function SectionsEditor({ orderId }: { orderId: string }) {
  const plan = useApi<PlanRow[]>(`/orders/${orderId}/sections`);
  const shop = useApi<ShopSection[]>("/sections");
  const [saved, setSaved] = useState(false);
  const title = t("sections_editor.title");
  return (
    <section aria-label={title} className="min-w-0">
      <Block title={title} state={combine(plan, shop)} empty={() => false} emptyText={t("editor.empty")}>
        {(data) => (
          <SectionsForm
            orderId={orderId}
            plan={data.plan}
            shop={data.shop}
            saved={saved}
            onEdit={() => setSaved(false)}
            onSaved={() => {
              setSaved(true);
              plan.reload();
            }}
          />
        )}
      </Block>
    </section>
  );
}
