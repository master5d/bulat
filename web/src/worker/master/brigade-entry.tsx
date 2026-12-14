import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { useApi } from "../../api/use-api";
import { useAuth } from "../../auth/auth-context";
import { ErrorLine } from "../../components/block";
import { FieldError } from "../../components/field-error";
import { FormField } from "../../components/form-field";
import { Select } from "../../components/select";
import { TextInput } from "../../components/text-input";
import { t } from "../../i18n/t";
import { newId } from "../new-id";
import { enqueue } from "../queue";

interface WorkerItem {
  id: string;
  full_name: string;
  personnel_no: string;
  section_id: string;
  archived_at: string | null;
}

interface OrderItem {
  id: string;
  number: string;
  title: string;
  status: string;
}

export interface BrigadeEntryProps {
  sectionId: string;
  today: string;
  login?: string;
}

const HOURS_REGEX = /^\d{1,2}(\.\d{1,2})?$/;
const QUANTITY_REGEX = /^\d{1,6}(\.\d{1,3})?$/;
const ZERO_REGEX = /^0+(\.0+)?$/;

export function BrigadeEntry({ sectionId, today, login: propLogin }: BrigadeEntryProps) {
  const { me } = useAuth();
  const login = propLogin ?? me?.login;

  const workersApi = useApi<WorkerItem[]>("/workers");
  const ordersApi = useApi<OrderItem[]>("/worker/orders");

  const [workerId, setWorkerId] = useState("");
  const [orderId, setOrderId] = useState("");
  const [workDate, setWorkDate] = useState(today);
  const previousToday = useRef(today);
  const [hours, setHours] = useState("");
  const [quantity, setQuantity] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [hoursOrQuantityError, setHoursOrQuantityError] = useState<string | null>(null);
  const [hoursError, setHoursError] = useState<string | null>(null);
  const [quantityError, setQuantityError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const previous = previousToday.current;
    previousToday.current = today;
    setWorkDate((current) => (current === previous ? today : current));
  }, [today]);

  const clearErrors = () => {
    setError(null);
    setHoursOrQuantityError(null);
    setHoursError(null);
    setQuantityError(null);
    setSuccess(false);
  };

  const workers = (workersApi.data ?? []).filter(
    (w) => w.section_id === sectionId && !w.archived_at,
  );
  const orders = ordersApi.data ?? [];

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    clearErrors();

    if (!workerId) {
      setError(t("master.brigade.worker_required"));
      return;
    }
    if (!orderId) {
      setError(t("master.brigade.order_required"));
      return;
    }

    const hasHours = Boolean(hours.trim());
    const hasQuantity = Boolean(quantity.trim());

    if ((hasHours && hasQuantity) || (!hasHours && !hasQuantity)) {
      setHoursOrQuantityError(t("master.brigade.hours_or_quantity"));
      return;
    }

    if (hasHours) {
      const h = hours.trim();
      if (!HOURS_REGEX.test(h) || ZERO_REGEX.test(h) || parseFloat(h) > 24) {
        setHoursError(t("master.brigade.hours_invalid"));
        return;
      }
    }

    if (hasQuantity) {
      const q = quantity.trim().replace(",", ".");
      if (!QUANTITY_REGEX.test(q) || ZERO_REGEX.test(q)) {
        setQuantityError(t("master.brigade.quantity_invalid"));
        return;
      }
    }

    setSubmitting(true);
    try {
      const id = newId();
      const body: Record<string, unknown> = {
        id,
        worker_id: workerId,
        order_id: orderId,
        section_id: sectionId,
        source: "master",
        work_date: workDate,
      };

      if (hasHours) {
        body.hours = hours.trim();
      } else if (hasQuantity) {
        body.quantity = quantity.trim().replace(",", ".");
      }

      if (!login) {
        setError(t("errors.invalid_login"));
        return;
      }

      await enqueue(
        {
          id,
          channel: "master",
          owner: `human:${login}`,
          path: "/time-entries",
          body,
        },
        Date.now(),
      );

      setHours("");
      setQuantity("");
      setSuccess(true);
    } catch {
      setError(t("errors.network_error"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto flex w-full max-w-lg flex-col gap-6">
      <div className="rounded-2xl border border-outline bg-surface-panel p-6 shadow-sm">
        <h2 className="mb-4 text-base font-semibold text-text-primary">
          {t("master.brigade.title")}
        </h2>

        {workersApi.error && <ErrorLine error={workersApi.error} />}
        {ordersApi.error && <ErrorLine error={ordersApi.error} />}

        {error && (
          <div className="mb-4 rounded bg-status-critical-bg p-3 text-sm text-status-critical">
            {error}
          </div>
        )}

        {success && (
          <div className="mb-4 rounded bg-status-ok-bg p-3 text-sm text-status-ok">
            {t("master.brigade.success")}
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <FormField id="brigade-worker" label={t("master.brigade.worker")} error={undefined}>
            {(aria) => (
              <Select
                {...aria}
                value={workerId}
                onChange={(e) => {
                  setWorkerId(e.target.value);
                  setSuccess(false);
                }}
              >
                <option value="">{t("master.brigade.choose_worker")}</option>
                {workers.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.full_name} ({w.personnel_no})
                  </option>
                ))}
              </Select>
            )}
          </FormField>

          <FormField id="brigade-order" label={t("master.brigade.order")} error={undefined}>
            {(aria) => (
              <Select
                {...aria}
                value={orderId}
                onChange={(e) => {
                  setOrderId(e.target.value);
                  setSuccess(false);
                }}
              >
                <option value="">{t("master.brigade.choose_order")}</option>
                {orders.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.number} — {o.title}
                  </option>
                ))}
              </Select>
            )}
          </FormField>

          <FormField id="brigade-date" label={t("master.brigade.date")} error={undefined}>
            {(aria) => (
              <TextInput
                {...aria}
                type="date"
                value={workDate}
                onChange={(e) => {
                  setWorkDate(e.target.value);
                  setSuccess(false);
                }}
              />
            )}
          </FormField>

          <div className="flex flex-col gap-1">
            <div className="grid grid-cols-2 gap-4">
              <FormField
                id="brigade-hours"
                label={t("master.brigade.hours")}
                error={hoursError ?? undefined}
              >
                {(aria) => (
                  <TextInput
                    {...aria}
                    aria-invalid={hoursError || hoursOrQuantityError ? true : undefined}
                    type="text"
                    inputMode="decimal"
                    placeholder="8"
                    value={hours}
                    onChange={(e) => {
                      setHours(e.target.value);
                      clearErrors();
                    }}
                    disabled={submitting}
                  />
                )}
              </FormField>

              <FormField
                id="brigade-quantity"
                label={t("master.brigade.quantity")}
                error={quantityError ?? undefined}
              >
                {(aria) => (
                  <TextInput
                    {...aria}
                    aria-invalid={quantityError || hoursOrQuantityError ? true : undefined}
                    type="text"
                    inputMode="decimal"
                    placeholder="10"
                    value={quantity}
                    onChange={(e) => {
                      setQuantity(e.target.value);
                      clearErrors();
                    }}
                    disabled={submitting}
                  />
                )}
              </FormField>
            </div>
            {hoursOrQuantityError && (
              <FieldError id="brigade-hours-or-quantity-error" text={hoursOrQuantityError} />
            )}
          </div>

          <Button type="submit" disabled={submitting || !login} className="mt-2 min-h-touch">
            {submitting ? t("common.sending") : t("master.brigade.submit")}
          </Button>
        </form>
      </div>
    </div>
  );
}
