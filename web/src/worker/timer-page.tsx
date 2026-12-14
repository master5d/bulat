import { Button } from "@desops/ui-kit/components/button";
import { Label } from "@desops/ui-kit/components/label";
import { TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { useParams } from "react-router";

import { BlockFrame } from "../components/block";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { TextInput } from "../components/text-input";
import { ApiError, errorText } from "../api/client";
import { t } from "../i18n/t";
import { formatDuration, formatQuantity } from "../lib/format";
import type { WorkerOrder } from "./home-page";
import type { Task } from "../tasks/tasks-api";
import { StopFirstDialog, SubmitDialog } from "./block-dialog";
import { cachedGet, readCached } from "./offline-cache";
import { pending } from "./queue";
import { overlayPending, submitTask, tasksCacheKey } from "./task-actions";
import {
  elapsedMs,
  finishTimer,
  FORGOTTEN_MS,
  isForgotten,
  pauseTimer,
  resumeTimer,
  runningTimer,
  startTimer,
  type Timer,
  timersOf,
} from "./timers";
import { useWorkerMe } from "./worker-me";

export interface TimerPageProps {
  channel: "worker" | "tablet";
  owner: string;
  workerId: string;
  scheme: string | null;
  workerSectionId?: string | null;
  tabletSectionId?: string | null;
  orderId?: string;
}

export function TimerPage({
  channel,
  owner,
  workerId,
  scheme,
  workerSectionId,
  tabletSectionId,
  orderId: propOrderId,
}: TimerPageProps) {
  const { orderId: paramOrderId } = useParams<{ orderId: string }>();
  const orderId = propOrderId ?? paramOrderId ?? "";
  const { me } = useWorkerMe();

  const [order, setOrder] = useState<WorkerOrder | null>(null);
  const [orderError, setOrderError] = useState<ApiError | null>(null);
  const [userSelectedSectionId, setUserSelectedSectionId] = useState<string | null>(null);
  const [existingTimerOnOrder, setExistingTimerOnOrder] = useState<Timer | null>(null);
  const [otherRunningOrderNumber, setOtherRunningOrderNumber] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now());
  type StopAsk = { task: Task; then: "start" | "resume" };
  const [stopTask, setStopTask] = useState<StopAsk | null>(null);
  const [submitAsk, setSubmitAsk] = useState<StopAsk | null>(null);

  // Forgotten timer state
  const [endTime, setEndTime] = useState("");
  const [endError, setEndError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  function showActionError(error: unknown) {
    const code = error instanceof Error ? error.message : "";
    setActionError(code === "invalid_end" ? t("worker.timer.invalid_end") : t("worker.timer.action_failed"));
    if (code !== "invalid_end") console.error("worker_timer_action_failed", error);
  }

  // Piece quantity dialog state
  const [quantityDialogOpen, setQuantityDialogOpen] = useState(false);
  const [quantity, setQuantity] = useState("");
  const [quantityError, setQuantityError] = useState<string | null>(null);

  // Load order data
  useEffect(() => {
    if (!orderId) return;
    let mounted = true;
    void cachedGet<WorkerOrder>(channel, `/worker/orders/${orderId}`, `order:${orderId}`)
      .then(({ data }) => {
        if (!mounted || !data) return;
        setOrder(data);
        setOrderError(null);
      })
      .catch((err: unknown) => {
        if (mounted) {
          if (err instanceof ApiError) {
            setOrderError(err);
          } else {
            setOrderError(new ApiError(0, "network_error", null));
          }
        }
      });
    return () => {
      mounted = false;
    };
  }, [channel, orderId]);

  // Load timer state and check if other timer is running
  const refreshTimerState = async () => {
    if (!orderId) return;
    const all = await timersOf(owner, workerId);
    const orderTimers = all.filter((t) => t.orderId === orderId);
    const running = orderTimers.find(
      (t) => t.segments.length > 0 && t.segments[t.segments.length - 1]?.end === null,
    );
    const paused = orderTimers.find(
      (t) => t.segments.length > 0 && t.segments[t.segments.length - 1]?.end !== null,
    );
    const timerOnThisOrder = running ?? paused ?? null;
    setExistingTimerOnOrder(timerOnThisOrder);

    const runningGlobal = await runningTimer(owner, workerId);
    if (runningGlobal && runningGlobal.orderId !== orderId) {
      try {
        const { data: otherOrder } = await cachedGet<WorkerOrder>(
          channel,
          `/worker/orders/${runningGlobal.orderId}`,
          `order:${runningGlobal.orderId}`,
        );
        setOtherRunningOrderNumber(otherOrder.number);
      } catch {
        setOtherRunningOrderNumber(runningGlobal.orderId);
      }
    } else {
      setOtherRunningOrderNumber(null);
    }
  };

  useEffect(() => {
    void refreshTimerState();
  }, [owner, workerId, orderId]);

  // Clock tick
  useEffect(() => {
    const interval = setInterval(() => {
      setNow(Date.now());
    }, 1000);
    return () => clearInterval(interval);
  }, []);

  // Section resolution logic according to findings
  const defaultSectionId = (() => {
    // 1. Timer of this worker on this order (running, then paused)
    if (existingTimerOnOrder) {
      return existingTimerOnOrder.sectionId;
    }
    // 2. workerSectionId if present in order
    if (workerSectionId && order?.sections.some((s) => s.section_id === workerSectionId)) {
      return workerSectionId;
    }
    // 3. Single section if order has only 1
    if (order?.sections.length === 1 && order.sections[0]) {
      return order.sections[0].section_id;
    }
    // 4. Otherwise nothing chosen
    return "";
  })();

  const activeSectionId = tabletSectionId || userSelectedSectionId || defaultSectionId;
  const isNotOnTabletSection = Boolean(tabletSectionId && order && !order.sections.some(s => s.section_id === tabletSectionId));

  const currentTimer =
    existingTimerOnOrder && existingTimerOnOrder.sectionId === activeSectionId
      ? existingTimerOnOrder
      : null;

  const selectedSection = order?.sections.find((s) => s.section_id === activeSectionId);
  const lastSeg = currentTimer?.segments[currentTimer.segments.length - 1];
  const isRunning = lastSeg !== undefined && lastSeg.end === null;
  const isPaused = currentTimer !== null && !isRunning;
  const isTimerForgotten = currentTimer ? isForgotten(currentTimer, Date.now()) : false;

  // A task started on this device (plan 53): the timer waits until the task is stopped (the one button of the dialog).
  async function startedTask(): Promise<Task | null> {
    const cached = await readCached<Task[]>(channel, tasksCacheKey(workerId));
    if (!cached) return null;
    const live = overlayPending(cached, await pending(owner));
    return live.find((task) => task.status === "started") ?? null;
  }

  async function handleStart() {
    const secId = activeSectionId;
    if (!orderId || !secId) return;
    const t0 = Date.now();
    let task: Task | null = null;
    try {
      task = await startedTask();
    } catch (error) {
      showActionError(error);
      return;
    }
    if (task) {
      setStopTask({ task, then: "start" });
      return;
    }
    await doStart(t0);
  }

  const taskStartMs = (task: Task) => (task.started_at ? Date.parse(task.started_at) : Date.now());

  // The stop dialog asked first; a piece worker (quantity) or a long segment (end time) goes through the same dialog as "Сдал".
  function stopTaskAndContinue() {
    const ask = stopTask;
    setStopTask(null);
    if (!ask) return;
    if (scheme === "piece" || Date.now() - taskStartMs(ask.task) > FORGOTTEN_MS) {
      setSubmitAsk(ask);
      return;
    }
    void submitAndContinue(ask, Date.now(), null);
  }

  async function submitAndContinue(ask: StopAsk, endedAt: number, quantity: string | null) {
    try {
      await submitTask(ask.task, { channel, owner, workerId }, { endedAt, quantity }, Date.now());
    } catch (error) {
      showActionError(error);
      return;
    }
    if (ask.then === "resume") await doResume();
    else await doStart(Date.now());
  }

  async function doStart(t0: number) {
    const secId = activeSectionId;
    if (!orderId || !secId) return;
    try {
      await startTimer(
        {
          channel,
          owner,
          workerId,
          orderId,
          sectionId: secId,
        },
        t0,
      );
    } catch (error) {
      showActionError(error);
    }
    await refreshTimerState();
  }

  async function handlePause() {
    if (!currentTimer) return;
    try {
      await pauseTimer(currentTimer.key, Date.now());
      setActionError(null);
      await refreshTimerState();
    } catch (error) {
      showActionError(error);
    }
  }

  async function handleResume() {
    const clickedAt = Date.now();
    if (!currentTimer) return;
    let task: Task | null = null;
    try {
      task = await startedTask();
    } catch (error) {
      showActionError(error);
      return;
    }
    if (task) {
      setStopTask({ task, then: "resume" });
      return;
    }
    await doResume(clickedAt);
  }

  async function doResume(at: number = Date.now()) {
    if (!currentTimer) return;
    try {
      await resumeTimer(currentTimer.key, at);
      setActionError(null);
      await refreshTimerState();
    } catch (error) {
      showActionError(error);
    }
  }

  function parseEndTimestamp(val: string, startMs: number, nowMs: number): number | null {
    if (!val) return null;
    const match = /^\d{2}:\d{2}(?::\d{2})?$/.exec(val);
    if (match) {
      const parts = val.split(":").map(Number);
      const start = new Date(startMs);
      const d = new Date(start.getFullYear(), start.getMonth(), start.getDate(), parts[0], parts[1], parts[2] ?? 0, 0);
      let ms = d.getTime();
      if (ms < startMs) {
        d.setDate(d.getDate() + 1);
        ms = d.getTime();
      }
      if (ms >= startMs && ms <= nowMs) {
        return ms;
      }
      return null;
    }
    const timestamp = Date.parse(val);
    if (!isNaN(timestamp) && timestamp >= startMs && timestamp <= nowMs) {
      return timestamp;
    }
    return null;
  }

  async function handleFinishClick() {
    if (!currentTimer) return;
    const currentTime = Date.now();

    // Forgotten timer check
    if (isForgotten(currentTimer, currentTime)) {
      const parsed = parseEndTimestamp(endTime.trim(), lastSeg?.start ?? 0, currentTime);
      if (!parsed) {
        setEndError(t("worker.timer.invalid_end"));
        return;
      }
      setEndError(null);
    }

    // Piece worker asks quantity
    if (scheme === "piece") {
      setQuantity("");
      setQuantityError(null);
      setQuantityDialogOpen(true);
      return;
    }

    // Regular finish
    const endMs = isForgotten(currentTimer, currentTime)
      ? parseEndTimestamp(endTime.trim(), lastSeg?.start ?? 0, currentTime) ?? undefined
      : undefined;
    try {
      await finishTimer(currentTimer.key, currentTime, { end: endMs });
      setActionError(null);
      setUserSelectedSectionId(null);
      await refreshTimerState();
    } catch (error) {
      showActionError(error);
    }
  }

  async function handleQuantitySubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!currentTimer) return;
    const currentTime = Date.now();

    const trimmed = quantity.trim().replace(",", ".");
    if (!/^\d+(\.\d{1,3})?$/.test(trimmed) || parseFloat(trimmed) <= 0) {
      setQuantityError(t("worker.timer.invalid_quantity"));
      return;
    }

    const endMs = isForgotten(currentTimer, currentTime)
      ? parseEndTimestamp(endTime.trim(), lastSeg?.start ?? 0, currentTime) ?? undefined
      : undefined;

    try {
      await finishTimer(currentTimer.key, currentTime, {
        end: endMs,
        quantity: trimmed,
        timezone: me?.timezone,
      });
      setActionError(null);
      setQuantityDialogOpen(false);
      setUserSelectedSectionId(null);
      await refreshTimerState();
    } catch (error) {
      showActionError(error);
    }
  }

  const elapsed = currentTimer ? elapsedMs(currentTimer, now) : 0;
  const isOrderActive = order?.status === "active";

  return (
    <div className="flex flex-col gap-6">
      <BlockFrame title={order ? `№ ${order.number} · ${order.title}` : t("worker.home_title")}>
        {actionError && <p role="alert" className="mb-4 text-sm text-status-critical">{actionError}</p>}
        {orderError ? (
          orderError.status === 0 ? (
            <p className="text-sm text-text-secondary">{t("worker.timer.order_offline")}</p>
          ) : (
            <div role="alert" className="text-sm text-status-critical">
              {errorText(orderError)}
            </div>
          )
        ) : (
          <div className="flex flex-col gap-4">
            {order?.mass_t && (
              <p className="text-sm text-text-secondary">
                {t("worker.timer.mass", { mass: formatQuantity(order.mass_t) })}
              </p>
            )}

            {/* Section Selector */}
            {order && order.sections.length > 0 && !tabletSectionId && (
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="timer-section-select">{t("worker.timer.section")}</Label>
                <select
                  id="timer-section-select"
                  value={activeSectionId}
                  onChange={(e) => setUserSelectedSectionId(e.target.value)}
                  disabled={currentTimer !== null}
                  className="min-h-touch w-full rounded border border-outline bg-surface-panel px-3 text-text-primary"
                >
                  {!activeSectionId && (
                    <option value="" disabled>
                      {t("worker.timer.choose_section")}
                    </option>
                  )}
                  {order.sections.map((sec) => (
                    <option key={sec.section_id} value={sec.section_id}>
                      {sec.name} {sec.unit ? `(${sec.unit})` : ""}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Not on tablet section */}
            {isNotOnTabletSection && (
              <div className="rounded border border-outline bg-surface-subtle p-3">
                <p className="text-sm text-text-secondary">
                  {t("worker.timer.not_on_tablet_section")}
                </p>
              </div>
            )}

            {/* Order closed or draft explanation */}
            {order && !isOrderActive && (
              <div className="rounded border border-outline bg-surface-subtle p-3">
                <p className="text-sm text-text-secondary">
                  {order.status === "closed"
                    ? t("worker.timer.order_closed")
                    : order.status === "draft"
                      ? t("worker.timer.order_draft")
                      : t("worker.timer.order_not_active")}
                </p>
              </div>
            )}

            {/* Forgotten Timer Banner */}
            {isTimerForgotten && (
              <div role="alert" className="flex flex-col gap-3 rounded border border-status-serious bg-surface-panel p-4">
                <div className="flex items-center gap-2 text-status-serious">
                  <TriangleAlert aria-hidden="true" className="size-5 shrink-0" />
                  <p className="text-sm font-medium">{t("worker.timer.forgotten_banner")}</p>
                </div>
                <div className="flex flex-col gap-1">
                  <Label htmlFor="timer-end-time">{t("worker.timer.end_time")}</Label>
                  <TextInput
                    id="timer-end-time"
                    type="time"
                    value={endTime}
                    onChange={(e) => {
                      setEndTime(e.target.value);
                      setEndError(null);
                    }}
                    required
                  />
                  {endError && <p role="alert" className="text-dense text-status-critical">{endError}</p>}
                </div>
              </div>
            )}

            {/* Timer Display */}
            <div className="my-6 text-center">
              <span className="text-5xl font-mono tabular-nums text-text-primary">
                {formatDuration(elapsed)}
              </span>
            </div>

            {/* Other running timer hint */}
            {otherRunningOrderNumber && (
              <p className="text-sm text-status-warning">
                {t("worker.timer.running_on_other", { orderNumber: otherRunningOrderNumber })}
              </p>
            )}

            {/* Action Buttons */}
            <div className="flex flex-col gap-3">
              {!currentTimer && isOrderActive && !isNotOnTabletSection && (
                <Button
                  type="button"
                  onClick={handleStart}
                  disabled={Boolean(otherRunningOrderNumber) || !activeSectionId}
                  className="min-h-touch w-full"
                >
                  {t("worker.timer.start")}
                </Button>
              )}

              {isRunning && (
                <>
                  {!isTimerForgotten && <Button
                    type="button"
                    variant="outline"
                    onClick={handlePause}
                    className="min-h-touch w-full"
                  >
                    {t("worker.timer.pause")}
                  </Button>}
                  <Button
                    type="button"
                    onClick={handleFinishClick}
                    className="min-h-touch w-full"
                  >
                    {t("worker.timer.finish")}
                  </Button>
                </>
              )}

              {isPaused && (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={handleResume}
                    disabled={Boolean(otherRunningOrderNumber)}
                    className="min-h-touch w-full"
                  >
                    {t("worker.timer.resume")}
                  </Button>
                  <Button
                    type="button"
                    onClick={handleFinishClick}
                    className="min-h-touch w-full"
                  >
                    {t("worker.timer.finish")}
                  </Button>
                </>
              )}
            </div>
          </div>
        )}
      </BlockFrame>
      <StopFirstDialog
        open={stopTask !== null}
        what={t("worker.tasks.stop_task", { text: stopTask?.task.text ?? "" })}
        onCancel={() => setStopTask(null)}
        onConfirm={stopTaskAndContinue}
      />
      {submitAsk && (
        <SubmitDialog
          open
          startMs={taskStartMs(submitAsk.task)}
          nowMs={Date.now()}
          needsEnd={Date.now() - taskStartMs(submitAsk.task) > FORGOTTEN_MS}
          needsQuantity={scheme === "piece"}
          onCancel={() => setSubmitAsk(null)}
          onConfirm={(result) => {
            const ask = submitAsk;
            setSubmitAsk(null);
            void submitAndContinue(ask, result.endedAt, result.quantity);
          }}
        />
      )}

      {/* Piece Quantity Dialog */}
      <Dialog open={quantityDialogOpen} onOpenChange={setQuantityDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("worker.timer.quantity_title")}</DialogTitle>
            <DialogDescription>
              {selectedSection?.unit
                ? t("worker.timer.quantity_label", { unit: selectedSection.unit })
                : t("worker.timer.quantity_title")}
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleQuantitySubmit} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="piece-quantity-input">
                {selectedSection?.unit
                  ? t("worker.timer.quantity_label", { unit: selectedSection.unit })
                  : t("worker.timer.quantity_title")}
              </Label>
              <TextInput
                id="piece-quantity-input"
                inputMode="decimal"
                autoComplete="off"
                value={quantity}
                onChange={(e) => {
                  setQuantity(e.target.value);
                  setQuantityError(null);
                }}
                autoFocus
              />
              {quantityError && (
                <p className="text-sm text-status-critical">{quantityError}</p>
              )}
            </div>

            <div className="flex justify-end gap-2">
              <Button type="submit">
                {t("worker.timer.quantity_confirm")}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
