import { Button } from "@desops/ui-kit/components/button";
import { useCallback, useEffect, useRef, useState } from "react";

import { BlockFrame } from "../components/block";
import { t } from "../i18n/t";
import { formatDuration, formatHours } from "../lib/format";
import type { BlockReason, Task } from "../tasks/tasks-api";
import { BlockDialog, EndTimeDialog, StopFirstDialog, SubmitDialog } from "./block-dialog";
import { cachedGet } from "./offline-cache";
import { pending, QUEUE_EVENT } from "./queue";
import { blockTask, overlayPending, startTask, submitTask, tasksCacheKey, tasksPath, type TaskCtx } from "./task-actions";
import { FORGOTTEN_MS, isForgotten, pauseTimer, runningTimer, type Timer } from "./timers";

export interface TasksBlockProps {
  channel: "worker" | "tablet";
  owner: string;
  workerId: string;
  scheme?: string | null;
}

type Dialog =
  | { kind: "submit"; task: Task }
  | { kind: "block"; task: Task }
  | { kind: "stop"; task: Task; what: string }
  | { kind: "timer_end"; task: Task; timer: Timer }
  | null;

export function TasksBlock({ channel, owner, workerId, scheme }: TasksBlockProps) {
  const ctx: TaskCtx = { channel, owner, workerId };
  const [tasks, setTasks] = useState<Task[]>([]);
  const [reasons, setReasons] = useState<BlockReason[]>([]);
  const reasonsRef = useRef<BlockReason[]>([]);
  const [now, setNow] = useState(Date.now());
  const [dialog, setDialog] = useState<Dialog>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const { data } = await cachedGet<Task[]>(channel, tasksPath({ channel, owner, workerId }), tasksCacheKey(workerId));
      if (!Array.isArray(data)) return;
      const queued = await pending(owner);
      setTasks(overlayPending(data, queued, reasonsRef.current));
    } catch {
      // No list and no cache: the block stays hidden, the timers and orders work as before.
    }
  }, [channel, owner, workerId]);

  useEffect(() => {
    void load();
    window.addEventListener(QUEUE_EVENT, load);
    window.addEventListener("online", load);
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      window.removeEventListener(QUEUE_EVENT, load);
      window.removeEventListener("online", load);
      clearInterval(tick);
    };
  }, [load]);

  useEffect(() => {
    if (tasks.length === 0) return;
    cachedGet<BlockReason[]>(channel, "/worker/block-reasons", "block-reasons")
      .then(({ data }) => { if (Array.isArray(data)) { reasonsRef.current = data; setReasons(data); void load(); } })
      .catch(() => {});
  }, [channel, tasks.length > 0]);

  if (tasks.length === 0) return null;

  async function act(run: () => Promise<void>) {
    setError(null);
    try {
      await run();
      await load();
    } catch (err) {
      console.error("worker_task_action_failed", err);
      setError(t("worker.tasks.action_failed"));
    }
  }

  async function begin(task: Task, stopTimer: boolean, timerEnd?: number) {
    await act(async () => {
      const running = await runningTimer(owner, workerId);
      if (running && stopTimer) await pauseTimer(running.key, Date.now(), timerEnd);
      await startTask(task, ctx, Date.now());
    });
  }

  async function onStart(task: Task) {
    const running = await runningTimer(owner, workerId);
    if (running) {
      setDialog({ kind: "stop", task, what: t("worker.tasks.stop_timer") });
      return;
    }
    await begin(task, false);
  }

  const hasStarted = tasks.some((task) => task.status === "started");
  const started = (task: Task) => (task.started_at ? Date.parse(task.started_at) : now);
  const longSegment = (task: Task) => now - started(task) > FORGOTTEN_MS;

  return (
    <BlockFrame title={t("worker.tasks.title")}>
      {error && <p role="alert" className="mb-2 text-sm text-status-critical">{error}</p>}
      <ul className="flex flex-col gap-3">
        {tasks.map((task, index) => (
          <li key={task.id} className="flex flex-col gap-2 rounded border border-outline bg-surface-panel p-3">
            <div className="flex items-start justify-between gap-3">
              <p className="font-medium text-text-primary">
                {index + 1}. {task.order_number ? t("tasks.order_label", { number: task.order_number }) : t("tasks.no_order")} · {task.text}
              </p>
              {task.norm_hours !== null && (
                <span className="shrink-0 text-dense text-text-secondary">
                  {t("tasks.norm_sum", { norm: formatHours(task.norm_hours) })}
                </span>
              )}
            </div>
            {task.status === "returned" && task.return_note && (
              <p className="text-sm text-status-warning">{t("tasks.returned_prefix", { note: task.return_note })}</p>
            )}
            {task.status === "blocked" && (
              <p className="text-sm text-text-secondary">
                {t("tasks.blocked_prefix", { reason: task.blocked_reason_name ?? "" })}
                {task.blocked_note ? ` · ${task.blocked_note}` : ""}
              </p>
            )}
            {task.status === "submitted" && (
              <p className="text-sm text-text-secondary">{t("worker.tasks.submitted")}</p>
            )}
            {task.status === "issued" && <p className="text-sm text-text-secondary">{t("tasks.status.issued")}</p>}
            {task.status === "started" && (
              <p className="font-mono text-xl tabular-nums text-text-primary" aria-label={t("worker.tasks.running")}>
                {formatDuration(Math.max(0, now - started(task)))}
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              {(task.status === "issued" || task.status === "returned") && !hasStarted && (
                <Button type="button" className="min-h-touch flex-1" onClick={() => void onStart(task)}>
                  {t("worker.timer.start")}
                </Button>
              )}
              {task.status === "started" && (
                <Button type="button" className="min-h-touch flex-1" onClick={() => setDialog({ kind: "submit", task })}>
                  {t("worker.tasks.submit")}
                </Button>
              )}
              {(task.status === "issued" || task.status === "returned" || task.status === "started") && (
                <Button type="button" variant="outline" className="min-h-touch" onClick={() => setDialog({ kind: "block", task })}>
                  {t("worker.tasks.block")}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>

      {dialog?.kind === "stop" && (
        <StopFirstDialog
          open
          what={dialog.what}
          onCancel={() => setDialog(null)}
          onConfirm={() => {
            const task = dialog.task;
            setDialog(null);
            void (async () => {
              const running = await runningTimer(owner, workerId);
              // A forgotten timer is stopped with the end time the worker names (the same as "Сдал" of a long segment).
              if (running && isForgotten(running, Date.now())) setDialog({ kind: "timer_end", task, timer: running });
              else await begin(task, true);
            })();
          }}
        />
      )}
      {dialog?.kind === "timer_end" && (
        <EndTimeDialog
          open
          startMs={dialog.timer.segments[dialog.timer.segments.length - 1]?.start ?? 0}
          nowMs={now}
          onCancel={() => setDialog(null)}
          onConfirm={(endedAt) => {
            const task = dialog.task;
            setDialog(null);
            void begin(task, true, endedAt);
          }}
        />
      )}
      {dialog?.kind === "submit" && (
        <SubmitDialog
          open
          startMs={started(dialog.task)}
          nowMs={now}
          needsEnd={longSegment(dialog.task)}
          needsQuantity={scheme === "piece"}
          onCancel={() => setDialog(null)}
          onConfirm={(result) => {
            const task = dialog.task;
            setDialog(null);
            void act(() => submitTask(task, ctx, { endedAt: result.endedAt, quantity: result.quantity }, Date.now()));
          }}
        />
      )}
      {dialog?.kind === "block" && (
        <BlockDialog
          open
          reasons={reasons}
          startMs={dialog.task.status === "started" ? started(dialog.task) : null}
          nowMs={now}
          needsEnd={dialog.task.status === "started" && longSegment(dialog.task)}
          onCancel={() => setDialog(null)}
          onConfirm={(result) => {
            const task = dialog.task;
            setDialog(null);
            void act(() =>
              blockTask(
                task,
                ctx,
                { reasonId: result.reason.id, note: result.note, reasonName: result.reason.name, endedAt: result.endedAt },
                Date.now(),
              ),
            );
          }}
        />
      )}
    </BlockFrame>
  );
}
