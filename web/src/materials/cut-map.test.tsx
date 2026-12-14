import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import rawFixture from "../test/fixtures/cutting-plan.json";
import { CutMap } from "./cut-map";
import { variantOf } from "./format";
import type { CuttingState, GroupPlan, PlanData } from "./types";

const NBSP = String.fromCharCode(0xa0);
const fixture: CuttingState = rawFixture as CuttingState;

function requirePlan(state: CuttingState): PlanData {
  if (state.plan === null) throw new Error("fixture has no plan");
  return state.plan.data;
}

test("fixture group with two identical bars renders a single ×2 row and full text under the bar", () => {
  const data = requirePlan(fixture);
  const channelGroup = variantOf(data, "no_splice").groups[1] as GroupPlan;
  expect(channelGroup.group).toBe("Швеллер 20П");

  render(<CutMap group={channelGroup} />);

  expect(screen.getByText("×2")).toBeTruthy();
  expect(screen.getByText("ост. 24")).toBeTruthy();
  expect(
    screen.getByText("поз. 4 — 6 020 мм, поз. 5 — 5 950 мм, остаток 24 мм"),
  ).toBeTruthy();
  expect(screen.getByTestId("cut-bar-text").textContent).toBe(
    `поз. 4 — 6${NBSP}020 мм, поз. 5 — 5${NBSP}950 мм, остаток 24 мм`,
  );
});

test("12 300 mm detail is shown as two spliced pieces with part labels and icon", () => {
  const data = requirePlan(fixture);
  const pipeGroup = variantOf(data, "no_splice").groups[0] as GroupPlan;
  expect(pipeGroup.group).toBe("Труба 140x140x5");

  render(<CutMap group={pipeGroup} />);

  const bars = screen.getAllByTestId("cut-bar");
  expect(bars).toHaveLength(3);

  const firstBar = bars[0] as HTMLElement;
  const secondBar = bars[1] as HTMLElement;
  expect(within(firstBar).getByText("11 600 · ч. 1")).toBeTruthy();
  expect(firstBar.querySelector("svg")).not.toBeNull();
  expect(within(secondBar).getByText("700 · ч. 2")).toBeTruthy();
  expect(secondBar.querySelector("svg")).not.toBeNull();

  const texts = screen.getAllByTestId("cut-bar-text").map((node) => node.textContent);
  expect(texts).toEqual([
    `поз. 1 — 11${NBSP}600 мм (ч. 1), остаток 397 мм`,
    `поз. 2 — 8${NBSP}400 мм, поз. 1 — 700 мм (ч. 2), остаток 2${NBSP}894 мм`,
    `поз. 3 — 7${NBSP}450 мм, остаток 4${NBSP}547 мм`,
  ]);
});

test("200 mm piece on a 12 000 mm bar hides its label inside the bar strip but names it in text below", () => {
  const data = requirePlan(fixture);
  const baseGroup = variantOf(data, "no_splice").groups[1] as GroupPlan;
  const shortPieceGroup: GroupPlan = {
    ...baseGroup,
    bars: [
      {
        stock_mm: 12000,
        remnant_mm: 5794,
        pieces: [
          { position: 7, length_mm: 6000, part: 0 },
          { position: 8, length_mm: 200, part: 0 },
        ],
      },
    ],
  };

  render(<CutMap group={shortPieceGroup} />);

  const bar = screen.getByTestId("cut-bar");
  expect(within(bar).getByText("6 000")).toBeTruthy();
  expect(within(bar).queryByText(/200/)).toBeNull();

  const textBelow = screen.getByTestId("cut-bar-text");
  expect(textBelow.textContent).toBe(
    `поз. 7 — 6${NBSP}000 мм, поз. 8 — 200 мм, остаток 5${NBSP}794 мм`,
  );
});

test("heuristic method shows warning icon, label, lower bound, and uncuttable positions warning", () => {
  const data = requirePlan(fixture);
  const baseGroup = variantOf(data, "no_splice").groups[0] as GroupPlan;
  const heuristicGroup: GroupPlan = {
    ...baseGroup,
    method: "heuristic",
    lower_bound_bars: 5,
    uncuttable: [7, 9],
  };

  const { container } = render(<CutMap group={heuristicGroup} />);

  expect(screen.getByText("быстрая раскладка")).toBeTruthy();
  expect(container.querySelector("svg.text-status-warning")).not.toBeNull();
  expect(screen.getByText(/нижняя граница.*5/i)).toBeTruthy();
  expect(screen.getByText(/не раскраивается.*7, 9/i)).toBeTruthy();
});
