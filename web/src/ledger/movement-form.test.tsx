import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { ShopDateProvider, useShopDate } from "../app/shop-date";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import morning from "../test/fixtures/morning.json";
import { makeLine, makeMovement } from "../test/ledger-reply";
import { MovementForm } from "./movement-form";
import type { MovementKind } from "./types";

const LINE = makeLine({
  id: "00000000-0000-4000-8000-000000005101",
  unit: "kg",
  need: "500.000",
  movements: [makeMovement({ kind: "issue", qty: "200.000" })],
});

function renderForm(kind: MovementKind, routes: StubRoutes = {}) {
  setToken("owner-token");
  const calls = stubFetch({
    "GET /reports/morning": { status: 200, body: morning },
    ...routes,
  });
  const onSaved = vi.fn();
  const onCancel = vi.fn();
  render(
    <ShopDateProvider>
      <MovementForm line={LINE} kind={kind} onSaved={onSaved} onCancel={onCancel} />
    </ShopDateProvider>,
  );
  return { calls, onSaved, onCancel };
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("defaults date to shop today via useShopDate and submits qty with comma", async () => {
  const { calls, onSaved } = renderForm("issue", {
    [`POST /material-lines/${LINE.id}/issue`]: { status: 201, body: makeMovement({ kind: "issue", qty: "12.500" }) },
  });

  const dateInput = screen.getByLabelText("Дата") as HTMLInputElement;
  await waitFor(() => expect(dateInput.value).toBe(morning.on));

  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Количество (кг)"), "12,5");
  await user.click(screen.getByRole("button", { name: "Записать передачу" }));

  expect(onSaved).toHaveBeenCalledTimes(1);
  const post = calls.find((c) => c.key === `POST /material-lines/${LINE.id}/issue`);
  expect(post).toBeDefined();
  expect(JSON.parse(String(post?.init?.body))).toEqual({
    qty: "12.5",
    moved_on: morning.on,
    note: null,
  });
});

test("cancel does not send a request", async () => {
  const { calls, onCancel } = renderForm("use");
  const dateInput = screen.getByLabelText("Дата") as HTMLInputElement;
  await waitFor(() => expect(dateInput.value).toBe(morning.on));

  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Количество (кг)"), "10");
  await user.click(screen.getByRole("button", { name: "Отмена" }));

  expect(onCancel).toHaveBeenCalledTimes(1);
  expect(calls.filter((c) => c.key.startsWith("POST "))).toHaveLength(0);
});

test.each([
  ["use", "material_use_exceeds_on_hand", "Записать расход"],
  ["return", "material_return_exceeds_on_hand", "Записать возврат"],
] as const)(
  "shows %s error (%s) inline under qty field without role=alert",
  async (kind, code, submitLabel) => {
    const { onSaved } = renderForm(kind, {
      [`POST /material-lines/${LINE.id}/${kind}`]: {
        status: 409,
        body: { error: code, detail: { on_hand: "200.000", requested: "250.000" } },
      },
    });

    const dateInput = screen.getByLabelText("Дата") as HTMLInputElement;
    await waitFor(() => expect(dateInput.value).toBe(morning.on));

    const user = userEvent.setup();
    const qtyInput = screen.getByLabelText("Количество (кг)");
    await user.type(qtyInput, "250");
    await user.click(screen.getByRole("button", { name: submitLabel }));

    const msg = await screen.findByText(t(`errors.${code}`));
    expect(msg).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(qtyInput.getAttribute("aria-invalid")).toBe("true");
    expect(onSaved).not.toHaveBeenCalled();
  },
);

test("updates untouched date when shop date rolls over to next day", async () => {
  let currentShopDate = "2026-11-22";
  renderForm("issue", {
    "GET /reports/morning": () => ({ status: 200, body: { ...morning, on: currentShopDate } }),
  });

  const dateInput = screen.getByLabelText("Дата") as HTMLInputElement;
  await waitFor(() => expect(dateInput.value).toBe("2026-11-22"));

  currentShopDate = "2026-11-23";
  window.dispatchEvent(new Event("focus"));

  await waitFor(() => expect(dateInput.value).toBe("2026-11-23"));
});

function ShopDateProbe() {
  const { on } = useShopDate();
  return <output data-testid="shop-date">{on ?? ""}</output>;
}

test("keeps manually changed date when shop date rolls over to next day", async () => {
  let currentShopDate = "2026-11-22";
  setToken("owner-token");
  stubFetch({
    "GET /reports/morning": () => ({ status: 200, body: { ...morning, on: currentShopDate } }),
  });
  render(
    <ShopDateProvider>
      <ShopDateProbe />
      <MovementForm line={LINE} kind="issue" onSaved={vi.fn()} onCancel={vi.fn()} />
    </ShopDateProvider>,
  );

  const dateInput = screen.getByLabelText("Дата") as HTMLInputElement;
  await waitFor(() => {
    expect(screen.getByTestId("shop-date").textContent).toBe("2026-11-22");
    expect(dateInput.value).toBe("2026-11-22");
  });

  const user = userEvent.setup();
  await user.clear(dateInput);
  await user.type(dateInput, "2026-11-15");
  expect(dateInput.value).toBe("2026-11-15");

  currentShopDate = "2026-11-23";
  window.dispatchEvent(new Event("focus"));

  await waitFor(() => expect(screen.getByTestId("shop-date").textContent).toBe("2026-11-23"));
  expect(dateInput.value).toBe("2026-11-15");
});

test("resets entered qty when remounted with updated unit in key", async () => {
  setToken("owner-token");
  stubFetch({
    "GET /reports/morning": { status: 200, body: morning },
  });
  const onSaved = vi.fn();
  const onCancel = vi.fn();
  const lineKg = makeLine({ id: "00000000-0000-4000-8000-000000005109", unit: "kg", movements: [] });
  const lineM = { ...lineKg, unit: "m" as const };

  const { rerender } = render(
    <ShopDateProvider>
      <MovementForm key={`${lineKg.id}:issue:${lineKg.unit}`} line={lineKg} kind="issue" onSaved={onSaved} onCancel={onCancel} />
    </ShopDateProvider>,
  );

  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Количество (кг)"), "10");
  expect((screen.getByLabelText("Количество (кг)") as HTMLInputElement).value).toBe("10");

  rerender(
    <ShopDateProvider>
      <MovementForm key={`${lineM.id}:issue:${lineM.unit}`} line={lineM} kind="issue" onSaved={onSaved} onCancel={onCancel} />
    </ShopDateProvider>,
  );

  expect((screen.getByLabelText("Количество (м)") as HTMLInputElement).value).toBe("");
});
