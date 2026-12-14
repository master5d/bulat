import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import rawFixture from "../test/fixtures/cutting-plan.json";
import { groupOf, kg, meters, stockText, variantOf } from "./format";
import { SummaryTable } from "./summary-table";
import type { CuttingState, GroupPlan, PlanData, SummaryRow } from "./types";

const fixture: CuttingState = rawFixture as CuttingState;

function requirePlan(state: CuttingState): PlanData {
  if (state.plan === null) throw new Error("fixture has no plan");
  return state.plan.data;
}

test("row numbers match formatted fixture values and plate row has no button", () => {
  const data = requirePlan(fixture);
  const noSplice = variantOf(data, "no_splice");

  render(<SummaryTable data={data} summary={fixture.summary} variant="no_splice" />);

  const headers = screen.getAllByRole("columnheader").map((th) => th.textContent);
  expect(headers).toEqual([
    "Профиль",
    "Сталь",
    "Деталей",
    "м",
    "кг чист.",
    "Хлысты",
    "кг к закупке",
    "Отход, кг",
  ]);

  const rows = screen.getAllByRole("row").slice(1);
  expect(rows).toHaveLength(fixture.summary.length);

  const pipeSummary = fixture.summary[0] as SummaryRow;
  const pipeGroup = groupOf(noSplice, pipeSummary) as GroupPlan;
  const pipeCells = within(rows[0] as HTMLElement).getAllByRole("cell").map((td) => td.textContent);
  expect(pipeCells).toEqual([
    pipeSummary.group,
    pipeSummary.steel,
    String(pipeSummary.parts),
    meters(pipeSummary.length_mm),
    kg(pipeSummary.net_kg),
    stockText(pipeGroup),
    kg(pipeGroup.purchased_kg),
    kg(pipeGroup.waste_kg),
  ]);

  const plateSummary = fixture.summary[2] as SummaryRow;
  const plateRow = rows[2] as HTMLElement;
  expect(within(plateRow).queryByRole("button")).toBeNull();
  const plateCells = within(plateRow).getAllByRole("cell").map((td) => td.textContent);
  expect(plateCells).toEqual([
    plateSummary.group,
    plateSummary.steel,
    String(plateSummary.parts),
    "—",
    kg(plateSummary.net_kg),
    `лист, надбавка ${data.flat.allowance_pct} %`,
    kg(noSplice.plate_kg),
    "—",
  ]);
});

test("clicking a rolled row opens its group cut map and second click closes it", async () => {
  const data = requirePlan(fixture);
  const user = userEvent.setup();

  render(<SummaryTable data={data} summary={fixture.summary} variant="no_splice" />);

  const channelButton = screen.getByRole("button", { name: "Швеллер 20П" });
  expect(channelButton.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByTestId("cut-bar")).toBeNull();

  await user.click(channelButton);
  expect(channelButton.getAttribute("aria-expanded")).toBe("true");
  expect(screen.getAllByTestId("cut-bar")).toHaveLength(1);
  expect(screen.getByText("×2")).toBeTruthy();
  expect(screen.queryByText(/700 · ч\. 2/)).toBeNull();

  await user.click(channelButton);
  expect(channelButton.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByTestId("cut-bar")).toBeNull();
});

test("switching variant updates bars and purchased mass", () => {
  const data = requirePlan(fixture);
  const noSpliceGroup = groupOf(variantOf(data, "no_splice"), fixture.summary[0] as SummaryRow) as GroupPlan;
  const spliceGroup = groupOf(variantOf(data, "splice"), fixture.summary[0] as SummaryRow) as GroupPlan;

  const { rerender } = render(
    <SummaryTable data={data} summary={fixture.summary} variant="no_splice" />,
  );

  const firstRowNoSplice = screen.getAllByRole("row")[1] as HTMLElement;
  expect(within(firstRowNoSplice).getByText(stockText(noSpliceGroup))).toBeTruthy();
  expect(within(firstRowNoSplice).getByText(kg(noSpliceGroup.purchased_kg))).toBeTruthy();

  rerender(<SummaryTable data={data} summary={fixture.summary} variant="splice" />);

  const firstRowSplice = screen.getAllByRole("row")[1] as HTMLElement;
  expect(within(firstRowSplice).getByText(stockText(spliceGroup))).toBeTruthy();
  expect(within(firstRowSplice).getByText(kg(spliceGroup.purchased_kg))).toBeTruthy();
});

test("without plan data only the first five columns are shown", () => {
  render(<SummaryTable data={null} summary={fixture.summary} variant="no_splice" />);

  const headers = screen.getAllByRole("columnheader").map((th) => th.textContent);
  expect(headers).toEqual(["Профиль", "Сталь", "Деталей", "м", "кг чист."]);
  expect(screen.queryByRole("button")).toBeNull();

  const rows = screen.getAllByRole("row").slice(1);
  expect(rows).toHaveLength(fixture.summary.length);
  const pipeSummary = fixture.summary[0] as SummaryRow;
  const cells = within(rows[0] as HTMLElement).getAllByRole("cell").map((td) => td.textContent);
  expect(cells).toEqual([
    pipeSummary.group,
    pipeSummary.steel,
    String(pipeSummary.parts),
    meters(pipeSummary.length_mm),
    kg(pipeSummary.net_kg),
  ]);
});
