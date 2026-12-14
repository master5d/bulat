import { AlertCircle, Check, Clock } from "lucide-react";
import { Link } from "react-router";

import { t, tp } from "../i18n/t";

export interface QueueStatusBadgeProps {
  status: {
    pending: number;
    rejected: number;
  };
  rejectedTo: string;
}

export function QueueStatusBadge({ status, rejectedTo }: QueueStatusBadgeProps) {
  if (status.rejected > 0) {
    return (
      <span
        role="status"
        className="inline-flex items-center gap-1.5 text-dense font-medium text-status-critical"
      >
        <Link to={rejectedTo} className="inline-flex items-center gap-1 underline-offset-2 hover:underline">
          <AlertCircle aria-hidden="true" className="size-4 shrink-0" />
          {tp("worker.queue.rejected", status.rejected)}
        </Link>
        {status.pending > 0 && (
          <>
            <span aria-hidden="true">·</span>
            <span className="inline-flex items-center gap-1">
              <Clock aria-hidden="true" className="size-4 shrink-0" />
              {tp("worker.queue.pending", status.pending)}
            </span>
          </>
        )}
      </span>
    );
  }

  if (status.pending > 0) {
    return (
      <span
        role="status"
        className="inline-flex items-center gap-1.5 text-dense font-medium text-status-warning"
      >
        <Clock aria-hidden="true" className="size-4 shrink-0" />
        <span>{tp("worker.queue.pending", status.pending)}</span>
      </span>
    );
  }

  return (
    <span
      role="status"
      className="inline-flex items-center gap-1.5 text-dense font-medium text-status-success"
    >
      <Check aria-hidden="true" className="size-4 shrink-0" />
      <span>{t("worker.queue.synced")}</span>
    </span>
  );
}
