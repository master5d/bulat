import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import loadFactor from "../test/fixtures/load-factor.json";
import metalMarkup from "../test/fixtures/metal-markup.json";
import morning from "../test/fixtures/morning.json";
import operations from "../test/fixtures/quote-operations.json";
import tariffs from "../test/fixtures/tariffs.json";

const [firstTariff, secondTariff] = tariffs as [typeof tariffs[number], typeof tariffs[number]];
const [byLoad, byPiece] = operations as [typeof operations[number], typeof operations[number]];
const baseRate = byLoad.rates[0]!;
const futureDay = "2026-11-24";
const ratePath = `POST /settings/operations/${byLoad.id}/rates`;

function renderTab(tab: "tariffs" | "quote-operations", routes: StubRoutes = {}) {
  setToken("owner-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /reports/morning": { status: 200, body: morning },
    "GET /settings/tariffs": { status: 200, body: tariffs },
    "GET /settings/operations": { status: 200, body: operations },
    "GET /settings/load-factor": { status: 200, body: loadFactor },
    "GET /settings/metal-markup": { status: 200, body: metalMarkup },
    ...routes,
  });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[`/settings?tab=${tab}`]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  return { calls, user };
}

function bodies(calls: StubCall[], key: string): unknown[] {
  return calls.filter((call) => call.key === key).map((call) => JSON.parse(String(call.init?.body)));
}

async function tariffForm(price: string) {
  await screen.findByRole("table", { name: firstTariff.product_type });
  const form = within(screen.getByRole("form", { name: "Новое значение тарифа" }));
  fireEvent.change(form.getByLabelText("Класс для нового значения"), { target: { value: firstTariff.id } });
  fireEvent.change(form.getByLabelText("Действует с"), { target: { value: morning.on } });
  fireEvent.change(form.getByLabelText("Цена за тонну, ₽"), { target: { value: price } });
  return form;
}

async function rateForm() {
  const form = within(await screen.findByRole("form", { name: "Новая ставка" }));
  fireEvent.change(form.getByLabelText("Операция"), { target: { value: byLoad.id } });
  fireEvent.change(form.getByLabelText("Действует с"), { target: { value: morning.on } });
  fireEvent.change(form.getByLabelText("Цена часа, ₽"), { target: { value: "1250,50" } });
  fireEvent.change(form.getByLabelText("Время по умолчанию, мин"), { target: { value: "7,25" } });
  return form;
}

beforeEach(() => sessionStorage.clear());
afterEach(() => vi.unstubAllGlobals());

test("groups tariffs by product and class and uses the shop date, including that day", async () => {
  const future = { ...firstTariff, id: "future", valid_from: futureDay, price_per_t: "777.00" };
  const current = { ...firstTariff, id: "current", valid_from: morning.on, price_per_t: "123.45" };
  const anotherProduct = { ...future, id: "other", product_type: "Рамы" };
  renderTab("tariffs", {
    "GET /settings/tariffs": { status: 200, body: [future, secondTariff, anotherProduct, current, firstTariff] },
  });
  const grouped = within(await screen.findByRole("table", { name: firstTariff.product_type }));
  expect(grouped.getAllByRole("row")).toHaveLength(3);
  const firstClass = within(grouped.getByRole("row", { name: new RegExp(firstTariff.class_name) }));
  const currentCell = firstClass.getAllByRole("cell")[1]!;
  await waitFor(() => expect(currentCell.textContent).toMatch(/123,45/));
  expect(currentCell.textContent).not.toMatch(/777,00/);
  const history = firstClass.getByText("История значений").closest("details")!;
  expect(history.textContent).toMatch(/24 ноября 2026[\s\S]*777,00[\s\S]*23 ноября 2026[\s\S]*123,45[\s\S]*1 ноября 2026[\s\S]*42\s000,00/);
  const other = within(screen.getByRole("table", { name: anotherProduct.product_type }));
  expect(other.getByText(firstTariff.class_name, { exact: true })).toBeTruthy();
  expect(other.getByText("Нет действующего значения")).toBeTruthy();
});

test("posts a dated price for an existing class as a decimal string and reloads the tariffs", async () => {
  const added = { ...firstTariff, id: "added", valid_from: morning.on, price_per_t: "1250.50" };
  let rows = tariffs;
  const { calls, user } = renderTab("tariffs", {
    "GET /settings/tariffs": () => ({ status: 200, body: rows }),
    "POST /settings/tariffs": () => {
      rows = [...tariffs, added];
      return { status: 201, body: added };
    },
  });
  const form = await tariffForm("1 250,50");
  await user.click(form.getByRole("button", { name: "Добавить значение" }));
  expect(bodies(calls, "POST /settings/tariffs")).toEqual([{
    product_type: firstTariff.product_type, class_name: firstTariff.class_name,
    description: firstTariff.description, valid_from: morning.on, price_per_t: "1250.50",
  }]);
  await waitFor(() => {
    const table = within(screen.getByRole("table", { name: firstTariff.product_type }));
    const row = within(table.getByRole("row", { name: new RegExp(firstTariff.class_name) }));
    expect(row.getAllByRole("cell")[1]?.textContent).toMatch(/1\s250,50/);
  });
});

test("marks a negative tariff price on its field without posting", async () => {
  const { calls, user } = renderTab("tariffs");
  const form = await tariffForm("-1");
  const price = form.getByLabelText("Цена за тонну, ₽");
  await user.click(form.getByRole("button", { name: "Добавить значение" }));
  expect(price.getAttribute("aria-invalid")).toBe("true");
  expect(form.getByText("Введите число от нуля.")).toBeTruthy();
  expect(bodies(calls, "POST /settings/tariffs")).toEqual([]);
});

test("saves km waste as a fraction and rejects values over 50", async () => {
  const { calls, user } = renderTab("tariffs", {
    "PUT /settings/metal-markup": { status: 200, body: { metal_markup: "0.1", km_waste: "0.08" } },
  });
  const input = await screen.findByRole<HTMLInputElement>("textbox", { name: "Отход при оценке по КМ, %" });
  const form = within(screen.getByRole("form", { name: "Отход при оценке по КМ, %" }));
  fireEvent.change(input, { target: { value: "60" } });
  await user.click(form.getByRole("button", { name: t("editor.save") }));
  expect(input.getAttribute("aria-invalid")).toBe("true");
  expect(bodies(calls, "PUT /settings/metal-markup")).toEqual([]);
  fireEvent.change(input, { target: { value: "8" } });
  await user.click(form.getByRole("button", { name: t("editor.save") }));
  await waitFor(() => expect(bodies(calls, "PUT /settings/metal-markup")).toEqual([{ km_waste: "0.08" }]));
});

test("saves metal markup as an exact share independently from the load factor", async () => {
  const { calls, user } = renderTab("tariffs", {
    "GET /settings/metal-markup": { status: 200, body: { metal_markup: "0.0125" } },
    "PUT /settings/metal-markup": { status: 200, body: { metal_markup: "0.0675" } },
  });
  const factor = await screen.findByRole<HTMLInputElement>("textbox", { name: "Коэффициент загрузки по умолчанию" });
  fireEvent.change(factor, { target: { value: "1,25" } });
  const markup = await screen.findByRole<HTMLInputElement>("textbox", { name: "Наценка на металл, %" });
  expect(markup.value).toBe("1,25");
  fireEvent.change(markup, { target: { value: "6,75" } });
  const form = within(screen.getByRole("form", { name: "Наценка на металл, %" }));
  await user.click(form.getByRole("button", { name: t("editor.save") }));
  expect(await form.findByText(t("editor.saved"))).toBeTruthy();
  expect(bodies(calls, "PUT /settings/metal-markup")).toEqual([{ metal_markup: "0.0675" }]);
  expect(bodies(calls, "PUT /settings/load-factor")).toEqual([]);
  expect(factor.value).toBe("1,25");
});

test("flags a zero load factor and accepts a positive load factor", async () => {
  const { calls, user } = renderTab("tariffs", {
    "PUT /settings/load-factor": { status: 200, body: { load_factor: "1.1250" } },
  });
  const input = await screen.findByRole("textbox", { name: "Коэффициент загрузки по умолчанию" });
  const form = within(screen.getByRole("form", { name: "Коэффициент загрузки по умолчанию" }));
  fireEvent.change(input, { target: { value: "0" } });
  await user.click(form.getByRole("button", { name: t("editor.save") }));
  expect(input.getAttribute("aria-invalid")).toBe("true");
  expect(form.getByText("Введите число больше нуля.")).toBeTruthy();
  expect(bodies(calls, "PUT /settings/load-factor")).toEqual([]);
  fireEvent.change(input, { target: { value: "1,125" } });
  await user.click(form.getByRole("button", { name: t("editor.save") }));
  expect(await form.findByText(t("editor.saved"))).toBeTruthy();
  expect(bodies(calls, "PUT /settings/load-factor")).toEqual([{ load_factor: "1.125" }]);
  expect(bodies(calls, "PUT /settings/metal-markup")).toEqual([]);
});

test.each([
  ["Наценка на металл, %", "6,755", "Введите не больше двух знаков после запятой.", "PUT /settings/metal-markup"],
  ["Коэффициент загрузки по умолчанию", "1.23456", "Введите не больше четырёх знаков после запятой.", "PUT /settings/load-factor"],
])("rejects excess decimal places in %s without saving", async (label, value, message, path) => {
  const { calls, user } = renderTab("tariffs");
  const form = within(await screen.findByRole("form", { name: label }));
  const input = form.getByRole<HTMLInputElement>("textbox", { name: label });
  fireEvent.change(input, { target: { value } });
  await user.click(form.getByRole("button", { name: t("editor.save") }));
  expect(input.getAttribute("aria-invalid")).toBe("true");
  expect(form.getByText(message)).toBeTruthy();
  expect(input.value).toBe(value);
  expect(bodies(calls, path)).toEqual([]);
});

test("names each operation mode and shows the applicable dated rate and its history", async () => {
  const future = { ...baseRate, id: "future", valid_from: futureDay, hour_price: "800.00", default_minutes: "9.00" };
  const current = { ...baseRate, id: "current", valid_from: morning.on, hour_price: "3750.50", default_minutes: "4.25" };
  renderTab("quote-operations", {
    "GET /settings/operations": { status: 200, body: [{ ...byLoad, rates: [current, future, baseRate] }, byPiece] },
  });
  const table = within(await screen.findByRole("table", { name: "Операции предрасчёта" }));
  const loadRow = within(table.getByRole("row", { name: new RegExp(byLoad.name) }));
  const pieceRow = within(table.getByRole("row", { name: new RegExp(byPiece.name) }));
  expect(loadRow.getByText("По загрузкам")).toBeTruthy();
  expect(pieceRow.getByText("По штукам")).toBeTruthy();
  await waitFor(() => {
    const [, price, time] = loadRow.getAllByRole("cell");
    expect(price?.textContent).toMatch(/3\s750,50/);
    expect(time?.textContent).toBe("4,25");
  });
  const history = loadRow.getByText("История ставок").closest("details")!;
  expect(history.textContent).toMatch(/24.*2026[\s\S]*800,00[\s\S]*9,00[\s\S]*23.*2026[\s\S]*4,25/);
});

test("posts a new operation with its chosen mode", async () => {
  const { calls, user } = renderTab("quote-operations", {
    "POST /settings/operations": { status: 201, body: { ...byLoad, name: "Fixture operation" } },
  });
  const form = within(await screen.findByRole("form", { name: "Новая операция" }));
  await user.type(form.getByLabelText("Название операции"), "Fixture operation");
  await user.selectOptions(form.getByLabelText("Вид учёта"), "per_load");
  await user.click(form.getByRole("button", { name: "Добавить операцию" }));
  expect(await form.findByText(t("settings.added"))).toBeTruthy();
  expect(bodies(calls, "POST /settings/operations")).toEqual([{ name: "Fixture operation", mode: "per_load" }]);
});

test("keeps the operation list and form drafts during a failed refresh and retries the list", async () => {
  const added = { ...byLoad, id: "new-operation", name: "Fixture operation", rates: [] };
  let rows = operations;
  const { user } = renderTab("quote-operations", {
    "GET /settings/operations": () => ({ status: 200, body: rows }),
    "POST /settings/operations": () => {
      rows = [...operations, added];
      return { status: 201, body: added };
    },
  });
  await rateForm();
  const table = screen.getByRole("table", { name: "Операции предрасчёта" });
  const fetchFixture = globalThis.fetch;
  let finishRefresh!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => { finishRefresh = resolve; });
  const refresh = vi.fn(() => pending);
  vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => (
    String(input) === "/api/v1/settings/operations" && (init?.method ?? "GET") === "GET" &&
    refresh.mock.calls.length === 0 ? refresh() : fetchFixture(input, init)
  ));

  const operation = within(screen.getByRole("form", { name: "Новая операция" }));
  const name = operation.getByLabelText<HTMLInputElement>("Название операции");
  await user.type(name, added.name);
  await user.selectOptions(operation.getByLabelText("Вид учёта"), added.mode);
  await user.click(operation.getByRole("button", { name: "Добавить операцию" }));
  await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
  fireEvent.change(name, { target: { value: "Another operation draft" } });
  const tableDuringRefresh = screen.queryByRole("table", { name: "Операции предрасчёта" });
  const rateFormDuringRefresh = screen.queryByRole("form", { name: "Новая ставка" });

  await act(async () => {
    finishRefresh(new Response(JSON.stringify({ error: "unexpected_error" }), {
      status: 500,
      headers: { "Content-Type": "application/json" },
    }));
  });
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(t("errors.unexpected_error"))).toBeTruthy();
  const rateFormAfterError = screen.getByRole("form", { name: "Новая ставка" });
  expect(rateFormAfterError).toBe(rateFormDuringRefresh);
  expect(screen.getByRole("table", { name: "Операции предрасчёта" })).toBe(table);
  expect(tableDuringRefresh).toBe(table);
  expect(alert.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const ratesAfterError = within(rateFormAfterError);
  expect(ratesAfterError.getByLabelText<HTMLSelectElement>("Операция").value).toBe(byLoad.id);
  expect(ratesAfterError.getByLabelText<HTMLInputElement>("Действует с").value).toBe(morning.on);
  expect(ratesAfterError.getByLabelText<HTMLInputElement>("Цена часа, ₽").value).toBe("1250,50");
  expect(ratesAfterError.getByLabelText<HTMLInputElement>("Время по умолчанию, мин").value).toBe("7,25");
  expect(name.value).toBe("Another operation draft");

  await user.click(within(alert).getByRole("button", { name: t("block.retry") }));
  expect(await within(table).findByText(added.name)).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  const ratesAfterRetry = within(screen.getByRole("form", { name: "Новая ставка" }));
  expect(ratesAfterRetry.getByLabelText<HTMLInputElement>("Цена часа, ₽").value).toBe("1250,50");
  expect(name.value).toBe("Another operation draft");
});

test("a double click on a new rate makes one request and an API refusal keeps the fields", async () => {
  const { calls } = renderTab("quote-operations", {
    [ratePath]: { status: 409, body: { error: "duplicate_reference" } },
  });
  const form = await rateForm();
  const button = form.getByRole("button", { name: "Добавить ставку" });
  act(() => {
    fireEvent.click(button);
    fireEvent.click(button);
  });
  expect((await form.findByRole("alert")).textContent).toBe(t("errors.duplicate_reference"));
  expect(bodies(calls, ratePath)).toEqual([{ valid_from: morning.on, hour_price: "1250.50", default_minutes: "7.25" }]);
  expect(form.getByLabelText<HTMLInputElement>("Действует с").value).toBe(morning.on);
  expect(form.getByLabelText<HTMLInputElement>("Цена часа, ₽").value).toBe("1250,50");
  expect(form.getByLabelText<HTMLInputElement>("Время по умолчанию, мин").value).toBe("7,25");
});
