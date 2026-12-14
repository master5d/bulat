import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { ShopDateProvider } from "../app/shop-date";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import morning from "../test/fixtures/morning.json";
import orderFixture from "../test/fixtures/order.json";
import { ledgerReply, makeLine, makeMovement } from "../test/ledger-reply";
import { LedgerTab } from "./ledger-tab";
import { createLineDraft, type LineDraft, LineForm } from "./line-form";
import type { LedgerLine } from "./types";

const ORDER_ID = "00000000-0000-4000-8000-000000000101";

beforeEach(() => {
  sessionStorage.clear();
  setToken("owner-token");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("creates a line with default source from order and accepts comma in quantity", async () => {
  const calls = stubFetch({
    [`POST /orders/${ORDER_ID}/material-lines`]: { status: 201, body: makeLine() },
  });
  const onSaved = vi.fn();
  const onCancel = vi.fn();

  render(
    <LineForm
      orderId={ORDER_ID}
      line={null}
      defaultSource="client"
      onSaved={onSaved}
      onCancel={onCancel}
    />,
  );

  const sourceSelect = screen.getByLabelText("Источник") as HTMLSelectElement;
  expect(sourceSelect.value).toBe("client");

  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Материал"), "Балка 20Б1");
  await user.selectOptions(screen.getByLabelText("Единица"), "m");
  await user.type(screen.getByLabelText("Потребность"), "125,375");
  await user.type(screen.getByLabelText("Заметка"), "Давальческий прокат");
  await user.click(screen.getByRole("button", { name: "Добавить" }));

  expect(onSaved).toHaveBeenCalledTimes(1);
  const post = calls.find((c) => c.key === `POST /orders/${ORDER_ID}/material-lines`);
  expect(post).toBeDefined();
  expect(JSON.parse(String(post?.init?.body))).toEqual({
    material_name: "Балка 20Б1",
    unit: "m",
    source: "client",
    need: "125.375",
    note: "Давальческий прокат",
  });
});

test("accepts dot in quantity and cancel sends no request", async () => {
  const calls = stubFetch({
    [`POST /orders/${ORDER_ID}/material-lines`]: { status: 201, body: makeLine() },
  });
  const onSaved = vi.fn();
  const onCancel = vi.fn();

  render(
    <LineForm
      orderId={ORDER_ID}
      line={null}
      defaultSource="stock"
      onSaved={onSaved}
      onCancel={onCancel}
    />,
  );

  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Отмена" }));
  expect(onCancel).toHaveBeenCalledTimes(1);
  expect(calls).toHaveLength(0);

  await user.type(screen.getByLabelText("Материал"), "Лист 8 мм");
  await user.type(screen.getByLabelText("Потребность"), "0.001");
  await user.click(screen.getByRole("button", { name: "Добавить" }));

  expect(onSaved).toHaveBeenCalledTimes(1);
  const post = calls.find((c) => c.key === `POST /orders/${ORDER_ID}/material-lines`);
  expect(JSON.parse(String(post?.init?.body)).need).toBe("0.001");
});

test("edits a line and locks unit when line has movements", async () => {
  const line = makeLine({
    id: "00000000-0000-4000-8000-000000005101",
    material_name: "Труба 140x140x5",
    unit: "kg",
    source: "stock",
    need: "500.000",
    movements: [makeMovement()],
  });
  const calls = stubFetch({
    [`PATCH /material-lines/${line.id}`]: { status: 200, body: line },
  });
  const onSaved = vi.fn();

  render(
    <LineForm
      orderId={ORDER_ID}
      line={line}
      defaultSource="stock"
      onSaved={onSaved}
      onCancel={vi.fn()}
    />,
  );

  const unitSelect = screen.getByLabelText("Единица") as HTMLSelectElement;
  expect(unitSelect.disabled).toBe(true);

  const user = userEvent.setup();
  const needInput = screen.getByLabelText("Потребность");
  await user.clear(needInput);
  await user.type(needInput, "600,5");
  await user.selectOptions(screen.getByLabelText("Источник"), "client");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));

  expect(onSaved).toHaveBeenCalledTimes(1);
  const patch = calls.find((c) => c.key === `PATCH /material-lines/${line.id}`);
  expect(patch).toBeDefined();
  const body = JSON.parse(String(patch?.init?.body));
  expect(body).toEqual({
    material_name: "Труба 140x140x5",
    source: "client",
    need: "600.5",
    note: null,
  });
  expect(body.unit).toBeUndefined();
});

test("allows changing unit when line has no movements", async () => {
  const line = makeLine({
    id: "00000000-0000-4000-8000-000000005102",
    material_name: "Швеллер 20П",
    unit: "kg",
    source: "stock",
    need: "100.000",
    movements: [],
  });
  const calls = stubFetch({
    [`PATCH /material-lines/${line.id}`]: { status: 200, body: line },
  });
  const onSaved = vi.fn();

  render(
    <LineForm
      orderId={ORDER_ID}
      line={line}
      defaultSource="stock"
      onSaved={onSaved}
      onCancel={vi.fn()}
    />,
  );

  const unitSelect = screen.getByLabelText("Единица") as HTMLSelectElement;
  expect(unitSelect.disabled).toBe(false);

  const user = userEvent.setup();
  await user.selectOptions(unitSelect, "m");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));

  expect(onSaved).toHaveBeenCalledTimes(1);
  const patch = calls.find((c) => c.key === `PATCH /material-lines/${line.id}`);
  expect(JSON.parse(String(patch?.init?.body)).unit).toBe("m");
});

test.each([
  ["customer", "client"],
  ["shop", "stock"],
  [null, "stock"],
] as const)(
  "derives default source from order inquiry_metal_mode=%s when adding a line via LedgerTab",
  async (metalMode, expectedSource) => {
    const calls = stubFetch({
      "GET /auth/me": { status: 200, body: authMe },
      "GET /reports/morning": { status: 200, body: morning },
      [`GET /orders/${orderFixture.id}`]: {
        status: 200,
        body: { ...orderFixture, inquiry_metal_mode: metalMode },
      },
      [`GET /orders/${orderFixture.id}/material`]: {
        status: 200,
        body: ledgerReply([], orderFixture.id),
      },
      [`POST /orders/${orderFixture.id}/material-lines`]: { status: 201, body: makeLine() },
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <ShopDateProvider>
            <LedgerTab orderId={orderFixture.id} />
          </ShopDateProvider>
        </AuthProvider>
      </MemoryRouter>,
    );

    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Добавить строку" }));

    const sourceSelect = screen.getByLabelText("Источник") as HTMLSelectElement;
    expect(sourceSelect.value).toBe(expectedSource);

    await user.type(screen.getByLabelText("Материал"), "Уголок 75x75x6");
    await user.type(screen.getByLabelText("Потребность"), "50");
    await user.click(screen.getByRole("button", { name: "Добавить" }));

    const post = calls.find((c) => c.key === `POST /orders/${orderFixture.id}/material-lines`);
    expect(post).toBeDefined();
    expect(JSON.parse(String(post?.init?.body)).source).toBe(expectedSource);
  },
);

test("blocks submit and disables controls when busy or onSubmitStart rejects", async () => {
  const calls = stubFetch({
    [`POST /orders/${ORDER_ID}/material-lines`]: { status: 201, body: makeLine() },
  });
  const onSubmitStart = vi.fn(() => false);
  const onSubmitEnd = vi.fn();
  const { rerender } = render(
    <LineForm
      orderId={ORDER_ID}
      line={null}
      defaultSource="stock"
      busy
      onSubmitStart={onSubmitStart}
      onSubmitEnd={onSubmitEnd}
      onSaved={vi.fn()}
      onCancel={vi.fn()}
    />,
  );

  expect((screen.getByLabelText("Материал") as HTMLInputElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Отправляем…" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Отмена" }) as HTMLButtonElement).disabled).toBe(true);

  rerender(
    <LineForm
      orderId={ORDER_ID}
      line={null}
      defaultSource="stock"
      busy={false}
      onSubmitStart={onSubmitStart}
      onSubmitEnd={onSubmitEnd}
      onSaved={vi.fn()}
      onCancel={vi.fn()}
    />,
  );

  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Материал"), "Швеллер 16П");
  await user.type(screen.getByLabelText("Потребность"), "25");
  await user.click(screen.getByRole("button", { name: "Добавить" }));

  expect(onSubmitStart).toHaveBeenCalledTimes(1);
  expect(onSubmitEnd).not.toHaveBeenCalled();
  expect(calls).toHaveLength(0);
});

test("takes unit from updated line.unit on rerender and does not send stale kg on note save", async () => {
  const lineKg = makeLine({
    id: "00000000-0000-4000-8000-000000005103",
    material_name: "Двутавр 20Б1",
    unit: "kg",
    source: "stock",
    need: "100.000",
    note: null,
    movements: [],
  });
  const lineM = { ...lineKg, unit: "m" as const };
  const calls = stubFetch({
    [`PATCH /material-lines/${lineKg.id}`]: { status: 200, body: { ...lineM, note: "Уточнение" } },
  });
  const onSaved = vi.fn();

  const { rerender } = render(
    <LineForm
      orderId={ORDER_ID}
      line={lineKg}
      defaultSource="stock"
      onSaved={onSaved}
      onCancel={vi.fn()}
    />,
  );
  expect((screen.getByLabelText("Единица") as HTMLSelectElement).value).toBe("kg");

  rerender(
    <LineForm
      orderId={ORDER_ID}
      line={lineM}
      defaultSource="stock"
      onSaved={onSaved}
      onCancel={vi.fn()}
    />,
  );
  expect((screen.getByLabelText("Единица") as HTMLSelectElement).value).toBe("m");

  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Заметка"), "Уточнение");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));

  expect(onSaved).toHaveBeenCalledTimes(1);
  const patch = calls.find((c) => c.key === `PATCH /material-lines/${lineKg.id}`);
  expect(patch).toBeDefined();
  const body = JSON.parse(String(patch?.init?.body));
  expect(body.note).toBe("Уточнение");
  expect(body.unit).not.toBe("kg");
  expect([undefined, "m"]).toContain(body.unit);
});

function ControlledEditHarness({
  line,
  formKey,
  onSaved,
}: {
  line: LedgerLine;
  formKey: string;
  onSaved: () => void;
}) {
  const [draft, setDraft] = useState<LineDraft>(() => createLineDraft(line, "stock"));
  return (
    <LineForm
      key={formKey}
      orderId={ORDER_ID}
      line={line}
      defaultSource="stock"
      draft={draft}
      onDraftChange={setDraft}
      onSaved={onSaved}
      onCancel={vi.fn()}
    />
  );
}

test("controlled LineDraft in edit mode keeps unit and need together across failed save and key remount", async () => {
  const lineKg = makeLine({
    id: "00000000-0000-4000-8000-000000005104",
    material_name: "Лист 16 мм",
    unit: "kg",
    source: "stock",
    need: "200.000",
    note: null,
    movements: [],
  });
  let patchAttempt = 0;
  const calls = stubFetch({
    [`PATCH /material-lines/${lineKg.id}`]: () => {
      patchAttempt += 1;
      if (patchAttempt === 1) return { status: 500, body: { error: "bulat_error" } };
      return { status: 200, body: { ...lineKg, unit: "m", need: "42.500" } };
    },
  });
  const onSaved = vi.fn();

  const { rerender } = render(
    <ControlledEditHarness line={lineKg} formKey="first" onSaved={onSaved} />,
  );

  const user = userEvent.setup();
  await user.selectOptions(screen.getByLabelText("Единица"), "m");
  const needInput = screen.getByLabelText("Потребность");
  await user.clear(needInput);
  await user.type(needInput, "42,5");

  // Save failure preserves both chosen unit and entered need
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect((screen.getByLabelText("Единица") as HTMLSelectElement).value).toBe("m");
  expect((screen.getByLabelText("Потребность") as HTMLInputElement).value).toBe("42,5");

  // Remounting by key preserves both chosen unit and entered need from parent draft
  rerender(<ControlledEditHarness line={lineKg} formKey="second" onSaved={onSaved} />);
  expect((screen.getByLabelText("Единица") as HTMLSelectElement).value).toBe("m");
  expect((screen.getByLabelText("Потребность") as HTMLInputElement).value).toBe("42,5");

  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(onSaved).toHaveBeenCalledTimes(1);
  const patchCalls = calls.filter((c) => c.key === `PATCH /material-lines/${lineKg.id}`);
  expect(patchCalls).toHaveLength(2);
  expect(JSON.parse(String(patchCalls[1]?.init?.body))).toEqual({
    material_name: "Лист 16 мм",
    unit: "m",
    source: "stock",
    need: "42.5",
    note: null,
  });
});

test("resets unit and need together when server line.unit changes in controlled or uncontrolled mode", async () => {
  const lineKg = makeLine({
    id: "00000000-0000-4000-8000-000000005105",
    material_name: "Балка 25Б1",
    unit: "kg",
    source: "stock",
    need: "200.000",
    note: null,
    movements: [],
  });
  const lineM = { ...lineKg, unit: "m" as const, need: "12.500" };
  stubFetch({});

  const user = userEvent.setup();
  const { rerender, unmount } = render(
    <ControlledEditHarness line={lineKg} formKey="same" onSaved={vi.fn()} />,
  );
  await user.selectOptions(screen.getByLabelText("Единица"), "m");
  const needInput = screen.getByLabelText("Потребность");
  await user.clear(needInput);
  await user.type(needInput, "99");

  rerender(<ControlledEditHarness line={lineM} formKey="same" onSaved={vi.fn()} />);
  expect((screen.getByLabelText("Единица") as HTMLSelectElement).value).toBe("m");
  expect((screen.getByLabelText("Потребность") as HTMLInputElement).value).toBe("12.5");
  unmount();

  const uncontrolled = render(
    <LineForm
      orderId={ORDER_ID}
      line={lineKg}
      defaultSource="stock"
      onSaved={vi.fn()}
      onCancel={vi.fn()}
    />,
  );
  await user.selectOptions(screen.getByLabelText("Единица"), "m");
  const uncontrolledNeed = screen.getByLabelText("Потребность");
  await user.clear(uncontrolledNeed);
  await user.type(uncontrolledNeed, "99");

  uncontrolled.rerender(
    <LineForm
      orderId={ORDER_ID}
      line={lineM}
      defaultSource="stock"
      onSaved={vi.fn()}
      onCancel={vi.fn()}
    />,
  );
  expect((screen.getByLabelText("Единица") as HTMLSelectElement).value).toBe("m");
  expect((screen.getByLabelText("Потребность") as HTMLInputElement).value).toBe("12.5");
});
