// A short break at the end of every hour of the shift: 08:00–17:00 with 10 minutes gives 08:50–09:00, 09:50–10:00 …
// An hour that already meets a break of the list (the lunch) gets none. Times are "HH:MM"; whole minutes only.
export type BreakPair = { start: string; end: string };

const CLOCK = /^(\d{2}):(\d{2})(?::\d{2})?$/;

export function minutesOf(time: string): number | null {
  const match = CLOCK.exec(time);
  if (match === null) return null;
  const hours = Number.parseInt(match[1] ?? "", 10);
  const minutes = Number.parseInt(match[2] ?? "", 10);
  return hours <= 23 && minutes <= 59 ? hours * 60 + minutes : null;
}

function clock(total: number): string {
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

// null: the shift or the length cannot be read (end not after start, length outside 1…59).
export function hourlyBreaks(
  shiftStart: string,
  shiftEnd: string,
  length: number,
  existing: readonly BreakPair[],
): BreakPair[] | null {
  const from = minutesOf(shiftStart);
  const to = minutesOf(shiftEnd);
  if (from === null || to === null || to <= from) return null;
  if (!Number.isInteger(length) || length < 1 || length > 59) return null;
  const taken = existing.flatMap((item) => {
    const start = minutesOf(item.start);
    const end = minutesOf(item.end);
    return start !== null && end !== null && end > start ? [[start, end] as const] : [];
  });
  const result: BreakPair[] = [];
  for (let hourEnd = from + 60; hourEnd <= to; hourEnd += 60) {
    const hourStart = hourEnd - 60;
    if (taken.some(([start, end]) => start < hourEnd && end > hourStart)) continue;
    result.push({ start: clock(hourEnd - length), end: clock(hourEnd) });
  }
  return result;
}

export function sortBreaks(breaks: readonly BreakPair[]): BreakPair[] {
  return [...breaks].sort((a, b) => (minutesOf(a.start) ?? 1440) - (minutesOf(b.start) ?? 1440));
}
