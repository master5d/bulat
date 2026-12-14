import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useState } from "react";

import { ApiError } from "../api/client";
import { ErrorLine } from "../components/block";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { newId } from "../worker/new-id";
import { shopLocalToIso, windowEndLocal } from "./end-time";
import { cancelTask, carryTask, type Task } from "./tasks-api";

export type ShopWindow = {
  timezone: string;
  shift_start: string | null;
  unpaid_breaks: [string, string][];
};

export type EndRequest = { kind: "carry" | "cancel"; task: Task };

type Props = {
  request: EndRequest | null;
  defaultCarryDate: string;
  shop: ShopWindow | null;
  sectionShift: ReadonlyMap<string, string>;
  onClose: () => void;
  onDone: () => void;
};

// Dialog of a started task: closes its work segment (ended_at in the shop zone) and carries or cancels the task.
// The body is mounted per request so every opening starts from its own defaults.
export function EndDialog({ request, defaultCarryDate, shop, sectionShift, onClose, onDone }: Props) {
  return (
    <Dialog open={request !== null} onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogContent className="max-w-md">
        {request !== null && (
          <EndDialogBody
            key={request.task.id + request.kind}
            request={request}
            defaultCarryDate={defaultCarryDate}
            shop={shop}
            sectionShift={sectionShift}
            onClose={onClose}
            onDone={onDone}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function EndDialogBody({
  request,
  defaultCarryDate,
  shop,
  sectionShift,
  onClose,
  onDone,
}: Omit<Props, "request"> & { request: EndRequest }) {
  const id = useId();
  const { task, kind } = request;
  const needsEnd = task.status === "started";
  const [entryId] = useState(() => newId());
  const [newTaskId] = useState(() => newId());
  const [carryDate, setCarryDate] = useState(defaultCarryDate);
  const [endedAt, setEndedAt] = useState(() =>
    shop === null
      ? ""
      : windowEndLocal(task.started_at, shop.timezone, shop.shift_start, sectionShift.get(task.section_id), shop.unpaid_breaks),
  );
  const [dateError, setDateError] = useState<string | undefined>(undefined);
  const [fieldError, setFieldError] = useState<string | undefined>(undefined);
  const [dialogError, setDialogError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (kind === "carry" && carryDate.trim() === "") {
      setDateError(t("tasks.tails.carry_date_required"));
      return;
    }
    let endPayload: { ended_at?: string; entry_id?: string } = {};
    if (needsEnd) {
      // Without the shop (its read failed) the browser zone is the only one left.
      const parsed = new Date(endedAt);
      const iso =
        endedAt.trim() === ""
          ? null
          : shop === null
            ? Number.isNaN(parsed.getTime()) ? null : parsed.toISOString()
            : shopLocalToIso(endedAt, shop.timezone);
      if (iso === null) {
        setFieldError(t("tasks.tails.ended_at_required"));
        return;
      }
      endPayload = { ended_at: iso, entry_id: entryId };
    }
    setFieldError(undefined);
    setDateError(undefined);
    setDialogError(null);
    setBusy(true);
    try {
      if (kind === "carry") {
        await carryTask(task.id, { id: newTaskId, task_date: carryDate, ...endPayload });
      } else {
        await cancelTask(task.id, endPayload);
      }
      onClose();
      onDone();
    } catch (caught) {
      setDialogError(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(kind === "carry" ? "tasks.tails.carry_title" : "tasks.tails.cancel_title")}</DialogTitle>
      </DialogHeader>
      <form noValidate onSubmit={submit} className="flex flex-col gap-3">
        {dialogError !== null && <ErrorLine error={dialogError} />}
        <p className="text-sm text-text-secondary">
          {task.worker_name} · {task.text}
        </p>
        {kind === "carry" && (
          <FormField id={`${id}-carry-date`} label={t("tasks.tails.carry_date")} error={dateError}>
            {(aria) => (
              <TextInput
                {...aria}
                type="date"
                required
                value={carryDate}
                disabled={busy}
                onChange={(event) => {
                  setCarryDate(event.target.value);
                  setDateError(undefined);
                }}
              />
            )}
          </FormField>
        )}
        {needsEnd && (
          <FormField
            id={`${id}-ended-at`}
            label={t("tasks.tails.ended_at")}
            hint={t("tasks.tails.ended_at_hint")}
            error={fieldError}
          >
            {(aria) => (
              <TextInput
                {...aria}
                type="datetime-local"
                required
                value={endedAt}
                disabled={busy}
                onChange={(event) => {
                  setEndedAt(event.target.value);
                  setFieldError(undefined);
                }}
              />
            )}
          </FormField>
        )}
        <div className="flex flex-wrap justify-end gap-2 pt-1">
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={onClose}>
            {t("tasks.tails.close")}
          </Button>
          <Button type="submit" size="sm" disabled={busy}>
            {t(kind === "carry" ? "tasks.tails.carry_confirm" : "tasks.tails.cancel_confirm")}
          </Button>
        </div>
      </form>
    </>
  );
}
