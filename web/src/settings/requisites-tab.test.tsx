import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import { RequisitesTab } from "./requisites-tab";

const REQUISITES = {
  address: "Демо-город, улица Примерная, 1",
  bank_name: "Демо-банк",
  bank_account: "00000000000000000001",
  bik: "000000001",
  signer_name: "Примеров Пример Примерович",
  signer_title: "Директор",
};
const FIRST = { id: "demo-first", name: "Демо-металл", tax_id: "0012345678", archived_at: null, requisites: REQUISITES };
const SECOND = { id: "demo-second", name: "Демо-сталь", tax_id: "0087654321", archived_at: null, requisites: {} };
const ARCHIVED = { ...FIRST, id: "demo-archived", name: "Демо-архив", archived_at: "2026-01-01" };
const PUT = `PUT /legal-entities/${FIRST.id}/requisites`;

function setup(routes: StubRoutes = {}) {
  const calls = stubFetch({
    "GET /legal-entities": { status: 200, body: [FIRST, SECOND, ARCHIVED] },
    "GET /counterparties": { status: 200, body: [] },
    [PUT]: { status: 200, body: FIRST },
    ...routes,
  });
  render(<RequisitesTab />);
  return { calls, user: userEvent.setup() };
}

function sent(calls: StubCall[], key: string) {
  return calls.filter((call) => call.key === key);
}

function input(form: HTMLElement, field: keyof typeof REQUISITES) {
  return within(form).getByLabelText(t(`settings.requisites.${field}`)) as HTMLInputElement;
}

function save(form: HTMLElement) {
  return within(form).getByRole("button", { name: t("settings.requisites.save") });
}

function fieldError(control: HTMLInputElement, message: string) {
  expect(control.getAttribute("aria-invalid")).toBe("true");
  const described = control.getAttribute("aria-describedby")?.split(" ") ?? [];
  expect(described.map((id) => document.getElementById(id)?.textContent)).toContain(message);
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("each active entity has its name, tax ID and six prefilled fields", async () => {
  setup();
  const first = await screen.findByRole("form", { name: FIRST.name });
  const second = screen.getByRole("form", { name: SECOND.name });
  // Две формы реквизитов и две формы ИНН и КПП (план 40, задача 4).
  expect(screen.getAllByRole("form")).toHaveLength(4);
  expect(screen.getByText(FIRST.tax_id, { exact: false })).toBeTruthy();
  expect(screen.getByText(SECOND.tax_id, { exact: false })).toBeTruthy();
  expect(screen.queryByText(ARCHIVED.name)).toBeNull();
  expect(within(first).getAllByRole("textbox")).toHaveLength(6);
  for (const field of Object.keys(REQUISITES) as (keyof typeof REQUISITES)[]) {
    expect(input(first, field).value).toBe(REQUISITES[field]);
    expect(input(second, field).value).toBe("");
    expect(input(first, field).id).not.toBe(input(second, field).id);
  }
  expect(input(first, "bik").type).toBe("text");
  expect(input(first, "bank_account").type).toBe("text");
});

test.each([{ entities: [] }, { entities: [ARCHIVED] }])("no active entities shows an explanation without a form: %j", async ({ entities }) => {
  setup({ "GET /legal-entities": { status: 200, body: entities } });
  expect(await screen.findByText(t("settings.requisites.none"))).toBeTruthy();
  expect(t("settings.requisites.none")).toMatch(/^Юрлица цеха нет/);
  expect(screen.queryByRole("form")).toBeNull();
});

test("invalid BIK and account stay at their fields, focus the first error and never send", async () => {
  const { calls, user } = setup();
  const form = await screen.findByRole("form", { name: FIRST.name });
  fireEvent.change(input(form, "bik"), { target: { value: "00000000" } });
  fireEvent.change(input(form, "bank_account"), { target: { value: "0".repeat(19) } });
  await user.click(save(form));
  fieldError(input(form, "bik"), "БИК — 9 цифр.");
  fieldError(input(form, "bank_account"), "Счёт — 20 цифр.");
  expect(document.activeElement).toBe(input(form, "bank_account"));
  expect(sent(calls, PUT)).toHaveLength(0);
  expect(within(screen.getByRole("form", { name: SECOND.name })).queryByText("БИК — 9 цифр.")).toBeNull();
});

test.each([
  ["bik", "00000000x", "errors.invalid_bik"],
  ["bank_account", "0000000000000000000x", "errors.invalid_bank_account"],
  ["address", "а".repeat(256), "errors.too_long"],
  ["bank_name", "б".repeat(256), "errors.too_long"],
  ["signer_name", "в".repeat(256), "errors.too_long"],
  ["signer_title", "г".repeat(256), "errors.too_long"],
] as const)("validates %s before sending", async (field, value, errorKey) => {
  const { calls, user } = setup();
  const form = await screen.findByRole("form", { name: FIRST.name });
  fireEvent.change(input(form, field), { target: { value } });
  await user.click(save(form));
  fieldError(input(form, field), t(errorKey));
  expect(sent(calls, PUT)).toHaveLength(0);
});

test.each([
  [" 004525001 ", " 40702810900000000001 ", "004525001", "40702810900000000001"],
  ["   ", REQUISITES.bank_account, "", REQUISITES.bank_account],
  [REQUISITES.bik, "   ", REQUISITES.bik, ""],
] as const)("trims bank fields before validation and PUT: BIK %j, account %j", async (bik, account, expectedBik, expectedAccount) => {
  const { calls, user } = setup();
  const form = await screen.findByRole("form", { name: FIRST.name });
  const textValues = {
    address: ` ${REQUISITES.address} `,
    bank_name: ` ${REQUISITES.bank_name} `,
    signer_name: ` ${REQUISITES.signer_name} `,
    signer_title: ` ${REQUISITES.signer_title} `,
  };
  for (const field of ["address", "bank_name", "signer_name", "signer_title"] as const) {
    fireEvent.change(input(form, field), { target: { value: textValues[field] } });
  }
  fireEvent.change(input(form, "bik"), { target: { value: bik } });
  fireEvent.change(input(form, "bank_account"), { target: { value: account } });
  await user.click(save(form));
  expect(await within(form).findByText(t("editor.saved"))).toBeTruthy();
  expect(sent(calls, PUT)).toHaveLength(1);
  expect(JSON.parse(String(sent(calls, PUT)[0]?.init?.body))).toEqual({
    ...textValues, bik: expectedBik, bank_account: expectedAccount,
  });
});

test("requisites error describes editable fields without tax IDs", () => {
  const message = t("errors.requisites_invalid");
  expect(message).toBe("Реквизиты заполнены неверно. Проверьте значения полей.");
  expect(message).not.toMatch(/ИНН|КПП/);
});

test("save sends exactly six strings, preserves leading zeroes, says saved and reads again", async () => {
  const { calls, user } = setup();
  const form = await screen.findByRole("form", { name: FIRST.name });
  fireEvent.change(input(form, "address"), { target: { value: "Новый демо-адрес" } });
  await user.click(save(form));
  expect(await within(form).findByText(t("editor.saved"))).toBeTruthy();
  expect(sent(calls, PUT)).toHaveLength(1);
  expect(JSON.parse(String(sent(calls, PUT)[0]?.init?.body))).toEqual({ ...REQUISITES, address: "Новый демо-адрес" });
  await waitFor(() => expect(sent(calls, "GET /legal-entities")).toHaveLength(2));
  expect(within(screen.getByRole("form", { name: SECOND.name })).queryByText(t("editor.saved"))).toBeNull();
});

test("clearing a field sends an empty string and all the other fields", async () => {
  const { calls, user } = setup();
  const form = await screen.findByRole("form", { name: FIRST.name });
  await user.clear(input(form, "address"));
  await user.click(save(form));
  expect(await within(form).findByText(t("editor.saved"))).toBeTruthy();
  expect(JSON.parse(String(sent(calls, PUT)[0]?.init?.body))).toEqual({ ...REQUISITES, address: "" });
});

test("empty requisites and text fields of exactly 255 characters can be saved", async () => {
  const key = `PUT /legal-entities/${SECOND.id}/requisites`;
  const { calls, user } = setup({ [key]: { status: 200, body: SECOND } });
  const form = await screen.findByRole("form", { name: SECOND.name });
  for (const field of ["address", "bank_name", "signer_name", "signer_title"] as const) {
    fireEvent.change(input(form, field), { target: { value: "я".repeat(255) } });
  }
  await user.click(save(form));
  expect(await within(form).findByText(t("editor.saved"))).toBeTruthy();
  expect(JSON.parse(String(sent(calls, key)[0]?.init?.body))).toEqual({
    address: "я".repeat(255), bank_name: "я".repeat(255), signer_name: "я".repeat(255), signer_title: "я".repeat(255),
    bank_account: "", bik: "",
  });
});

test.each([
  ["bik", "invalid_bik", "БИК — 9 цифр."],
  ["bank_account", "invalid_bank_account", "Счёт — 20 цифр."],
  ["address", "too_long", "Значение не должно быть длиннее 255 символов."],
  ["signer_name", "invalid", t("field.invalid")],
] as const)("server 422 places %s / %s at the field", async (field, reason, message) => {
  setup({ [PUT]: { status: 422, body: { error: "requisites_invalid", detail: { field, reason } } } });
  const form = await screen.findByRole("form", { name: FIRST.name });
  fireEvent.click(save(form));
  await waitFor(() => fieldError(input(form, field), message));
  expect(document.activeElement).toBe(input(form, field));
  expect(within(form).queryByRole("alert")).toBeNull();
  expect(input(form, "bank_name").value).toBe(REQUISITES.bank_name);
  expect(within(screen.getByRole("form", { name: SECOND.name })).queryByText(message)).toBeNull();
});

test("422 without a field stays above the controls and preserves input", async () => {
  setup({ [PUT]: { status: 422, body: { error: "requisites_invalid", detail: { reason: "invalid" } } } });
  const form = await screen.findByRole("form", { name: FIRST.name });
  fireEvent.change(input(form, "address"), { target: { value: "Введённый адрес" } });
  fireEvent.click(save(form));
  const error = await within(form).findByRole("alert");
  expect(error.textContent).toContain(t("errors.requisites_invalid"));
  expect(error.compareDocumentPosition(input(form, "address")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(input(form, "address").value).toBe("Введённый адрес");
  expect(within(form).queryAllByRole("textbox").every((control) => !control.hasAttribute("aria-invalid"))).toBe(true);
});

test("two clicks while saving send one PUT and keep the button disabled", async () => {
  const { calls } = setup();
  const form = await screen.findByRole("form", { name: FIRST.name });
  const originalFetch = vi.mocked(globalThis.fetch).getMockImplementation();
  if (originalFetch === undefined) throw new Error("fetch stub missing");
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const response = originalFetch(url, init);
    if (init?.method === "PUT") await pending;
    return response;
  }));
  const button = save(form);
  fireEvent.click(button);
  fireEvent.click(button);
  // Also protect submission paths that bypass the disabled button.
  fireEvent.submit(form);
  expect(sent(calls, PUT)).toHaveLength(1);
  expect((button as HTMLButtonElement).disabled).toBe(true);
  await act(async () => release());
  expect(await within(form).findByText(t("editor.saved"))).toBeTruthy();
  expect(sent(calls, PUT)).toHaveLength(1);
});

test("saving the first entity preserves the second draft during and after list reload", async () => {
  let reads = 0;
  const { calls, user } = setup({
    "GET /legal-entities": () => ({ status: 200, body: reads++ === 0 ? [FIRST, SECOND] : [{ ...FIRST, requisites: { ...REQUISITES, address: "Адрес с сервера" } }, SECOND] }),
  });
  const first = await screen.findByRole("form", { name: FIRST.name });
  const second = screen.getByRole("form", { name: SECOND.name });
  await user.type(input(second, "address"), "Черновик второго");
  await user.click(save(first));
  expect(await within(first).findByText(t("editor.saved"))).toBeTruthy();
  await waitFor(() => expect(input(screen.getByRole("form", { name: FIRST.name }), "address").value).toBe("Адрес с сервера"));
  expect(sent(calls, "GET /legal-entities")).toHaveLength(2);
  expect(input(screen.getByRole("form", { name: SECOND.name }), "address").value).toBe("Черновик второго");
  expect(within(second).queryByText(t("editor.saved"))).toBeNull();
  await user.type(input(first, "address"), "!");
  expect(within(first).queryByText(t("editor.saved"))).toBeNull();
});

test("юрлицо без ИНН: форма показывает предупреждение со значком и сохраняется (план 40)", async () => {
  const NO_TAX = { ...SECOND, id: "demo-no-tax", name: "Демо без ИНН", tax_id: null };
  const { calls, user } = setup({
    "GET /legal-entities": { status: 200, body: [NO_TAX] },
    [`PUT /legal-entities/${NO_TAX.id}/requisites`]: { status: 200, body: NO_TAX },
  });
  const form = await screen.findByRole("form", { name: NO_TAX.name });
  const warning = within(form).getByText("ИНН не указан: документы выйдут без ИНН");
  expect(warning.parentElement?.querySelector("svg")).toBeTruthy();
  expect(within(form).queryByText(/null/)).toBeNull();
  await user.type(input(form, "address"), "Демо-город");
  await user.click(save(form));
  await waitFor(() => expect(sent(calls, `PUT /legal-entities/${NO_TAX.id}/requisites`)).toHaveLength(1));
});

test("юрлицо с ИНН: предупреждения нет", async () => {
  setup();
  const form = await screen.findByRole("form", { name: FIRST.name });
  expect(within(form).getByText(`ИНН: ${FIRST.tax_id}`)).toBeTruthy();
  expect(within(form).queryByText("ИНН не указан: документы выйдут без ИНН")).toBeNull();
});

test("вкладка реквизитов показывает и блок контрагентов (план 40, задача 3)", async () => {
  setup({ "GET /counterparties": { status: 200, body: [{ id: "demo-cp", name: "Клиент Демо", tax_id: null, requisites: { phone: "+7 000" } }] } });
  const region = await screen.findByRole("region", { name: "Контрагенты" });
  expect(within(region).getByRole("link", { name: "+7 000" }).getAttribute("href")).toBe("tel:+7000");
  expect(screen.getByRole("form", { name: FIRST.name })).toBeTruthy();
});

test("ИНН и КПП юрлица правятся формой рядом с реквизитами (план 40, задача 4)", async () => {
  const key = `PUT /legal-entities/${FIRST.id}/tax-id`;
  const { calls, user } = setup({ [key]: { status: 422, body: { error: "invalid_tax_branch_code" } } });
  const form = await screen.findByRole("form", { name: `ИНН и КПП: ${FIRST.name}` });
  expect((within(form).getByLabelText("ИНН") as HTMLInputElement).value).toBe(FIRST.tax_id);
  await user.click(within(form).getByRole("button", { name: "Сохранить ИНН и КПП" }));
  await waitFor(() => expect(sent(calls, key)).toHaveLength(1));
  expect(JSON.parse(String(sent(calls, key)[0]?.init?.body))).toEqual({ tax_id: FIRST.tax_id, tax_branch_code: "" });
  await waitFor(() => expect(within(form).getByLabelText("КПП").getAttribute("aria-invalid")).toBe("true"));
});
