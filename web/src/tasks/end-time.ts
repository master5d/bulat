import { minutesOf } from "../settings/hourly-breaks";
import { shopDay } from "../worker/shop-day";

const DAY_MIN = 1440;
const LOCAL = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/;

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

// Offset of the zone from UTC at the moment `at`, in milliseconds.
function zoneOffset(timezone: string, at: number): number {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(at);
  const get = (type: string) => Number(parts.find((part) => part.type === type)?.value ?? "0");
  const wall = Date.UTC(get("year"), get("month") - 1, get("day"), get("hour"), get("minute"), get("second"));
  return wall - Math.floor(at / 1000) * 1000;
}

// A datetime-local value read as wall-clock time of the shop zone (not of the browser) -> ISO moment in UTC.
export function shopLocalToIso(local: string, timezone: string): string | null {
  const match = LOCAL.exec(local);
  if (match === null) return null;
  const [, y, mo, d, h, mi] = match;
  const guess = Date.UTC(Number(y), Number(mo) - 1, Number(d), Number(h), Number(mi));
  let moment = guess - zoneOffset(timezone, guess);
  moment = guess - zoneOffset(timezone, moment);
  return new Date(moment).toISOString();
}

// End of the working window of the day the task was started, as a datetime-local value of the shop zone.
// Mirrors bulat.workwindow.work_window: a break inside the window pushes its end later. "" when the start is unknown.
export function windowEndLocal(
  startedAt: string | null,
  timezone: string,
  shiftStart: string | null,
  shiftHours: string | undefined,
  breaks: readonly (readonly [string, string])[],
): string {
  if (startedAt === null || shiftStart === null || shiftHours === undefined) return "";
  const start = minutesOf(shiftStart);
  const hours = Number(shiftHours);
  const startMs = Date.parse(startedAt);
  if (start === null || !Number.isFinite(hours) || Number.isNaN(startMs)) return "";
  const day = shopDay(timezone, startMs);

  let end = start + Math.round(hours * 60);
  const intervals: [number, number][] = [];
  for (const shift of [-1, 0, 1]) {
    for (const [from, to] of breaks) {
      const a = minutesOf(from);
      const b = minutesOf(to);
      if (a === null || b === null || a === b) continue;
      const left = shift * DAY_MIN + a;
      const right = shift * DAY_MIN + (b < a ? DAY_MIN : 0) + b;
      if (right > start) intervals.push([Math.max(start, left), right]);
    }
  }
  intervals.sort((x, y) => x[0] - y[0] || x[1] - y[1]);
  let covered = start;
  for (const [left, right] of intervals) {
    if (left >= end) break;
    end += Math.max(0, right - Math.max(left, covered));
    covered = Math.max(covered, right);
  }

  const [y = 1970, m = 1, d = 1] = day.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d + Math.floor(end / DAY_MIN)));
  const inDay = ((end % DAY_MIN) + DAY_MIN) % DAY_MIN;
  return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}T${pad(Math.floor(inDay / 60))}:${pad(inDay % 60)}`;
}
