import { Button } from "@desops/ui-kit/components/button";
import { useState } from "react";

import { ApiError } from "../api/client";
import { BlockFrame, ErrorLine } from "../components/block";
import { asApiError } from "../components/field-error";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { t } from "../i18n/t";
import { formatDate } from "../lib/format";
import type { EndRequest } from "./end-dialog";
import { cancelTask, type Task, type TaskStatus } from "./tasks-api";

type Props = {
  tails: Task[];
  onEnd: (request: EndRequest) => void;
  onChanged: () => void;
};

const TAIL_TONE: Record<TaskStatus, StatusTone> = {
  draft: "neutral",
  issued: "neutral",
  started: "warning",
  submitted: "neutral",
  accepted: "good",
  blocked: "critical",
  returned: "serious",
  cancelled: "neutral",
};

export function TailsBlock({ tails, onEnd, onChanged }: Props) {
  const [inlineError, setInlineError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  if (tails.length === 0) return null;

  function openCancel(task: Task) {
    if (task.status === "started") {
      onEnd({ kind: "cancel", task });
      return;
    }
    void runDirectCancel(task);
  }

  async function runDirectCancel(task: Task) {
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

  return (
    <BlockFrame title={t("tasks.tails.title", { count: tails.length })}>
      {inlineError !== null && (
        <div className="mb-3">
          <ErrorLine error={inlineError} />
        </div>
      )}
      <ul className="divide-y divide-outline">
        {tails.map((task) => {
          const orderText = task.order_number
            ? t("tasks.order_label", { number: task.order_number })
            : t("tasks.no_order");
          return (
            <li key={task.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-text-secondary">{formatDate(task.task_date)}</span>
                  <span className="font-medium text-text-primary">{task.worker_name}</span>
                  <span className="text-text-secondary">{orderText}</span>
                  <span>{task.text}</span>
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <StatusBadge tone={TAIL_TONE[task.status]} label={t(`tasks.status.${task.status}`)} />
                  {task.status === "blocked" && task.blocked_reason_name && (
                    <span className="text-text-secondary">
                      {t("tasks.blocked_prefix", { reason: task.blocked_reason_name })}
                      {task.blocked_note ? ` — ${task.blocked_note}` : ""}
                    </span>
                  )}
                  {task.status === "returned" && task.return_note && (
                    <span className="text-text-secondary">
                      {t("tasks.returned_prefix", { note: task.return_note })}
                    </span>
                  )}
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => onEnd({ kind: "carry", task })}>
                  {t("tasks.tails.carry")}
                </Button>
                <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => openCancel(task)}>
                  {t("tasks.tails.cancel")}
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
    </BlockFrame>
  );
}
