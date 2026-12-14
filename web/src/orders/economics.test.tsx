import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { hasKey, t } from "../i18n/t";
import { formatRub, parseKopecks } from "../lib/format";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import economics from "../test/fixtures/economics.json";
import feed from "../test/fixtures/feed.json";
import order from "../test/fixtures/order.json";
import sections from "../test/fixtures/sections.json";
import { EconomicsBlock } from "./economics-block";
import { FeedBlock, feedTime } from "./feed-block";

const ID = order.id;

function renderEconomics(body: unknown = economics) {
  const routes: StubRoutes = {
    [`GET /orders/${ID}/economics`]: { status: 200, body },
    "GET /sections": { status: 200, body: sections },
  };
  stubFetch(routes);
  render(<EconomicsBlock orderId={ID} on="2026-11-23" />);
}

function renderFeed(body: unknown = feed) {
  stubFetch({ [`GET /orders/${ID}/feed`]: { status: 200, body } });
  render(<FeedBlock orderId={ID} />);
}

// Text queries normalize the DOM text (NBSP becomes a space) but not the string they are given.
function rubText(value: string): string {
  return formatRub(parseKopecks(value), { kopecks: true }).replace(/\s+/g, " ");
}

function sectionName(id: string): string {
  return sections.find((section) => section.id === id)?.name ?? id;
}

async function cell(rowName: string, column: string): Promise<HTMLElement> {
  const table = await screen.findByRole("table");
  const headers = within(table).getAllByRole("columnheader").map((header) => header.textContent);
  const row = within(table).getByText(rowName).closest("tr") as HTMLElement;
  return row.querySelectorAll("td")[headers.indexOf(column)] as HTMLElement;
}

const IN_PROGRESS = economics.sections.find((section) => section.method === "extrapolated");
const NO_FACT = economics.sections.find((section) => section.fact === null);

afterEach(() => {
  vi.unstubAllGlobals();
});

test("null fact renders факта нет", async () => {
  expect(NO_FACT).toBeDefined();
  renderEconomics();
  const fact = await cell(sectionName(NO_FACT?.section_id ?? ""), t("economics.fact"));
  expect(fact.textContent).toBe("факта нет");
  expect(t("economics.no_fact")).toBe("факта нет");
  expect(fact.textContent).not.toContain("0,00");
  expect(within(fact).queryByText(rubText("0"))).toBeNull();
});

test("method shown in tooltip", async () => {
  renderEconomics();
  const forecast = await cell(sectionName(IN_PROGRESS?.section_id ?? ""), t("economics.forecast"));
  const trigger = within(forecast).getByText(rubText(IN_PROGRESS?.forecast?.total ?? ""));
  expect(screen.queryByRole("tooltip")).toBeNull();
  act(() => trigger.focus());
  const tooltip = screen.getByRole("tooltip");
  expect(tooltip.textContent).toBe(t("forecast.method.extrapolated"));
  expect(trigger.getAttribute("aria-describedby")).toBe(tooltip.id);
});

test("readiness as percent", async () => {
  renderEconomics();
  const readiness = await cell(sectionName(IN_PROGRESS?.section_id ?? ""), t("economics.readiness"));
  expect(IN_PROGRESS?.readiness).toBe("0.4000");
  expect(readiness.textContent?.replace(/\s+/g, " ")).toBe("40 %");
});

test("negative margin badge", async () => {
  renderEconomics({ ...economics, margin_forecast: "-15300.00" });
  const label = await screen.findByText(t("economics.negative"));
  expect(t("economics.negative")).toBe("в минус");
  const badge = label.parentElement as HTMLElement;
  expect(badge.querySelector(".text-status-critical")).not.toBeNull();
  expect(screen.getByText(rubText("-15300.00"))).toBeTruthy();
});

test("feed order preserved", async () => {
  // The fixture puts the pending decision first although it is the oldest item; a reversed list must stay reversed.
  for (const body of [feed, [...feed].reverse()]) {
    renderFeed(body);
    const list = await screen.findByRole("list", { name: t("feed.title") });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(body.length);
    items.forEach((item, index) => expect(item.textContent).toContain(feedTime((body[index] as (typeof feed)[number]).at)));
    vi.unstubAllGlobals();
    cleanup();
  }
});

test("pending in feed has actions", async () => {
  renderFeed();
  const list = await screen.findByRole("list", { name: t("feed.title") });
  const [pending, ...rest] = within(list).getAllByRole("listitem") as [HTMLElement, ...HTMLElement[]];
  expect(within(pending).getByRole("button", { name: t("decisions.approve") })).toBeTruthy();
  expect(within(pending).getByRole("button", { name: t("decisions.reject") })).toBeTruthy();
  for (const item of rest) expect(within(item).queryByRole("button", { name: t("decisions.approve") })).toBeNull();
});

test("tooltip closes on escape", async () => {
  renderEconomics();
  const forecast = await cell(sectionName(IN_PROGRESS?.section_id ?? ""), t("economics.forecast"));
  const trigger = within(forecast).getByText(rubText(IN_PROGRESS?.forecast?.total ?? ""));
  act(() => trigger.focus());
  expect(screen.getByRole("tooltip")).toBeTruthy();
  await userEvent.setup().keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("tooltip")).toBeNull());
  expect(document.activeElement).toBe(trigger);
  expect(trigger.getAttribute("aria-describedby")).toBeNull();
});

// Every forecast method of the core has its words: a method without a key would show its code in the hint.
test("every forecast method has a key", () => {
  const core = resolve(dirname(fileURLToPath(import.meta.url)), "../../../src/bulat/economics.py");
  // The lower snake case string literals of bulat/economics.py are its forecast methods.
  const methods = [...readFileSync(core, "utf8").matchAll(/"([a-z_]+)"/g)].map((match) => match[1] as string);
  expect(methods).toContain("extrapolated");
  expect(methods.filter((method) => !hasKey(`forecast.method.${method}`))).toEqual([]);
});
