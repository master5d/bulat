import { Button } from "@desops/ui-kit/components/button";
import { useId, useRef, useState } from "react";

import { ErrorLine } from "../components/block";
import { decimalText, type Failure, FieldError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { OriginBadge } from "./badges";
import { minutes } from "./format";
import { reasonText, useInquiryForm } from "./save";
import type { OperationsPositionInput, QuoteOperation } from "./types";

type OperationLine = OperationsPositionInput["lines"][number];
type LineDraft = Omit<OperationLine, "loads"> & { loads: string; key: number };
const EMPTY_LINE: Omit<LineDraft, "key"> = {
  operation_id: "", program_minutes: "0", program_origin: "expert",
  default_minutes: null, loads: "", setup_minutes: "0", setup_origin: null,
};
const TIME_ORIGINS = ["program", "expert"] as const;
const LINE_FIELDS = ["operation_id", "program_minutes", "program_origin", "default_minutes", "loads", "setup_minutes", "setup_origin"];
const POSITION_FIELDS = ["title", "quantity", "lines", "compare_quantities", "fixture_amount", "material_mode", "material_amount"];

function count(text: string): number | null {
  const value = Number(text);
  return /^\d+$/.test(text.trim()) && Number.isSafeInteger(value) && value > 0 ? value : null;
}

function countList(text: string): number[] | null {
  if (text.trim() === "") return [];
  const parsed = text.split(",").map(count);
  return parsed.every((value) => value !== null) ? parsed : null;
}

function lineMode(line: LineDraft, operation: QuoteOperation | undefined) {
  return operation?.mode ?? (line.loads === "" ? "per_piece" : "per_load");
}

function OperationFields({ line, row, operations, inquiryDate, fields, onChange, onRemove }: {
  line: LineDraft;
  row: number;
  operations: QuoteOperation[];
  inquiryDate: string;
  fields: Failure["fields"];
  onChange: (patch: Partial<LineDraft>) => void;
  onRemove: () => void;
}) {
  const id = useId();
  const operation = operations.find(({ id }) => id === line.operation_id);
  const perLoad = lineMode(line, operation) === "per_load";
  const rate = operation?.rates.filter(({ valid_from }) => valid_from <= inquiryDate)
    .reduce<QuoteOperation["rates"][number] | undefined>((latest, rate) =>
      latest === undefined || latest.valid_from < rate.valid_from ? rate : latest, undefined);
  const fieldProps = (field: string) => ({ id: `${id}-${field}`, error: fields[`${line.key}.${field}`] });
  const rowError = fields[`${line.key}.lines`];
  const rowErrorId = `${id}-lines-error`;
  const time = (field: "program_minutes" | "setup_minutes" | "default_minutes", label: string, placeholder?: string) => (
    <FormField {...fieldProps(field)} label={label}>
      {(aria) => <TextInput {...aria} value={line[field] ?? ""} inputMode="decimal" placeholder={placeholder}
        onChange={(event) => onChange({ [field]: event.target.value })} />}
    </FormField>
  );
  const origin = (field: "program_origin" | "setup_origin") => (
    <FormField {...fieldProps(field)} label={t(`inquiry.edit.${field}`)}>
      {(aria) => (
        <Select {...aria} value={line[field] ?? ""} onChange={(event) => {
          const selected = TIME_ORIGINS.find((value) => value === event.target.value);
          onChange(field === "setup_origin" ? { setup_origin: selected ?? null } : { program_origin: selected ?? "expert" });
        }}>
          {field === "setup_origin" && <option value="">{t("inquiry.header.no_selection")}</option>}
          {TIME_ORIGINS.map((value) => <option key={value} value={value}>{t(`inquiry.origin.${value}`)}</option>)}
        </Select>
      )}
    </FormField>
  );

  return (
    <fieldset tabIndex={-1} aria-invalid={rowError === undefined ? undefined : true}
      aria-describedby={rowError === undefined ? undefined : rowErrorId}
      className="min-w-0 space-y-2 border-t border-surface-variant pt-3">
      <legend className="text-sm font-medium">{t("inquiry.edit.operation_row", { number: row })}</legend>
      <FieldError id={rowErrorId} text={rowError} />
      <FormField {...fieldProps("operation_id")} label={t("inquiry.edit.operation_id")}>
        {(aria) => (
          <Select {...aria} value={line.operation_id} onChange={(event) => {
            const operation_id = event.target.value;
            const next = operations.find(({ id }) => id === operation_id);
            onChange({ operation_id, default_minutes: null, loads: next?.mode === "per_load" ? line.loads : "" });
          }}>
            <option value="">{t("inquiry.header.no_selection")}</option>
            {operation === undefined && line.operation_id !== "" && (
              <option value={line.operation_id} disabled>{t("inquiry.edit.unavailable", { value: line.operation_id })}</option>
            )}
            {operations.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
          </Select>
        )}
      </FormField>
      <div className="grid gap-2 sm:grid-cols-2">
        {time("program_minutes", t(perLoad ? "inquiry.edit.program_batch" : "inquiry.edit.program_piece"))}
        {origin("program_origin")}
        <div className="space-y-1">
          {time("default_minutes", t(perLoad ? "inquiry.edit.default_load" : "inquiry.edit.default_piece"),
            rate === undefined ? undefined : minutes(rate.default_minutes))}
          <OriginBadge origin={line.default_minutes ? "expert" : "reference"} />
        </div>
        {perLoad && (
          <FormField {...fieldProps("loads")} label={t("inquiry.edit.loads")}>
            {(aria) => <TextInput {...aria} value={line.loads} inputMode="numeric" onChange={(event) => onChange({ loads: event.target.value })} />}
          </FormField>
        )}
        {time("setup_minutes", t("inquiry.edit.setup_minutes"))}
        {origin("setup_origin")}
      </div>
      <Button type="button" size="sm" variant="ghost" onClick={onRemove}>{t("inquiry.edit.delete_operation")}</Button>
    </fieldset>
  );
}

type Props = {
  value: OperationsPositionInput;
  operations: QuoteOperation[];
  onSubmit: (value: OperationsPositionInput) => Promise<void>;
  position?: number;
  inquiryDate?: string;
};

export function OperationsForm({ value, operations, onSubmit, position = 1, inquiryDate = "9999-12-31" }: Props) {
  const id = useId();
  const nextKey = useRef(value.lines.length);
  const [lines, setLines] = useState<LineDraft[]>(() => value.lines.map((line, key) => ({ ...line, key, loads: String(line.loads ?? "") })));
  const [texts, setTexts] = useState({
    title: value.title,
    quantity: String(value.quantity),
    fixture_amount: value.fixture_amount,
    material_amount: value.material_amount,
    compare_quantities: value.compare_quantities.join(", "),
  });
  const [materialMode, setMaterialMode] = useState(value.material_mode);
  const shopMetal = materialMode === "shop";
  const { formProps, failure, unplacedReason, sending, clearFields } = useInquiryForm((fields): OperationsPositionInput => {
    const title = texts.title.trim();
    const quantity = count(texts.quantity);
    const compare_quantities = countList(texts.compare_quantities);
    const material_amount = shopMetal ? decimalText(texts.material_amount) : "0";
    if (title === "") fields.title = t("field.missing");
    if (quantity === null) fields.quantity = t("inquiry.edit.whole_positive");
    if (compare_quantities === null) fields.compare_quantities = t("inquiry.edit.compare_invalid");
    else if (new Set(compare_quantities).size !== compare_quantities.length) fields.compare_quantities = reasonText("duplicate");
    if (material_amount === "") fields.material_amount = t("field.missing");

    const submittedLines = lines.map((line): OperationLine => {
      const operation = operations.find(({ id }) => id === line.operation_id);
      const perLoad = lineMode(line, operation) === "per_load";
      const loads = perLoad ? count(line.loads) : null;
      const program_minutes = decimalText(line.program_minutes);
      const setup_minutes = decimalText(line.setup_minutes) || "0";
      if (line.operation_id === "") fields[`${line.key}.operation_id`] = t("field.missing");
      if (program_minutes === "") fields[`${line.key}.program_minutes`] = t("field.missing");
      if (perLoad && loads === null) fields[`${line.key}.loads`] = t("inquiry.edit.whole_positive");
      return {
        operation_id: line.operation_id, program_minutes, program_origin: line.program_origin,
        default_minutes: decimalText(line.default_minutes ?? "") || null, loads, setup_minutes, setup_origin: line.setup_origin,
      };
    });
    return {
      method: "operations", title, quantity: quantity ?? 0, compare_quantities: compare_quantities ?? [],
      fixture_amount: decimalText(texts.fixture_amount) || "0", material_mode: materialMode, material_amount, lines: submittedLines,
    };
  }, onSubmit, ({ position: invalidPosition, line, field }) => {
    if (invalidPosition !== position) return null;
    if (line === null) {
      return POSITION_FIELDS.includes(field) && (field !== "material_amount" || shopMetal) ? field : null;
    }
    const draft = lines[line - 1];
    if (draft === undefined) return null;
    if (field === "lines") return `${draft.key}.lines`;
    if (!LINE_FIELDS.includes(field)) return null;
    const operation = operations.find(({ id }) => id === draft.operation_id);
    return field !== "loads" || lineMode(draft, operation) === "per_load" ? `${draft.key}.${field}` : null;
  });

  const input = (field: keyof typeof texts, label: string, inputMode?: "numeric" | "decimal") => (
    <FormField id={`${id}-${field}`} label={label} error={failure.fields[field]}>
      {(aria) => <TextInput {...aria} value={texts[field]} inputMode={inputMode}
        onChange={(event) => setTexts((previous) => ({ ...previous, [field]: event.target.value }))} />}
    </FormField>
  );

  function addOperation() {
    const line = { ...EMPTY_LINE, key: nextKey.current++ };
    setLines((previous) => [...previous, line]);
  }

  function removeOperation(key: number) {
    setLines((previous) => previous.filter((line) => line.key !== key));
    clearFields((field) => field.startsWith(`${key}.`));
  }

  return (
    <form {...formProps} className="space-y-3">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      {unplacedReason !== null && <p className="text-sm">{unplacedReason}</p>}
      <fieldset disabled={sending} className="grid min-w-0 gap-3">
        <div className="grid gap-3 sm:grid-cols-2">
          {input("title", t("inquiry.header.title"))}
          {input("quantity", t("inquiry.edit.quantity"), "numeric")}
        </div>
        <FormField id={`${id}-lines`} error={failure.fields.lines}>
          {(aria) => (
            <fieldset {...aria} tabIndex={-1} className="grid min-w-0 gap-3">
              <legend className="sr-only">{t("inquiry.edit.operations")}</legend>
              {lines.map((line, index) => (
                <OperationFields key={line.key} row={index + 1} {...{ line, operations, inquiryDate }} fields={failure.fields}
                  onChange={(patch) => setLines((previous) => previous.map((current) => current.key === line.key ? { ...current, ...patch } : current))}
                  onRemove={() => removeOperation(line.key)} />
              ))}
              <div><Button type="button" size="sm" variant="outline" onClick={addOperation}>{t("inquiry.edit.add_operation")}</Button></div>
            </fieldset>
          )}
        </FormField>
        <div className="grid gap-3 sm:grid-cols-2">
          {input("fixture_amount", t("inquiry.line.fixture"), "decimal")}
          {input("compare_quantities", t("inquiry.card.runs"))}
          <FormField id={`${id}-material_mode`} label={t("inquiry.line.metal_position")} error={failure.fields.material_mode}>
            {(aria) => (
              <Select {...aria} value={materialMode} onChange={(event) => setMaterialMode(event.target.value as typeof materialMode)}>
                <option value="none">{t("inquiry.edit.no_metal")}</option>
                <option value="shop">{t("inquiry.edit.shop_metal_amount")}</option>
                <option value="customer">{t("inquiry.card.metal.mode.customer")}</option>
              </Select>
            )}
          </FormField>
          {shopMetal && input("material_amount", t("inquiry.edit.shop_metal_amount"), "decimal")}
        </div>
      </fieldset>
      <Button type="submit" size="sm" disabled={sending}>{t(sending ? "editor.saving" : "editor.save")}</Button>
    </form>
  );
}
