// @vitest-environment node
import { expect, test } from "vitest";

import { hourlyBreaks, sortBreaks } from "./hourly-breaks";

test("a break at the end of every hour of the shift", () => {
  expect(hourlyBreaks("08:00", "11:00", 10, [])).toEqual([
    { start: "08:50", end: "09:00" },
    { start: "09:50", end: "10:00" },
    { start: "10:50", end: "11:00" },
  ]);
});

test("an hour that meets an existing break gets none", () => {
  const lunch = [{ start: "12:00", end: "13:00" }];
  const made = hourlyBreaks("10:00", "14:00", 5, lunch);
  expect(made).toEqual([
    { start: "10:55", end: "11:00" },
    { start: "11:55", end: "12:00" },
    { start: "13:55", end: "14:00" },
  ]);
});

test("a second run adds nothing: every hour already has its break", () => {
  const first = hourlyBreaks("08:00", "17:00", 10, []) ?? [];
  expect(hourlyBreaks("08:00", "17:00", 10, first)).toEqual([]);
});

test("a shift that does not start on the hour and an incomplete last hour", () => {
  expect(hourlyBreaks("08:30", "10:45", 10, [])).toEqual([
    { start: "09:20", end: "09:30" },
    { start: "10:20", end: "10:30" },
  ]);
});

test.each([
  ["17:00", "08:00", 10],
  ["08:00", "08:00", 10],
  ["", "17:00", 10],
  ["08:00", "25:00", 10],
  ["08:00", "17:00", 0],
  ["08:00", "17:00", 60],
  ["08:00", "17:00", 7.5],
])("an unreadable shift or length gives null: %s–%s, %s", (start, end, length) => {
  expect(hourlyBreaks(start, end, length, [])).toBeNull();
});

test("breaks are put in the order of the day, unreadable ones last", () => {
  expect(sortBreaks([{ start: "12:00", end: "13:00" }, { start: "", end: "" }, { start: "08:50", end: "09:00" }])).toEqual([
    { start: "08:50", end: "09:00" },
    { start: "12:00", end: "13:00" },
    { start: "", end: "" },
  ]);
});
