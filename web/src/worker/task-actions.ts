import type { BlockReason, Task } from "../tasks/tasks-api";
import type { DeviceKind } from "./device-session";
import { updateCached } from "./offline-cache";
import { newId } from "./new-id";
import { enqueue, type QueueItem, taskAction } from "./queue";

// Actions of a worker on a task (plan 53): the device puts the action into the offline queue (its id and its time are
// the device's, the server takes a repeat without a double) and changes the cached task list at once.
export interface TaskCtx {
  channel: DeviceKind;
  owner: string;
  workerId: string;
}

export const tasksCacheKey = (workerId: string) => `tasks:${workerId}`;

export function tasksPath(ctx: TaskCtx): string {
  // A tablet names the worker; a phone is its own worker.
  return ctx.channel === "tablet" ? `/worker/tasks?worker_id=${ctx.workerId}` : "/worker/tasks";
}

function who(ctx: TaskCtx): { worker_id?: string } {
  return ctx.channel === "tablet" ? { worker_id: ctx.workerId } : {};
}

// What one queued action does to the task it names. Used for the cache and as an overlay on a fresh server answer
// while the action still waits in the queue; a rejected action leaves the queue, so the status rolls back by itself.
export function applyAction(
  task: Task,
  action: "start" | "submit" | "block",
  body: Record<string, unknown>,
  reasons: readonly BlockReason[] = [],
): Task {
  if (action === "start") {
    return { ...task, status: "started", started_at: String(body.at), return_note: null };
  }
  if (action === "submit") {
    return { ...task, status: "submitted", submitted_at: String(body.ended_at) };
  }
  return {
    ...task,
    status: "blocked",
    blocked_reason_id: String(body.reason_id),
    blocked_reason_name: typeof body.reason_name === "string"
      ? body.reason_name
      : (reasons.find((reason) => reason.id === body.reason_id)?.name ?? task.blocked_reason_name),
    blocked_note: typeof body.note === "string" ? body.note : null,
    blocked_at: String(body.at),
  };
}

export function overlayPending(tasks: Task[], items: readonly QueueItem[], reasons: readonly BlockReason[] = []): Task[] {
  let result = tasks;
  for (const item of items) {
    const parsed = taskAction(item.path);
    if (parsed === null) continue;
    result = result.map((task) => (task.id === parsed.taskId ? applyAction(task, parsed.action, item.body, reasons) : task));
  }
  return result;
}

async function put(
  task: Task,
  ctx: TaskCtx,
  action: "start" | "submit" | "block",
  id: string,
  body: Record<string, unknown>,
  cacheExtra: Record<string, unknown>,
  now: number,
): Promise<void> {
  await enqueue(
    { id, channel: ctx.channel, owner: ctx.owner, path: `/worker/tasks/${task.id}/${action}`, body },
    now,
  );
  await updateCached<Task[]>(ctx.channel, tasksCacheKey(ctx.workerId), (list) =>
    list.map((row) => (row.id === task.id ? applyAction(row, action, { ...body, ...cacheExtra }) : row)),
  );
}

export function startTask(task: Task, ctx: TaskCtx, now: number): Promise<void> {
  return put(task, ctx, "start", newId(), { ...who(ctx), at: new Date(now).toISOString() }, {}, now);
}

export function submitTask(
  task: Task,
  ctx: TaskCtx,
  input: { endedAt: number; quantity?: string | null },
  now: number,
): Promise<void> {
  const entryId = newId();
  const body: Record<string, unknown> = { ...who(ctx), entry_id: entryId, ended_at: new Date(input.endedAt).toISOString() };
  if (input.quantity) body.quantity = input.quantity;
  return put(task, ctx, "submit", entryId, body, {}, now);
}

export function blockTask(
  task: Task,
  ctx: TaskCtx,
  input: { reasonId: string; note: string; reasonName?: string; endedAt?: number },
  now: number,
): Promise<void> {
  const body: Record<string, unknown> = {
    ...who(ctx),
    at: new Date(input.endedAt ?? now).toISOString(),
    reason_id: input.reasonId,
  };
  if (input.note.trim() !== "") body.note = input.note.trim();
  // A started task closes its work segment with an entry (the server needs an id for it).
  const id = newId();
  if (task.status === "started") body.entry_id = id;
  // The name is not sent (the server forbids extra fields): the cache gets it now, the overlay finds it by reason_id.
  return put(task, ctx, "block", id, body, { reason_name: input.reasonName }, now);
}
