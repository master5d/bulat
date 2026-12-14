import { Button } from "@desops/ui-kit/components/button";
import { type ReactNode } from "react";

import { t } from "../i18n/t";
import { QueueStatusBadge } from "./queue-status";

export interface WorkerShellProps {
  title: ReactNode;
  nav?: ReactNode;
  status: {
    pending: number;
    rejected: number;
  } | null;
  onUpdate?: (() => void) | null;
  rejectedTo?: string;
  children: ReactNode;
}

export function WorkerShell({
  title,
  nav,
  status,
  onUpdate,
  rejectedTo = "/w/rejected",
  children,
}: WorkerShellProps) {
  return (
    <div className="flex min-h-screen flex-col bg-surface-subtle text-text-primary">
      <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-outline bg-surface-panel px-4 shadow-sm">
        <div className="flex items-center gap-3">
          <h1 className="text-base font-semibold leading-none text-text-primary">
            {title}
          </h1>
        </div>

        <div className="flex items-center gap-3">
          {status !== null && <QueueStatusBadge status={status} rejectedTo={rejectedTo} />}
          {onUpdate && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={onUpdate}
              className="text-dense"
            >
              {t("worker.update")}
            </Button>
          )}
        </div>
      </header>

      {/* Room at the bottom for the fixed navigation and the feedback button above it (bottom-20 + min-h-touch). */}
      <main className="flex-1 p-4 pb-36">{children}</main>

      {nav && (
        <nav className="fixed bottom-0 left-0 right-0 z-20 flex min-h-touch items-center justify-around border-t border-outline bg-surface-panel px-2 shadow-lg">
          {nav}
        </nav>
      )}
    </div>
  );
}
