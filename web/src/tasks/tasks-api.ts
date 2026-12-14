import { apiFetch } from "../api/client";

export type TaskStatus =
  | "draft"
  | "issued"
  | "started"
  | "submitted"
  | "accepted"
  | "blocked"
  | "returned"
  | "cancelled";

export type Task = {
  id: string;
  worker_id: string;
  section_id: string;
  order_id: string | null;
  task_date: string;
  position: number;
  text: string;
  norm_hours: string | null;
  status: TaskStatus;
  issued_by: string | null;
  issued_at: string | null;
  started_at: string | null;
  submitted_at: string | null;
  accepted_by: string | null;
  accepted_at: string | null;
  blocked_reason_id: string | null;
  blocked_note: string | null;
  blocked_at: string | null;
  return_note: string | null;
  carried_from: string | null;
  created_at: string;
  worker_name: string;
  order_number: string | null;
  section_name: string;
  blocked_reason_name: string | null;
  hours: string;
};

export type TasksReply = {
  date: string;
  tasks: Task[];
  tails: Task[];
  awaiting: Task[];
};

export type BlockReason = {
  id: string;
  code: string;
  name: string;
  position: number;
  active: boolean;
  requires_note: boolean;
};

export type TaskCreateInput = {
  id: string;
  worker_id: string;
  section_id: string;
  order_id: string | null;
  task_date: string;
  text: string;
  norm_hours: string | null;
};

export type TaskUpdateInput = Partial<Omit<TaskCreateInput, "id">> & {
  position?: number;
};

export type TaskEndInput = {
  ended_at?: string | null;
  entry_id?: string | null;
};

export type TaskCarryInput = TaskEndInput & {
  id: string;
  task_date: string;
};

export type BlockReasonCreateInput = {
  code: string;
  name: string;
  requires_note?: boolean;
};

export type BlockReasonUpdateInput = {
  name?: string;
  position?: number;
  active?: boolean;
  requires_note?: boolean;
};

export type TasksReport = {
  from: string;
  to: string;
  counts: { issued: number; accepted: number; cancelled: number; blocked: number };
  workers: {
    worker_id: string;
    worker_name: string;
    idle_hours: string;
    worked_hours: string;
    awaiting_hours: string | null;
    norm_hours: string;
    fact_hours: string;
  }[];
  reasons: { reason_id: string; name: string; count: number; share: string }[];
  no_order: { hours: string; wages: string | null };
};

export function reportPath(
  from: string,
  to: string,
  filters: { workerId?: string | null; sectionId?: string | null } = {},
): string {
  const query = new URLSearchParams({ from, to });
  if (filters.workerId) query.set("worker_id", filters.workerId);
  if (filters.sectionId) query.set("section_id", filters.sectionId);
  return `/reports/tasks?${query.toString()}`;
}

export function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, (d ?? 1) + days));
  return dt.toISOString().slice(0, 10);
}

// Monday of the week the day falls in.
export function weekStart(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const weekday = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1)).getUTCDay();
  return addDays(iso, -((weekday + 6) % 7));
}

export function tasksPath(date: string, sectionId?: string | null): string {
  const params = new URLSearchParams({ date });
  if (sectionId) params.set("section_id", sectionId);
  return `/tasks?${params.toString()}`;
}

export function listTasks(date: string, sectionId?: string | null): Promise<TasksReply> {
  return apiFetch<TasksReply>(tasksPath(date, sectionId));
}

export function createTask(body: TaskCreateInput): Promise<Task> {
  return apiFetch<Task>("/tasks", { method: "POST", json: body });
}

export function updateTask(taskId: string, body: TaskUpdateInput): Promise<Task> {
  return apiFetch<Task>(`/tasks/${taskId}`, { method: "PATCH", json: body });
}

export function issueTasks(ids: string[]): Promise<Task[]> {
  return apiFetch<Task[]>("/tasks/issue", { method: "POST", json: { ids } });
}

export function unblockTask(taskId: string): Promise<Task> {
  return apiFetch<Task>(`/tasks/${taskId}/unblock`, { method: "POST" });
}

export function acceptTask(taskId: string): Promise<Task> {
  return apiFetch<Task>(`/tasks/${taskId}/accept`, { method: "POST" });
}

export function returnTask(taskId: string, note: string): Promise<Task> {
  return apiFetch<Task>(`/tasks/${taskId}/return`, { method: "POST", json: { note } });
}

export function cancelTask(taskId: string, end?: TaskEndInput): Promise<Task> {
  return apiFetch<Task>(`/tasks/${taskId}/cancel`, { method: "POST", json: end ?? {} });
}

export function carryTask(taskId: string, body: TaskCarryInput): Promise<Task> {
  return apiFetch<Task>(`/tasks/${taskId}/carry`, { method: "POST", json: body });
}

export function listBlockReasons(all = false): Promise<BlockReason[]> {
  return apiFetch<BlockReason[]>(all ? "/block-reasons?all=true" : "/block-reasons");
}

export function createBlockReason(body: BlockReasonCreateInput): Promise<BlockReason> {
  return apiFetch<BlockReason>("/block-reasons", { method: "POST", json: body });
}

export function updateBlockReason(reasonId: string, body: BlockReasonUpdateInput): Promise<BlockReason> {
  return apiFetch<BlockReason>(`/block-reasons/${reasonId}`, { method: "PATCH", json: body });
}
