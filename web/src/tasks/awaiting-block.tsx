import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useState } from "react";

import { ApiError } from "../api/client";
import { BlockFrame, ErrorLine } from "../components/block";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextArea } from "../components/text-area";
import { t } from "../i18n/t";
import { formatDate, formatHours } from "../lib/format";
import { acceptTask, cancelTask, returnTask, type Task } from "./tasks-api";

type Props = {
  awaiting: Task[];
  onChanged: () => void;
};

export function AwaitingBlock({ awaiting, onChanged }: Props) {
  const id = useId();
  const [returning, setReturning] = useState<Task | null>(null);
  const [note, setNote] = useState("");
  const [noteError, setNoteError] = useState<string | undefined>(undefined);
  const [dialogError, setDialogError] = useState<ApiError | null>(null);
  const [inlineError, setInlineError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  if (awaiting.length === 0) return null;

  async function accept(task: Task) {
    if (busy) return;
    setBusy(true);
    setInlineError(null);
    try {
      await acceptTask(task.id);
      onChanged();
    } catch (caught) {
      setInlineError(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  async function cancel(task: Task) {
    if (busy) return;
    setBusy(true);
    setInlineError(null);
    try {
      await cancelTask(task.id);
      onChanged();
    } catch (caught) {
      setInlineError(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  function openReturn(task: Task) {
    setReturning(task);
    setNote("");
    setNoteError(undefined);
    setDialogError(null);
  }

  async function submitReturn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || returning === null) return;
    const trimmed = note.trim();
    if (trimmed === "") {
      setNoteError(t("tasks.awaiting.return_note_required"));
      return;
    }
    setNoteError(undefined);
    setDialogError(null);
    setBusy(true);
    try {
      await returnTask(returning.id, trimmed);
      setReturning(null);
      onChanged();
    } catch (caught) {
      setDialogError(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <BlockFrame title={t("tasks.awaiting.title", { count: awaiting.length })}>
        {inlineError !== null && (
          <div className="mb-3">
            <ErrorLine error={inlineError} />
          </div>
        )}
        <ul className="divide-y divide-outline">
          {awaiting.map((task) => {
            const orderText = task.order_number
              ? t("tasks.order_label", { number: task.order_number })
              : t("tasks.no_order");
            return (
              <li key={task.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-text-secondary">{formatDate(task.task_date)}</span>
                    <span className="font-medium text-text-primary">{task.worker_name}</span>
                    <span className="text-text-secondary">{task.section_name}</span>
                    <span className="text-text-secondary">{orderText}</span>
                    <span>{task.text}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-3 font-mono text-dense tabular-nums text-text-secondary">
                    <span>{formatHours(task.hours)}</span>
                    {task.norm_hours !== null && (
                      <span>{t("tasks.norm_sum", { norm: formatHours(task.norm_hours) })}</span>
                    )}
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button type="button" size="sm" disabled={busy} onClick={() => void accept(task)}>
                    {t("tasks.awaiting.accept")}
                  </Button>
                  <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => openReturn(task)}>
                    {t("tasks.awaiting.return")}
                  </Button>
                  <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => void cancel(task)}>
                    {t("tasks.cancel")}
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      </BlockFrame>

      <Dialog open={returning !== null} onOpenChange={(next) => { if (!busy && !next) setReturning(null); }}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>{t("tasks.awaiting.return_title")}</DialogTitle>
          </DialogHeader>
          {returning !== null && (
            <form noValidate onSubmit={submitReturn} className="flex flex-col gap-3">
              {dialogError !== null && <ErrorLine error={dialogError} />}
              <p className="text-sm text-text-secondary">
                {returning.worker_name} · {returning.text}
              </p>
              <FormField id={`${id}-return-note`} label={t("tasks.awaiting.return_note")} error={noteError}>
                {(aria) => (
                  <TextArea
                    {...aria}
                    required
                    maxLength={1000}
                    value={note}
                    disabled={busy}
                    onChange={(event) => {
                      setNote(event.target.value);
                      setNoteError(undefined);
                    }}
                  />
                )}
              </FormField>
              <div className="flex flex-wrap justify-end gap-2 pt-1">
                <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => setReturning(null)}>
                  {t("tasks.awaiting.return_cancel")}
                </Button>
                <Button type="submit" size="sm" disabled={busy}>
                  {t("tasks.awaiting.return_confirm")}
                </Button>
              </div>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
