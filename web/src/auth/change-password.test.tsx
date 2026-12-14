import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { apiFetch, setUnauthorizedHandler } from "../api/client";
import { AppRoutes } from "../app/routes";
import { stubFetch, type StubReply } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import morning from "../test/fixtures/morning.json";
import { AuthProvider, type Role } from "./auth-context";
import { getToken, setToken } from "./session";

const CURRENT = "demo-current-password";
const NEXT = "demo-next-password";

function Where() {
  const location = useLocation();
  return <output data-testid="where">{location.pathname + location.search}</output>;
}

function renderAt(path = "/password") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
        <Where />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function setup(reply: StubReply = { status: 204 }, role: Role = "staff") {
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role } },
    "GET /reports/morning": { status: 200, body: morning },
    "PUT /auth/password": reply,
  });
  renderAt();
  return calls;
}

async function fill(next = NEXT, repeat = next, current = CURRENT) {
  fireEvent.change(await screen.findByLabelText("Текущий пароль"), { target: { value: current } });
  fireEvent.change(screen.getByLabelText("Новый пароль"), { target: { value: next } });
  fireEvent.change(screen.getByLabelText("Повтор"), { target: { value: repeat } });
}

function submit() {
  return userEvent.setup().click(screen.getByRole("button", { name: "Сменить пароль" }));
}

function expectFieldError(label: string, text: string) {
  const field = screen.getByLabelText(label);
  expect(field.getAttribute("aria-invalid")).toBe("true");
  const errorId = field.getAttribute("aria-describedby");
  expect(errorId).toBeTruthy();
  expect(document.getElementById(errorId ?? "")?.textContent).toContain(text);
}

function expectEmptyPasswords() {
  for (const label of ["Текущий пароль", "Новый пароль", "Повтор"]) {
    expect((screen.getByLabelText(label) as HTMLInputElement).value).toBe("");
  }
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

afterEach(() => {
  setUnauthorizedHandler(() => {});
  vi.unstubAllGlobals();
});

test.each<Role>(["staff", "owner", "technologist"])("%s can open /password inside the shell", async (role) => {
  const calls = setup({ status: 204 }, role);
  const current = await screen.findByLabelText("Текущий пароль");
  expect(screen.getByTestId("where").textContent).toBe("/password");
  expect(screen.getAllByRole("main")).toHaveLength(1);
  const header = screen.getByRole("banner");
  expect(within(header).getByRole("link", { name: "Сменить пароль" }).getAttribute("href")).toBe("/password");
  expect(within(header).getByRole("button", { name: "Выйти" })).toBeTruthy();
  expect(current.getAttribute("type")).toBe("password");
  expect(current.getAttribute("autocomplete")).toBe("current-password");
  for (const label of ["Новый пароль", "Повтор"]) {
    const field = screen.getByLabelText(label);
    expect(field.getAttribute("type")).toBe("password");
    expect(field.getAttribute("autocomplete")).toBe("new-password");
  }
  expect(calls.some(({ key }) => key.includes("/users"))).toBe(false);
});

test("master is refused /password without mounting the shell or sending office requests", async () => {
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role: "master" } },
    "GET /reports/morning": { status: 403, body: { error: "role_forbidden" } },
    "GET /money/profit": { status: 403, body: { error: "role_forbidden" } },
  });
  renderAt();

  expect(await screen.findByText("Кабина мастера — в приложении рабочего")).toBeTruthy();
  expect(screen.getByTestId("where").textContent).toBe("/password");
  expect(screen.getByRole("link", { name: "Открыть режим мастера" }).getAttribute("href")).toBe("/w/master");
  expect(screen.getByRole("button", { name: "Выйти" })).toBeTruthy();
  expect(screen.queryByRole("banner")).toBeNull();
  expect(screen.queryByRole("navigation")).toBeNull();
  expect(screen.queryByRole("link", { name: "Сменить пароль" })).toBeNull();
  expect(screen.queryByRole("form", { name: "Сменить пароль" })).toBeNull();
  for (const label of ["Текущий пароль", "Новый пароль", "Повтор"]) {
    expect(screen.queryByLabelText(label)).toBeNull();
  }
  expect(calls.map(({ key }) => key)).toEqual(["GET /auth/me"]);
  expect(getToken()).toBe("demo-token");
});

test("anonymous visitor returns to login with /password as next", async () => {
  const calls = stubFetch({});
  renderAt();
  await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/login?next=%2Fpassword"));
  expect(calls).toEqual([]);
});

test.each([11, 257])("new password of %i characters is refused locally", async (length) => {
  const calls = setup();
  await fill("n".repeat(length));
  await submit();
  expectFieldError("Новый пароль", "от 12 до 256");
  expect(calls.filter(({ key }) => key === "PUT /auth/password")).toEqual([]);
});

test("mismatching repetition is refused locally at Repeat", async () => {
  const calls = setup();
  await fill(NEXT, "another-demo-password");
  await submit();
  expectFieldError("Повтор", "Пароли не совпадают");
  expect(calls.filter(({ key }) => key === "PUT /auth/password")).toEqual([]);
});

test("current password is required before sending", async () => {
  const calls = setup();
  await fill(NEXT, NEXT, "");
  await submit();
  expectFieldError("Текущий пароль", "Заполните поле");
  expect(calls.filter(({ key }) => key === "PUT /auth/password")).toEqual([]);
});

test.each([12, 256])("%i characters sends exactly the two password properties and clears fields on 204", async (length) => {
  const calls = setup();
  const next = "n".repeat(length);
  await fill(next);
  await submit();
  expect(await screen.findByText("Пароль изменён")).toBeTruthy();
  const sent = calls.filter(({ key }) => key === "PUT /auth/password");
  expect(sent).toHaveLength(1);
  expect(JSON.parse(String(sent[0]?.init?.body))).toEqual({ current_password: CURRENT, new_password: next });
  expectEmptyPasswords();
  expect(getToken()).toBe("demo-token");
  expect(JSON.stringify(sessionStorage)).not.toContain(CURRENT);
  expect(JSON.stringify(sessionStorage)).not.toContain(next);
  expect(localStorage.length).toBe(0);
});

test("401 invalid_credentials is a current password error and preserves the session", async () => {
  setup({ status: 401, body: { error: "invalid_credentials" } });
  await fill();
  await submit();
  await waitFor(() => expectFieldError("Текущий пароль", "Неверный текущий пароль"));
  expect(screen.getByTestId("where").textContent).toBe("/password");
  expect(getToken()).toBe("demo-token");
  expectEmptyPasswords();
});

test.each([
  { code: "same_password", text: "Новый пароль должен отличаться от текущего" },
  { code: "invalid_password", text: "от 12 до 256" },
])("422 $code is attached to the new password", async ({ code, text }) => {
  setup({ status: 422, body: { error: code, detail: { min: 12, max: 256 } } });
  await fill();
  await submit();
  await waitFor(() => expectFieldError("Новый пароль", text));
  expectEmptyPasswords();
});

test("other server errors use a form alert without submitted passwords", async () => {
  setup({ status: 503, body: { error: "db_unavailable", detail: { current_password: CURRENT, new_password: NEXT } } });
  await fill();
  await submit();
  expect((await screen.findByRole("alert")).textContent).toContain("База данных недоступна");
  expect(document.body.textContent).not.toContain(CURRENT);
  expect(document.body.textContent).not.toContain(NEXT);
  expectEmptyPasswords();
});

test("passwords clear while the request is pending and duplicate submits do not send", async () => {
  const calls = setup();
  await fill();
  let finish!: (response: Response) => void;
  const fetchMock = vi.fn(() => new Promise<Response>((resolve) => { finish = resolve; }));
  vi.stubGlobal("fetch", fetchMock);
  await submit();
  expectEmptyPasswords();
  const button = screen.getByRole("button", { name: "Меняем пароль…" }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.submit(button.closest("form")!);
  expect(fetchMock).toHaveBeenCalledTimes(1);
  await act(async () => { finish(new Response(null, { status: 204 })); });
  expect(await screen.findByText("Пароль изменён")).toBeTruthy();
  expect(calls.filter(({ key }) => key === "PUT /auth/password")).toEqual([]);
});

test.each([
  { path: "/auth/password", method: "PUT", code: "invalid_credentials", clears: false },
  { path: "/auth/password", method: "PUT", code: "auth_required", clears: true },
  { path: "/orders", method: "GET", code: "invalid_credentials", clears: true },
  { path: "/auth/password", method: "POST", code: "invalid_credentials", clears: true },
])("client: $method $path 401 $code clears session: $clears", async ({ path, method, code, clears }) => {
  setToken("demo-token");
  const handler = vi.fn();
  setUnauthorizedHandler(handler);
  stubFetch({ [`${method} ${path}`]: { status: 401, body: { error: code } } });
  await expect(apiFetch(path, { method })).rejects.toMatchObject({ status: 401, code });
  expect(getToken()).toBe(clears ? null : "demo-token");
  expect(handler).toHaveBeenCalledTimes(clears ? 1 : 0);
});
