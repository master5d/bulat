import { useEffect, useState } from "react";

import { BlockFrame } from "../components/block";
import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { formatHours, formatRub, parseKopecks } from "../lib/format";
import { pending, type QueueItem, taskAction } from "./queue";
import { isFeedbackItem } from "./rejected-feedback-card";
import { workerFetch } from "./worker-client";

export interface SummaryPeriod {
  hours: string;
  hours_pending: string;
  piece_pay: string | null;
  piece_pay_pending: string | null;
}

export interface SummaryEntry {
  id: string;
  order_id: string | null;
  task_id?: string | null;
  order_number: string;
  section_id: string;
  started_at: string | null;
  ended_at: string | null;
  work_date: string;
  hours: string;
  quantity: string | null;
  status: "approved" | "pending" | "rejected" | string;
  source: string;
}

export interface WorkerSummary {
  on: string;
  scheme: string | null;
  day: SummaryPeriod;
  month: SummaryPeriod;
  entries: SummaryEntry[];
}

export interface HoursPageProps {
  channel: "worker" | "tablet";
  owner: string;
  workerId: string;
  pinSummary?: WorkerSummary | null;
}

export function HoursPage({ channel, owner, workerId, pinSummary }: HoursPageProps) {
  const [tab, setTab] = useState<"day" | "month">("day");
  const [summary, setSummary] = useState<WorkerSummary | null>(null);
  const [queuedItems, setQueuedItems] = useState<QueueItem[]>([]);

  useEffect(() => {
    let mounted = true;
    if (pinSummary) {
      setSummary(pinSummary);
    } else {
      void workerFetch<WorkerSummary>(channel, `/worker/summary?worker_id=${workerId}`)
        .then((data) => {
          if (mounted && data) {
            setSummary(data);
          }
        })
        .catch(() => {
          // Offline or server unavailable
        });
    }

    void pending(owner).then((items) => {
      if (mounted) {
        // Only marks: a queued feedback and its attachments are not time and have no row here.
        setQueuedItems(
          items.filter((item) => !isFeedbackItem(item) && taskAction(item.path) === null && (!item.body.worker_id || item.body.worker_id === workerId)),
        );
      }
    });

    return () => {
      mounted = false;
    };
  }, [channel, owner, workerId, pinSummary]);

  const currentPeriod = tab === "day" ? summary?.day : summary?.month;
  const payStr = currentPeriod?.piece_pay;

  let showPay = false;
  if (payStr !== null && payStr !== undefined) {
    if (summary?.scheme === "piece") {
      showPay = true;
    } else if (summary?.month?.piece_pay && parseKopecks(summary.month.piece_pay) > 0n) {
      showPay = true;
    }
  }

  const isTabletWithoutPay = !pinSummary && summary?.scheme === "piece";

  return (
    <div className="flex flex-col gap-6">
      {/* Day / Month Tabs */}
      <div className="flex rounded border border-outline bg-surface-panel p-1">
        <button
          type="button"
          onClick={() => setTab("day")}
          className={`min-h-touch flex-1 rounded text-sm font-medium ${
            tab === "day"
              ? "bg-primary text-on-primary"
              : "text-text-secondary hover:text-text-primary"
          }`}
        >
          {t("worker.hours.tab_day")}
        </button>
        <button
          type="button"
          onClick={() => setTab("month")}
          className={`min-h-touch flex-1 rounded text-sm font-medium ${
            tab === "month"
              ? "bg-primary text-on-primary"
              : "text-text-secondary hover:text-text-primary"
          }`}
        >
          {t("worker.hours.tab_month")}
        </button>
      </div>

      {/* Summary Metrics */}
      <div className="grid grid-cols-2 gap-4">
        <BlockFrame title={t("worker.hours.approved")}>
          <p className="text-3xl font-semibold text-text-primary">
            {currentPeriod ? formatHours(currentPeriod.hours) : "—"}
          </p>
        </BlockFrame>

        <BlockFrame title={t("worker.hours.pending")}>
          <p className="text-3xl font-semibold text-text-secondary">
            {currentPeriod ? formatHours(currentPeriod.hours_pending) : "—"}
          </p>
        </BlockFrame>
      </div>

      {/* Piece Pay Section */}
      {showPay && payStr && (
        <BlockFrame title={t("worker.hours.piece_pay")}>
          <p className="text-3xl font-semibold text-status-good">
            {formatRub(parseKopecks(payStr), { kopecks: true })}
          </p>
        </BlockFrame>
      )}

      {/* Tablet pay hint */}
      {isTabletWithoutPay && (
        <div className="rounded border border-outline bg-surface-panel p-4">
          <p className="text-sm text-text-secondary">{t("worker.hours.pay_by_pin")}</p>
        </div>
      )}

      {/* Time entries list */}
      <BlockFrame title={t("worker.hours.entries")}>
        <div className="flex flex-col gap-3">
          {/* Queued marks */}
          {queuedItems.map((item) => {
            const body = item.body as {
              quantity?: string;
              started_at?: string;
              ended_at?: string;
            };
            return (
              <div
                key={item.id}
                className="flex min-h-touch items-center justify-between border-b border-outline pb-2"
              >
                <div>
                  <p className="text-sm font-medium text-text-primary">
                    {body.quantity ? `${body.quantity}` : "—"}
                  </p>
                </div>
                <StatusBadge tone="neutral" label={t("worker.hours.status_queued")} />
              </div>
            );
          })}

          {/* Server entries */}
          {summary?.entries.map((entry) => {
            let tone: "good" | "warning" | "critical" = "neutral" as any;
            let label = "";
            if (entry.status === "approved") {
              tone = "good";
              label = t("worker.hours.status_approved");
            } else if (entry.status === "pending") {
              tone = "warning";
              label = t("worker.hours.status_pending");
            } else {
              tone = "critical";
              label = t("worker.hours.status_rejected");
            }

            const valText = entry.quantity
              ? `${entry.quantity}`
              : formatHours(entry.hours);

            return (
              <div
                key={entry.id}
                className="flex min-h-touch items-center justify-between border-b border-outline pb-2"
              >
                <div>
                  <p className="text-sm font-medium text-text-primary">
                    {entry.order_id === null ? t("worker.hours.no_order") : entry.order_number ? `№ ${entry.order_number}` : ""} · {valText}
                  </p>
                </div>
                <StatusBadge tone={tone} label={label} />
              </div>
            );
          })}

          {summary?.entries.length === 0 && queuedItems.length === 0 && (
            <p className="text-sm text-text-secondary">{t("worker.hours.no_entries")}</p>
          )}
        </div>
      </BlockFrame>
    </div>
  );
}
