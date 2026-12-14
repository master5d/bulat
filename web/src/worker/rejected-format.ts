import { ApiError, errorText } from "../api/client";
import { hasKey, t } from "../i18n/t";
import { formatDate, formatHoursAndQuantity } from "../lib/format";
import { shopDay } from "./shop-day";
import { type RejectedItem, taskAction } from "./queue";

const dayFormatter = (timeZone: string) => new Intl.DateTimeFormat("ru-RU", {
  timeZone, day: "numeric", month: "long",
});
const timeFormatter = (timeZone: string) => new Intl.DateTimeFormat("ru-RU", {
  timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

export function rejectedWhen(body: Record<string, unknown>, timezone: string | null): string {
  const started = typeof body.started_at === "string" ? body.started_at : null;
  const ended = typeof body.ended_at === "string" ? body.ended_at : null;
  if (started && ended) {
    if (!timezone) return t("worker.rejected.time_unknown");
    const startDate = new Date(started);
    const endDate = new Date(ended);
    if (Number.isNaN(startDate.valueOf()) || Number.isNaN(endDate.valueOf())) return t("worker.rejected.time_unknown");
    const startDay = shopDay(timezone, startDate.valueOf());
    const endDay = shopDay(timezone, endDate.valueOf());
    const dayStart = dayFormatter(timezone).format(startDate);
    const dayEnd = dayFormatter(timezone).format(endDate);
    const times = `${timeFormatter(timezone).format(startDate)}–${timeFormatter(timezone).format(endDate)}`;
    return startDay === endDay ? `${dayStart}, ${times}` : `${dayStart}, ${timeFormatter(timezone).format(startDate)} – ${dayEnd}, ${timeFormatter(timezone).format(endDate)}`;
  }
  // A task action (plan 53) carries one moment: `at` (start, block) or `ended_at` (submit).
  const moment = typeof body.at === "string" ? body.at : typeof body.ended_at === "string" ? body.ended_at : null;
  if (moment !== null && timezone) {
    const date = new Date(moment);
    if (!Number.isNaN(date.valueOf())) return `${dayFormatter(timezone).format(date)}, ${timeFormatter(timezone).format(date)}`;
  }
  if (typeof body.work_date === "string") {
    const amount = formatHoursAndQuantity(
      typeof body.hours === "string" ? body.hours : null,
      typeof body.quantity === "string" ? body.quantity : null,
    );
    return `${formatDate(body.work_date)}${amount ? ` · ${amount}` : ""}`;
  }
  return t("worker.rejected.time_unknown");
}

export function rejectedReason(item: Pick<RejectedItem, "status" | "code" | "body"> & { path?: string }): string {
  if (item.path !== undefined && taskAction(item.path) !== null) {
    return hasKey(`errors.${item.code}`) ? errorText(new ApiError(item.status, item.code, null)) : t("worker.rejected.task_default");
  }
  if (item.code === "missing_amount" && typeof item.body.started_at === "string") {
    return t("worker.rejected.no_paid_time");
  }
  return errorText(new ApiError(item.status, item.code, null));
}
