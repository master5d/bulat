import { Button } from "@desops/ui-kit/components/button";
import { useId, useState } from "react";

import { ApiError, apiFetch } from "../api/client";
import { reloadReads, useApi } from "../api/use-api";
import { useShopDate } from "../app/shop-date";
import { BlockFrame, ErrorLine } from "../components/block";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { StatusBadge } from "../components/status-badge";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { formatDate } from "../lib/format";
import type { Order } from "./order-card";

type MetaPatch = Partial<Pick<Order, "ready_by" | "responsible_user_id" | "order_type_id">>;
type AssignableUser = { id: string; display_name: string };
type TypeOption = { id: string; name: string; archived: boolean };

const FIELDS = ["ready_by", "responsible_user_id", "order_type_id"] as const;
const GRID = "grid grid-cols-1 gap-3 sm:grid-cols-3";

function Overdue({ readyBy, status, today }: { readyBy: string | null; status: Order["status"]; today: string | null }) {
  if (readyBy === null || today === null || status === "closed" || readyBy >= today) return null;
  return <StatusBadge tone="warning" label={t("order.meta.overdue")} />;
}

export function OrderDeadline({ readyBy, status, today }: { readyBy: string | null; status: Order["status"]; today: string | null }) {
  if (readyBy === null) return <>{t("order.meta.no_value")}</>;
  return (
    <span className="flex flex-col gap-1">
      <time dateTime={readyBy} className="whitespace-nowrap tabular-nums">{formatDate(readyBy)}</time>
      <Overdue readyBy={readyBy} status={status} today={today} />
    </span>
  );
}

function ReadOnlyMeta({ order }: { order: Order }) {
  const { on } = useShopDate();
  const values = {
    ready_by: <OrderDeadline readyBy={order.ready_by ?? null} status={order.status} today={on} />,
    responsible_user_id: order.responsible_name ?? t("order.meta.no_value"),
    order_type_id: order.order_type_name ?? t("order.meta.no_value"),
  };
  return (
    <dl className={GRID}>
      {FIELDS.map((field) => (
        <div key={field} className="min-w-0 text-sm">
          <dt className="text-text-secondary">{t(`order.meta.${field}`)}</dt>
          <dd className="mt-1 text-text-primary">{values[field]}</dd>
        </div>
      ))}
    </dl>
  );
}

function EditMeta({ order }: { order: Order }) {
  const id = useId();
  const { on } = useShopDate();
  const users = useApi<AssignableUser[]>("/users/assignable");
  const types = useApi<TypeOption[]>("/order-types?include_archived=true");
  const [saved, setSaved] = useState(order);
  const [draft, setDraft] = useState<MetaPatch>({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const dirty = Object.keys(draft).length > 0;
  const lookupError = users.error ?? types.error;

  function value(field: (typeof FIELDS)[number]) {
    return field in draft ? draft[field] ?? "" : saved[field] ?? "";
  }

  function change(field: (typeof FIELDS)[number], text: string) {
    const next = text === "" ? null : text;
    setDraft((previous) => {
      const updated = { ...previous };
      if (next === (saved[field] ?? null)) delete updated[field];
      else updated[field] = next;
      return updated;
    });
    setError(null);
  }

  async function save() {
    if (!dirty || pending) return;
    setPending(true);
    setError(null);
    try {
      setSaved(await apiFetch<Order>(`/orders/${order.id}/meta`, { method: "PATCH", json: draft }));
      setDraft({});
    } catch (caught) {
      setError(caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null));
    } finally {
      setPending(false);
    }
  }

  return (
    <form className="flex flex-col gap-3" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <div className={GRID}>
        <div className="flex min-w-0 flex-col gap-1">
          <FormField id={`${id}-ready`} label={t("order.meta.ready_by")} error={undefined}>
            {(aria) => (
              <TextInput {...aria} type="date" value={value("ready_by")} disabled={pending}
                onChange={(event) => change("ready_by", event.currentTarget.value)} />
            )}
          </FormField>
          <Overdue readyBy={saved.ready_by ?? null} status={saved.status} today={on} />
        </div>
        <FormField id={`${id}-responsible`} label={t("order.meta.responsible_user_id")} error={undefined}>
          {(aria) => (
            <Select {...aria} value={value("responsible_user_id")} disabled={pending || users.loading || users.data === null}
              onChange={(event) => change("responsible_user_id", event.currentTarget.value)}>
              <option value="">{t("order.meta.no_responsible")}</option>
              {saved.responsible_user_id != null && !users.data?.some((user) => user.id === saved.responsible_user_id) && (
                <option value={saved.responsible_user_id}>{saved.responsible_name ?? t("order.meta.no_value")}</option>
              )}
              {users.data?.map((user) => <option key={user.id} value={user.id}>{user.display_name}</option>)}
            </Select>
          )}
        </FormField>
        <FormField id={`${id}-type`} label={t("order.meta.order_type_id")} error={undefined}>
          {(aria) => (
            <Select {...aria} value={value("order_type_id")} disabled={pending || types.loading || types.data === null}
              onChange={(event) => change("order_type_id", event.currentTarget.value)}>
              <option value="">{t("order.meta.no_type")}</option>
              {saved.order_type_id != null && !types.data?.some((type) => type.id === saved.order_type_id) && (
                <option value={saved.order_type_id}>{saved.order_type_name ?? t("order.meta.no_value")}</option>
              )}
              {types.data?.filter((type) => !type.archived || type.id === saved.order_type_id).map((type) => (
                <option key={type.id} value={type.id}>
                  {type.archived ? t("order.meta.archived_option", { name: type.name }) : type.name}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
      {(users.loading || types.loading) && <p role="status" className="text-sm text-text-secondary">{t("block.loading")}</p>}
      {error !== null ? <ErrorLine error={error} onRetry={() => { void save(); }} /> : lookupError !== null && (
        <ErrorLine error={lookupError} onRetry={() => reloadReads([users, types])} />
      )}
      <Button type="submit" size="sm" className="self-start" disabled={!dirty || pending}>
        {t(pending ? "order.meta.saving" : "order.meta.save")}
      </Button>
    </form>
  );
}

export function OrderMetaBlock({ order, canEdit }: { order: Order; canEdit: boolean }) {
  return (
    <BlockFrame title={t("order.meta.title")}>
      {canEdit ? <EditMeta key={order.id} order={order} /> : <ReadOnlyMeta order={order} />}
    </BlockFrame>
  );
}
