import { FEEDBACK_KINDS } from "../feedback/feedback-dialog";
import { t } from "../i18n/t";
import { isFileItem, type RejectedItem } from "./queue";
import { rejectedReason } from "./rejected-format";

const FEEDBACK_PATHS: readonly string[] = ["/worker/feedback", "/feedback"];

// A rejected item is a feedback by its path: it has no order, section or worker, only a kind and a text. An attachment
// of a feedback (plan 44) is one too.
export function isFeedbackItem(item: Pick<RejectedItem, "path">): boolean {
  return FEEDBACK_PATHS.includes(item.path) || isFileItem(item);
}

// An attachment the server turned down (422 type or limit, 413, 409, 404): its name, the reason and "Убрать". The
// bytes cannot be shown back, the person attaches the file again to a new message if it is still needed.
function RejectedFileCard({ item, onRemove }: { item: RejectedItem; onRemove: () => void }) {
  const name = typeof item.body.name === "string" ? item.body.name : "—";
  return (
    <div className="flex flex-col gap-2 rounded border border-outline bg-surface-panel p-3">
      <div className="flex items-start justify-between gap-3">
        <p className="min-w-0 break-words text-sm font-medium">{t("worker.rejected.feedback_file", { name })}</p>
        <button
          type="button"
          className="min-h-touch shrink-0 rounded border border-outline px-3 text-sm"
          onClick={onRemove}
        >
          {t("worker.rejected.feedback_remove")}
        </button>
      </div>
      <p role="alert" className="text-sm text-status-critical">
        {rejectedReason(item)}
      </p>
    </div>
  );
}

// The server turned the message down (403/422/409): the card keeps the whole text on screen so the person can copy it
// (the widget must not lose what was typed), names the reason, and "Убрать" takes the item off the queue.
export function RejectedFeedbackCard({ item, onRemove }: { item: RejectedItem; onRemove: () => void }) {
  if (isFileItem(item)) return <RejectedFileCard item={item} onRemove={onRemove} />;
  const kind = FEEDBACK_KINDS.find((candidate) => candidate === item.body.kind);
  const text = typeof item.body.text === "string" ? item.body.text : "";
  return (
    <div className="flex flex-col gap-2 rounded border border-outline bg-surface-panel p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1 text-sm">
          <p className="font-medium">
            {t("worker.rejected.feedback", { kind: kind ? t(`feedback.kind.${kind}`) : "—" })}
          </p>
          <p className="select-text whitespace-pre-wrap break-words">{text}</p>
          <p className="text-text-secondary">{t("worker.rejected.feedback_hint")}</p>
        </div>
        <button
          type="button"
          className="min-h-touch shrink-0 rounded border border-outline px-3 text-sm"
          onClick={onRemove}
        >
          {t("worker.rejected.feedback_remove")}
        </button>
      </div>
      <p role="alert" className="text-sm text-status-critical">
        {rejectedReason(item)}
      </p>
    </div>
  );
}
