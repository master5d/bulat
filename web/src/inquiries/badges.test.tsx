import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import rowsFixture from "../test/fixtures/inquiries.json";
import { InquiryStatusBadge, OriginBadge, ProvenanceBar } from "./badges";
import type { InquiryRow, Origin } from "./types";

const rows: InquiryRow[] = rowsFixture as InquiryRow[];
const origins: Record<Origin, string> = {
  reference: "справочник", program: "программа станка", expert: "экспертно", manual: "вручную",
};

test("each origin has its own label and Lucide icon", () => {
  const keys = Object.keys(origins) as Origin[];
  const { container } = render(<>{keys.map((origin) => <OriginBadge key={origin} origin={origin} />)}</>);
  const paths = keys.map((origin) => {
    const badge = container.querySelector<HTMLElement>(`[data-origin="${origin}"]`);
    if (badge === null) throw new Error(`badge missing: ${origin}`);
    expect(within(badge).getByText(origins[origin])).toBeTruthy();
    const icon = badge.querySelector("svg");
    expect(icon?.getAttribute("aria-hidden")).toBe("true");
    const path = icon?.querySelector("path")?.getAttribute("d");
    expect(path).toBeTruthy();
    return path;
  });
  expect(new Set(paths).size).toBe(4);
});

test("provenance shows a segment and a legend row only for each positive share", () => {
  const { container } = render(<ProvenanceBar parts={{
    reference: "5.00", program: "0.00", expert: "2.00", manual: "3.00",
  }} />);
  const segments = container.querySelectorAll('[aria-hidden="true"] > [data-origin]');
  expect([...segments].map((segment) => segment.getAttribute("data-origin"))).toEqual(["reference", "expert", "manual"]);
  const legend = screen.getByRole("list");
  const rows = within(legend).getAllByRole("listitem");
  expect(rows).toHaveLength(3);
  const expected = [["reference", "50,0"], ["expert", "20,0"], ["manual", "30,0"]] as const;
  for (const [index, [origin, percent]] of expected.entries()) {
    const row = rows[index];
    if (row === undefined) throw new Error(`legend row missing: ${origin}`);
    expect(within(row).getByText(origins[origin])).toBeTruthy();
    expect(within(row).getByText(`${percent} %`)).toBeTruthy();
  }
  expect(screen.queryByText(origins.program)).toBeNull();
});

test("an empty provenance breakdown has no segments or legend", () => {
  const { container } = render(<ProvenanceBar parts={{
    reference: "0.00", program: "0.00", expert: "0.00", manual: "0.00",
  }} />);
  expect(container.querySelectorAll("[data-origin]")).toHaveLength(0);
  expect(screen.queryByRole("list")).toBeNull();
});

test("review badge uses a clock and a textual status", () => {
  const review = rows.find((row) => row.status === "review");
  if (review === undefined) throw new Error("review fixture missing");
  const { container } = render(<InquiryStatusBadge row={review} />);
  expect(screen.getByText("на проверке")).toBeTruthy();
  expect(container.querySelector("svg.lucide-clock")?.getAttribute("aria-hidden")).toBe("true");
});
