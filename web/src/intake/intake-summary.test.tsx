import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { t } from "../i18n/t";
import { IntakeSummary } from "./intake-summary";
import type { IntakeSummary as Summary } from "./types";

const base: Summary = {
  pages: 1, unread_pages: [], tables: 1, unknown_tables: 0, rows: 0, flagged_rows: 0,
  blocking: 0, waiting_model: 0, model_failed: 0,
};

test("skipped bodies are shown only when there are some", () => {
  const { rerender } = render(<IntakeSummary summary={{ ...base, skipped_no_volume: 0 }} />);
  expect(screen.queryByText(t("intake.summary.skipped_no_volume"))).toBeNull();
  rerender(<IntakeSummary summary={{ ...base, skipped_no_volume: 3, step_unit: "mm", step_extent_mm: 6000 }} />);
  expect(screen.getByText(t("intake.summary.skipped_no_volume")).nextSibling?.textContent).toBe("3");
  expect(screen.getByText(t("intake.summary.no_rows_skipped"))).toBeTruthy();
  expect(screen.getByText(t("intake.summary.step_unit")).nextSibling?.textContent).toBe("mm");
});
