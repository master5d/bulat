import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { ApiError, apiFetch, errorText } from "../../api/client";
import { useApi } from "../../api/use-api";
import { ErrorLine } from "../../components/block";
import { ConfirmDialog } from "../../components/confirm-dialog";
import { DangerButton } from "../../components/danger-button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../../components/dialog";
import { FormField } from "../../components/form-field";
import { Table, type TableColumn, type TableRow } from "../../components/table";
import { TextArea } from "../../components/text-area";
import { TextInput } from "../../components/text-input";
import { t } from "../../i18n/t";
import { formatHoursAndQuantity } from "../../lib/format";

export interface TimeEntryItem {
  id: string;
  worker_id: string;
  order_id: string | null;
  task_id?: string | null;
  section_id: string;
  work_date: string;
  hours: string;
  quantity: string | null;
  started_at: string | null;
  ended_at: string | null;
  source: string;
  status: string;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
}

interface WorkerItem {
  id: string;
  full_name: string;
  personnel_no: string;
}

interface OrderItem {
  id: string;
  number: string;
  title: string;
}

export interface DayApprovalProps {
  sectionId: string;
  // Raised by the parent when the marks of the day changed on the server (a task accepted).
  reloadKey?: number;
  today: string;
}

function formatSource(source: string): string {
  if (source === "phone") return t("master.day.source_phone");
  if (source === "tablet") return t("master.day.source_tablet");
  if (source === "master") return t("master.day.source_master");
  return source;
}

export function DayApproval({ sectionId, today, reloadKey = 0 }: DayApprovalProps) {
  const [workDate, setWorkDate] = useState(today);
  const previousToday = useRef(today);
  const [entries, setEntries] = useState<TimeEntryItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const workersApi = useApi<WorkerItem[]>("/workers");
  const ordersApi = useApi<OrderItem[]>("/worker/orders");

  // Day approve confirm dialog
  const [approveOpen, setApproveOpen] = useState(false);
  const [approveSending, setApproveSending] = useState(false);
  const [approveError, setApproveError] = useState<ApiError | null>(null);
  const [approvedResult, setApprovedResult] = useState<{ approved: number; skipped: number } | null>(null);

  // Reject dialog
  const [rejectingEntry, setRejectingEntry] = useState<TimeEntryItem | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [rejectError, setRejectError] = useState<string | null>(null);
  const [rejectSending, setRejectSending] = useState(false);

  useEffect(() => {
    const previous = previousToday.current;
    previousToday.current = today;
    setWorkDate((current) => (current === previous ? today : current));
  }, [today]);

  const loadEntries = async (date: string) => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<TimeEntryItem[]>(
        `/time-entries?section_id=${sectionId}&work_date=${date}`,
      );
      setEntries(data);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err);
      } else {
        setError(new ApiError(0, "network_error", null));
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (sectionId && workDate) {
      loadEntries(workDate);
    }
  }, [sectionId, workDate, reloadKey]);

  const handleApproveConfirm = async () => {
    setApproveSending(true);
    setApproveError(null);
    try {
      const res = await apiFetch<{ approved: number; skipped_own: number }>(
        "/time-entries/approve",
        {
          method: "POST",
          json: { section_id: sectionId, work_date: workDate },
        },
      );
      setApprovedResult({ approved: res.approved, skipped: res.skipped_own });
      setApproveOpen(false);
      loadEntries(workDate);
    } catch (err) {
      if (err instanceof ApiError) {
        setApproveError(err);
      } else {
        setApproveError(new ApiError(0, "network_error", null));
      }
    } finally {
      setApproveSending(false);
    }
  };

  const handleRejectSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!rejectingEntry) return;

    if (!rejectReason.trim()) {
      setRejectError(t("master.reject_reason_required"));
      return;
    }

    setRejectSending(true);
    setRejectError(null);
    try {
      await apiFetch(`/time-entries/${rejectingEntry.id}/reject`, {
        method: "POST",
        json: { reason: rejectReason.trim() },
      });
      setRejectingEntry(null);
      setRejectReason("");
      loadEntries(workDate);
    } catch (err) {
      if (err instanceof ApiError) {
        setRejectError(errorText(err));
      } else {
        setRejectError(t("errors.network_error"));
      }
    } finally {
      setRejectSending(false);
    }
  };

  const workerMap = new Map((workersApi.data ?? []).map((w) => [w.id, w.full_name]));
  const orderMap = new Map((ordersApi.data ?? []).map((o) => [o.id, o.number]));

  const columns: TableColumn[] = [
    { key: "worker", label: t("master.day.worker") },
    { key: "order", label: t("master.day.order") },
    { key: "hours_quantity", label: t("master.day.hours_quantity") },
    { key: "source", label: t("master.day.source") },
    { key: "status", label: t("master.day.status") },
    { key: "actions", label: t("master.day.actions") },
  ];

  const rows: TableRow[] = entries.map((entry) => ({
    id: entry.id,
    worker: workerMap.get(entry.worker_id) ?? entry.worker_id,
    order: entry.order_id === null ? t("worker.hours.no_order") : orderMap.get(entry.order_id) ?? entry.order_id,
    hours_quantity: formatHoursAndQuantity(entry.hours, entry.quantity),
    source: formatSource(entry.source),
    status: entry.status === "approved"
      ? t("worker.hours.status_approved")
      : entry.status === "rejected"
        ? t("worker.hours.status_rejected")
        : t("worker.hours.status_pending"),
    actions: entry.status === "pending" && (
      <Button
        type="button"
        size="sm"
        variant="ghost"
        onClick={() => {
          setRejectReason("");
          setRejectError(null);
          setRejectingEntry(entry);
        }}
      >
        {t("master.reject_entry")}
      </Button>
    ),
  }));

  const hasPending = entries.some((e) => e.status === "pending");

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <label htmlFor="day-date" className="text-sm font-medium text-text-primary">
            {t("master.day.date")}:
          </label>
          <TextInput
            id="day-date"
            type="date"
            value={workDate}
            onChange={(e) => {
              setWorkDate(e.target.value);
              setApprovedResult(null);
            }}
          />
        </div>

        <Button
          type="button"
          disabled={!hasPending || loading}
          onClick={() => {
            setApproveError(null);
            setApprovedResult(null);
            setApproveOpen(true);
          }}
        >
          {t("master.approve_day")}
        </Button>
      </div>

      {approvedResult && (
        <div role="status" className="rounded-md bg-status-ok-bg p-3 text-sm text-status-ok">
          {t("master.approved", {
            approved: approvedResult.approved,
            skipped: approvedResult.skipped,
          })}
        </div>
      )}

      {error && <ErrorLine error={error} onRetry={() => loadEntries(workDate)} />}

      {loading && <p className="text-sm text-text-secondary">{t("block.loading")}</p>}

      {!loading && entries.length === 0 && (
        <p className="text-sm text-text-secondary">{t("master.day.empty")}</p>
      )}

      {entries.length > 0 && <Table columns={columns} rows={rows} />}

      <ConfirmDialog
        open={approveOpen}
        title={t("master.approve_title")}
        text={t("master.approve_text")}
        confirm={t("master.approve_confirm")}
        keep={t("master.approve_keep")}
        sending={approveSending}
        error={approveError}
        onConfirm={handleApproveConfirm}
        onClose={() => !approveSending && setApproveOpen(false)}
      />

      <Dialog
        open={rejectingEntry !== null}
        onOpenChange={(next) => (!next && !rejectSending ? setRejectingEntry(null) : undefined)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("master.reject_title")}</DialogTitle>
          </DialogHeader>

          <form onSubmit={handleRejectSubmit} className="flex flex-col gap-4">
            <FormField id="reject-reason" label={t("master.reject_reason")} error={rejectError ?? undefined}>
              {(aria) => (
                <TextArea
                  {...aria}
                  value={rejectReason}
                  onChange={(e) => {
                    setRejectReason(e.target.value);
                    setRejectError(null);
                  }}
                  disabled={rejectSending}
                  rows={3}
                  autoFocus
                />
              )}
            </FormField>

            <div className="flex justify-end gap-2">
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={rejectSending}
                onClick={() => setRejectingEntry(null)}
              >
                {t("master.reject_keep")}
              </Button>
              <DangerButton type="submit" size="sm" disabled={rejectSending}>
                {rejectSending ? t("common.sending") : t("master.reject_confirm")}
              </DangerButton>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
