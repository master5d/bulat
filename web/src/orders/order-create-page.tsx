import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";

import { apiFetch } from "../api/client";
import { type ApiState, reloadReads, useApi } from "../api/use-api";
import { Block, type BlockState, ErrorLine } from "../components/block";
import { decimalText, type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { percentShare } from "../lib/percent";
import type { Order } from "./order-card";

type Named = { id: string; name: string };
type Lists = { entities: Named[]; counterparties: Named[] };

// The fields of OrderInput as the form keeps them: text, exactly as typed.
type Values = {
  number: string;
  title: string;
  legal_entity_id: string;
  counterparty_id: string;
  price_net: string;
  vat_rate: string;
  estimate_date: string;
  mass_t: string;
};
type Name = keyof Values;
type TextName = Exclude<Name, "legal_entity_id" | "counterparty_id">;

const EMPTY: Values = {
  number: "",
  title: "",
  legal_entity_id: "",
  counterparty_id: "",
  price_net: "",
  vat_rate: "",
  estimate_date: "",
  mass_t: "",
};
const NAMES = Object.keys(EMPTY) as Name[];
const DECIMAL: ReadonlySet<Name> = new Set<Name>(["price_net", "mass_t"]);
// Column lengths of orders.number and orders.title: a longer text would fail in the database without a field.
const NUMBER_MAX = 32;
const TITLE_MAX = 255;

// The POST body: money and the rate go as strings ("1250000.00"), never through Number; the rate is typed in percent
// and goes as the share (20 → "0.2"). An empty field is not sent: a required one comes back as a 422 "missing" at its
// field, an optional one takes the server default. A rate with more than two places is an error at the field.
function bodyOf(values: Values): { body: Partial<Values>; fields: Record<string, string> } {
  const body: Partial<Values> = {};
  const fields: Record<string, string> = {};
  for (const name of NAMES) {
    if (name === "vat_rate") {
      const { share, error } = percentShare(values[name]);
      if (error !== undefined) fields[name] = error;
      else if (share !== "") body[name] = share;
      continue;
    }
    const text = DECIMAL.has(name) ? decimalText(values[name]) : values[name].trim();
    if (text !== "") body[name] = text;
  }
  return { body, fields };
}

// Two reads, one block: it waits for both and fails with the first error; retry repeats the failed reads, or both
// when the drawing of the form failed. While a read is under way the block waits, so a new answer gets a fresh body.
function combine(entities: ApiState<Named[]>, counterparties: ApiState<Named[]>): BlockState<Lists> {
  const error = entities.error ?? counterparties.error;
  const data =
    error === null && entities.data !== null && counterparties.data !== null
      ? { entities: entities.data, counterparties: counterparties.data }
      : null;
  return {
    loading: error === null && (data === null || entities.loading || counterparties.loading),
    error,
    data,
    reload: () => reloadReads([entities, counterparties]),
  };
}

const HINTS: Partial<Record<TextName, () => string>> = {
  price_net: () => t("order_form.money_hint"),
  vat_rate: () => t("order_form.vat_rate_hint"),
  estimate_date: () => t("order_form.estimate_date_hint"),
  mass_t: () => t("order_form.mass_t_hint"),
};

function OrderForm({ lists, labelledBy }: { lists: Lists; labelledBy: string }) {
  const id = useId();
  const navigate = useNavigate();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<Values>(EMPTY);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  function set(name: Name, value: string) {
    setValues((previous) => ({ ...previous, [name]: value }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const { body, fields } = bodyOf(values);
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      const created = await apiFetch<Order>("/orders", { method: "POST", json: body });
      navigate(`/orders/${created.id}`);
    } catch (caught) {
      setFailure(failureOf(caught, (path) => (NAMES as string[]).includes(path)));
      setSending(false);
    }
  }

  const field = (name: Name) => ({ id: `${id}-${name}`, error: failure.fields[name] });
  const text = (
    name: TextName,
    extra: { inputMode?: "decimal"; type?: "date"; required?: boolean; maxLength?: number } = {},
  ) => (
    <FormField {...field(name)} label={t(`order_form.${name}`)} hint={HINTS[name]?.()}>
      {(aria) => (
        <TextInput {...aria} {...extra} value={values[name]} onChange={(event) => set(name, event.target.value)} />
      )}
    </FormField>
  );
  const choice = (name: "legal_entity_id" | "counterparty_id", label: string, options: Named[], none: string) => (
    <FormField {...field(name)} label={label} hint={options.length === 0 ? none : undefined}>
      {(aria) => (
        <Select {...aria} required value={values[name]} onChange={(event) => set(name, event.target.value)}>
          <option value="">{t("order_form.choose")}</option>
          {options.map((option) => (
            <option key={option.id} value={option.id}>
              {option.name}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  );

  return (
    <form ref={formRef} aria-labelledby={labelledBy} noValidate onSubmit={submit} className="flex flex-col gap-4">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {text("number", { required: true, maxLength: NUMBER_MAX })}
        {text("title", { required: true, maxLength: TITLE_MAX })}
        {choice("legal_entity_id", t("order_form.legal_entity"), lists.entities, t("order_form.no_legal_entities"))}
        {choice("counterparty_id", t("order_form.counterparty"), lists.counterparties, t("order_form.no_counterparties"))}
        {text("price_net", { inputMode: "decimal", required: true })}
        {text("vat_rate", { inputMode: "decimal", required: true })}
        {text("estimate_date", { type: "date" })}
        {text("mass_t", { inputMode: "decimal" })}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("order_form.sending") : t("order_form.submit")}
        </Button>
      </div>
    </form>
  );
}

// /orders/new for owner and staff (the whole cockpit stands behind RequireRole). After 201 the card of the new order.
export function OrderCreatePage() {
  const headingId = useId();
  const entities = useApi<Named[]>("/legal-entities");
  const counterparties = useApi<Named[]>("/counterparties");
  return (
    <div className="flex max-w-3xl flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 id={headingId} className="text-lg font-semibold text-text-primary">
          {t("screen.order_new")}
        </h1>
        <Link to="/orders" className="ml-auto text-sm text-primary underline underline-offset-2">
          {t("order_form.back")}
        </Link>
      </div>
      <Block
        title={t("order_form.block")}
        state={combine(entities, counterparties)}
        empty={() => false}
        emptyText={t("block.empty")}
      >
        {(lists) => <OrderForm lists={lists} labelledBy={headingId} />}
      </Block>
    </div>
  );
}
