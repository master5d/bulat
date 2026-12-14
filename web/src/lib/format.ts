// Money arrives as strings and becomes whole kopecks (bigint); it never passes through number.
const MONEY = /^(-)?(\d+)(?:\.(\d+))?$/;
// "1234567.89" → 123456789n; "-0.01" → -1n; "0" → 0n; "1000.5" → 100050n; "12.3400" → 1234n
// дробная часть длиннее 2 знаков допускается, только если хвост — нули; иначе Error("money_scale")
// не строка или не по регулярке → Error("money_format"); number на вход не принимается типом
export function parseKopecks(value: string): bigint {
  if (typeof value !== "string") throw new Error("money_format");
  const match = MONEY.exec(value);
  if (match === null) throw new Error("money_format");
  const [, minus, whole, fraction = ""] = match;
  if (fraction.length > 2 && !/^0+$/.test(fraction.slice(2))) throw new Error("money_scale");
  const kopecks = BigInt(whole as string) * 100n + BigInt(fraction.slice(0, 2).padEnd(2, "0"));
  return minus ? -kopecks : kopecks;
}

const NBSP = String.fromCharCode(0xa0);
const MINUS = String.fromCharCode(0x2212);
const groups = new Intl.NumberFormat("ru-RU");

export function formatRub(kopecks: bigint, opts: { kopecks: boolean }): string {
  const negative = kopecks < 0n;
  const abs = negative ? -kopecks : kopecks;
  let body: string;
  let zero: boolean;
  if (opts.kopecks) {
    body = `${groups.format(abs / 100n)},${(abs % 100n).toString().padStart(2, "0")}`;
    zero = abs === 0n;
  } else {
    // Half away from zero, in whole kopecks.
    const rubles = (abs + 50n) / 100n;
    body = groups.format(rubles);
    zero = rubles === 0n;
  }
  return `${negative && !zero ? MINUS : ""}${body}${NBSP}₽`;
}

const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;
const dayMonth = new Intl.DateTimeFormat("ru-RU", { timeZone: "UTC", day: "numeric", month: "long" });

// The shop date is a calendar day: it is formatted in UTC, the browser time zone takes no part.
export function formatDate(iso: string): string {
  const match = ISO_DATE.exec(iso);
  if (match === null) throw new Error("date_format");
  const [, year, month, day] = match;
  return dayMonth.format(new Date(Date.UTC(Number(year), Number(month) - 1, Number(day))));
}

const dayMonthYear = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "UTC",
  day: "numeric",
  month: "long",
  year: "numeric",
});

export function formatDateWithYear(iso: string): string {
  const match = ISO_DATE.exec(iso);
  if (match === null) throw new Error("date_format");
  const [, year, month, day] = match;
  const formatted = dayMonthYear.format(new Date(Date.UTC(Number(year), Number(month) - 1, Number(day))));
  const suffix = `${String.fromCharCode(0x433)}.`;
  return `${formatted.replace(suffix, "").trimEnd()} ${suffix}`;
}

const RATIO = /^(-)?(\d+)(?:\.(\d+))?$/;

// "0.8500" → "85 %": the ratio goes to whole ten-thousandths, then to whole percent (half away from zero).
export function formatPercent(ratio: string): string {
  const match = RATIO.exec(ratio);
  if (match === null) throw new Error("ratio_format");
  const [, minus, whole, fraction = ""] = match;
  if (fraction.length > 4 && !/^0+$/.test(fraction.slice(4))) throw new Error("ratio_scale");
  const units = BigInt(whole as string) * 10000n + BigInt(fraction.slice(0, 4).padEnd(4, "0"));
  const percent = (units + 50n) / 100n;
  return `${minus && percent !== 0n ? MINUS : ""}${groups.format(percent)}${NBSP}%`;
}

const HOURS_RE = /^(-)?(\d+)(?:\.(\d+))?$/;
const HOUR_SUFFIX = String.fromCharCode(0x20, 0x0447);

// Hours arrive as strings ("7.50", "8.00", "0.25"); formatted without number, zeros trimmed.
export function formatHours(value: string): string {
  if (typeof value !== "string") throw new Error("hours_format");
  const match = HOURS_RE.exec(value);
  if (match === null) throw new Error("hours_format");
  const [, minus, whole, rawFraction = ""] = match;
  const fraction = rawFraction.replace(/0+$/, "");
  const formattedWhole = groups.format(BigInt(whole as string));
  const sign = minus && (formattedWhole !== "0" || fraction.length > 0) ? MINUS : "";
  if (fraction.length === 0) {
    return `${sign}${formattedWhole}${HOUR_SUFFIX}`;
  }
  return `${sign}${formattedWhole},${fraction}${HOUR_SUFFIX}`;
}

export function formatDuration(ms: number): string {
  const totalSeconds = Math.floor(Math.max(0, ms) / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return `${hours}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function formatQuantity(value: string): string {
  const [whole = "0", fraction = ""] = value.split(".");
  const trimmed = fraction.replace(/0+$/, "");
  return trimmed.length > 0 ? `${whole},${trimmed}` : whole;
}

const ZERO_HOURS_RE = /^0+(\.0+)?$/;

export function formatHoursAndQuantity(
  hours: string | null | undefined,
  quantity: string | null | undefined,
): string {
  const parts: string[] = [];
  if (hours && !ZERO_HOURS_RE.test(hours)) parts.push(formatHours(hours));
  if (quantity !== null && quantity !== undefined) parts.push(formatQuantity(quantity));
  return parts.join(" · ");
}
