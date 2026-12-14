import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import sections from "../test/fixtures/sections.json";
import sectionsLoad from "../test/fixtures/sections-load.json";
import { loadBucket } from "./load-bucket";
import { LoadHeatmap } from "./load-heatmap";

const ASSEMBLY = "00000000-0000-4000-8000-000000000002";
// Section 3 has no key in sections-load.json.
const PAINT = "00000000-0000-4000-8000-000000000003";

function renderHeatmap() {
  stubFetch({
    "GET /sections": { status: 200, body: sections },
    "GET /sections/load": { status: 200, body: sectionsLoad },
  });
  render(
    <MemoryRouter>
      <LoadHeatmap on="2026-11-23" />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

test("load buckets", () => {
  expect(loadBucket(null)).toEqual({ kind: "none" });
  expect(loadBucket("0.0000")).toEqual({ kind: "none" });
  expect(loadBucket("0.2500")).toEqual({ kind: "seq", step: 100 });
  expect(loadBucket("0.2501")).toEqual({ kind: "seq", step: 200 });
  expect(loadBucket("0.9000")).toEqual({ kind: "seq", step: 450 });
  expect(loadBucket("1.0000")).toEqual({ kind: "seq", step: 600 });
  expect(loadBucket("1.0001")).toEqual({ kind: "critical" });
});

test("overload is critical with icon and label", async () => {
  renderHeatmap();
  // sections-load.json: the assembly section has "1.2000" on 2026-11-24.
  const cell = await screen.findByTestId(`load-${ASSEMBLY}-2026-11-24`);
  expect(cell.className).toContain("bg-status-critical");
  expect(cell.querySelector("svg")).not.toBeNull();
  expect(within(cell).getByText("перегруз")).toBeTruthy();
});

test("table view toggle", async () => {
  renderHeatmap();
  await screen.findByTestId(`load-${ASSEMBLY}-2026-11-24`);
  expect(vi.mocked(fetch).mock.calls.map(([input]) => String(input))).toContain(
    "/api/v1/sections/load?from=2026-11-23&to=2026-11-29",
  );
  expect(screen.queryByRole("table")).toBeNull();
  await userEvent.setup().click(screen.getByRole("tab", { name: t("load.view_table") }));
  const table = screen.getByRole("table");
  expect(within(table).getByText("120 %")).toBeTruthy();
});

test("section without hours is zero row", async () => {
  renderHeatmap();
  const row = await screen.findByTestId(`load-row-${PAINT}`);
  const cells = row.querySelectorAll("[data-bucket]");
  expect(cells).toHaveLength(7);
  expect([...cells].every((cell) => cell.getAttribute("data-bucket") === "none")).toBe(true);
});

// jsdom measures no layout: the width of the cell is checked in the browser.
test("overloaded cell keeps the sign and the word whole", async () => {
  renderHeatmap();
  const cell = await screen.findByTestId(`load-${ASSEMBLY}-2026-11-24`);
  const sign = cell.querySelector("svg");
  const word = within(cell).getByText(t("load.overloaded"));
  // The sign stands above the word: a column with the sign first.
  expect(sign).not.toBeNull();
  expect((sign as SVGElement).compareDocumentPosition(word) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(cell.className.split(" ")).toContain("flex-col");
  expect(word.className.split(" ")).toContain("leading-none");
  // The grid scrolls in a region of its own that takes the focus; the legend stays outside, under it.
  const region = screen.getByRole("region", { name: t("load.map_label") });
  const grid = cell.closest(".grid") as HTMLElement;
  expect(region.contains(grid)).toBe(true);
  expect(region.tabIndex).toBe(0);
  expect(region.className.split(" ")).toContain("overflow-x-auto");
  expect(region.contains(screen.getByText(t("load.legend_low")))).toBe(false);
  // A day column is never narrower than the word with its paddings.
  expect(grid.className).toContain("minmax(3.75rem,1fr)");
  expect(grid.className).not.toContain("minmax(0,1fr)");
});
