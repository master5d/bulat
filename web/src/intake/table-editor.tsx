import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useCallback, useId, useState } from "react";

import { Checkbox } from "../components/checkbox";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { fieldLabel } from "./labels";
import { EditorError, useApplied } from "./row-editor";
import {
  type ApplyOps,
  type FillEmptyField,
  INTAKE_FIELDS,
  ELEMENT_FIELDS,
  type IntakeEditView,
  type IntakeField,
  type IntakeTable,
} from "./types";

const FILL_EMPTY_FIELDS: readonly FillEmptyField[] = ["steel", "standard", "profile"];

const MAX_MARK_COUNT = 100000;

// What the server asks of a mapping (valid_mapping): these fields, and the weight or the row total.
const REQUIRED_FIELDS: readonly IntakeField[] = ["position", "profile", "steel", "length", "quantity"];

// Whole 1…100000, or null for nothing typed; undefined when what was typed is not that.
function parseMarkCount(raw: string): number | null | undefined {
  const text = raw.trim();
  if (text === "") return null;
  if (!/^\d+$/.test(text)) return undefined;
  const value = Number(text);
  return value >= 1 && value <= MAX_MARK_COUNT ? value : undefined;
}

function MarkForm({ table, apply, locked }: { table: IntakeTable; apply: ApplyOps; locked: boolean }) {
  const id = useId();
  const [mark, setMark] = useState(table.mark ?? "");
  const [count, setCount] = useState(table.mark_count === null ? "" : String(table.mark_count));
  const [noMark, setNoMark] = useState(table.no_mark === true);
  const [markError, setMarkError] = useState<string | undefined>(undefined);
  const [countError, setCountError] = useState<string | undefined>(undefined);
  const { sending, error, run } = useApplied(apply);

  async function save() {
    if (noMark) {
      setMarkError(undefined);
      setCountError(undefined);
      await run([{ op: "set_mark", table: table.id, mark: null, mark_count: null, no_mark: true }]);
      return;
    }
    const markCount = parseMarkCount(count);
    if (markCount === undefined) {
      setCountError(t("intake.table.mark_count_error"));
      return;
    }
    setCountError(undefined);
    const text = mark.trim();
    if (text === "" && markCount !== null) {
      setMarkError(t("intake.table.mark_needed_error"));
      return;
    }
    setMarkError(undefined);
    await run([{ op: "set_mark", table: table.id, mark: text === "" ? null : text, mark_count: markCount, no_mark: false }]);
  }

  return (
    <div className="flex flex-wrap items-start gap-3">
      <FormField id={`${id}-mark`} label={t("intake.table.mark_field")} error={markError}>
        {(aria) => (
          <TextInput {...aria} className="h-8 w-40" disabled={noMark} value={noMark ? "" : mark} onChange={(event) => {
              setMark(event.target.value);
              setMarkError(undefined);
            }} />
        )}
      </FormField>
      <FormField id={`${id}-count`} label={t("intake.table.mark_count_field")} error={countError}>
        {(aria) => (
          <TextInput
            {...aria}
            inputMode="numeric"
            className="h-8 w-32 text-right font-mono tabular-nums"
            disabled={noMark}
            value={noMark ? "" : count}
            onChange={(event) => {
              setCount(event.target.value);
              setCountError(undefined);
            }}
          />
        )}
      </FormField>
      <div className="flex flex-col gap-1 self-end">
        <Checkbox
          label={t("intake.table.no_mark_field")}
          checked={noMark}
          onChange={(event) => {
            setNoMark(event.target.checked);
            setMarkError(undefined);
            setCountError(undefined);
          }}
        />
      </div>
      <Button type="button" size="sm" variant="outline" className="self-end" disabled={locked || sending} onClick={() => void save()}>
        {t("intake.table.mark_save")}
      </Button>
      <EditorError text={error} />
    </div>
  );
}

function skippedText(item: IntakeEditView["remember_skipped"][number]): string {
  if (item.reason === "truncated") return t("intake.skipped.truncated", { count: item.count });
  return t("intake.skipped.text", { header: item.header, reason: t(`intake.skipped.${item.reason}`) });
}

export type ColumnChoices = ReturnType<typeof useColumnChoices>;

// The field chosen for each column of an unknown table, and what the choice lacks: the state lives with the table, the
// selects stand in the column headers and the form below keeps the verdict.
export function useColumnChoices(table: IntakeTable) {
  const [kind, setKind] = useState<"spec" | "elements">("spec");
  const fields: readonly IntakeField[] = kind === "elements" ? ELEMENT_FIELDS : INTAKE_FIELDS;
  const [choices, setChoices] = useState<(IntakeField | "")[]>(() =>
    table.header.map((_, index) => INTAKE_FIELDS.find((field) => table.mapping?.[field] === index) ?? ""),
  );
  const choose = useCallback((index: number, value: IntakeField | "") => {
    setChoices((previous) => previous.map((choice, at) => (at === index ? value : choice)));
  }, []);
  const chosen = choices.filter((choice): choice is IntakeField => choice !== "");
  const incomplete = kind === "elements"
    ? !chosen.includes("mark") || !(chosen.includes("total") || (chosen.includes("weight") && chosen.includes("quantity")))
    : !REQUIRED_FIELDS.every((field) => chosen.includes(field)) || !(chosen.includes("weight") || chosen.includes("total"));
  const repeated = fields.filter((field) => chosen.filter((choice) => choice === field).length > 1);
  return { choices, choose, chosen, incomplete, repeated, kind, fields, setKind: (next: "spec" | "elements") => { setKind(next); setChoices(table.header.map(() => "")); } };
}

export function ColumnSelect({ header, index, value, onChange, disabled, fields }: {
  fields: readonly IntakeField[]; header: string; index: number; value: IntakeField | ""; onChange: (value: IntakeField | "") => void; disabled: boolean;
}) {
  const id = useId();
  return (
    <FormField id={id} error={undefined}>
      {(aria) => (
        <Select
          {...aria}
          aria-label={t("intake.map.column", { header: header === "" ? t("intake.col.cell", { n: index + 1 }) : header })}
          className="h-8 w-full min-w-32"
          disabled={disabled}
          value={value}
          onChange={(event) => onChange(event.target.value as IntakeField | "")}
        >
          <option value="">{t("intake.map.none")}</option>
          {fields.map((field) => (
            <option key={field} value={field}>{fieldLabel(field)}</option>
          ))}
        </Select>
      )}
    </FormField>
  );
}

function ColumnMapForm({ table, apply, locked, onSkipped, columns }: {
  table: IntakeTable; apply: ApplyOps; locked: boolean; onSkipped: (skipped: IntakeEditView["remember_skipped"]) => void;
  columns: ColumnChoices;
}) {
  const { choices, incomplete, repeated, kind, setKind } = columns;
  const id = useId();
  const [remember, setRemember] = useState(false);
  const { sending, error, run } = useApplied(apply);

  async function save() {
    const mapping: Partial<Record<IntakeField, number>> = {};
    choices.forEach((choice, index) => {
      if (choice !== "") mapping[choice] = index;
    });
    const result = await run([{ op: "map_columns", table: table.id, kind, mapping, remember }]);
    if (result.ok) onSkipped(result.view.remember_skipped);
  }

  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="text-sm font-medium text-text-primary">{t("intake.map.title")}</legend>
      <FormField id={id} label={t("intake.kind.label")} error={undefined}>{(aria) => <Select {...aria} value={kind} disabled={locked} onChange={(event) => setKind(event.target.value as "spec" | "elements")}><option value="spec">{t("intake.kind.spec")}</option><option value="elements">{t("intake.kind.elements")}</option></Select>}</FormField>
      {repeated.map((field) => (
        <p key={field} className="text-sm text-text-primary">{t("intake.map.duplicate", { field: fieldLabel(field) })}</p>
      ))}
      {incomplete && <p className="text-sm text-text-secondary">{t(kind === "elements" ? "intake.map.incomplete_elements" : "intake.map.incomplete")}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Checkbox label={t("intake.map.remember")} checked={remember} onChange={(event) => setRemember(event.target.checked)} />
        <Button type="button" size="sm" disabled={locked || sending || repeated.length > 0 || incomplete} onClick={() => void save()}>
          {t("intake.map.save")}
        </Button>
      </div>
      <EditorError text={error} />
    </fieldset>
  );
}

function FillEmptyForm({ table, apply, locked, onClose }: {
  table: IntakeTable; apply: ApplyOps; locked: boolean; onClose: () => void;
}) {
  const id = useId();
  const [field, setField] = useState<FillEmptyField>("steel");
  const [value, setValue] = useState("");
  const { sending, error, run } = useApplied(apply);
  const disabled = locked || sending;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = value.trim();
    if (disabled || trimmed === "") return;
    const result = await run([{ op: "fill_empty", table: table.id, field, value: trimmed }]);
    if (result.ok) onClose();
  }

  return (
    <form noValidate onSubmit={(event) => void submit(event)} className="flex flex-wrap items-end gap-3">
      <FormField id={`${id}-field`} label={t("intake.fill_empty.field")} error={undefined}>
        {(aria) => (
          <Select
            {...aria}
            className="h-8 w-40"
            disabled={disabled}
            value={field}
            onChange={(event) => setField(event.target.value as FillEmptyField)}
          >
            {FILL_EMPTY_FIELDS.map((item) => (
              <option key={item} value={item}>{fieldLabel(item)}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField id={`${id}-value`} label={t("intake.fill_empty.value")} error={undefined}>
        {(aria) => (
          <TextInput
            {...aria}
            className="h-8 w-48"
            disabled={disabled}
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        )}
      </FormField>
      <Button type="submit" size="sm" disabled={disabled || value.trim() === ""}>
        {t("intake.fill_empty.submit")}
      </Button>
      <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={onClose}>
        {t("intake.fill_empty.cancel")}
      </Button>
      <EditorError text={error} />
    </form>
  );
}

export function TableEditor({ table, apply, busy, columns }: {
  table: IntakeTable; apply: ApplyOps; busy: boolean; columns: ColumnChoices;
}) {
  const [skipped, setSkipped] = useState<IntakeEditView["remember_skipped"]>([]);
  const [filling, setFilling] = useState(false);
  const { sending, error, run } = useApplied(apply);
  const locked = busy || sending;
  const waiting = table.rows.some((row) => row.origin === "vision" && !row.confirmed && !row.excluded);
  const canFillEmpty = table.kind === "spec" && !table.excluded;
  return (
    <div className="flex flex-col gap-2">
      {table.kind === "spec" && <MarkForm table={table} apply={apply} locked={locked} />}
      {table.kind === "unknown" && (
        <ColumnMapForm table={table} apply={apply} locked={locked} onSkipped={setSkipped} columns={columns} />
      )}
      <div className="flex flex-wrap gap-2">
        {waiting && (
          <Button type="button" size="sm" variant="outline" disabled={locked} onClick={() => void run([{ op: "confirm", table: table.id }])}>
            {t("intake.table.confirm_all")}
          </Button>
        )}
        {canFillEmpty && !filling && (
          <Button type="button" size="sm" variant="outline" disabled={locked} onClick={() => setFilling(true)}>
            {t("intake.fill_empty.open")}
          </Button>
        )}
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={locked}
          onClick={() => void run([{ op: "exclude", table: table.id, excluded: !table.excluded }])}
        >
          {t(table.excluded ? "intake.table.restore" : "intake.table.exclude")}
        </Button>
      </div>
      {canFillEmpty && filling && (
        <FillEmptyForm table={table} apply={apply} locked={locked} onClose={() => setFilling(false)} />
      )}
      <EditorError text={error} />
      {skipped.length > 0 && (
        <div role="status" className="space-y-1 text-sm text-text-primary">
          {skipped.map((item, index) => <p key={index}>{skippedText(item)}</p>)}
        </div>
      )}
    </div>
  );
}
