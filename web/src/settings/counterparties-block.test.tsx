import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import { CounterpartiesBlock, telHref } from "./counterparties-block";

const WITH_CONTACTS = {
  id: "demo-cp-1", name: "Клиент Демо", tax_id: "0098765437",
  requisites: { address: "Демо-город, ул. Примерная, 1", contact_name: "Демо Контактов", phone: "+7 (000) 000-00-01", note: "После обеда" },
};
const BARE = { id: "demo-cp-2", name: "Клиент без ИНН Демо", tax_id: null, requisites: {} };
const PUT = `PUT /counterparties/${WITH_CONTACTS.id}/requisites`;

function setup(routes: StubRoutes = {}) {
  const calls = stubFetch({
    "GET /counterparties": { status: 200, body: [WITH_CONTACTS, BARE] },
    [PUT]: { status: 200, body: WITH_CONTACTS },
    ...routes,
  });
  render(<CounterpartiesBlock />);
  return { calls, user: userEvent.setup() };
}

afterEach(() => vi.unstubAllGlobals());

test("список показывает контакт, телефон ссылкой tel: и предупреждение без ИНН", async () => {
  setup();
  const region = await screen.findByRole("region", { name: "Контрагенты" });
  const first = within(region).getByRole("form", { name: WITH_CONTACTS.name }).parentElement!;
  expect(within(first).getByText("Контактное лицо: Демо Контактов")).toBeTruthy();
  const link = within(first).getByRole("link", { name: "+7 (000) 000-00-01" });
  expect(link.getAttribute("href")).toBe("tel:+70000000001");
  expect(within(first).getByText("ИНН: 0098765437")).toBeTruthy();

  const second = within(region).getByRole("form", { name: BARE.name }).parentElement!;
  const warning = within(second).getByText("ИНН не указан: документы выйдут без ИНН");
  expect(warning.parentElement?.querySelector("svg")).toBeTruthy();
  expect(within(second).queryByRole("link")).toBeNull();
  expect(within(second).queryByText(/Контактное лицо:/)).toBeNull();
});

test("форма шлёт только изменённые поля, обрезанные; пустое поле стирает (план 40, задача 4)", async () => {
  const { calls, user } = setup();
  const form = await screen.findByRole("form", { name: WITH_CONTACTS.name });
  expect((within(form).getByLabelText("Контактное лицо") as HTMLInputElement).value).toBe("Демо Контактов");
  await user.clear(within(form).getByLabelText("Телефон"));
  await user.type(within(form).getByLabelText("Телефон"), "  8 000 доб. 5  ");
  await user.clear(within(form).getByLabelText("Примечание"));
  await user.click(within(form).getByRole("button", { name: "Сохранить" }));
  await waitFor(() => expect(calls.filter((call) => call.key === PUT)).toHaveLength(1));
  // Адрес и контактное лицо не менялись — не уходят и не перетирают правку адреса из экрана КП.
  expect(JSON.parse(String(calls.find((call) => call.key === PUT)?.init?.body))).toEqual({
    phone: "8 000 доб. 5", note: "",
  });
  expect(await within(form).findByRole("status")).toBeTruthy();
});

test("слишком длинное примечание не уходит на сервер", async () => {
  const { calls, user } = setup();
  const form = await screen.findByRole("form", { name: WITH_CONTACTS.name });
  const note = within(form).getByLabelText("Примечание") as HTMLTextAreaElement;
  await user.clear(note);
  await user.click(note);
  await user.paste("я".repeat(2001));
  await user.click(within(form).getByRole("button", { name: "Сохранить" }));
  expect(note.getAttribute("aria-invalid")).toBe("true");
  expect(calls.filter((call) => call.key === PUT)).toHaveLength(0);
});

test("отказ сервера too_long ложится на поле", async () => {
  const { user } = setup({
    [PUT]: { status: 422, body: { error: "requisites_invalid", detail: { field: "phone", reason: "too_long" } } },
  });
  const form = await screen.findByRole("form", { name: WITH_CONTACTS.name });
  await user.type(within(form).getByLabelText("Телефон"), "2");
  await user.click(within(form).getByRole("button", { name: "Сохранить" }));
  await waitFor(() => expect(within(form).getByLabelText("Телефон").getAttribute("aria-invalid")).toBe("true"));
});

test("пустой список говорит словами", async () => {
  setup({ "GET /counterparties": { status: 200, body: [] } });
  expect(await screen.findByText("Контрагентов пока нет.")).toBeTruthy();
});

test("telHref оставляет цифры и ведущий плюс", () => {
  expect(telHref("+7 (000) 000-00-01")).toBe("tel:+70000000001");
  expect(telHref("8 000 доб. 5")).toBe("tel:8000");
  expect(telHref("звонить секретарю")).toBeNull();
});

test("без изменений запрос не уходит и форма говорит об этом", async () => {
  const { calls, user } = setup();
  const form = await screen.findByRole("form", { name: WITH_CONTACTS.name });
  await user.type(within(form).getByLabelText("Адрес"), " ");
  await user.click(within(form).getByRole("button", { name: "Сохранить" }));
  expect(await within(form).findByText("Изменений нет.")).toBeTruthy();
  expect(calls.filter((call) => call.key === PUT)).toHaveLength(0);
});

const TAX_PUT = `PUT /counterparties/${BARE.id}/tax-id`;

test("ИНН и КПП контрагента правятся отдельной формой", async () => {
  const { calls, user } = setup({ [TAX_PUT]: { status: 200, body: { ...BARE, tax_id: "0098765437" } } });
  const form = await screen.findByRole("form", { name: `ИНН и КПП: ${BARE.name}` });
  await user.type(within(form).getByLabelText("ИНН"), " 0098765437 ");
  await user.type(within(form).getByLabelText("КПП"), "001601001");
  await user.click(within(form).getByRole("button", { name: "Сохранить ИНН и КПП" }));
  await waitFor(() => expect(calls.filter((call) => call.key === TAX_PUT)).toHaveLength(1));
  expect(JSON.parse(String(calls.find((call) => call.key === TAX_PUT)?.init?.body)))
    .toEqual({ tax_id: "0098765437", tax_branch_code: "001601001" });
  await waitFor(() => expect(calls.filter((call) => call.key === "GET /counterparties")).toHaveLength(2));
});

test("неверный формат ИНН — ошибка у поля без запроса; отказ сервера — тоже у поля", async () => {
  const { calls, user } = setup({ [TAX_PUT]: { status: 422, body: { error: "invalid_tax_id" } } });
  const form = await screen.findByRole("form", { name: `ИНН и КПП: ${BARE.name}` });
  const taxId = within(form).getByLabelText("ИНН");
  await user.type(taxId, "123");
  await user.click(within(form).getByRole("button", { name: "Сохранить ИНН и КПП" }));
  expect(taxId.getAttribute("aria-invalid")).toBe("true");
  expect(calls.filter((call) => call.key === TAX_PUT)).toHaveLength(0);

  await user.clear(taxId);
  await user.type(taxId, "0098765430");
  await user.click(within(form).getByRole("button", { name: "Сохранить ИНН и КПП" }));
  await waitFor(() => expect(calls.filter((call) => call.key === TAX_PUT)).toHaveLength(1));
  await waitFor(() => expect(taxId.getAttribute("aria-invalid")).toBe("true"));
  const described = taxId.getAttribute("aria-describedby")?.split(" ") ?? [];
  expect(described.map((id) => document.getElementById(id)?.textContent)).toContain("Неверный ИНН.");
});
