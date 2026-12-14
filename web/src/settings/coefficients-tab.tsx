import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Table, type TableColumn } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { percentShare } from "../lib/percent";
import { dayText, takenAt } from "./settings-format";

// A row of GET /coefficients, in the order of valid_from (the oldest first, as the server sends them). The shares come
// as strings with four places ("0.3000").
type Coefficients = { id: string; valid_from: string; payroll_charges: string; overhead: string };

const COLUMNS: TableColumn[] = [
  { key: "valid_from", label: t("settings.coefficients.valid_from") },
  { key: "payroll_charges", label: t("settings.coefficients.payroll_charges"), numeric: true },
  { key: "overhead", label: t("settings.coefficients.overhead"), numeric: true },
];

const SHARE = /^(\d+)(?:\.(\d+))?$/;
const NBSP = String.fromCharCode(0xa0);

// "0.3020" → "30,2 %": the share becomes whole ten-thousandths (bigint) and is shown to a hundredth of a percent, so two
// coefficients that differ by less than a whole percent do not look the same; no Number on the way. A share in another
// form is shown as it came.
function shareText(share: string): string {
  const match = SHARE.exec(share);
  if (match === null) return share;
  const [, whole, fraction = ""] = match;
  if (fraction.length > 4 && !/^0+$/.test(fraction.slice(4))) return share;
  const units = BigInt(whole as string) * 10000n + BigInt(fraction.slice(0, 4).padEnd(4, "0"));
  const rest = (units % 100n).toString().padStart(2, "0").replace(/0+$/, "");
  return `${units / 100n}${rest === "" ? "" : `,${rest}`}${NBSP}%`;
}

type Texts = { valid_from: string; payroll_charges: string; overhead: string };
type Name = keyof Texts;

const EMPTY: Texts = { valid_from: "", payroll_charges: "", overhead: "" };
const FIELDS: readonly string[] = ["valid_from", "payroll_charges", "overhead"];
// The server keeps a share from 0 to 5 (ge=0, le=5): its refusal is said at the field as the bound in percent.
const BOUNDS: Readonly<Record<string, string>> = {
  less_than_equal: t("settings.coefficients.less_than_equal"),
  greater_than_equal: t("settings.coefficients.greater_than_equal"),
};

// The POST body {valid_from, payroll_charges, overhead}: the owner types percents (30 is 30 %), the API takes shares
// (0.3), moved as strings, never through Number; an empty field is not sent and comes back as a 422 "missing" at its
// field. A percent with more than two places is an error at its field before the send.
function bodyOf(texts: Texts): { body: Record<string, string>; fields: Record<string, string> } {
  const body: Record<string, string> = {};
  const fields: Record<string, string> = {};
  if (texts.valid_from !== "") body.valid_from = texts.valid_from;
  for (const name of ["payroll_charges", "overhead"] as const) {
    const { share, error } = percentShare(texts[name]);
    if (error !== undefined) fields[name] = error;
    else if (share !== "") body[name] = share;
  }
  return { body, fields };
}

// New coefficients are a new row from their day: the history is not edited after the fact, as in the API.
function CoefficientsForm({ onAdded }: { onAdded: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [texts, setTexts] = useState<Texts>(EMPTY);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [added, setAdded] = useState(false);
  useFocusFirstInvalid(formRef, failure);

  function setText(name: Name, value: string) {
    setTexts((previous) => ({ ...previous, [name]: value }));
    setAdded(false);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const { body, fields } = bodyOf(texts);
    if (Object.keys(fields).length > 0) {
      setAdded(false);
      setFailure({ fields, form: null });
      return;
    }
    setSending(true);
    setFailure(NO_FAILURE);
    setAdded(false);
    try {
      await apiFetch("/coefficients", { method: "POST", json: body });
      setTexts(EMPTY);
      setAdded(true);
      onAdded();
    } catch (caught) {
      const failed = failureOf(caught, (path) => FIELDS.includes(path), BOUNDS);
      // valid_from is unique: a taken day comes back as a 409 conflict and is said at the day field.
      setFailure(takenAt(failed, "valid_from", t("settings.coefficients.taken")));
    } finally {
      setSending(false);
    }
  }

  const share = (name: "payroll_charges" | "overhead") => (
    <FormField
      id={`${id}-${name}`}
      label={t(`settings.coefficients.${name}`)}
      hint={t("settings.coefficients.share_hint")}
      error={failure.fields[name]}
    >
      {(aria) => (
        <TextInput
          {...aria}
          required
          inputMode="decimal"
          value={texts[name]}
          onChange={(event) => setText(name, event.target.value)}
        />
      )}
    </FormField>
  );

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={t("settings.coefficients.new")}
      onSubmit={submit}
      className="flex flex-col gap-3"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <p className="text-sm text-text-secondary">{t("settings.history_hint")}</p>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <FormField id={`${id}-valid_from`} label={t("settings.coefficients.valid_from")} error={failure.fields.valid_from}>
          {(aria) => (
            <TextInput
              {...aria}
              type="date"
              required
              value={texts.valid_from}
              onChange={(event) => setText("valid_from", event.target.value)}
            />
          )}
        </FormField>
        {share("payroll_charges")}
        {share("overhead")}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("settings.adding") : t("settings.coefficients.add")}
        </Button>
        {added && (
          <p role="status" className="text-sm text-text-primary">
            {t("settings.added")}
          </p>
        )}
      </div>
    </form>
  );
}

// Cost coefficients: payroll charges and overhead as percents of the direct payroll (shares in the API), each row in force from its day.
export function CoefficientsTab() {
  const coefficients = useApi<Coefficients[]>("/coefficients");
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Block
        title={t("settings.coefficients.title")}
        state={coefficients}
        empty={(data) => data.length === 0}
        emptyText={t("settings.coefficients.empty")}
      >
        {(data) => (
          <Table
            caption={t("settings.coefficients.title")}
            columns={COLUMNS}
            rows={data.map((item) => ({
              valid_from: <span className="tabular-nums">{dayText(item.valid_from)}</span>,
              payroll_charges: shareText(item.payroll_charges),
              overhead: shareText(item.overhead),
            }))}
          />
        )}
      </Block>
      <BlockFrame title={t("settings.coefficients.new")}>
        <CoefficientsForm onAdded={coefficients.reload} />
      </BlockFrame>
    </div>
  );
}
