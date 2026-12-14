import { Button } from "@desops/ui-kit/components/button";
import { CircleAlert } from "lucide-react";
import { Link } from "react-router";

import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { useIntake } from "./api";
import { toneOf } from "./labels";

// One line of the metal block: the state of the last intake of the inquiry and the way into it. No intake: only the
// empty live region (so the text that appears later is announced). A failed read is told, never silent.
export function IntakeStatusLine({ inquiryId }: { inquiryId: string }) {
  const { data, error, reload } = useIntake(inquiryId);
  return (
    <div role="status" className="empty:sr-only">
      {data !== null ? (
        <div role="group" className="flex flex-wrap items-center gap-x-3 gap-y-1 text-dense" aria-label={t("intake.line.label")}>
          <StatusBadge tone={toneOf(data.status, data.summary.blocking)} label={t(`intake.status.${data.status}`)} />
          <span className="break-all">{data.file.name}</span>
          <span className="text-text-secondary">
            {t("intake.line.counts", { flagged: data.summary.flagged_rows, blocking: data.summary.blocking })}
          </span>
          <Link to={`/inquiries/${encodeURIComponent(inquiryId)}/intake`} className="text-primary underline underline-offset-2">
            {t("intake.line.open")}
          </Link>
        </div>
      ) : error !== null ? (
        <div className="flex flex-wrap items-center gap-2 text-dense text-text-primary">
          <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
          <span>{t("intake.line.read_failed")}</span>
          <Button type="button" size="sm" variant="outline" onClick={reload}>
            {t("intake.line.retry")}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
