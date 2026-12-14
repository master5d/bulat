import { Button } from "@desops/ui-kit/components/button";
import { Card } from "@desops/ui-kit/components/card";
import { useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router";

import { ApiError } from "../api/client";
import { useApi } from "../api/use-api";
import { useShopDate } from "../app/shop-date";
import { Block, ErrorLine } from "../components/block";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { formatDate, formatHours } from "../lib/format";
import { AwaitingBlock } from "./awaiting-block";
import { EndDialog, type EndRequest, type ShopWindow } from "./end-dialog";
import { TailsBlock } from "./tails-block";
import { type OrderOption, type SectionOption, TaskForm, type WorkerOption } from "./task-form";
import { cancelTask, issueTasks, type Task, tasksPath, type TasksReply, type TaskStatus, unblockTask } from "./tasks-api";

const NO_WORKERS: WorkerOption[] = [];
const NO_SECTIONS: SectionOption[] = [];
const NO_ORDERS: OrderOption[] = [];

const STATUS_TONE: Record<TaskStatus, StatusTone> = {
  draft: "neutral",
  issued: "neutral",
  started: "warning",
  submitted: "neutral",
  accepted: "good",
  blocked: "critical",
  returned: "serious",
  cancelled: "neutral",
};

function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, (d ?? 1) + days));
  const year = dt.getUTCFullYear();
  const month = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const day = String(dt.getUTCDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function sumNormHours(tasks: readonly Task[]): string {
  let hundredths = 0n;
  for (const task of tasks) {
    if (task.status === "cancelled" || task.norm_hours === null) continue;
    const [whole = "0", frac = ""] = task.norm_hours.split(".");
    hundredths += BigInt(whole) * 100n + BigInt(frac.slice(0, 2).padEnd(2, "0"));
  }
  const whole = hundredths / 100n;
  const frac = (hundredths % 100n).toString().padStart(2, "0");
  return `${whole}.${frac}`;
}

type WorkerGroup = {
  workerId: string;
  workerName: string;
  sectionId: string;
  sectionName: string;
  tasks: Task[];
  normSum: string;
};

function groupByWorker(tasks: readonly Task[]): WorkerGroup[] {
  const map = new Map<string, WorkerGroup>();
  for (const task of tasks) {
    const key = `${task.worker_id}|${task.section_id}`;
    let group = map.get(key);
    if (!group) {
      group = {
        workerId: task.worker_id,
        workerName: task.worker_name,
        sectionId: task.section_id,
        sectionName: task.section_name,
        tasks: [],
        normSum: "0.00",
      };
      map.set(key, group);
    }
    group.tasks.push(task);
  }
  const result = Array.from(map.values());
  for (const group of result) {
    group.tasks.sort((a, b) => a.position - b.position || a.id.localeCompare(b.id));
    group.normSum = sumNormHours(group.tasks);
  }
  return result;
}

export function TasksPage() {
  const id = useId();
  const { on: shopToday, error: shopDateError } = useShopDate();
  const [date, setDate] = useState<string | null>(null);
  const [sectionId, setSectionId] = useState<string>("");
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Task | null>(null);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [endRequest, setEndRequest] = useState<EndRequest | null>(null);

  useEffect(() => {
    if (shopToday !== null && date === null) {
      setDate(addDays(shopToday, 1));
    }
  }, [shopToday, date]);

  const replyPath = date ? tasksPath(date, sectionId || null) : null;
  const reply = useApi<TasksReply>(replyPath, { refresh: true });
  const shop = useApi<ShopWindow>("/shop");
  // Data of an earlier day or section is not the current selection.
  const current = reply.data !== null && reply.dataPath === replyPath ? reply.data : null;
  const workers = useApi<WorkerOption[]>("/workers");
  const sections = useApi<SectionOption[]>("/sections");
  const orders = useApi<OrderOption[]>("/orders");

  const sectionShift = useMemo(() => {
    const map = new Map<string, string>();
    for (const s of sections.data ?? []) {
      map.set(s.id, s.shift_hours);
    }
    return map;
  }, [sections.data]);

  const draftIds = useMemo(
    () => (current?.tasks ?? []).filter((task) => task.status === "draft").map((task) => task.id),
    [current],
  );

  const groups = useMemo(() => groupByWorker(current?.tasks ?? []), [current]);

  async function runAction(fn: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    setActionError(null);
    try {
      await fn();
      reply.reload();
    } catch (caught) {
      setActionError(asApiError(caught));
    } finally {
      setBusy(false);
    }
  }

  function openNew() {
    setEditing(null);
    setFormOpen(true);
  }

  function openEdit(task: Task) {
    setEditing(task);
    setFormOpen(true);
  }

  const heading = date ? t("tasks.title", { date: formatDate(date) }) : t("nav.tasks");

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <h1 className="text-lg font-semibold text-text-primary">{heading}</h1>
        <div className="flex flex-wrap items-end gap-2">
          <FormField id={`${id}-date`} label={t("tasks.date")} error={undefined}>
            {(aria) => (
              <TextInput
                {...aria}
                type="date"
                className="h-8 w-40"
                value={date ?? ""}
                onChange={(event) => {
                  if (event.target.value) setDate(event.target.value);
                }}
              />
            )}
          </FormField>
          <FormField id={`${id}-section`} label={t("tasks.section_filter")} error={undefined}>
            {(aria) => (
              <Select
                {...aria}
                className="h-8 w-48"
                value={sectionId}
                onChange={(event) => setSectionId(event.target.value)}
              >
                <option value="">{t("tasks.section_all")}</option>
                {(sections.data ?? []).map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <Link className="text-sm text-text-link underline" to="/tasks/report">
            {t("tasks.report_link")}
          </Link>
          <Button type="button" size="sm" onClick={openNew} disabled={date === null}>
            {t("tasks.add")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy || reply.loading || current === null || draftIds.length === 0}
            onClick={() => void runAction(() => issueTasks(draftIds))}
          >
            {t("tasks.issue_all")}
          </Button>
        </div>
      </div>

      {shopDateError !== null && <ErrorLine error={shopDateError} />}
      {actionError !== null && <ErrorLine error={actionError} />}

      {current !== null && (
        <AwaitingBlock awaiting={current.awaiting} onChanged={reply.reload} />
      )}

      <Block
        title={heading}
        state={{
          ...reply,
          data: current,
          loading: date === null || (reply.loading && current === null),
        }}
        empty={(data) => data.tasks.length === 0}
        emptyText={t("tasks.empty")}
      >
        {() => (
          <div className="flex flex-col gap-3">
            {groups.map((group) => {
              const shift = sectionShift.get(group.sectionId);
              const normLabel = shift
                ? t("tasks.norm_of_shift", { norm: formatHours(group.normSum), shift: formatHours(shift) })
                : t("tasks.norm_sum", { norm: formatHours(group.normSum) });
              return (
                <Card key={`${group.workerId}|${group.sectionId}`} className="p-3">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-outline pb-2">
                    <div className="text-sm font-semibold text-text-primary">
                      {group.workerName} · <span className="font-normal text-text-secondary">{group.sectionName}</span>
                    </div>
                    <div className="font-mono text-dense tabular-nums text-text-secondary">{normLabel}</div>
                  </div>
                  <ul className="divide-y divide-outline">
                    {group.tasks.map((task) => {
                      const orderText = task.order_number
                        ? t("tasks.order_label", { number: task.order_number })
                        : t("tasks.no_order");
                      const editable = task.status === "draft" || task.status === "issued";
                      const cancellable = task.status === "draft" || task.status === "issued" || task.status === "blocked" || task.status === "returned" || task.status === "started";
                      return (
                        <li key={task.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-dense tabular-nums text-text-secondary">{task.position}</span>
                              <span className="text-text-secondary">{orderText}</span>
                              <span className="text-text-primary">{task.text}</span>
                            </div>
                            {task.status === "blocked" && task.blocked_reason_name && (
                              <div className="mt-0.5 text-dense text-text-secondary">
                                {t("tasks.blocked_prefix", { reason: task.blocked_reason_name })}
                                {task.blocked_note ? ` — ${task.blocked_note}` : ""}
                              </div>
                            )}
                            {task.status === "returned" && task.return_note && (
                              <div className="mt-0.5 text-dense text-text-secondary">
                                {t("tasks.returned_prefix", { note: task.return_note })}
                              </div>
                            )}
                          </div>
                          <div className="flex flex-wrap items-center gap-3">
                            {task.norm_hours !== null && (
                              <span className="font-mono text-dense tabular-nums text-text-secondary">
                                {formatHours(task.norm_hours)}
                              </span>
                            )}
                            <StatusBadge tone={STATUS_TONE[task.status]} label={t(`tasks.status.${task.status}`)} />
                            {editable && (
                              <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => openEdit(task)}>
                                {t("tasks.edit")}
                              </Button>
                            )}
                            {task.status === "blocked" && (
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                disabled={busy}
                                onClick={() => void runAction(() => unblockTask(task.id))}
                              >
                                {t("tasks.unblock")}
                              </Button>
                            )}
                            {cancellable && (
                              <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                disabled={busy}
                                onClick={() => {
                                  if (task.status === "started") setEndRequest({ kind: "cancel", task });
                                  else void runAction(() => cancelTask(task.id));
                                }}
                              >
                                {t("tasks.cancel")}
                              </Button>
                            )}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </Card>
              );
            })}
          </div>
        )}
      </Block>

      {current !== null && date !== null && (
        <TailsBlock tails={current.tails} onEnd={setEndRequest} onChanged={reply.reload} />
      )}

      {date !== null && (
        <EndDialog
          request={endRequest}
          defaultCarryDate={date}
          shop={shop.data}
          sectionShift={sectionShift}
          onClose={() => setEndRequest(null)}
          onDone={reply.reload}
        />
      )}

      {date !== null && (
        <TaskForm
          open={formOpen}
          onOpenChange={setFormOpen}
          defaultDate={date}
          workers={workers.data ?? NO_WORKERS}
          sections={sections.data ?? NO_SECTIONS}
          orders={orders.data ?? NO_ORDERS}
          task={editing}
          onSaved={reply.reload}
        />
      )}
    </div>
  );
}
