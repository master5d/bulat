import { Button } from "@desops/ui-kit/components/button";
import { type ComponentProps, type FormEvent, type ReactNode, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { useShopDate } from "../app/shop-date";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { decimalText, type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { Table, type TableColumn } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import type { Tariff } from "../inquiries/types";
import { formatRub, parseKopecks } from "../lib/format";
import { shiftPercent } from "../lib/percent";
import { dayText } from "./settings-format";

type FieldErrors = Failure["fields"];
type Request = { path: string; json: Record<string, string | null> };
const DECIMAL = /^(?:\d+(?:\.\d*)?|\.\d+)$/;
const NUMBERS = "font-mono tabular-nums";

export function quoteText(data: FormData, name: string, errors?: FieldErrors): string {
  const value = String(data.get(name) ?? "").trim();
  if (errors !== undefined && value === "") errors[name] = t("field.missing");
  return value;
}

export function quoteDecimal(data: FormData, name: string, errors: FieldErrors, positive = false): string {
  const value = decimalText(quoteText(data, name, errors));
  if (value !== "" && (!DECIMAL.test(value) || (positive && !/[1-9]/.test(value)))) {
    errors[name] = t(positive ? "settings.quote.positive" : "settings.quote.nonnegative");
  }
  return value;
}

// Both reference endpoints store whole kopecks.
export function quoteMoney(value: string): string {
  return formatRub(parseKopecks(value), { kopecks: true });
}

export function newestFirst<T extends { valid_from: string }>(history: T[]): T[] {
  return [...history].sort((a, b) => b.valid_from.localeCompare(a.valid_from));
}

export function effectiveOn<T extends { valid_from: string }>(history: T[], on: string | null): T | undefined {
  return on === null ? undefined : history.find((row) => row.valid_from <= on);
}

export function QuoteChangeHint() {
  const { error } = useShopDate();
  return (
    <div className="space-y-1 text-sm text-text-secondary">
      <p>{t("settings.quote.change_hint")}</p>
      {error !== null && <p role="status">{t("settings.quote.shop_date_unavailable")}</p>}
    </div>
  );
}

export function QuoteInput({
  label, error, hint, ...input
}: Omit<ComponentProps<typeof TextInput>, "id"> & { label: string; error?: string; hint?: string }) {
  const id = useId();
  return (
    <FormField id={id} label={label} error={error} hint={hint}>
      {(aria) => <TextInput {...input} {...aria} />}
    </FormField>
  );
}

type QuoteReferenceFormProps = {
  label: string;
  button: string;
  fields: readonly string[];
  request: (data: FormData, errors: FieldErrors) => Request;
  method?: "POST" | "PUT";
  onSaved?: () => void;
  children: (errors: FieldErrors) => ReactNode;
};

export function QuoteReferenceForm({
  label, button, fields, request, method = "POST", onSaved, children,
}: QuoteReferenceFormProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const inFlight = useRef(false);
  const [sending, setSending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    const form = event.currentTarget;
    const errors: FieldErrors = {};
    const { path, json } = request(new FormData(form), errors);
    setSaved(false);
    if (Object.keys(errors).length > 0) {
      setFailure({ fields: errors, form: null });
      return;
    }

    inFlight.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(path, { method, json });
      if (method === "POST") form.reset();
      setSaved(true);
      onSaved?.();
    } catch (caught) {
      setFailure(failureOf(caught, (field) => fields.includes(field)));
    } finally {
      inFlight.current = false;
      setSending(false);
    }
  }

  return (
    <form ref={formRef} aria-label={label} noValidate onSubmit={submit} onChange={() => setSaved(false)}>
      <fieldset disabled={sending} className="flex min-w-0 flex-col gap-3">
        {failure.form !== null && <ErrorLine error={failure.form} />}
        {children(failure.fields)}
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={sending}>
            {sending ? t(method === "PUT" ? "editor.saving" : "settings.adding") : button}
          </Button>
          {saved && (
            <p role="status" className="text-sm text-text-primary">
              {t(method === "PUT" ? "editor.saved" : "settings.added")}
            </p>
          )}
        </div>
      </fieldset>
    </form>
  );
}

const TARIFFS = "/settings/tariffs";
const TARIFF_COLUMNS: TableColumn[] = [
  { key: "class", label: t("settings.tariffs.class_name") },
  { key: "price", label: t("settings.tariffs.current_price"), numeric: true },
  { key: "history", label: t("settings.tariffs.history") },
];
const TARIFF_FIELDS = ["product_type", "class_name", "description", "valid_from", "price_per_t"];

function groupTariffs(tariffs: Tariff[]) {
  const products = new Map<string, Map<string, Tariff[]>>();
  for (const tariff of tariffs) {
    let classes = products.get(tariff.product_type);
    if (classes === undefined) {
      classes = new Map();
      products.set(tariff.product_type, classes);
    }
    const history = classes.get(tariff.class_name);
    if (history === undefined) classes.set(tariff.class_name, [tariff]);
    else history.push(tariff);
  }
  for (const classes of products.values()) {
    for (const [name, history] of classes) classes.set(name, newestFirst(history));
  }
  return products;
}

function TariffTables({ tariffs, on }: { tariffs: Tariff[]; on: string | null }) {
  return (
    <div className="space-y-4">
      {[...groupTariffs(tariffs)].map(([product, classes]) => (
        <div key={product}>
          <h3 className="mb-1 text-sm font-medium text-text-primary">{product}</h3>
          <Table
            caption={product}
            columns={TARIFF_COLUMNS}
            rows={[...classes].map(([name, history]) => {
              const current = effectiveOn(history, on);
              return {
                class: (
                  <>
                    <div>{name}</div>
                    {current?.description && <div className="text-text-secondary">{current.description}</div>}
                  </>
                ),
                price: current === undefined
                  ? <span className="font-sans text-text-secondary">{on === null ? "—" : t("settings.quote.no_current")}</span>
                  : quoteMoney(current.price_per_t),
                history: (
                  <details className="py-1">
                    <summary className="cursor-pointer">{t("settings.tariffs.history")}</summary>
                    <ul className="space-y-1 pt-1">
                      {history.map((value) => (
                        <li key={value.id}>
                          <span className={NUMBERS}>{dayText(value.valid_from)} · {quoteMoney(value.price_per_t)}</span>
                          {value.description && <div className="text-text-secondary">{value.description}</div>}
                        </li>
                      ))}
                    </ul>
                  </details>
                ),
              };
            })}
          />
        </div>
      ))}
    </div>
  );
}

function TariffForm({ tariffs, on, reload }: { tariffs: Tariff[]; on: string | null; reload: () => void }) {
  const id = useId();
  const [selectedId, setSelectedId] = useState("");
  const classes = [...groupTariffs(tariffs).values()].flatMap((product) =>
    [...product.values()].map((history) => ({ id: history.at(-1)!.id, value: effectiveOn(history, on) ?? history[0]! })),
  );
  const selected = classes.find((entry) => entry.id === selectedId)?.value;
  const title = t("settings.tariffs.new");

  function request(data: FormData, errors: FieldErrors): Request {
    return {
      path: TARIFFS,
      json: {
        product_type: quoteText(data, "product_type", errors),
        class_name: quoteText(data, "class_name", errors),
        description: quoteText(data, "description") || null,
        valid_from: quoteText(data, "valid_from", errors),
        price_per_t: quoteDecimal(data, "price_per_t", errors),
      },
    };
  }

  return (
    <BlockFrame title={title}>
      <QuoteReferenceForm
        label={title}
        button={t("settings.tariffs.add")}
        fields={TARIFF_FIELDS}
        request={request}
        onSaved={() => {
          setSelectedId("");
          reload();
        }}
      >
        {(errors) => (
          <>
            {classes.length > 0 && (
              <FormField id={id} label={t("settings.tariffs.class_for_value")} error={undefined}>
                {(aria) => (
                  <Select {...aria} value={selectedId} onChange={(event) => setSelectedId(event.target.value)}>
                    <option value="">{t("settings.tariffs.new_class")}</option>
                    {classes.map(({ id: classId, value }) => (
                      <option key={classId} value={classId}>
                        {t("settings.tariffs.class_option", { product: value.product_type, class: value.class_name })}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
            )}
            <div key={selectedId} className="grid gap-3 sm:grid-cols-2">
              <QuoteInput
                name="product_type" label={t("settings.tariffs.product_type")} error={errors.product_type}
                maxLength={128} defaultValue={selected?.product_type} readOnly={selected !== undefined} required
              />
              <QuoteInput
                name="class_name" label={t("settings.tariffs.class_name")} error={errors.class_name}
                maxLength={128} defaultValue={selected?.class_name} readOnly={selected !== undefined} required
              />
              <div className="sm:col-span-2">
                <QuoteInput
                  name="description" label={t("settings.tariffs.description")} error={errors.description}
                  defaultValue={selected?.description ?? ""}
                />
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <QuoteInput
                name="valid_from" label={t("settings.quote.valid_from")} error={errors.valid_from} type="date" required
              />
              <QuoteInput
                name="price_per_t" label={t("settings.material_rules.price_per_tonne")} error={errors.price_per_t}
                inputMode="decimal" required
              />
            </div>
          </>
        )}
      </QuoteReferenceForm>
    </BlockFrame>
  );
}

function QuoteDefault({ name }: { name: "load_factor" | "metal_markup" | "km_waste" }) {
  const markup = name !== "load_factor";
  const path = markup ? "/settings/metal-markup" : "/settings/load-factor";
  const state = useApi<Record<typeof name, string>>(path);
  const title = t(`settings.tariffs.${name}`);

  return (
    <Block title={title} state={state} empty={() => false} emptyText={t("settings.quote.no_current")}>
      {(data) => (
        <QuoteReferenceForm
          label={title}
          button={t("editor.save")}
          fields={[name]}
          method="PUT"
          request={(values, errors) => {
            const value = quoteDecimal(values, name, errors, !markup);
            const fraction = value.split(".")[1] ?? "";
            if (name === "km_waste" && errors[name] === undefined && Number(value) > 50) errors[name] = t("settings.tariffs.km_waste_range");
            if (errors[name] === undefined && fraction.length > (markup ? 2 : 4)) {
              errors[name] = t(markup ? "settings.tariffs.metal_markup_precision" : "settings.tariffs.load_factor_precision");
            }
            return { path, json: { [name]: markup && errors[name] === undefined ? shiftPercent(value, -2) : value } };
          }}
        >
          {(errors) => {
            const value = markup ? shiftPercent(data[name] ?? "0", 2) : data[name].replace(/(\.\d{2,}?)0+$/, "$1");
            return (
              <QuoteInput
                name={name} label={title} error={errors[name]} inputMode="decimal" className={NUMBERS} required
                hint={markup ? undefined : t("settings.tariffs.load_factor_hint")}
                defaultValue={value.replace(".", ",")}
              />
            );
          }}
        </QuoteReferenceForm>
      )}
    </Block>
  );
}

export function TariffsTab() {
  const tariffs = useApi<Tariff[]>(TARIFFS);
  const { on } = useShopDate();
  return (
    <div className="space-y-4">
      <QuoteChangeHint />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <Block
          title={t("settings.tab.tariffs")}
          state={tariffs}
          empty={(data) => data.length === 0}
          emptyText={t("settings.tariffs.empty")}
        >
          {(data) => <TariffTables tariffs={data} on={on} />}
        </Block>
        <TariffForm tariffs={tariffs.data ?? []} on={on} reload={tariffs.reload} />
        <QuoteDefault name="load_factor" />
        <QuoteDefault name="metal_markup" />
        <QuoteDefault name="km_waste" />
      </div>
    </div>
  );
}
