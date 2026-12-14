import { Button } from "@desops/ui-kit/components/button";
import { useId, useState } from "react";

import { ErrorLine } from "../components/block";
import { decimalText } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { tonnes } from "./format";
import { reasonText, useInquiryForm } from "./save";
import type { Tariff, TonnagePositionInput } from "./types";

export type MarkChoice = { mark: string; mass_t: string | null; occupied: boolean };

type Props = {
  value: TonnagePositionInput;
  tariffs: Tariff[];
  marks: MarkChoice[];
  onSubmit: (value: TonnagePositionInput) => Promise<void>;
  position?: number;
};

export function TonnageForm({ value, tariffs, marks, onSubmit, position = 1 }: Props) {
  const id = useId();
  const [draft, setDraft] = useState(value);
  const [manualMass, setManualMass] = useState(value.mass_t ?? "");
  const products = [...new Set(tariffs.map(({ product_type }) => product_type))];
  const classes = [...new Set(tariffs.filter(({ product_type }) => product_type === draft.product_type)
    .map(({ class_name }) => class_name))];
  const fromParts = draft.mass_source === "parts";
  const sortedMarks = [...marks].sort((a, b) => a.mark.localeCompare(b.mark, "ru"));
  const { formProps, failure, unplacedReason, sending } = useInquiryForm((fields): TonnagePositionInput => {
    const title = draft.title.trim();
    const mass_t = fromParts ? null : decimalText(manualMass);
    const selected = fromParts ? draft.marks : [];
    if (title === "") fields.title = t("field.missing");
    if (draft.product_type === "") fields.product_type = t("field.missing");
    if (draft.class_name === "") fields.class_name = t("field.missing");
    if (draft.alt_class_name !== null && draft.class_name === draft.alt_class_name) {
      fields.alt_class_name = reasonText("duplicate");
    }
    if (fromParts && selected.length === 0) fields.marks = t("inquiry.edit.mark_required");
    if (mass_t === "") fields.mass_t = t("field.missing");
    return { ...draft, title, mass_t, marks: selected };
  }, onSubmit, ({ position: invalidPosition, line, field }) => {
    const visible = ["title", "product_type", "class_name", "alt_class_name", "mass_source", fromParts ? "marks" : "mass_t"];
    return invalidPosition === position && line === null && visible.includes(field) ? field : null;
  });

  function change(patch: Partial<TonnagePositionInput>) {
    setDraft((previous) => ({ ...previous, ...patch }));
  }

  function toggle(mark: string, checked: boolean) {
    setDraft((previous) => ({
      ...previous, marks: checked ? [...previous.marks, mark] : previous.marks.filter((selected) => selected !== mark),
    }));
  }

  const fieldProps = (field: string) => ({ id: `${id}-${field}`, error: failure.fields[field] });
  const choice = (field: "product_type" | "class_name" | "alt_class_name", choices: string[], set: (next: string) => void) => {
    const current = draft[field] ?? "";
    return (
      <FormField {...fieldProps(field)} label={t(`inquiry.edit.${field}`)}>
        {(aria) => (
          <Select {...aria} value={current} onChange={(event) => set(event.target.value)}>
            <option value="">{t("inquiry.header.no_selection")}</option>
            {current !== "" && !choices.includes(current) && (
              <option value={current} disabled>{t("inquiry.edit.unavailable", { value: current })}</option>
            )}
            {choices.map((name) => <option key={name} value={name}>{name}</option>)}
          </Select>
        )}
      </FormField>
    );
  };

  return (
    <form {...formProps} className="space-y-3">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      {unplacedReason !== null && <p className="text-sm">{unplacedReason}</p>}
      <fieldset disabled={sending} className="grid min-w-0 gap-3">
        <FormField {...fieldProps("title")} label={t("inquiry.header.title")}>
          {(aria) => <TextInput {...aria} value={draft.title} onChange={(event) => change({ title: event.target.value })} />}
        </FormField>
        <div className="grid gap-3 sm:grid-cols-2">
          {choice("product_type", products, (product_type) => change({ product_type, class_name: "", alt_class_name: null }))}
          {choice("class_name", classes, (class_name) => change({ class_name }))}
          {choice("alt_class_name", classes, (name) => change({ alt_class_name: name || null }))}
        </div>
        <FormField {...fieldProps("mass_source")} label={t("inquiry.edit.mass_source")}>
          {(aria) => (
            <Select {...aria} value={draft.mass_source} onChange={(event) =>
              change({ mass_source: event.target.value === "manual" ? "manual" : "parts" })}>
              <option value="parts">{t("inquiry.edit.parts")}</option>
              <option value="manual">{t("inquiry.origin.manual")}</option>
            </Select>
          )}
        </FormField>
        {fromParts ? (
          <FormField {...fieldProps("marks")}>
            {(aria) => (
              <fieldset {...aria} tabIndex={-1} className="space-y-1">
                <legend className="text-sm font-medium">{t("inquiry.edit.marks")}</legend>
                {marks.length === 0 && <p className="text-dense text-text-secondary">{t("inquiry.card.metal.no_parts")}</p>}
                {sortedMarks.map(({ mark, mass_t, occupied }) => (
                  <label key={mark} className="flex items-center gap-2 text-dense">
                    <input type="checkbox" checked={draft.marks.includes(mark)} disabled={occupied}
                      onChange={(event) => toggle(mark, event.target.checked)} />
                    <span>{mark}</span>{" "}
                    {mass_t === null ? <span className="text-text-secondary">{t("inquiry.edit.mark_mass_unavailable")}</span> : (
                      <span className="font-mono tabular-nums">{t("inquiry.card.tonnes", { mass: tonnes(mass_t) })}</span>
                    )}
                    {occupied && <>{" "}<span className="text-text-secondary">{t("inquiry.edit.mark_occupied")}</span></>}
                  </label>
                ))}
              </fieldset>
            )}
          </FormField>
        ) : (
          <FormField {...fieldProps("mass_t")} label={t("inquiry.edit.mass_t")}>
            {(aria) => <TextInput {...aria} inputMode="decimal" value={manualMass} onChange={(event) => setManualMass(event.target.value)} />}
          </FormField>
        )}
      </fieldset>
      <Button type="submit" size="sm" disabled={sending}>{t(sending ? "editor.saving" : "editor.save")}</Button>
    </form>
  );
}
