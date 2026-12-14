import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, ErrorLine } from "../components/block";
import { FieldError, type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";

type Rule = {
  stock_lengths_mm: number[];
  kerf_mm: number;
  end_trim_mm: number;
  max_splices: number;
  min_piece_mm: number;
  price_per_tonne: string | null;
};

type MaterialRule = Rule & { group: string; steel: string | null };
type MaterialRules = { default: Rule & { flat_allowance: string; splice_price: string }; rules: MaterialRule[] };

type RuleTexts = {
  stock_lengths_mm: string;
  kerf_mm: string;
  end_trim_mm: string;
  max_splices: string;
  min_piece_mm: string;
  price_per_tonne: string;
};

type RuleRow = RuleTexts & { group: string; steel: string };
type Texts = { default: RuleTexts & { flat_allowance: string; splice_price: string }; rules: RuleRow[] };

const FIELDS: readonly (keyof RuleTexts)[] = [
  "stock_lengths_mm",
  "kerf_mm",
  "end_trim_mm",
  "max_splices",
  "min_piece_mm",
  "price_per_tonne",
];
const RULE_COLUMNS: readonly ("group" | "steel" | keyof RuleTexts | "actions")[] = ["group", "steel", ...FIELDS, "actions"];

// The API stores the allowance as a decimal share, but the screen names and edits it as a percentage. This moves the
// decimal point without a floating-point conversion, keeping the API value a string.
function scaleDecimal(raw: string, shift: number): string | null {
  const match = /^(\d+)(?:\.(\d+))?$/.exec(raw);
  if (match === null) return null;
  let digits = `${match[1]}${match[2] ?? ""}`.replace(/^0+/, "") || "0";
  let scale = (match[2] ?? "").length - shift;
  if (scale < 0) {
    digits += "0".repeat(-scale);
    scale = 0;
  }
  if (digits === "0") return "0";
  const value = scale === 0 ? digits : scale < digits.length ? `${digits.slice(0, -scale)}.${digits.slice(-scale)}` : `0.${"0".repeat(scale - digits.length)}${digits}`;
  return value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
}

function ruleTexts(rule: Rule): RuleTexts {
  return {
    stock_lengths_mm: rule.stock_lengths_mm.join(", "),
    kerf_mm: String(rule.kerf_mm),
    end_trim_mm: String(rule.end_trim_mm),
    max_splices: String(rule.max_splices),
    min_piece_mm: String(rule.min_piece_mm),
    price_per_tonne: rule.price_per_tonne ?? "",
  };
}

function textsOf(rules: MaterialRules): Texts {
  return {
    default: {
      ...ruleTexts(rules.default),
      flat_allowance: scaleDecimal(rules.default.flat_allowance, 2) ?? rules.default.flat_allowance,
      splice_price: rules.default.splice_price,
    },
    rules: rules.rules.map((rule) => ({ ...ruleTexts(rule), group: rule.group, steel: rule.steel ?? "" })),
  };
}

function stockLengths(raw: string): number[] | null {
  const values = raw.split(",").map((item) => item.trim());
  if (values.length === 0 || values.some((item) => !/^\d+$/.test(item))) return null;
  const lengths = values.map(Number);
  return lengths.every((item) => item > 0) ? lengths : null;
}

function numericText(raw: string): boolean {
  return raw.trim() !== "" && Number.isFinite(Number(raw));
}

type RuleResult = { rule: Rule | null; errors: Partial<Record<keyof RuleTexts, string>> };

function ruleOf(texts: RuleTexts): RuleResult {
  const errors: Partial<Record<keyof RuleTexts, string>> = {};
  const lengths = stockLengths(texts.stock_lengths_mm);
  if (lengths === null) errors.stock_lengths_mm = t("settings.material_rules.stock_lengths_invalid");
  for (const field of ["kerf_mm", "end_trim_mm", "max_splices", "min_piece_mm"] as const) {
    if (!numericText(texts[field])) errors[field] = t("field.invalid");
  }
  if (texts.price_per_tonne !== "" && !numericText(texts.price_per_tonne)) errors.price_per_tonne = t("field.invalid");
  if (Object.keys(errors).length > 0 || lengths === null) return { rule: null, errors };
  return {
    rule: {
    stock_lengths_mm: lengths,
    kerf_mm: Number(texts.kerf_mm),
    end_trim_mm: Number(texts.end_trim_mm),
    max_splices: Number(texts.max_splices),
    min_piece_mm: Number(texts.min_piece_mm),
    price_per_tonne: texts.price_per_tonne === "" ? null : texts.price_per_tonne,
    },
    errors,
  };
}

function bodyOf(texts: Texts): { body: MaterialRules | null; fields: Record<string, string> } {
  const fields: Record<string, string> = {};
  const defaultRule = ruleOf(texts.default);
  for (const [field, error] of Object.entries(defaultRule.errors)) fields[`default.${field}`] = error;
  const flatAllowance = scaleDecimal(texts.default.flat_allowance, -2);
  if (flatAllowance === null) fields["default.flat_allowance"] = t("field.invalid");
  if (!numericText(texts.default.splice_price)) fields["default.splice_price"] = t("field.invalid");
  const rules: MaterialRule[] = [];
  for (const [index, row] of texts.rules.entries()) {
    const rule = ruleOf(row);
    for (const [field, error] of Object.entries(rule.errors)) fields[`rules.${index}.${field}`] = error;
    if (rule.rule !== null) rules.push({ ...rule.rule, group: row.group, steel: row.steel === "" ? null : row.steel });
  }
  if (Object.keys(fields).length > 0 || defaultRule.rule === null || flatAllowance === null) return { body: null, fields };
  return {
    body: {
      default: {
        ...defaultRule.rule,
        flat_allowance: flatAllowance,
        splice_price: texts.default.splice_price,
      },
      rules,
    },
    fields,
  };
}

function RuleCells({ row, index, onChange, failure }: { row: RuleRow; index: number; onChange: (patch: Partial<RuleRow>) => void; failure: Failure }) {
  const name = (field: keyof RuleRow) => t("editor.cell", { column: t(`settings.material_rules.${field}`), row: index + 1 });
  return (
    <>
      <td className="px-2 py-1">
        <TextInput aria-label={t("settings.material_rules.group")} value={row.group} onChange={(event) => onChange({ group: event.target.value })} />
      </td>
      <td className="px-2 py-1">
        <TextInput aria-label={t("settings.material_rules.steel")} value={row.steel} onChange={(event) => onChange({ steel: event.target.value })} />
      </td>
      {FIELDS.map((field) => (
        <td key={field} className="px-2 py-1">
          {(() => {
            const error = failure.fields[`rules.${index}.${field}`];
            const errorId = `material-rule-${index}-${field}-error`;
            const aria = error === undefined ? {} : { "aria-describedby": errorId, "aria-invalid": true as const };
            return <>
          {field === "max_splices" ? (
            <Select {...aria} aria-label={name(field)} value={row[field]} onChange={(event) => onChange({ [field]: event.target.value })}>
              <option value="0">0</option>
              <option value="1">1</option>
            </Select>
          ) : (
            <TextInput
              {...aria}
              aria-label={name(field)}
              inputMode={field === "price_per_tonne" ? "decimal" : "numeric"}
              value={row[field]}
              onChange={(event) => onChange({ [field]: event.target.value })}
            />
          )}
              <FieldError id={errorId} text={error} />
            </>;
          })()}
        </td>
      ))}
    </>
  );
}

function MaterialRulesForm({ initial }: { initial: MaterialRules }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [texts, setTexts] = useState<Texts>(() => textsOf(initial));
  const [sending, setSending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  function changeDefault(patch: Partial<Texts["default"]>) {
    setTexts((previous) => ({ ...previous, default: { ...previous.default, ...patch } }));
    setSaved(false);
  }

  function changeRule(index: number, patch: Partial<RuleRow>) {
    setTexts((previous) => ({ ...previous, rules: previous.rules.map((row, at) => (at === index ? { ...row, ...patch } : row)) }));
    setSaved(false);
  }

  function addRule() {
    const { flat_allowance: _flatAllowance, splice_price: _splicePrice, ...rule } = texts.default;
    setTexts((previous) => ({ ...previous, rules: [...previous.rules, { ...rule, group: "", steel: "" }] }));
    setSaved(false);
  }

  function removeRule(index: number) {
    setTexts((previous) => ({ ...previous, rules: previous.rules.filter((_, at) => at !== index) }));
    setSaved(false);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const parsed = bodyOf(texts);
    if (parsed.body === null) {
      setFailure({ fields: parsed.fields, form: null });
      return;
    }
    setSending(true);
    setFailure(NO_FAILURE);
    setSaved(false);
    try {
      const response = await apiFetch<MaterialRules>("/settings/material-rules", { method: "PUT", json: parsed.body });
      setTexts(textsOf(response));
      setSaved(true);
    } catch (caught) {
      setFailure(failureOf(caught, () => false));
    } finally {
      setSending(false);
    }
  }

  return (
    <form ref={formRef} noValidate aria-label={t("settings.material_rules.default")} onSubmit={submit} className="flex flex-col gap-4">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
        <FormField id={`${id}-stock`} label={t("settings.material_rules.stock_lengths_mm")} hint={t("settings.material_rules.stock_lengths_hint")} error={failure.fields["default.stock_lengths_mm"]}>
          {(aria) => <TextInput {...aria} inputMode="numeric" value={texts.default.stock_lengths_mm} onChange={(event) => changeDefault({ stock_lengths_mm: event.target.value })} />}
        </FormField>
        {(["kerf_mm", "end_trim_mm", "min_piece_mm"] as const).map((field) => (
          <FormField key={field} id={`${id}-${field}`} label={t(`settings.material_rules.${field}`)} error={failure.fields[`default.${field}`]}>
            {(aria) => <TextInput {...aria} inputMode="numeric" value={texts.default[field]} onChange={(event) => changeDefault({ [field]: event.target.value })} />}
          </FormField>
        ))}
        <FormField id={`${id}-max-splices`} label={t("settings.material_rules.max_splices")} error={failure.fields["default.max_splices"]}>
          {(aria) => (
            <Select {...aria} value={texts.default.max_splices} onChange={(event) => changeDefault({ max_splices: event.target.value })}>
              <option value="0">0</option>
              <option value="1">1</option>
            </Select>
          )}
        </FormField>
        <FormField id={`${id}-price`} label={t("settings.material_rules.price_per_tonne")} hint={t("settings.material_rules.price_hint")} error={failure.fields["default.price_per_tonne"]}>
          {(aria) => <TextInput {...aria} inputMode="decimal" value={texts.default.price_per_tonne} onChange={(event) => changeDefault({ price_per_tonne: event.target.value })} />}
        </FormField>
        <FormField id={`${id}-allowance`} label={t("settings.material_rules.flat_allowance")} error={failure.fields["default.flat_allowance"]}>
          {(aria) => <TextInput {...aria} inputMode="decimal" value={texts.default.flat_allowance} onChange={(event) => changeDefault({ flat_allowance: event.target.value })} />}
        </FormField>
        <FormField id={`${id}-splice-price`} label={t("settings.material_rules.splice_price")} error={failure.fields["default.splice_price"]}>
          {(aria) => <TextInput {...aria} inputMode="decimal" value={texts.default.splice_price} onChange={(event) => changeDefault({ splice_price: event.target.value })} />}
        </FormField>
      </div>

      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold text-text-primary">{t("settings.material_rules.profiles")}</h3>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-dense text-text-primary">
            <thead>
              <tr className="h-8 border-b border-surface-variant">
                {RULE_COLUMNS.map((field) => <th key={field} scope="col" className="px-2 text-left font-medium text-text-secondary">{t(`settings.material_rules.${field}`)}</th>)}
              </tr>
            </thead>
            <tbody>
              {texts.rules.map((row, index) => (
                <tr key={index} className="border-b border-surface-variant last:border-b-0">
                  <RuleCells row={row} index={index} onChange={(patch) => changeRule(index, patch)} failure={failure} />
                  <td className="px-2 py-1">
                    <Button type="button" size="sm" variant="outline" onClick={() => removeRule(index)}>{t("settings.material_rules.remove_rule")}</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div><Button type="button" size="sm" variant="outline" onClick={addRule}>{t("settings.material_rules.add_rule")}</Button></div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>{sending ? t("editor.saving") : t("editor.save")}</Button>
        {saved && <p role="status" className="text-sm text-text-primary">{t("editor.saved")}</p>}
      </div>
      {saved && <p className="text-sm text-text-secondary">{t("settings.material_rules.stale_hint")}</p>}
    </form>
  );
}

export function MaterialRulesTab() {
  const rules = useApi<MaterialRules>("/settings/material-rules");
  return (
    <Block title={t("settings.material_rules.title")} state={rules} empty={() => false} emptyText={t("settings.material_rules.empty")}>
      {(data) => <MaterialRulesForm initial={data} />}
    </Block>
  );
}
