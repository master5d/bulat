import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import rawPlan from "../test/fixtures/cutting-plan.json";
import order from "../test/fixtures/order.json";
import { kg, percent, rub, variantOf } from "./format";
import { MaterialsTab } from "./materials-tab";
import type { CuttingState, PlanData } from "./types";

const fixture: CuttingState = rawPlan as CuttingState;

function cloneState(): CuttingState {
  return structuredClone(fixture);
}

function requirePlan(state: CuttingState): PlanData {
  if (state.plan === null) throw new Error("plan_missing");
  return state.plan.data;
}

function norm(value: string): string {
  return value.replace(/\s+/g, " ");
}

function renderTab(state: CuttingState = fixture, extraRoutes: StubRoutes = {}, orderBody = order) {
  const calls = stubFetch({
    [`GET /orders/${order.id}`]: { status: 200, body: orderBody },
    [`GET /orders/${order.id}/cutting-plan`]: { status: 200, body: state },
    ...extraRoutes,
  });
  render(
    <MemoryRouter>
      <MaterialsTab orderId={order.id} />
    </MemoryRouter>,
  );
  return calls;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("fresh plan renders both variant cards with fixture numbers, marks recommended, and shows flat estimate", async () => {
  renderTab();
  const data = requirePlan(fixture);
  const noSplice = variantOf(data, "no_splice");
  const splice = variantOf(data, "splice");

  expect(await screen.findByText(t("materials.status.fresh"))).toBeTruthy();
  expect(screen.getByRole("button", { name: t("materials.recompute") })).toBeTruthy();

  const noSpliceCard = screen.getByRole("region", { name: t("materials.variant.no_splice") });
  expect(within(noSpliceCard).getByText(String(noSplice.bars))).toBeTruthy();
  expect(within(noSpliceCard).getByText(norm(kg(noSplice.purchased_kg)))).toBeTruthy();
  expect(
    within(noSpliceCard).getByText(
      norm(t("materials.card.waste_value", { kg: kg(noSplice.waste_kg), pct: percent(noSplice.waste_pct) })),
    ),
  ).toBeTruthy();
  expect(within(noSpliceCard).getByText(String(noSplice.splices))).toBeTruthy();
  expect(within(noSpliceCard).getByText(norm(rub(noSplice.cost) ?? ""))).toBeTruthy();
  expect(within(noSpliceCard).queryByText(t("materials.recommended.cost"))).toBeNull();

  const spliceCard = screen.getByRole("region", { name: t("materials.variant.splice") });
  expect(within(spliceCard).getByText(t("materials.recommended.cost"))).toBeTruthy();
  expect(within(spliceCard).getByText(String(splice.bars))).toBeTruthy();
  expect(within(spliceCard).getByText(norm(kg(splice.purchased_kg)))).toBeTruthy();
  expect(
    within(spliceCard).getByText(
      norm(t("materials.card.waste_value", { kg: kg(splice.waste_kg), pct: percent(splice.waste_pct) })),
    ),
  ).toBeTruthy();
  expect(within(spliceCard).getByText(String(splice.splices))).toBeTruthy();
  expect(within(spliceCard).getByText(norm(rub(splice.cost) ?? ""))).toBeTruthy();

  expect(
    screen.getByText(
      norm(
        t("materials.flat_estimate", {
          pct: data.flat.allowance_pct,
          cost: rub(data.flat.cost) ?? "",
        }),
      ),
    ),
  ).toBeTruthy();
});

test("null plan with parts shows missing status, compute button, and summary table without variants", async () => {
  const state: CuttingState = {
    ...cloneState(),
    plan: null,
  };
  renderTab(state);

  expect(await screen.findByText(t("materials.status.missing"))).toBeTruthy();
  expect(screen.getByRole("button", { name: t("materials.compute") })).toBeTruthy();
  expect(screen.queryByRole("region", { name: t("materials.variant.no_splice") })).toBeNull();
  expect(screen.queryByRole("region", { name: t("materials.variant.splice") })).toBeNull();

  const table = screen.getByRole("table");
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows).toHaveLength(fixture.summary.length);
});

test("zero parts shows empty state in words without variants or summary table", async () => {
  const state: CuttingState = {
    parts: 0,
    fingerprint: null,
    summary: [],
    plan: null,
    applied: null,
    manual_materials: false,
    proposed: false,
  };
  renderTab(state);

  expect(await screen.findByText(t("materials.empty"))).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
  expect(screen.queryByRole("region", { name: t("materials.variant.no_splice") })).toBeNull();
  expect(screen.queryByRole("region", { name: t("materials.variant.splice") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("materials.compute") })).toBeNull();
});

test("stale plan shows warning status, disables apply buttons with reason, and notes previous applied sum", async () => {
  const state = cloneState();
  if (state.plan === null) throw new Error("plan_missing");
  state.plan.stale = true;
  state.applied = {
    variant: "splice",
    fingerprint: "older-fingerprint",
    at: "2026-11-18T10:05:00+00:00",
    amount: "131095.27",
  };
  renderTab(state);

  expect(await screen.findByText(t("materials.status.stale"))).toBeTruthy();
  const applyButtons = screen.getAllByRole("button", { name: t("materials.apply") });
  expect(applyButtons).toHaveLength(2);
  for (const button of applyButtons) {
    expect(button.hasAttribute("disabled")).toBe(true);
  }
  expect(screen.getAllByText(t("materials.blocked.stale"))).toHaveLength(2);
  expect(
    screen.getByText(norm(t("materials.stale_applied", { amount: rub(state.applied.amount) ?? "" }))),
  ).toBeTruthy();
});

test("variant with uncuttable part names position 9 and still allows applying the other variant", async () => {
  const state = cloneState();
  const data = requirePlan(state);
  const noSplice = variantOf(data, "no_splice");
  noSplice.uncuttable = [9];
  renderTab(state);

  const noSpliceCard = await screen.findByRole("region", { name: t("materials.variant.no_splice") });
  const noSpliceApply = within(noSpliceCard).getByRole("button", { name: t("materials.apply") });
  expect(noSpliceApply.hasAttribute("disabled")).toBe(true);
  expect(within(noSpliceCard).getByText(t("materials.blocked.uncuttable", { positions: "9" }))).toBeTruthy();

  const spliceCard = screen.getByRole("region", { name: t("materials.variant.splice") });
  const spliceApply = within(spliceCard).getByRole("button", { name: t("materials.apply") });
  expect(spliceApply.hasAttribute("disabled")).toBe(false);
});

test("null cost shows incomplete prices message, recommendation by mass, and blocks apply", async () => {
  const state = cloneState();
  const data = requirePlan(state);
  data.recommended = "splice";
  data.recommended_by = "mass";
  data.flat.cost = null;
  data.flat.cost_complete = false;
  for (const variant of data.variants) {
    variant.cost = null;
    variant.cost_complete = false;
  }
  renderTab(state);

  expect(await screen.findByText(t("materials.recommended.mass"))).toBeTruthy();
  expect(screen.getAllByText(t("materials.cost_incomplete")).length).toBeGreaterThanOrEqual(2);
  const applyButtons = screen.getAllByRole("button", { name: t("materials.apply") });
  expect(applyButtons).toHaveLength(2);
  for (const button of applyButtons) {
    expect(button.hasAttribute("disabled")).toBe(true);
  }
  expect(screen.getAllByText(t("materials.blocked.cost_incomplete"))).toHaveLength(2);
});

test("applied variant on current fingerprint shows applied badge and double-count warning only when manual_materials is true", async () => {
  const stateWithManual = cloneState();
  stateWithManual.applied = {
    variant: "splice",
    fingerprint: stateWithManual.plan?.fingerprint ?? "",
    at: "2026-11-18T10:05:00+00:00",
    amount: "131095.27",
  };
  stateWithManual.manual_materials = true;
  renderTab(stateWithManual);

  const spliceCard = await screen.findByRole("region", { name: t("materials.variant.splice") });
  const expectedBadge = norm(
    t("materials.applied_badge", {
      amount: rub("131095.27") ?? "",
      date: formatDate("2026-11-18"),
    }),
  );
  expect(within(spliceCard).getByText(expectedBadge)).toBeTruthy();
  expect(within(spliceCard).queryByRole("button", { name: t("materials.apply") })).toBeNull();
  expect(screen.getByText(t("materials.manual_warning"))).toBeTruthy();

  cleanup();
  vi.unstubAllGlobals();

  const stateWithoutApplied = cloneState();
  stateWithoutApplied.applied = null;
  stateWithoutApplied.manual_materials = true;
  renderTab(stateWithoutApplied);

  await screen.findByRole("region", { name: t("materials.variant.splice") });
  expect(screen.queryByText(t("materials.manual_warning"))).toBeNull();
});

test("proposed state shows agent proposal line with link to /decisions", async () => {
  const state = cloneState();
  state.proposed = true;
  renderTab(state);

  expect(await screen.findByText(t("materials.proposed"))).toBeTruthy();
  const link = screen.getByRole("link", { name: t("materials.proposed_link") });
  expect(link.getAttribute("href")).toBe("/decisions");
});

test("recompute sends one POST /cutting-plan, blocks button during flight, updates plan, and shows ErrorLine on failure", async () => {
  const user = userEvent.setup();
  const updated = cloneState();
  const updatedData = requirePlan(updated);
  variantOf(updatedData, "splice").bars = 42;

  let resolvePost!: (response: Response) => void;
  let postCount = 0;

  renderTab(fixture);
  const recomputeBtn = await screen.findByRole("button", { name: t("materials.recompute") });

  const originalFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "POST" && url.pathname.endsWith("/cutting-plan")) {
        postCount += 1;
        return new Promise<Response>((resolve) => {
          resolvePost = resolve;
        });
      }
      return originalFetch(input, init);
    }),
  );

  await user.click(recomputeBtn);
  expect(recomputeBtn.hasAttribute("disabled")).toBe(true);
  await user.click(recomputeBtn);
  expect(postCount).toBe(1);

  resolvePost(
    new Response(JSON.stringify(updated), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );

  const spliceCard = await screen.findByRole("region", { name: t("materials.variant.splice") });
  expect(await within(spliceCard).findByText("42")).toBeTruthy();

  cleanup();
  vi.unstubAllGlobals();

  renderTab(fixture, {
    [`POST /orders/${order.id}/cutting-plan`]: { status: 500, body: { error: "bulat_error" } },
  });
  await user.click(await screen.findByRole("button", { name: t("materials.recompute") }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByText(t("errors.bulat_error"))).toBeTruthy();
});

test("apply opens dialog with variant name and sum, sends one POST /apply, and handles 409 cutting_plan_stale by reloading state", async () => {
  const user = userEvent.setup();
  const data = requirePlan(fixture);
  const splice = variantOf(data, "splice");

  const appliedState = cloneState();
  appliedState.applied = {
    variant: "splice",
    fingerprint: fixture.plan?.fingerprint ?? "",
    at: "2026-11-18T10:05:00+00:00",
    amount: splice.cost ?? "0.00",
  };

  let currentGetState = fixture;
  let resolveApply!: (response: Response) => void;
  const applyBodies: unknown[] = [];

  stubFetch({
    [`GET /orders/${order.id}`]: { status: 200, body: order },
    [`GET /orders/${order.id}/cutting-plan`]: () => ({ status: 200, body: currentGetState }),
  });

  render(
    <MemoryRouter>
      <MaterialsTab orderId={order.id} />
    </MemoryRouter>,
  );

  const spliceCard = await screen.findByRole("region", { name: t("materials.variant.splice") });
  await user.click(within(spliceCard).getByRole("button", { name: t("materials.apply") }));

  const dialog = await screen.findByRole("dialog");
  expect(
    within(dialog).getByText(t("materials.apply.confirm_title", { variant: t("materials.variant.splice") })),
  ).toBeTruthy();
  expect(
    within(dialog).getByText(
      norm(
        t("materials.apply.confirm_text", {
          variant: t("materials.variant.splice"),
          amount: rub(splice.cost) ?? "",
        }),
      ),
    ),
  ).toBeTruthy();

  const baseFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "POST" && url.pathname.endsWith("/cutting-plan/apply")) {
        applyBodies.push(JSON.parse(String(init?.body ?? "{}")));
        return new Promise<Response>((resolve) => {
          resolveApply = resolve;
        });
      }
      return baseFetch(input, init);
    }),
  );

  const confirmBtn = within(dialog).getByRole("button", { name: t("materials.apply.confirm") });
  await user.click(confirmBtn);
  await user.click(confirmBtn);
  expect(applyBodies).toEqual([{ variant: "splice", fingerprint: fixture.plan?.fingerprint }]);

  currentGetState = appliedState;
  resolveApply(
    new Response(
      JSON.stringify({
        amount: splice.cost,
        variant: "splice",
        fingerprint: fixture.plan?.fingerprint,
        manual_materials: false,
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    ),
  );

  const expectedBadge = norm(
    t("materials.applied_badge", {
      amount: rub(splice.cost) ?? "",
      date: formatDate("2026-11-18"),
    }),
  );
  expect(await screen.findByText(expectedBadge)).toBeTruthy();

  cleanup();
  vi.unstubAllGlobals();

  const staleState = cloneState();
  if (staleState.plan === null) throw new Error("plan_missing");
  staleState.plan.stale = true;
  let getCount = 0;

  stubFetch({
    [`GET /orders/${order.id}`]: { status: 200, body: order },
    [`GET /orders/${order.id}/cutting-plan`]: () => {
      getCount += 1;
      return { status: 200, body: getCount === 1 ? fixture : staleState };
    },
    [`POST /orders/${order.id}/cutting-plan/apply`]: {
      status: 409,
      body: { error: "cutting_plan_stale" },
    },
  });

  render(
    <MemoryRouter>
      <MaterialsTab orderId={order.id} />
    </MemoryRouter>,
  );

  const card2 = await screen.findByRole("region", { name: t("materials.variant.splice") });
  await user.click(within(card2).getByRole("button", { name: t("materials.apply") }));
  const dialog2 = await screen.findByRole("dialog");
  await user.click(within(dialog2).getByRole("button", { name: t("materials.apply.confirm") }));

  expect(await screen.findByText(t("errors.cutting_plan_stale"))).toBeTruthy();
  expect(await screen.findByText(t("materials.status.stale"))).toBeTruthy();
  expect(getCount).toBe(2);
});

test("closed order hides compute and apply buttons while still showing the plan", async () => {
  renderTab(fixture, {}, { ...order, status: "closed" });

  expect(await screen.findByText(t("materials.status.fresh"))).toBeTruthy();
  expect(screen.getByRole("region", { name: t("materials.variant.no_splice") })).toBeTruthy();
  expect(screen.getByRole("region", { name: t("materials.variant.splice") })).toBeTruthy();
  expect(screen.queryByRole("button", { name: t("materials.recompute") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("materials.compute") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("materials.apply") })).toBeNull();
});

test("order that is not read yet or failed offers no changing action", async () => {
  renderTab(fixture, { [`GET /orders/${order.id}`]: { status: 500, body: { error: "internal_error" } } });
  expect(await screen.findByText(t("materials.status.fresh"))).toBeTruthy();
  expect(screen.queryByRole("button", { name: t("materials.import.open") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("materials.compute") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("materials.recompute") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("materials.apply") })).toBeNull();
});

test("uploading an order workbook uses the order path and reloads the cutting plan", async () => {
  const user = userEvent.setup();
  const cuttingPath = `/orders/${order.id}/cutting-plan`;
  const importPath = `/orders/${order.id}/parts-import`;
  const updated = cloneState();
  requirePlan(updated).variants[0]!.bars = 42;
  let state = fixture;
  const calls = renderTab(fixture, {
    [`GET ${cuttingPath}`]: () => ({ status: 200, body: state }),
    [`POST ${importPath}`]: () => {
      state = updated;
      return { status: 200, body: { parts: updated.parts } };
    },
  });

  await user.click(await screen.findByRole("button", { name: t("materials.import.open") }));
  const form = screen.getByRole("region", { name: t("materials.import.title") });
  await user.upload(within(form).getByLabelText(t("materials.import.file")), new File(["parts"], "parts.xlsx"));
  await user.click(within(form).getByRole("button", { name: t("materials.import.submit") }));

  const variant = await screen.findByRole("region", { name: t(`materials.variant.${requirePlan(updated).variants[0]!.key}`) });
  expect(await within(variant).findByText("42")).toBeTruthy();
  expect(calls.filter(({ key }) => key.endsWith("/parts-import")).map(({ key }) => key)).toEqual([`POST ${importPath}`]);
  expect(calls.filter(({ key }) => key === `GET ${cuttingPath}`)).toHaveLength(2);
});
