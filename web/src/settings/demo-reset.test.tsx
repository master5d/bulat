import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { DemoModeProvider } from "../app/demo-mode";
import { AuthProvider } from "../auth/auth-context";
import { getToken, setToken } from "../auth/session";
import { t } from "../i18n/t";
import { stubFetch, type StubRoutes } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import { DemoReset } from "./demo-reset";

const TOKEN = "test-owner-token";
const RESET = "POST /demo/reset";

function TestPage() {
  const location = useLocation();
  return <output>{location.pathname + location.search}</output>;
}

function renderReset(status = 202, role = authMe.role, routes: StubRoutes = {}) {
  setToken(TOKEN);
  const calls = stubFetch({
    "GET /health": { status: 200, body: { status: "ok", version: "test", demo: true } },
    "GET /auth/me": { status: 200, body: { ...authMe, role } },
    "POST /auth/logout": { status: 204 },
    [RESET]: { status, ...(status === 202 ? { text: "" } : { body: { error: "test_error" } }) },
    ...routes,
  });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/settings"]}>
      <AuthProvider>
        <DemoModeProvider>
          <Routes>
            <Route path="/settings" element={<DemoReset />} />
            <Route path="/login" element={<TestPage />} />
          </Routes>
        </DemoModeProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
  return { user, calls };
}

async function openConfirmation(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Сбросить демо" }));
  return within(screen.getByRole("dialog", { name: "Сбросить демо" }));
}

afterEach(() => {
  sessionStorage.clear();
  localStorage.removeItem("bulat.demo");
  vi.unstubAllGlobals();
});

test("staff does not see the reset button when the component is rendered in demo mode", async () => {
  const { calls } = renderReset(202, "staff");
  await act(async () => {});
  expect(calls.map(({ key }) => key)).toEqual(expect.arrayContaining(["GET /health", "GET /auth/me"]));
  expect(document.documentElement.dataset.theme).toBe("demo");
  expect(screen.queryByRole("button", { name: t("demo.reset") })).toBeNull();
});

test("cancel closes the confirmation without sending a reset", async () => {
  const { user, calls } = renderReset();
  const dialog = await openConfirmation(user);
  expect(dialog.getByText(t("demo.reset_confirm"))).toBeTruthy();
  await user.click(dialog.getByRole("button", { name: "Отмена" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(calls.filter(({ key }) => key.startsWith("POST "))).toEqual([]);
  expect(getToken()).toBe(TOKEN);
});

test("confirm posts an authenticated reset and logs out after an empty 202", async () => {
  const { user, calls } = renderReset();
  const dialog = await openConfirmation(user);
  expect(calls.some(({ key }) => key === RESET)).toBe(false);
  await user.click(dialog.getByRole("button", { name: "Сбросить демо" }));
  expect(await screen.findByText("/login")).toBeTruthy();
  expect(getToken()).toBeNull();
  const posts = calls.filter(({ key }) => key.startsWith("POST "));
  expect(posts.map(({ key }) => key)).toEqual([RESET, "POST /auth/logout"]);
  expect(new Headers(posts[0]?.init?.headers).get("Authorization")).toBe(`Bearer ${TOKEN}`);
});

test.each([409, 500, 401])("reset error %s leaves the session and shows the error", async (status) => {
  const { user, calls } = renderReset(status);
  const dialog = await openConfirmation(user);
  await user.click(dialog.getByRole("button", { name: "Сбросить демо" }));
  await waitFor(() => expect(dialog.getByRole("alert").textContent).toBe(t("demo.reset_failed")));
  expect(screen.queryByText("/login")).toBeNull();
  expect(getToken()).toBe(TOKEN);
  expect(calls.filter(({ key }) => key.startsWith("POST ")).map(({ key }) => key)).toEqual([RESET]);
  expect(calls.filter(({ key }) => key === "GET /auth/me")).toHaveLength(1);
});

test.each([401, 200])("lost reset response checks the original session (GET returns %i)", async (status) => {
  let resetSent = false;
  const { user, calls } = renderReset(202, authMe.role, {
    [RESET]: () => {
      resetSent = true;
      throw new TypeError("response lost");
    },
    "GET /auth/me": () => ({ status: resetSent ? status : 200, body: authMe }),
  });
  const dialog = await openConfirmation(user);
  await user.click(dialog.getByRole("button", { name: t("demo.reset") }));
  const afterReset = calls.slice(calls.findIndex(({ key }) => key === RESET) + 1);
  expect(afterReset[0]?.key).toBe("GET /auth/me");
  expect(new Headers(afterReset[0]?.init?.headers).get("Authorization")).toBe(`Bearer ${TOKEN}`);
  if (status === 401) {
    expect(await screen.findByText("/login")).toBeTruthy();
    expect(getToken()).toBeNull();
  } else {
    expect((await dialog.findByRole("alert")).textContent).toBe(t("demo.reset_failed"));
    expect((dialog.getByRole("button", { name: t("demo.reset") }) as HTMLButtonElement).disabled).toBe(false);
    expect(getToken()).toBe(TOKEN);
  }
});

test("lost reset and session responses leave the result unknown and allow retry", async () => {
  let resetSent = false;
  const { user, calls } = renderReset(202, authMe.role, {
    [RESET]: () => {
      resetSent = true;
      throw new TypeError("response lost");
    },
    "GET /auth/me": () => {
      if (resetSent) throw new TypeError("offline");
      return { status: 200, body: authMe };
    },
  });
  const dialog = await openConfirmation(user);
  await user.click(dialog.getByRole("button", { name: t("demo.reset") }));
  expect((await dialog.findByRole("alert")).textContent).toBe(
    "Нет связи: неизвестно, прошёл ли сброс. Обновите страницу, когда связь вернётся",
  );
  expect(calls.slice(calls.findIndex(({ key }) => key === RESET)).map(({ key }) => key))
    .toEqual([RESET, "GET /auth/me"]);
  expect(getToken()).toBe(TOKEN);
  expect(screen.queryByText("/login")).toBeNull();
  expect((dialog.getByRole("button", { name: t("demo.reset") }) as HTMLButtonElement).disabled).toBe(false);
});
