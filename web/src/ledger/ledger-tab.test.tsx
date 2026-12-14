import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { ShopDateProvider } from "../app/shop-date";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { formatDateWithYear } from "../lib/format";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import morning from "../test/fixtures/morning.json";
import order from "../test/fixtures/order.json";
import orderMaterial from "../test/fixtures/order-material.json";
import { ledgerReply, makeLine, makeMovement } from "../test/ledger-reply";
import { LedgerTab } from "./ledger-tab";

const BASE_ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /reports/morning": { status: 200, body: morning },
  [`GET /orders/${order.id}`]: { status: 200, body: order },
  [`GET /orders/${order.id}/material`]: { status: 200, body: orderMaterial },
};

function renderTab(routes: StubRoutes = BASE_ROUTES) {
  setToken("owner-token");
  const calls = stubFetch(routes);
  render(
    <MemoryRouter>
      <AuthProvider>
        <ShopDateProvider>
          <LedgerTab orderId={order.id} />
        </ShopDateProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("shows loading then error with retry", async () => {
  let attempt = 0;
  renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: () => {
      attempt += 1;
      if (attempt === 1) return { status: 500, body: { error: "bulat_error" } };
      return { status: 200, body: orderMaterial };
    },
  });

  const status = screen.getByRole("status");
  expect(status.textContent).toContain(t("block.loading"));

  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("errors.bulat_error"))).toBeTruthy();
  await userEvent.setup().click(within(alert).getByRole("button", { name: t("block.retry") }));
  expect(await screen.findByText("Труба 140x140x5 С355")).toBeTruthy();
  expect(screen.queryByRole("status")).toBeNull();
});

test("renders lines with totals, source badges, separate kg/m units without total row, missing hint and ordered movements", async () => {
  renderTab();

  const firstHeading = await screen.findByText("Труба 140x140x5 С355");
  const firstCard = firstHeading.closest("article") as HTMLElement;
  expect(firstCard).toBeTruthy();
  expect(within(firstCard).getByText("со склада")).toBeTruthy();
  const firstTotals = firstCard.querySelector("dl") as HTMLElement;
  expect(within(firstTotals).getByText("Передано")).toBeTruthy();
  expect(within(firstTotals).getByText("Расход")).toBeTruthy();
  expect(within(firstTotals).getByText("Возвращено")).toBeTruthy();
  expect(within(firstTotals).getByText("На руках")).toBeTruthy();
  expect(within(firstTotals).getByText("Не хватает")).toBeTruthy();
  expect(within(firstTotals).getByText(/400\s*кг/)).toBeTruthy();
  expect(within(firstTotals).getByText(/200\s*кг/)).toBeTruthy();
  // Missing hint is shown when missing > 0
  expect(within(firstCard).getByText(/^Не хватает\s+150\s*кг/)).toBeTruthy();
  // Movements by date in explicit order
  const firstMovements = firstCard.querySelector("ul") as HTMLElement;
  const movementItems = within(firstMovements).getAllByRole("listitem");
  expect(movementItems).toHaveLength(3);
  expect(movementItems[0]?.textContent).toContain(formatDateWithYear("2026-11-20"));
  expect(movementItems[1]?.textContent).toContain(formatDateWithYear("2026-11-21"));
  expect(movementItems[2]?.textContent).toContain(formatDateWithYear("2026-11-22"));
  expect(within(firstMovements).getByText("Выдача со склада №1")).toBeTruthy();

  const secondHeading = screen.getByText("Швеллер 20П С255");
  const secondCard = secondHeading.closest("article") as HTMLElement;
  expect(secondCard).toBeTruthy();
  expect(within(secondCard).getByText("давальческий")).toBeTruthy();
  const secondTotals = secondCard.querySelector("dl") as HTMLElement;
  expect(within(secondTotals).getAllByText(/24,5\s*м/).length).toBeGreaterThan(0);
  expect(within(secondTotals).getByText(/12,5\s*м/)).toBeTruthy();
  // No missing hint badge at all when missing === 0 (not just "Не хватает 0")
  expect(within(secondCard).queryByText(/^Не хватает\s+/)).toBeNull();

  // No summary/total row across lines
  expect(screen.queryByText(/Итого/i)).toBeNull();
});

test("preserves 3-decimal precision for extreme quantities", async () => {
  const reply = ledgerReply([
    makeLine({
      id: "00000000-0000-4000-8000-000000005199",
      material_name: "Лист 10 мм",
      need: "99999999999.999",
      movements: [makeMovement({ kind: "issue", qty: "0.001", moved_on: "2026-11-20" })],
    }),
  ]);
  renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: { status: 200, body: reply },
  });

  await screen.findByText("Лист 10 мм");
  expect(screen.getByText(/99[\s\u00a0]999[\s\u00a0]999[\s\u00a0]999,999\s*кг/)).toBeTruthy();
  expect(screen.getAllByText(/0,001\s*кг/).length).toBeGreaterThan(0);
});

test("shows block error without data or write buttons on 403", async () => {
  renderTab({
    ...BASE_ROUTES,
    "GET /auth/me": { status: 200, body: { ...authMe, role: "master" } },
    [`GET /orders/${order.id}/material`]: { status: 403, body: { error: "role_forbidden" } },
  });

  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("errors.role_forbidden"))).toBeTruthy();
  expect(screen.queryByText("Труба 140x140x5 С355")).toBeNull();
  expect(screen.queryByRole("button", { name: "Добавить строку" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Передать" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Списать расход" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Вернуть" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Изменить" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Удалить" })).toBeNull();
});

test.each(["staff", "technologist"] as const)("office role %s sees write buttons", async (role) => {
  renderTab({
    ...BASE_ROUTES,
    "GET /auth/me": { status: 200, body: { ...authMe, role } },
  });
  await screen.findByText("Труба 140x140x5 С355");
  expect(screen.getByRole("button", { name: "Добавить строку" })).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "Передать" }).length).toBe(2);
  expect(screen.getAllByRole("button", { name: "Списать расход" }).length).toBe(2);
  expect(screen.getAllByRole("button", { name: "Вернуть" }).length).toBe(2);
});

test("empty line shows Remove in open order and hides it in closed order while keeping Return", async () => {
  const emptyLine = makeLine({
    id: "00000000-0000-4000-8000-000000005188",
    material_name: "Лист 12 мм С245",
    movements: [],
  });
  const replyWithEmpty = { ...orderMaterial, lines: [...orderMaterial.lines, emptyLine] };

  // Open order: empty line has Remove, lines with movements do not
  renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: { status: 200, body: replyWithEmpty },
  });
  const emptyHeading = await screen.findByText("Лист 12 мм С245");
  const emptyCard = emptyHeading.closest("article") as HTMLElement;
  expect(within(emptyCard).getByRole("button", { name: "Удалить" })).toBeTruthy();
  const busyCard = screen.getByText("Труба 140x140x5 С355").closest("article") as HTMLElement;
  expect(within(busyCard).queryByRole("button", { name: "Удалить" })).toBeNull();

  // Closed order: write buttons including Remove on empty line are hidden, Return stays
  vi.unstubAllGlobals();
  cleanup();
  renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}`]: { status: 200, body: { ...order, status: "closed" } },
    [`GET /orders/${order.id}/material`]: { status: 200, body: replyWithEmpty },
  });

  await screen.findByText("Лист 12 мм С245");
  expect(screen.queryByRole("button", { name: "Добавить строку" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Передать" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Списать расход" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Изменить" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Удалить" })).toBeNull();
  expect(screen.getAllByRole("button", { name: "Вернуть" }).length).toBe(3);
});

test("wraps 255-char unbroken material name and long URLs in line and movement notes", async () => {
  const longName = "М".repeat(255);
  const longLineUrl = `https://example.invalid/spec/${"a".repeat(120)}`;
  const longMovUrl = `https://example.invalid/doc/${"b".repeat(120)}`;
  const reply = ledgerReply([
    makeLine({
      id: "00000000-0000-4000-8000-000000005177",
      material_name: longName,
      note: longLineUrl,
      movements: [makeMovement({ kind: "issue", qty: "10.000", note: longMovUrl })],
    }),
  ]);
  renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: { status: 200, body: reply },
  });

  const heading = await screen.findByText(longName);
  expect(heading.className).toContain("break-words");
  expect(heading.className).toContain("[overflow-wrap:anywhere]");

  const lineNote = screen.getByText(longLineUrl);
  expect(lineNote.className).toContain("break-words");
  expect(lineNote.className).toContain("[overflow-wrap:anywhere]");

  const movNote = screen.getByText(longMovUrl);
  expect(movNote.className).toContain("break-words");
  expect(movNote.className).toContain("[overflow-wrap:anywhere]");
});

test("shows retry when GET order fails while material succeeds, and restores write buttons after retry", async () => {
  let orderAttempt = 0;
  renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}`]: () => {
      orderAttempt += 1;
      if (orderAttempt === 1) return { status: 500, body: { error: "bulat_error" } };
      return { status: 200, body: order };
    },
  });

  await screen.findByText("Труба 140x140x5 С355");
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("errors.bulat_error"))).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Добавить строку" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Вернуть" })).toBeNull();

  await userEvent.setup().click(within(alert).getByRole("button", { name: t("block.retry") }));
  expect(await screen.findByRole("button", { name: "Добавить строку" })).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("resets movement form qty, note and error when switching operation on the same line", async () => {
  renderTab();
  const firstHeading = await screen.findByText("Труба 140x140x5 С355");
  const firstCard = firstHeading.closest("article") as HTMLElement;
  const user = userEvent.setup();

  await user.click(within(firstCard).getByRole("button", { name: "Передать" }));
  await user.type(within(firstCard).getByLabelText("Количество (кг)"), "abc");
  await user.type(within(firstCard).getByLabelText("Заметка"), "Черновик передачи");
  await user.click(within(firstCard).getByRole("button", { name: "Записать передачу" }));
  expect(within(firstCard).getByText(t("ledger.movement_form.qty_invalid"))).toBeTruthy();

  await user.click(within(firstCard).getByRole("button", { name: "Списать расход" }));
  expect((within(firstCard).getByLabelText("Количество (кг)") as HTMLInputElement).value).toBe("");
  expect((within(firstCard).getByLabelText("Заметка") as HTMLInputElement).value).toBe("");
  expect(within(firstCard).queryByText(t("ledger.movement_form.qty_invalid"))).toBeNull();
});

test("disables all write buttons and blocks second write while movement POST is in flight", async () => {
  const firstLineId = orderMaterial.lines[0]?.id ?? "";
  expect(firstLineId).not.toBe("");
  const emptyLine = makeLine({
    id: "00000000-0000-4000-8000-000000005166",
    material_name: "Лист 8 мм С245",
    movements: [],
  });
  const replyWithEmpty = { ...orderMaterial, lines: [...orderMaterial.lines, emptyLine] };

  let resolvePost: () => void = () => {};
  const postStarted = new Promise<void>((resolve) => {
    resolvePost = resolve;
  });
  let finishPost: () => void = () => {};
  const postGate = new Promise<void>((resolve) => {
    finishPost = resolve;
  });

  const calls = renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: { status: 200, body: replyWithEmpty },
    [`POST /material-lines/${firstLineId}/issue`]: {
      status: 201,
      body: makeMovement({ kind: "issue", qty: "10.000" }),
    },
  });
  const baseFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "POST" && url.pathname.endsWith(`/material-lines/${firstLineId}/issue`)) {
        const replyPromise = baseFetch(input, init);
        resolvePost();
        await postGate;
        return replyPromise;
      }
      return baseFetch(input, init);
    }),
  );

  const firstCard = (await screen.findByText("Труба 140x140x5 С355")).closest("article") as HTMLElement;
  const secondCard = screen.getByText("Швеллер 20П С255").closest("article") as HTMLElement;
  const emptyCard = screen.getByText("Лист 8 мм С245").closest("article") as HTMLElement;
  const user = userEvent.setup();

  await user.click(within(firstCard).getByRole("button", { name: "Передать" }));
  const dateInput = within(firstCard).getByLabelText("Дата") as HTMLInputElement;
  await waitFor(() => expect(dateInput.value).toBe(morning.on));
  await user.type(within(firstCard).getByLabelText("Количество (кг)"), "10");

  await user.click(within(firstCard).getByRole("button", { name: "Записать передачу" }));
  await postStarted;

  // Tab-level lock: every write button across all lines and top bar is disabled
  expect((screen.getByRole("button", { name: "Добавить строку" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(firstCard).getByRole("button", { name: "Передать" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(firstCard).getByRole("button", { name: "Списать расход" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(firstCard).getByRole("button", { name: "Вернуть" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(firstCard).getByRole("button", { name: "Изменить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(firstCard).getByRole("button", { name: t("common.sending") }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(secondCard).getByRole("button", { name: "Передать" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(secondCard).getByRole("button", { name: "Списать расход" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(secondCard).getByRole("button", { name: "Вернуть" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(secondCard).getByRole("button", { name: "Изменить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Изменить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Удалить" }) as HTMLButtonElement).disabled).toBe(true);

  await user.click(screen.getByRole("button", { name: "Добавить строку" }));
  await user.click(within(firstCard).getByRole("button", { name: "Списать расход" }));
  await user.click(within(secondCard).getByRole("button", { name: "Списать расход" }));
  await user.click(within(emptyCard).getByRole("button", { name: "Изменить" }));
  await user.click(within(emptyCard).getByRole("button", { name: "Удалить" }));
  await user.click(within(firstCard).getByRole("button", { name: t("common.sending") }));
  expect(within(emptyCard).queryByLabelText("Единица")).toBeNull();

  const writeCalls = () => calls.filter((c) => /^(POST|PATCH|DELETE) /.test(c.key));
  expect(writeCalls()).toHaveLength(1);

  finishPost();
  await waitFor(() => expect(within(firstCard).queryByLabelText("Количество (кг)")).toBeNull());
  expect((screen.getByRole("button", { name: "Добавить строку" }) as HTMLButtonElement).disabled).toBe(false);
  expect((within(firstCard).getByRole("button", { name: "Передать" }) as HTMLButtonElement).disabled).toBe(false);
  expect((within(secondCard).getByRole("button", { name: "Списать расход" }) as HTMLButtonElement).disabled).toBe(false);
  expect(writeCalls()).toHaveLength(1);
});

test("disables all write buttons during in-flight line PATCH and blocks opening movement form", async () => {
  const emptyLine = makeLine({
    id: "00000000-0000-4000-8000-000000005167",
    material_name: "Полоса 40x4 С245",
    unit: "kg",
    movements: [],
  });
  const replyWithEmpty = { ...orderMaterial, lines: [...orderMaterial.lines, emptyLine] };

  let resolvePatch: () => void = () => {};
  const patchStarted = new Promise<void>((resolve) => {
    resolvePatch = resolve;
  });
  let finishPatch: () => void = () => {};
  const patchGate = new Promise<void>((resolve) => {
    finishPatch = resolve;
  });

  const calls = renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: { status: 200, body: replyWithEmpty },
    [`PATCH /material-lines/${emptyLine.id}`]: {
      status: 200,
      body: { ...emptyLine, unit: "m" },
    },
  });
  const baseFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "PATCH" && url.pathname.endsWith(`/material-lines/${emptyLine.id}`)) {
        const replyPromise = baseFetch(input, init);
        resolvePatch();
        await patchGate;
        return replyPromise;
      }
      return baseFetch(input, init);
    }),
  );

  const firstCard = (await screen.findByText("Труба 140x140x5 С355")).closest("article") as HTMLElement;
  const emptyCard = screen.getByText("Полоса 40x4 С245").closest("article") as HTMLElement;
  const user = userEvent.setup();

  await user.click(within(emptyCard).getByRole("button", { name: "Изменить" }));
  await user.selectOptions(within(emptyCard).getByLabelText("Единица"), "m");
  await user.click(within(emptyCard).getByRole("button", { name: "Сохранить" }));
  await patchStarted;

  // All write actions across the tab are disabled while PATCH is in flight
  expect((screen.getByRole("button", { name: "Добавить строку" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Передать" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Списать расход" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Вернуть" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Изменить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Удалить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: t("common.sending") }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(firstCard).getByRole("button", { name: "Передать" }) as HTMLButtonElement).disabled).toBe(true);

  // Attempting to open movement form or resubmit during PATCH has no effect
  await user.click(within(emptyCard).getByRole("button", { name: "Передать" }));
  await user.click(within(emptyCard).getByRole("button", { name: t("common.sending") }));
  expect(within(emptyCard).queryByLabelText(/^Количество/)).toBeNull();

  const writeCalls = () => calls.filter((c) => /^(POST|PATCH|DELETE) /.test(c.key));
  expect(writeCalls()).toHaveLength(1);

  finishPatch();
  await waitFor(() => expect(within(emptyCard).queryByLabelText("Единица")).toBeNull());
  expect((within(emptyCard).getByRole("button", { name: "Передать" }) as HTMLButtonElement).disabled).toBe(false);
  expect(writeCalls()).toHaveLength(1);
});

test("resets movement form qty when line unit changes from kg to m on reload", async () => {
  const firstLineId = orderMaterial.lines[0]?.id ?? "";
  const emptyLine = makeLine({
    id: "00000000-0000-4000-8000-000000005168",
    material_name: "Уголок 50x5 С245",
    unit: "kg",
    movements: [],
  });
  const initialReply = { ...orderMaterial, lines: [...orderMaterial.lines, emptyLine] };
  const updatedReply = {
    ...orderMaterial,
    lines: [...orderMaterial.lines, { ...emptyLine, unit: "m" as const }],
  };

  let getCount = 0;
  let resolveReloadStarted: () => void = () => {};
  const reloadStarted = new Promise<void>((resolve) => {
    resolveReloadStarted = resolve;
  });
  let finishReload: () => void = () => {};
  const reloadGate = new Promise<void>((resolve) => {
    finishReload = resolve;
  });

  const calls = renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: () => {
      getCount += 1;
      return { status: 200, body: getCount === 1 ? initialReply : updatedReply };
    },
    [`POST /material-lines/${firstLineId}/issue`]: {
      status: 201,
      body: makeMovement({ kind: "issue", qty: "10.000" }),
    },
  });
  const baseFetch = globalThis.fetch;
  let materialGetNum = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "GET" && url.pathname.endsWith(`/orders/${order.id}/material`)) {
        materialGetNum += 1;
        if (materialGetNum === 1) {
          const replyPromise = baseFetch(input, init);
          resolveReloadStarted();
          await reloadGate;
          return replyPromise;
        }
      }
      return baseFetch(input, init);
    }),
  );

  const firstCard = (await screen.findByText("Труба 140x140x5 С355")).closest("article") as HTMLElement;
  const emptyCard = screen.getByText("Уголок 50x5 С245").closest("article") as HTMLElement;
  const user = userEvent.setup();

  // Trigger a POST on line 1 so reload GET #2 stays pending while write lock is released
  await user.click(within(firstCard).getByRole("button", { name: "Передать" }));
  await waitFor(() => expect((within(firstCard).getByLabelText("Дата") as HTMLInputElement).value).toBe(morning.on));
  await user.type(within(firstCard).getByLabelText("Количество (кг)"), "10");
  await user.click(within(firstCard).getByRole("button", { name: "Записать передачу" }));
  await reloadStarted;

  // Open movement form on emptyLine (currently kg) and enter 10
  await user.click(within(emptyCard).getByRole("button", { name: "Передать" }));
  await user.type(within(emptyCard).getByLabelText("Количество (кг)"), "10");
  expect((within(emptyCard).getByLabelText("Количество (кг)") as HTMLInputElement).value).toBe("10");

  // Reload finishes with emptyLine unit changed to m: form remounts and clears qty
  finishReload();
  const qtyInMeters = (await within(emptyCard).findByLabelText("Количество (м)")) as HTMLInputElement;
  expect(qtyInMeters.value).toBe("");
  expect(calls.filter((c) => /^(POST|PATCH|DELETE) /.test(c.key))).toHaveLength(1);
});

test("failed reload GET after successful POST preserves draft on another line across retry", async () => {
  const firstLineId = orderMaterial.lines[0]?.id ?? "";
  expect(firstLineId).not.toBe("");

  let getAttempt = 0;
  let resolveReloadStarted: () => void = () => {};
  const reloadStarted = new Promise<void>((resolve) => {
    resolveReloadStarted = resolve;
  });
  let finishReload: () => void = () => {};
  const reloadGate = new Promise<void>((resolve) => {
    finishReload = resolve;
  });

  renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: () => {
      getAttempt += 1;
      if (getAttempt === 2) return { status: 500, body: { error: "bulat_error" } };
      return { status: 200, body: orderMaterial };
    },
    [`POST /material-lines/${firstLineId}/issue`]: {
      status: 201,
      body: makeMovement({ kind: "issue", qty: "10.000" }),
    },
  });
  const baseFetch = globalThis.fetch;
  let materialGetNum = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "GET" && url.pathname.endsWith(`/orders/${order.id}/material`)) {
        materialGetNum += 1;
        if (materialGetNum === 1) {
          const replyPromise = baseFetch(input, init);
          resolveReloadStarted();
          await reloadGate;
          return replyPromise;
        }
      }
      return baseFetch(input, init);
    }),
  );

  const firstCard = (await screen.findByText("Труба 140x140x5 С355")).closest("article") as HTMLElement;
  const secondCard = screen.getByText("Швеллер 20П С255").closest("article") as HTMLElement;
  const user = userEvent.setup();

  await user.click(within(firstCard).getByRole("button", { name: "Передать" }));
  await waitFor(() => expect((within(firstCard).getByLabelText("Дата") as HTMLInputElement).value).toBe(morning.on));
  await user.type(within(firstCard).getByLabelText("Количество (кг)"), "10");
  await user.click(within(firstCard).getByRole("button", { name: "Записать передачу" }));
  await reloadStarted;

  // Open movement form on second line and type draft while reload GET #2 is still in flight
  await user.click(within(secondCard).getByRole("button", { name: "Списать расход" }));
  await user.type(within(secondCard).getByLabelText("Количество (м)"), "7,5");
  await user.type(within(secondCard).getByLabelText("Заметка"), "Черновик второй строки");

  // Reload GET #2 fails -> Block replaces body with ErrorLine
  finishReload();
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("errors.bulat_error"))).toBeTruthy();
  expect(screen.queryByLabelText("Количество (м)")).toBeNull();

  // Retry succeeds -> second line's form and draft return intact
  await user.click(within(alert).getByRole("button", { name: t("block.retry") }));
  const restoredSecondCard = (await screen.findByText("Швеллер 20П С255")).closest("article") as HTMLElement;
  expect((within(restoredSecondCard).getByLabelText("Количество (м)") as HTMLInputElement).value).toBe("7,5");
  expect((within(restoredSecondCard).getByLabelText("Заметка") as HTMLInputElement).value).toBe("Черновик второй строки");
});

test("blocks edit unit PATCH while empty line movement POST is in flight", async () => {
  const emptyLine = makeLine({
    id: "00000000-0000-4000-8000-000000005169",
    material_name: "Лист 6 мм С245",
    unit: "kg",
    movements: [],
  });
  const replyWithEmpty = { ...orderMaterial, lines: [...orderMaterial.lines, emptyLine] };

  let resolvePost: () => void = () => {};
  const postStarted = new Promise<void>((resolve) => {
    resolvePost = resolve;
  });
  let finishPost: () => void = () => {};
  const postGate = new Promise<void>((resolve) => {
    finishPost = resolve;
  });

  const calls = renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: { status: 200, body: replyWithEmpty },
    [`POST /material-lines/${emptyLine.id}/issue`]: {
      status: 201,
      body: makeMovement({ line_id: emptyLine.id, kind: "issue", qty: "10.000" }),
    },
  });
  const baseFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "POST" && url.pathname.endsWith(`/material-lines/${emptyLine.id}/issue`)) {
        const replyPromise = baseFetch(input, init);
        resolvePost();
        await postGate;
        return replyPromise;
      }
      return baseFetch(input, init);
    }),
  );

  const emptyCard = (await screen.findByText("Лист 6 мм С245")).closest("article") as HTMLElement;
  const user = userEvent.setup();

  await user.click(within(emptyCard).getByRole("button", { name: "Передать" }));
  await waitFor(() => expect((within(emptyCard).getByLabelText("Дата") as HTMLInputElement).value).toBe(morning.on));
  await user.type(within(emptyCard).getByLabelText("Количество (кг)"), "10");
  await user.click(within(emptyCard).getByRole("button", { name: "Записать передачу" }));
  await postStarted;

  const writeCalls = () => calls.filter((c) => /^(POST|PATCH|DELETE) /.test(c.key));
  expect(writeCalls()).toHaveLength(1);
  expect((within(emptyCard).getByRole("button", { name: "Изменить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Удалить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Списать расход" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Вернуть" }) as HTMLButtonElement).disabled).toBe(true);

  await user.click(within(emptyCard).getByRole("button", { name: "Изменить" }));
  expect(within(emptyCard).queryByLabelText("Единица")).toBeNull();
  expect(writeCalls()).toHaveLength(1);

  finishPost();
  await waitFor(() => expect(within(emptyCard).queryByLabelText("Количество (кг)")).toBeNull());
  expect(writeCalls()).toHaveLength(1);
});

test("blocks second write during in-flight PATCH kg->m opened after movement form and resets open movement qty when m arrives", async () => {
  let serverLine = makeLine({
    id: "00000000-0000-4000-8000-000000005170",
    material_name: "Полоса 50x5 С245",
    unit: "kg",
    need: "500.000",
    movements: [],
  });

  let resolvePatch: () => void = () => {};
  const patchStarted = new Promise<void>((resolve) => {
    resolvePatch = resolve;
  });
  let finishPatch: () => void = () => {};
  const patchGate = new Promise<void>((resolve) => {
    finishPatch = resolve;
  });
  let holdNextMaterialGet = false;
  let resolveReloadStarted: () => void = () => {};
  const reloadStarted = new Promise<void>((resolve) => {
    resolveReloadStarted = resolve;
  });
  let finishReload: () => void = () => {};
  const reloadGate = new Promise<void>((resolve) => {
    finishReload = resolve;
  });

  const calls = renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: () => ({
      status: 200,
      body: { ...orderMaterial, lines: [...orderMaterial.lines, serverLine] },
    }),
    [`PATCH /material-lines/${serverLine.id}`]: (init) => {
      const body = JSON.parse(String(init?.body)) as Partial<typeof serverLine>;
      serverLine = { ...serverLine, ...body };
      return { status: 200, body: serverLine };
    },
  });
  const baseFetch = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PATCH" && url.pathname.endsWith(`/material-lines/${serverLine.id}`)) {
        const replyPromise = baseFetch(input, init);
        resolvePatch();
        await patchGate;
        return replyPromise;
      }
      if (method === "GET" && url.pathname.endsWith(`/orders/${order.id}/material`) && holdNextMaterialGet) {
        holdNextMaterialGet = false;
        const replyPromise = baseFetch(input, init);
        resolveReloadStarted();
        await reloadGate;
        return replyPromise;
      }
      return baseFetch(input, init);
    }),
  );

  const firstCard = (await screen.findByText("Труба 140x140x5 С355")).closest("article") as HTMLElement;
  const emptyCard = screen.getByText("Полоса 50x5 С245").closest("article") as HTMLElement;
  const user = userEvent.setup();

  // Direct order: start with open movement form and enter qty in kg
  await user.click(within(emptyCard).getByRole("button", { name: "Передать" }));
  await user.type(within(emptyCard).getByLabelText("Количество (кг)"), "10");
  expect((within(emptyCard).getByLabelText("Количество (кг)") as HTMLInputElement).value).toBe("10");

  // Switch to edit form on the same line and send held PATCH kg -> m
  await user.click(within(emptyCard).getByRole("button", { name: "Изменить" }));
  expect(within(emptyCard).queryByLabelText("Количество (кг)")).toBeNull();
  await user.selectOptions(within(emptyCard).getByLabelText("Единица"), "m");
  await user.click(within(emptyCard).getByRole("button", { name: "Сохранить" }));
  await patchStarted;

  const writeCalls = () => calls.filter((c) => /^(POST|PATCH|DELETE) /.test(c.key));
  // Write count before attempted second write is 1, and PATCH body actually contains unit: "m"
  expect(writeCalls()).toHaveLength(1);
  expect(JSON.parse(String(writeCalls()[0]?.init?.body)).unit).toBe("m");
  expect((screen.getByRole("button", { name: "Добавить строку" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Передать" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Списать расход" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Вернуть" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Изменить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: "Удалить" }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(emptyCard).getByRole("button", { name: t("common.sending") }) as HTMLButtonElement).disabled).toBe(true);
  expect((within(firstCard).getByRole("button", { name: "Передать" }) as HTMLButtonElement).disabled).toBe(true);

  await user.click(within(emptyCard).getByRole("button", { name: "Передать" }));
  await user.click(screen.getByRole("button", { name: "Добавить строку" }));
  await user.click(within(emptyCard).getByRole("button", { name: t("common.sending") }));
  expect(within(emptyCard).queryByLabelText(/^Количество/)).toBeNull();
  expect(writeCalls()).toHaveLength(1);

  // Finish PATCH while holding reload GET so line is still visible as kg
  holdNextMaterialGet = true;
  finishPatch();
  await reloadStarted;
  await waitFor(() => expect(within(emptyCard).queryByLabelText("Единица")).toBeNull());

  // Reopen movement form on still-kg line and enter qty before reload GET applies unit: "m"
  await user.click(within(emptyCard).getByRole("button", { name: "Передать" }));
  await user.type(within(emptyCard).getByLabelText("Количество (кг)"), "10");
  expect((within(emptyCard).getByLabelText("Количество (кг)") as HTMLInputElement).value).toBe("10");

  // Reload GET finishes with unit: "m" derived from PATCH body -> open movement form resets qty
  finishReload();
  const qtyInMeters = (await within(emptyCard).findByLabelText("Количество (м)")) as HTMLInputElement;
  expect(qtyInMeters.value).toBe("");
  expect(within(emptyCard).getByText(/^Не хватает\s+500\s*м/)).toBeTruthy();
  expect(writeCalls()).toHaveLength(1);
});

test("reopened edit form after PATCH kg->m and failed reload GET resets draft from m and does not send kg", async () => {
  const emptyLine = makeLine({
    id: "00000000-0000-4000-8000-000000005171",
    material_name: "Круг 20 С245",
    unit: "kg",
    note: null,
    movements: [],
  });
  const initialReply = { ...orderMaterial, lines: [...orderMaterial.lines, emptyLine] };
  const updatedLine = { ...emptyLine, unit: "m" as const };
  const updatedReply = { ...orderMaterial, lines: [...orderMaterial.lines, updatedLine] };

  let getAttempt = 0;
  let resolveReloadStarted: () => void = () => {};
  const reloadStarted = new Promise<void>((resolve) => {
    resolveReloadStarted = resolve;
  });
  let finishReload: () => void = () => {};
  const reloadGate = new Promise<void>((resolve) => {
    finishReload = resolve;
  });

  const calls = renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: () => {
      getAttempt += 1;
      if (getAttempt === 1) return { status: 200, body: initialReply };
      if (getAttempt === 2) return { status: 500, body: { error: "bulat_error" } };
      return { status: 200, body: updatedReply };
    },
    [`PATCH /material-lines/${emptyLine.id}`]: { status: 200, body: updatedLine },
  });
  const baseFetch = globalThis.fetch;
  let materialGetNum = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "GET" && url.pathname.endsWith(`/orders/${order.id}/material`)) {
        materialGetNum += 1;
        if (materialGetNum === 1) {
          const replyPromise = baseFetch(input, init);
          resolveReloadStarted();
          await reloadGate;
          return replyPromise;
        }
      }
      return baseFetch(input, init);
    }),
  );

  const emptyCard = (await screen.findByText("Круг 20 С245")).closest("article") as HTMLElement;
  const user = userEvent.setup();

  // First PATCH: kg -> m
  await user.click(within(emptyCard).getByRole("button", { name: "Изменить" }));
  await user.selectOptions(within(emptyCard).getByLabelText("Единица"), "m");
  await user.click(within(emptyCard).getByRole("button", { name: "Сохранить" }));
  await reloadStarted;

  // While reload GET #2 still holds stale kg data, reopen edit and type a note
  await user.click(within(emptyCard).getByRole("button", { name: "Изменить" }));
  await user.type(within(emptyCard).getByLabelText("Заметка"), "Устаревший черновик");

  // Reload GET #2 fails -> form unmounts
  finishReload();
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("errors.bulat_error"))).toBeTruthy();
  expect(screen.queryByLabelText("Единица")).toBeNull();

  // Retry succeeds with unit: "m" -> edit form reopens with m and fresh fields from line
  await user.click(within(alert).getByRole("button", { name: t("block.retry") }));
  const restoredCard = (await screen.findByText("Круг 20 С245")).closest("article") as HTMLElement;
  expect(within(restoredCard).getByText(/^Не хватает\s+500\s*м/)).toBeTruthy();
  expect((within(restoredCard).getByLabelText("Единица") as HTMLSelectElement).value).toBe("m");
  expect((within(restoredCard).getByLabelText("Заметка") as HTMLInputElement).value).toBe("");

  await user.type(within(restoredCard).getByLabelText("Заметка"), "Актуальная заметка");
  await user.click(within(restoredCard).getByRole("button", { name: "Сохранить" }));

  const patchCalls = calls.filter((c) => c.key === `PATCH /material-lines/${emptyLine.id}`);
  await waitFor(() => expect(patchCalls).toHaveLength(2));
  const secondBody = JSON.parse(String(patchCalls[1]?.init?.body));
  expect(secondBody.note).toBe("Актуальная заметка");
  expect(secondBody.unit).not.toBe("kg");
  expect([undefined, "m"]).toContain(secondBody.unit);
});

test("reopened edit form after failed reload GET preserves draft when unit did not change", async () => {
  const emptyLine = makeLine({
    id: "00000000-0000-4000-8000-000000005172",
    material_name: "Шестигранник 19 С245",
    unit: "kg",
    note: null,
    movements: [],
  });
  const firstLineId = orderMaterial.lines[0]?.id ?? "";
  const replyWithEmpty = { ...orderMaterial, lines: [...orderMaterial.lines, emptyLine] };

  let getAttempt = 0;
  let resolveReloadStarted: () => void = () => {};
  const reloadStarted = new Promise<void>((resolve) => {
    resolveReloadStarted = resolve;
  });
  let finishReload: () => void = () => {};
  const reloadGate = new Promise<void>((resolve) => {
    finishReload = resolve;
  });

  renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: () => {
      getAttempt += 1;
      if (getAttempt === 2) return { status: 500, body: { error: "bulat_error" } };
      return { status: 200, body: replyWithEmpty };
    },
    [`POST /material-lines/${firstLineId}/issue`]: {
      status: 201,
      body: makeMovement({ kind: "issue", qty: "10.000" }),
    },
  });
  const baseFetch = globalThis.fetch;
  let materialGetNum = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "GET" && url.pathname.endsWith(`/orders/${order.id}/material`)) {
        materialGetNum += 1;
        if (materialGetNum === 1) {
          const replyPromise = baseFetch(input, init);
          resolveReloadStarted();
          await reloadGate;
          return replyPromise;
        }
      }
      return baseFetch(input, init);
    }),
  );

  const firstCard = (await screen.findByText("Труба 140x140x5 С355")).closest("article") as HTMLElement;
  const emptyCard = screen.getByText("Шестигранник 19 С245").closest("article") as HTMLElement;
  const user = userEvent.setup();

  await user.click(within(firstCard).getByRole("button", { name: "Передать" }));
  await waitFor(() => expect((within(firstCard).getByLabelText("Дата") as HTMLInputElement).value).toBe(morning.on));
  await user.type(within(firstCard).getByLabelText("Количество (кг)"), "10");
  await user.click(within(firstCard).getByRole("button", { name: "Записать передачу" }));
  await reloadStarted;

  await user.click(within(emptyCard).getByRole("button", { name: "Изменить" }));
  await user.type(within(emptyCard).getByLabelText("Заметка"), "Сохранённый черновик");

  finishReload();
  const alert = await screen.findByRole("alert");
  expect(screen.queryByLabelText("Единица")).toBeNull();

  await user.click(within(alert).getByRole("button", { name: t("block.retry") }));
  const restoredCard = (await screen.findByText("Шестигранник 19 С245")).closest("article") as HTMLElement;
  expect((within(restoredCard).getByLabelText("Заметка") as HTMLInputElement).value).toBe("Сохранённый черновик");
  expect((within(restoredCard).getByLabelText("Единица") as HTMLSelectElement).value).toBe("kg");
});

test("reopened edit form after failed reload GET preserves selected unit m and entered need together", async () => {
  const emptyLine = makeLine({
    id: "00000000-0000-4000-8000-000000005173",
    material_name: "Пруток 25 С245",
    unit: "kg",
    need: "500.000",
    note: null,
    movements: [],
  });
  const firstLineId = orderMaterial.lines[0]?.id ?? "";
  const replyWithEmpty = { ...orderMaterial, lines: [...orderMaterial.lines, emptyLine] };

  let getAttempt = 0;
  let resolveReloadStarted: () => void = () => {};
  const reloadStarted = new Promise<void>((resolve) => {
    resolveReloadStarted = resolve;
  });
  let finishReload: () => void = () => {};
  const reloadGate = new Promise<void>((resolve) => {
    finishReload = resolve;
  });

  const calls = renderTab({
    ...BASE_ROUTES,
    [`GET /orders/${order.id}/material`]: () => {
      getAttempt += 1;
      if (getAttempt === 2) return { status: 500, body: { error: "bulat_error" } };
      return { status: 200, body: replyWithEmpty };
    },
    [`POST /material-lines/${firstLineId}/issue`]: {
      status: 201,
      body: makeMovement({ kind: "issue", qty: "10.000" }),
    },
    [`PATCH /material-lines/${emptyLine.id}`]: {
      status: 200,
      body: { ...emptyLine, unit: "m", need: "125.500" },
    },
  });
  const baseFetch = globalThis.fetch;
  let holdNextMaterialGet = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://127.0.0.1");
      if ((init?.method ?? "GET").toUpperCase() === "GET" && url.pathname.endsWith(`/orders/${order.id}/material`) && holdNextMaterialGet) {
        holdNextMaterialGet = false;
        const replyPromise = baseFetch(input, init);
        resolveReloadStarted();
        await reloadGate;
        return replyPromise;
      }
      return baseFetch(input, init);
    }),
  );

  const firstCard = (await screen.findByText("Труба 140x140x5 С355")).closest("article") as HTMLElement;
  const emptyCard = screen.getByText("Пруток 25 С245").closest("article") as HTMLElement;
  const user = userEvent.setup();

  await user.click(within(firstCard).getByRole("button", { name: "Передать" }));
  await waitFor(() => expect((within(firstCard).getByLabelText("Дата") as HTMLInputElement).value).toBe(morning.on));
  await user.type(within(firstCard).getByLabelText("Количество (кг)"), "10");
  holdNextMaterialGet = true;
  await user.click(within(firstCard).getByRole("button", { name: "Записать передачу" }));
  await reloadStarted;

  await user.click(within(emptyCard).getByRole("button", { name: "Изменить" }));
  await user.selectOptions(within(emptyCard).getByLabelText("Единица"), "m");
  const needInput = within(emptyCard).getByLabelText("Потребность");
  await user.clear(needInput);
  await user.type(needInput, "125,5");
  expect((within(emptyCard).getByLabelText("Единица") as HTMLSelectElement).value).toBe("m");
  expect((within(emptyCard).getByLabelText("Потребность") as HTMLInputElement).value).toBe("125,5");

  finishReload();
  const alert = await screen.findByRole("alert");
  expect(screen.queryByLabelText("Единица")).toBeNull();

  await user.click(within(alert).getByRole("button", { name: t("block.retry") }));
  const restoredCard = (await screen.findByText("Пруток 25 С245")).closest("article") as HTMLElement;
  expect((within(restoredCard).getByLabelText("Единица") as HTMLSelectElement).value).toBe("m");
  expect((within(restoredCard).getByLabelText("Потребность") as HTMLInputElement).value).toBe("125,5");

  await user.click(within(restoredCard).getByRole("button", { name: "Сохранить" }));
  const patch = calls.find((c) => c.key === `PATCH /material-lines/${emptyLine.id}`);
  await waitFor(() => expect(patch).toBeDefined());
  expect(JSON.parse(String(patch?.init?.body))).toEqual({
    material_name: "Пруток 25 С245",
    unit: "m",
    source: "stock",
    need: "125.5",
    note: null,
  });
});
