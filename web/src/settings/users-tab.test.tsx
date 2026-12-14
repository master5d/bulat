import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import { UsersTab } from "./users-tab";

const OWNER = { id: 1, login: authMe.login, display_name: "Демо-владелец", role: "owner", active: true, locked: false, created_at: "2026-01-01T00:00:00Z" };
const STAFF = { ...OWNER, id: 2, login: "demo.staff", display_name: "Демо-сотрудник", role: "staff" };
const LOCKED = { ...OWNER, id: 3, login: "demo.locked", display_name: "Демо-технолог", role: "technologist", locked: true };
const DISABLED = { ...OWNER, id: 4, login: "demo.disabled", display_name: "Демо-мастер", role: "master", active: false, locked: true };
const PASSWORD = "demo-password-123";

function setup(routes: StubRoutes = {}) {
  sessionStorage.clear();
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /users": { status: 200, body: [OWNER, STAFF, LOCKED, DISABLED] },
    "POST /users": { status: 201, body: STAFF },
    [`PUT /users/${STAFF.login}/password`]: { status: 204 },
    [`POST /users/${STAFF.login}/deactivate`]: { status: 204 },
    [`POST /users/${LOCKED.login}/unlock`]: { status: 204 },
    ...routes,
  });
  render(<AuthProvider><UsersTab /></AuthProvider>);
  return { calls, user: userEvent.setup() };
}

function sent(calls: StubCall[], key: string) {
  return calls.filter((call) => call.key === key);
}

async function row(login: string) {
  return (await screen.findByText(login)).closest("tr") as HTMLElement;
}

function control(form: HTMLElement, label: string) {
  return within(form).getByLabelText(label) as HTMLInputElement;
}

function fieldError(input: HTMLInputElement, message: string) {
  expect(input.getAttribute("aria-invalid")).toBe("true");
  const ids = input.getAttribute("aria-describedby")?.split(" ") ?? [];
  expect(ids.map((id) => document.getElementById(id)?.textContent)).toContain(message);
}

async function fillNew() {
  const form = await screen.findByRole("form", { name: "Добавить пользователя" });
  fireEvent.change(control(form, "Логин"), { target: { value: "demo.new" } });
  fireEvent.change(control(form, "Имя"), { target: { value: "Демо-новый" } });
  fireEvent.change(control(form, "Пароль"), { target: { value: PASSWORD } });
  return form;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

test("table sorts logins and shows names, roles, status and only permitted actions", async () => {
  setup();
  const staff = await row(STAFF.login);
  expect(within(staff).getByText(STAFF.display_name)).toBeTruthy();
  expect(within(staff).getByText("Сотрудник")).toBeTruthy();
  expect(within(staff).getByText("активен")).toBeTruthy();
  expect(within(staff).getByRole("button", { name: "Сменить пароль" })).toBeTruthy();
  expect(within(staff).getByRole("button", { name: "Отключить" })).toBeTruthy();
  expect(within(staff).queryByRole("button", { name: "Снять замок" })).toBeNull();
  const locked = await row(LOCKED.login);
  expect(within(locked).getByText("Технолог")).toBeTruthy();
  expect(within(locked).getByText("заблокирован")).toBeTruthy();
  expect(within(locked).getAllByRole("button")).toHaveLength(3);
  expect(within(locked).getByRole("button", { name: "Снять замок" })).toBeTruthy();
  const disabled = await row(DISABLED.login);
  expect(within(disabled).getByText("Мастер")).toBeTruthy();
  expect(within(disabled).getByText("отключён")).toBeTruthy();
  expect(within(disabled).queryAllByRole("button")).toEqual([]);
  const owner = await row(OWNER.login);
  expect(within(owner).getByText("Владелец")).toBeTruthy();
  expect(within(owner).queryByRole("button", { name: "Отключить" })).toBeNull();
  expect(within(owner).getByRole("button", { name: "Сменить пароль" })).toBeTruthy();
  const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
  expect(rows.map((item) => within(item).getAllByRole("cell")[0]?.textContent)).toEqual(
    [OWNER, STAFF, LOCKED, DISABLED].map((item) => item.login).sort(),
  );
});

test.each(["owner", "staff", "technologist"])("creates %s with exactly four fields, reloads and clears the form", async (role) => {
  let created = false;
  const { calls, user } = setup({
    "GET /users": () => ({ status: 200, body: created ? [OWNER, { ...STAFF, login: "demo.new" }] : [OWNER] }),
    "POST /users": () => { created = true; return { status: 201, body: STAFF }; },
  });
  const form = await fillNew();
  const select = within(form).getByRole("combobox");
  expect(within(select).getAllByRole("option").map((option) => (option as HTMLOptionElement).value)).toEqual(["owner", "staff", "technologist"]);
  await user.selectOptions(select, role);
  expect(control(form, "Пароль").type).toBe("password");
  await user.click(within(form).getByRole("button", { name: "Добавить пользователя" }));
  await screen.findByText("demo.new");
  expect(sent(calls, "POST /users").map((call) => JSON.parse(String(call.init?.body)))).toEqual([
    { login: "demo.new", display_name: "Демо-новый", role, password: PASSWORD },
  ]);
  expect(sent(calls, "GET /users")).toHaveLength(2);
  for (const label of ["Логин", "Имя", "Пароль"]) expect(control(form, label).value).toBe("");
  expect(JSON.stringify(sessionStorage)).not.toContain(PASSWORD);
  expect(JSON.stringify(localStorage)).not.toContain(PASSWORD);
});

test.each([
  [422, "invalid_password", "Пароль", "Пароль — 12–256 знаков."],
  [409, "login_taken", "Логин", "Такой логин уже занят."],
  [422, "invalid_login", "Логин", "Неверный логин."],
])("creation refusal %s %s is at its field and clears the password", async (status, error, label, message) => {
  const { calls, user } = setup({ "POST /users": { status, body: { error, detail: { min: 12, max: 256 } } } });
  const form = await fillNew();
  await user.click(within(form).getByRole("button", { name: "Добавить пользователя" }));
  await waitFor(() => fieldError(control(form, label), message));
  expect(control(form, "Пароль").value).toBe("");
  expect(sent(calls, "POST /users")).toHaveLength(1);
  expect(sent(calls, "GET /users")).toHaveLength(1);
  expect(screen.queryByText(PASSWORD)).toBeNull();
});

test("unknown creation failure stays above the form", async () => {
  const { user } = setup({ "POST /users": { status: 500, body: { error: "unexpected_error" } } });
  const form = await fillNew();
  await user.click(within(form).getByRole("button", { name: "Добавить пользователя" }));
  expect(await within(form).findByRole("alert")).toBeTruthy();
  expect(control(form, "Пароль").value).toBe("");
});

test("password dialog submits only password, refreshes and forgets it on reopening", async () => {
  const { calls, user } = setup();
  await user.click(within(await row(STAFF.login)).getByRole("button", { name: "Сменить пароль" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText(STAFF.login)).toBeTruthy();
  const password = control(dialog, "Пароль");
  expect(password.type).toBe("password");
  await user.type(password, PASSWORD);
  await user.click(within(dialog).getByRole("button", { name: "Сменить пароль" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(calls, `PUT /users/${STAFF.login}/password`).map((call) => JSON.parse(String(call.init?.body)))).toEqual([{ password: PASSWORD }]);
  await waitFor(() => expect(sent(calls, "GET /users")).toHaveLength(2));
  await user.click(within(await row(STAFF.login)).getByRole("button", { name: "Сменить пароль" }));
  expect(control(screen.getByRole("dialog"), "Пароль").value).toBe("");
});

test("password refusal stays at the field with no retained password", async () => {
  const { user } = setup({ [`PUT /users/${STAFF.login}/password`]: { status: 422, body: { error: "invalid_password", detail: { min: 12, max: 256 } } } });
  await user.click(within(await row(STAFF.login)).getByRole("button", { name: "Сменить пароль" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.change(control(dialog, "Пароль"), { target: { value: PASSWORD } });
  await user.click(within(dialog).getByRole("button", { name: "Сменить пароль" }));
  await waitFor(() => fieldError(control(dialog, "Пароль"), "Пароль — 12–256 знаков."));
  expect(control(dialog, "Пароль").value).toBe("");
});

test.each(["last_owner", "self_deactivate"])("deactivation waits for confirmation and keeps %s in the dialog", async (error) => {
  const { calls, user } = setup({ [`POST /users/${STAFF.login}/deactivate`]: { status: 409, body: { error } } });
  await user.click(within(await row(STAFF.login)).getByRole("button", { name: "Отключить" }));
  const dialog = screen.getByRole("dialog");
  expect(sent(calls, `POST /users/${STAFF.login}/deactivate`)).toHaveLength(0);
  await user.click(within(dialog).getByRole("button", { name: "Отключить" }));
  const alert = await within(dialog).findByRole("alert");
  expect(alert.textContent).toContain(error === "last_owner" ? "Нельзя отключить последнего активного владельца." : "Нельзя отключить свою учётную запись.");
  expect(screen.getByRole("dialog")).toBe(dialog);
  expect(sent(calls, `POST /users/${STAFF.login}/deactivate`)).toHaveLength(1);
});

test("deactivation cancel sends nothing, confirmation refreshes the disabled row", async () => {
  let disabled = false;
  const { calls, user } = setup({
    "GET /users": () => ({ status: 200, body: [OWNER, { ...STAFF, active: !disabled }] }),
    [`POST /users/${STAFF.login}/deactivate`]: () => { disabled = true; return { status: 204 }; },
  });
  await user.click(within(await row(STAFF.login)).getByRole("button", { name: "Отключить" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Отмена" }));
  expect(sent(calls, `POST /users/${STAFF.login}/deactivate`)).toHaveLength(0);
  await user.click(within(await row(STAFF.login)).getByRole("button", { name: "Отключить" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Отключить" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(within(await row(STAFF.login)).getByText("отключён")).toBeTruthy();
  expect(within(await row(STAFF.login)).queryAllByRole("button")).toEqual([]);
  expect(sent(calls, "GET /users")).toHaveLength(2);
});

test("unlock refreshes status and removes its action", async () => {
  let locked = true;
  const { calls, user } = setup({
    "GET /users": () => ({ status: 200, body: [OWNER, { ...LOCKED, locked }] }),
    [`POST /users/${LOCKED.login}/unlock`]: () => { locked = false; return { status: 204 }; },
  });
  await user.click(within(await row(LOCKED.login)).getByRole("button", { name: "Снять замок" }));
  await waitFor(() => expect(within(screen.getByText(LOCKED.login).closest("tr") as HTMLElement).queryByRole("button", { name: "Снять замок" })).toBeNull());
  expect(within(await row(LOCKED.login)).getByText("активен")).toBeTruthy();
  expect(sent(calls, `POST /users/${LOCKED.login}/unlock`)).toHaveLength(1);
  expect(sent(calls, "GET /users")).toHaveLength(2);
});

test("pending creation clears password immediately and rejects duplicate submits", async () => {
  const { calls } = setup();
  const form = await fillNew();
  const originalFetch = globalThis.fetch;
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const response = originalFetch(url, init);
    if (init?.method === "POST") await pending;
    return response;
  }));
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(sent(calls, "POST /users")).toHaveLength(1);
  expect(control(form, "Пароль").value).toBe("");
  await act(async () => release());
  await waitFor(() => expect(sent(calls, "GET /users")).toHaveLength(2));
});
