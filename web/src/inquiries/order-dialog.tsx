import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch, type ApiError, errorText } from "../api/client";
import { useApi } from "../api/use-api";
import { ErrorLine } from "../components/block";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError, decimalText, type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { parseKopecks } from "../lib/format";
import { percentShare } from "../lib/percent";
import type { Order } from "../orders/order-card";
import { fork } from "./format";
import type { InquiryCard } from "./types";

type Named = { id: string; name: string };
type Entity = Named & { vat_mode: "vat" | "usn" };
type OrderValues = Pick<Order, "number" | "counterparty_id" | "legal_entity_id" | "vat_rate" | "price_net">;
type Bounds = { min: string; max: string; low: bigint; high: bigint };
type CreatedOrder = Omit<Order, "inquiry_id" | "inquiry_metal_mode">;
type OrderDialogProps = { card: InquiryCard; onCreated: (order: CreatedOrder) => void; onQuoteChanged?: () => void };
const NUMERIC = "font-mono tabular-nums";

function readBounds(min: unknown, max: unknown): Bounds | null {
  if (typeof min !== "string" || typeof max !== "string") return null;
  try {
    const low = parseKopecks(min);
    const high = parseKopecks(max);
    return low <= high ? { min, max, low, high } : null;
  } catch {
    return null;
  }
}

function rangeError(bounds: Bounds): string {
  return t("inquiry.order.price_range_error", { range: fork(bounds.min, bounds.max) });
}

function rejectedPriceBounds(error: ApiError): Bounds | null {
  if (error.code !== "price_outside_quote" || error.detail === null || typeof error.detail !== "object") return null;
  const { min, max } = error.detail as { min?: unknown; max?: unknown };
  return readBounds(min, max);
}

function orderFailure(error: ApiError, values: OrderValues): Failure {
  if (error.code === "invalid_vat_rate") return { form: null, fields: { vat_rate: errorText(error) } };
  if (error.status === 409 && error.code === "conflict") {
    return { form: null, fields: { number: t("inquiry.order.duplicate_number") } };
  }
  return failureOf(error, (path) => Object.hasOwn(values, path));
}

function validate(values: OrderValues, bounds: Bounds): Record<string, string> {
  const fields: Record<string, string> = {};
  for (const [name, value] of Object.entries(values)) {
    if (value === "") fields[name] = t("field.missing");
  }
  if (values.price_net !== "") {
    try {
      const price = parseKopecks(values.price_net);
      if (price < bounds.low || price > bounds.high) fields.price_net = rangeError(bounds);
      else if (price <= 0n) fields.price_net = t("inquiry.order.price_positive");
    } catch {
      fields.price_net = t("inquiry.order.price_decimal");
    }
  }
  return fields;
}

function OrderForm({ card, onCreated, onQuoteChanged, onClose }: OrderDialogProps & { onClose: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const inFlight = useRef(false);
  const entities = useApi<Entity[]>("/legal-entities");
  const clients = useApi<Named[]>("/counterparties");
  const [serverBounds, setServerBounds] = useState<Bounds | null>(null);
  const bounds = serverBounds ?? readBounds(card.quote?.total_min, card.quote?.total_max);
  const priceHint = bounds !== null && (serverBounds !== null || bounds.low !== bounds.high)
    ? t("inquiry.order.price_range", { range: fork(bounds.min, bounds.max) }) : undefined;
  const [values, setValues] = useState<OrderValues>(() => ({
    number: "",
    counterparty_id: card.inquiry.counterparty_id ?? "",
    legal_entity_id: card.inquiry.legal_entity_id ?? "",
    vat_rate: "",
    price_net: bounds !== null && bounds.low === bounds.high ? bounds.min : "",
  }));
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  const ready = entities.data !== null && clients.data !== null && !entities.loading && !clients.loading;
  const entityList = entities.data ?? [];
  const clientList = clients.data ?? [];
  const entity = entityList.find(({ id }) => id === values.legal_entity_id);
  const client = clientList.find(({ id }) => id === values.counterparty_id);
  const withoutVat = entity?.vat_mode === "usn";
  const vatRate = withoutVat ? "0" : values.vat_rate;

  function set(name: keyof OrderValues, value: string) {
    setValues((previous) => ({ ...previous, [name]: value }));
  }

  function close() {
    if (!inFlight.current) onClose();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || !ready || bounds === null) return;
    // The rate is typed in percent and goes as the share: 20 → "0.2"; without VAT it is "0".
    const rate = percentShare(vatRate);
    const json: OrderValues = {
      number: values.number.trim(), counterparty_id: client?.id ?? "", legal_entity_id: entity?.id ?? "",
      vat_rate: rate.share, price_net: decimalText(values.price_net),
    };
    const fields = validate(json, bounds);
    if (rate.error !== undefined && fields.vat_rate === undefined) fields.vat_rate = rate.error;
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    inFlight.current = true;
    setBusy(true);
    setFailure(NO_FAILURE);
    let created: CreatedOrder;
    try {
      created = await apiFetch<CreatedOrder>(`/inquiries/${encodeURIComponent(card.inquiry.id)}/order`, { method: "POST", json });
    } catch (caught) {
      const error = asApiError(caught);
      const updatedBounds = rejectedPriceBounds(error);
      if (updatedBounds !== null) {
        setServerBounds(updatedBounds);
        setFailure({ form: null, fields: { price_net: rangeError(updatedBounds) } });
        onQuoteChanged?.();
      } else {
        setFailure(orderFailure(error, values));
      }
      inFlight.current = false;
      setBusy(false);
      return;
    }
    onCreated(created);
  }

  const field = (name: keyof OrderValues) => ({ id: `${id}-${name}`, error: failure.fields[name] });
  const choice = (name: "counterparty_id" | "legal_entity_id", label: string, options: Named[], selected: Named | undefined, emptyHint: string) => (
    <FormField {...field(name)} label={label} hint={options.length === 0 ? emptyHint : undefined}>
      {(aria) => <Select {...aria} required value={selected?.id ?? ""} onChange={(event) => set(name, event.target.value)}>
        <option value="">{t("order_form.choose")}</option>
        {options.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
      </Select>}
    </FormField>
  );

  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <DialogContent aria-describedby={undefined} className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader><DialogTitle>{t("order_form.submit")}</DialogTitle></DialogHeader>
        {entities.error !== null && <ErrorLine error={entities.error} onRetry={entities.reload} />}
        {clients.error !== null && <ErrorLine error={clients.error} onRetry={clients.reload} />}
        {(entities.loading || clients.loading) && <p role="status" className="text-sm text-text-secondary">{t("block.loading")}</p>}
        {bounds === null && <p role="alert" className="text-sm text-text-primary">{t("inquiry.order.price_unavailable")}</p>}
        {ready && <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
          {failure.form !== null && <ErrorLine error={failure.form} />}
          <fieldset disabled={busy} className="space-y-3">
            <FormField {...field("number")} label={t("order_form.number")}>
              {(aria) => <TextInput {...aria} required maxLength={32} className={NUMERIC} value={values.number}
                onChange={(event) => set("number", event.target.value)} />}
            </FormField>
            {choice("counterparty_id", t("order_form.counterparty"), clientList, client, t("order_form.no_counterparties"))}
            {choice("legal_entity_id", t("order_form.legal_entity"), entityList, entity, t("order_form.no_legal_entities"))}
            <FormField {...field("vat_rate")} label={t("order_form.vat_rate")}
              hint={t(withoutVat ? "inquiry.order.vat_zero" : "order_form.vat_rate_hint")}>
              {(aria) => <TextInput {...aria} required inputMode="decimal" className={NUMERIC} readOnly={withoutVat} value={vatRate}
                onChange={(event) => set("vat_rate", event.target.value)} />}
            </FormField>
            <FormField {...field("price_net")} label={t("order_form.price_net")} hint={priceHint}>
              {(aria) => <TextInput {...aria} required inputMode="decimal" className={NUMERIC} value={values.price_net}
                onChange={(event) => set("price_net", event.target.value)} />}
            </FormField>
          </fieldset>
          <div className="flex justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={close}>{t("inquiry.edit.cancel")}</Button>
            <Button type="submit" size="sm" disabled={busy || bounds === null}
              onClick={(event) => { if (event.detail > 1) event.preventDefault(); }}>
              {t(busy ? "order_form.sending" : "order_form.submit")}
            </Button>
          </div>
        </form>}
      </DialogContent>
    </Dialog>
  );
}

export function OrderDialog({ card, onCreated, onQuoteChanged }: OrderDialogProps) {
  const [open, setOpen] = useState(false);
  return <>
    <Button type="button" size="sm" onClick={() => setOpen(true)}>{t("order_form.submit")}</Button>
    {open && <OrderForm card={card} onQuoteChanged={onQuoteChanged} onClose={() => setOpen(false)} onCreated={(order) => {
      setOpen(false);
      onCreated(order);
    }} />}
  </>;
}
