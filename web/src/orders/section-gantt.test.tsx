import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { ShopDateProvider } from "../app/shop-date";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { formatRub, parseKopecks } from "../lib/format";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import economics from "../test/fixtures/economics.json";
import morning from "../test/fixtures/morning.json";
import order from "../test/fixtures/order.json";
import orderSections from "../test/fixtures/order-sections.json";
import sections from "../test/fixtures/sections.json";
import { SectionGantt } from "./section-gantt";

const ID = order.id;
const BLANKING = "00000000-0000-4000-8000-000000000001";
const ASSEMBLY = "00000000-0000-4000-8000-000000000002";
const LABEL = t("gantt.label", { count: orderSections.length });

// The shop date comes from /reports/morning (morning.json: 2026-11-23), the rows from the three reads of the block.
function routes(extra: StubRoutes = {}): StubRoutes {
  return {
    "GET /reports/morning": { status: 200, body: morning },
    [`GET /orders/${ID}/sections`]: { status: 200, body: orderSections },
    [`GET /orders/${ID}/economics`]: { status: 200, body: economics },
    "GET /sections": { status: 200, body: sections },
    ...extra,
  };
}

function renderGantt(extra?: StubRoutes) {
  stubFetch(routes(extra));
  render(
    <ShopDateProvider>
      <SectionGantt orderId={ID} />
    </ShopDateProvider>,
  );
}

// Text queries normalize the DOM text (NBSP becomes a space) but not the string they are given.
function overspendText(kopecksOf: string): string {
  return t("gantt.overspend", { amount: formatRub(parseKopecks(kopecksOf), { kopecks: true }) }).replace(/\s+/g, " ");
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("svg has role img and label", async () => {
  // Through the order card: the sections tab holds the chart.
  setToken("owner-token");
  stubFetch(routes({ "GET /auth/me": { status: 200, body: authMe }, [`GET /orders/${ID}`]: { status: 200, body: order } }));
  render(
    <MemoryRouter initialEntries={[`/orders/${ID}`]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  await userEvent.setup().click(await screen.findByRole("tab", { name: t("order.tab.sections") }));
  const chart = await screen.findByRole("img", { name: LABEL });
  expect(chart.tagName).toBe("svg");
  expect(LABEL).toBe("График участков заказа, участков: 3");
  // The marks of the brief by their token classes: dates, readiness, the today line, the overspend tail.
  for (const mark of ["fill-seq-200", "fill-seq-600", "stroke-text-secondary", "fill-status-critical"]) {
    expect(chart.querySelector(`.${mark}`), mark).not.toBeNull();
  }
  // The today line marks time, not a status: the neutral ink of its label, no status color.
  const lines = chart.querySelectorAll("line");
  expect(lines).toHaveLength(1);
  const today = [...(lines[0]?.classList ?? [])];
  expect(today).toContain("stroke-text-secondary");
  expect(today.filter((name) => name.startsWith("stroke-status-"))).toEqual([]);
  // The words stand beside the image, in the money column of the block.
  const block = screen.getByRole("region", { name: t("gantt.title") });
  // economics.json: blanking spent 79 200.00 of 72 000.00 — the tail carries the exact difference in words too.
  expect(within(block).getByText(overspendText("7200.00"))).toBeTruthy();
  // economics.json: painting has no fact yet.
  expect(within(block).getByText(t("gantt.no_fact"))).toBeTruthy();
});

test("rows follow sections position", async () => {
  // The shop list comes shuffled and has a section outside the order at its head; the order lists its sections in
  // its own sequence; blanking has no dates, which keeps its place among the rows.
  const store = { ...sections[0], id: "00000000-0000-4000-8000-000000000009", name: "Склад", position: 0 };
  const shuffled = [sections[2], store, sections[0], sections[1]];
  const undated = orderSections.map((row) =>
    row.section_id === BLANKING ? { ...row, planned_start: null, planned_end: null } : row,
  );
  renderGantt({
    "GET /sections": { status: 200, body: shuffled },
    [`GET /orders/${ID}/sections`]: { status: 200, body: undated },
  });
  const chart = await screen.findByRole("img", { name: LABEL });
  const shown = within(screen.getByRole("region", { name: t("gantt.title") }))
    .getAllByTestId("gantt-name")
    .map((name) => name.textContent);
  const planned = new Set(orderSections.map((row) => row.section_id));
  const byPosition = [...sections]
    .sort((a, b) => a.position - b.position)
    .filter((section) => planned.has(section.id))
    .map((section) => section.name);
  const byResponse = orderSections.map((row) => sections.find((section) => section.id === row.section_id)?.name);
  expect(byResponse).not.toEqual(byPosition);
  expect(shown).toEqual(byPosition);
  expect(shown).not.toContain(store.name);
  expect(within(chart).getByText(t("gantt.no_dates"))).toBeTruthy();
});

test("table view toggle", async () => {
  // The brief example on the assembly section: estimate 1000.00, fact 1300.00. The chart reads only the totals.
  const body = {
    ...economics,
    sections: economics.sections.map((section) =>
      section.section_id === ASSEMBLY
        ? { ...section, estimate: { ...section.estimate, total: "1000.00" }, fact: { ...section.fact, total: "1300.00" } }
        : section,
    ),
  };
  renderGantt({ [`GET /orders/${ID}/economics`]: { status: 200, body } });
  await screen.findByRole("img", { name: LABEL });
  expect(screen.queryByRole("table")).toBeNull();
  await userEvent.setup().click(screen.getByRole("tab", { name: t("gantt.view_table") }));
  const table = screen.getByRole("table");
  expect(screen.queryByRole("img", { name: LABEL })).toBeNull();
  expect(overspendText("300.00")).toBe("перерасход +300,00 ₽");
  expect(within(table).getByText("перерасход +300,00 ₽")).toBeTruthy();
});

test("gantt survives a broken money value", async () => {
  // React reports the error its boundary caught on the console; the test reads the screen.
  const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
  // "1.234" has a third kopeck digit: parseKopecks throws money_scale while the chart is computed. The second answer
  // of the economics is the fixture again.
  const broken = {
    ...economics,
    sections: economics.sections.map((section) =>
      section.section_id === BLANKING ? { ...section, fact: { ...section.fact, total: "1.234" } } : section,
    ),
  };
  let answers = 0;
  const calls = stubFetch(
    routes({
      [`GET /orders/${ID}/economics`]: () => {
        answers += 1;
        return { status: 200, body: answers === 1 ? broken : economics };
      },
    }),
  );
  render(
    <ShopDateProvider>
      <SectionGantt orderId={ID} />
    </ShopDateProvider>,
  );
  // The card does not fall: the block of the chart says in words that the answer is broken.
  const block = await screen.findByRole("region", { name: t("gantt.title") });
  const alert = await within(block).findByRole("alert");
  expect(alert.textContent).toContain(t("errors.invalid_response"));
  // No read failed, the drawing did: retry asks all three addresses again.
  const keys = [`GET /orders/${ID}/sections`, "GET /sections", `GET /orders/${ID}/economics`];
  const asked = () => keys.map((key) => calls.filter((call) => call.key === key).length);
  const before = asked();
  expect(before).toEqual([1, 1, 1]);
  await userEvent.setup().click(within(alert).getByRole("button", { name: t("block.retry") }));
  const grew = () => asked().map((count, index) => count > (before[index] as number));
  await waitFor(() => expect(grew()).toEqual([true, true, true]));
  // The good answer is drawn by a fresh body: the chart comes back and the error line goes.
  expect(await within(block).findByRole("img", { name: LABEL })).toBeTruthy();
  expect(within(block).queryByRole("alert")).toBeNull();
  quiet.mockRestore();
});
