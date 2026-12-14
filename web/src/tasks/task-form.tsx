import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useEffect, useId, useMemo, useState } from "react";

import { ApiError } from "../api/client";
import { ErrorLine } from "../components/block";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { TextArea } from "../components/text-area";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { newId } from "../worker/new-id";
import { createTask, type Task, updateTask } from "./tasks-api";

export type WorkerOption = {
  id: string;
  full_name: string;
  section_id: string;
  archived_at: string | null;
};

export type SectionOption = {
  id: string;
  name: string;
  shift_hours: string;
};

export type OrderOption = {
  id: string;
  number: string;
  title: string;
  status: string;
};

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  defaultDate: string;
  workers: WorkerOption[];
  sections: SectionOption[];
  orders: OrderOption[];
  task?: Task | null;
  onSaved: () => void;
};

const NORM_RE = /^\d{1,4}(?:\.\d{1,2})?$/;

function parseNorm(raw: string): string | null | "invalid" {
  const normalized = raw.trim().replace(",", ".");
  if (normalized === "") return null;
  if (!NORM_RE.test(normalized)) return "invalid";
  const [whole = "0", frac = ""] = normalized.split(".");
  if (Number(whole) === 0 && Number(frac.padEnd(2, "0")) === 0) return "invalid";
  return normalized;
}

export function TaskForm({ open, onOpenChange, defaultDate, workers, sections, orders, task, onSaved }: Props) {
  const id = useId();
  const activeWorkers = useMemo(() => workers.filter((w) => w.archived_at === null), [workers]);
  const activeOrders = useMemo(
    () => orders.filter((o) => o.status === "active" || (task !== null && task !== undefined && o.id === task.order_id)),
    [orders, task],
  );

  const [clientId, setClientId] = useState(() => newId());
  const [workerId, setWorkerId] = useState("");
  const [sectionId, setSectionId] = useState("");
  const [orderId, setOrderId] = useState("");
  const [orderSearch, setOrderSearch] = useState("");
  const [text, setText] = useState("");
  const [normHours, setNormHours] = useState("");
  const [taskDate, setTaskDate] = useState(defaultDate);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [serverError, setServerError] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setFieldErrors({});
    setServerError(null);
    setOrderSearch("");
    if (task) {
      setWorkerId(task.worker_id);
      setSectionId(task.section_id);
      setOrderId(task.order_id ?? "");
      setText(task.text);
      setNormHours(task.norm_hours ?? "");
      setTaskDate(task.task_date);
    } else {
      setClientId(newId());
      const first = activeWorkers[0];
      setWorkerId(first?.id ?? "");
      setSectionId(first?.section_id ?? sections[0]?.id ?? "");
      setOrderId("");
      setText("");
      setNormHours("");
      setTaskDate(defaultDate);
    }
    // Only the opening (and the edited task) restarts the form: a late /workers answer must not wipe typed text.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, task?.id]);

  // Reference data that arrives after opening fills only an untouched default worker/section.
  useEffect(() => {
    if (!open || task) return;
    const first = activeWorkers[0];
    setWorkerId((current) => (current === "" ? (first?.id ?? "") : current));
    setSectionId((current) => (current === "" ? (first?.section_id ?? sections[0]?.id ?? "") : current));
  }, [open, task, activeWorkers, sections]);

  const filteredOrders = useMemo(() => {
    const q = orderSearch.trim().toLowerCase();
    if (q === "") return activeOrders;
    return activeOrders.filter(
      (o) => o.id === orderId || o.number.toLowerCase().includes(q) || o.title.toLowerCase().includes(q),
    );
  }, [activeOrders, orderSearch, orderId]);

  function onWorkerChange(nextWorkerId: string) {
    setWorkerId(nextWorkerId);
    const worker = activeWorkers.find((w) => w.id === nextWorkerId);
    if (worker) setSectionId(worker.section_id);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;

    const errors: Record<string, string> = {};
    if (workerId === "") errors.worker_id = t("tasks.form.worker_required");
    if (sectionId === "") errors.section_id = t("tasks.form.section_required");
    if (text.trim() === "") errors.text = t("tasks.form.text_required");
    if (taskDate === "") errors.task_date = t("tasks.form.date_required");
    const norm = parseNorm(normHours);
    if (norm === "invalid") errors.norm_hours = t("tasks.form.norm_invalid");

    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors);
      return;
    }

    setFieldErrors({});
    setServerError(null);
    setSaving(true);
    try {
      const payload = {
        worker_id: workerId,
        section_id: sectionId,
        order_id: orderId === "" ? null : orderId,
        task_date: taskDate,
        text: text.trim(),
        norm_hours: norm === "invalid" ? null : norm,
      };
      if (task) {
        await updateTask(task.id, payload);
      } else {
        await createTask({ id: clientId, ...payload });
      }
      onOpenChange(false);
      onSaved();
    } catch (caught) {
      setServerError(asApiError(caught));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!saving) onOpenChange(next); }}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{t(task ? "tasks.form.edit_title" : "tasks.form.new_title")}</DialogTitle>
        </DialogHeader>
        <form noValidate onSubmit={submit} className="flex flex-col gap-3">
          {serverError !== null && <ErrorLine error={serverError} />}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField id={`${id}-worker`} label={t("tasks.form.worker")} error={fieldErrors.worker_id}>
              {(aria) => (
                <Select
                  {...aria}
                  value={workerId}
                  disabled={saving}
                  onChange={(event) => onWorkerChange(event.target.value)}
                >
                  <option value="">{t("tasks.form.choose_worker")}</option>
                  {activeWorkers.map((w) => (
                    <option key={w.id} value={w.id}>{w.full_name}</option>
                  ))}
                </Select>
              )}
            </FormField>
            <FormField id={`${id}-section`} label={t("tasks.form.section")} error={fieldErrors.section_id}>
              {(aria) => (
                <Select
                  {...aria}
                  value={sectionId}
                  disabled={saving}
                  onChange={(event) => setSectionId(event.target.value)}
                >
                  <option value="">{t("tasks.form.choose_section")}</option>
                  {sections.map((s) => (
                    <option key={s.id} value={s.id}>{s.name}</option>
                  ))}
                </Select>
              )}
            </FormField>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField id={`${id}-order-search`} label={t("tasks.form.order_search")} error={undefined}>
              {(aria) => (
                <TextInput
                  {...aria}
                  placeholder={t("tasks.form.order_search_placeholder")}
                  value={orderSearch}
                  disabled={saving}
                  onChange={(event) => setOrderSearch(event.target.value)}
                />
              )}
            </FormField>
            <FormField id={`${id}-order`} label={t("tasks.form.order")} error={undefined}>
              {(aria) => (
                <Select
                  {...aria}
                  value={orderId}
                  disabled={saving}
                  onChange={(event) => setOrderId(event.target.value)}
                >
                  <option value="">{t("tasks.form.no_order")}</option>
                  {filteredOrders.map((o) => (
                    <option key={o.id} value={o.id}>{`${o.number} — ${o.title}`}</option>
                  ))}
                </Select>
              )}
            </FormField>
          </div>
          <FormField id={`${id}-text`} label={t("tasks.form.text")} error={fieldErrors.text}>
            {(aria) => (
              <TextArea
                {...aria}
                required
                maxLength={1000}
                value={text}
                disabled={saving}
                onChange={(event) => setText(event.target.value)}
              />
            )}
          </FormField>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField id={`${id}-norm`} label={t("tasks.form.norm_hours")} error={fieldErrors.norm_hours}>
              {(aria) => (
                <TextInput
                  {...aria}
                  inputMode="decimal"
                  value={normHours}
                  disabled={saving}
                  onChange={(event) => setNormHours(event.target.value)}
                />
              )}
            </FormField>
            <FormField id={`${id}-date`} label={t("tasks.form.date")} error={fieldErrors.task_date}>
              {(aria) => (
                <TextInput
                  {...aria}
                  type="date"
                  required
                  value={taskDate}
                  disabled={saving}
                  onChange={(event) => setTaskDate(event.target.value)}
                />
              )}
            </FormField>
          </div>
          <div className="flex flex-wrap justify-end gap-2 pt-1">
            <Button type="button" size="sm" variant="outline" disabled={saving} onClick={() => onOpenChange(false)}>
              {t("tasks.form.cancel")}
            </Button>
            <Button type="submit" size="sm" disabled={saving}>
              {saving ? t("editor.saving") : t(task ? "tasks.form.save" : "tasks.form.create")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
