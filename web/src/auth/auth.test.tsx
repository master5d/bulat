import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { AppRoutes } from "../app/routes";
import { Block } from "../components/block";
import { t } from "../i18n/t";
import { useShopTimezone } from "../inquiries/shop-timezone";
import { stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import login from "../test/fixtures/login.json";
import { AuthProvider, useAuth } from "./auth-context";
import { setToken } from "./session";

function Where() {
  const location = useLocation();
  return <output data-testid="where">{location.pathname + location.search}</output>;
}

function renderAt(path: string, children = <AppRoutes />) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        {children}
        <Where />
      </AuthProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("master sees stub and logout", async () => {
  setToken("master-token");
  stubFetch({ "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master" } } });
  renderAt("/");
  expect(await screen.findByText(t("auth.master_stub"))).toBeTruthy();
  expect(screen.getByRole("button", { name: t("auth.logout") })).toBeTruthy();
  expect(screen.queryByRole("navigation")).toBeNull();
});

test("master stub links to master mode", async () => {
  setToken("master-token");
  stubFetch({ "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master" } } });
  renderAt("/");
  expect(await screen.findByText(t("auth.master_stub"))).toBeTruthy();
  const link = screen.getByRole("link", { name: t("auth.master_open") });
  expect(link).toBeTruthy();
  expect(link.getAttribute("href")).toBe("/w/master");
});

test("technologist enters the cockpit and sees inquiries after orders", async () => {
  setToken("technologist-token");
  stubFetch({ "GET /auth/me": { status: 200, body: { ...authMe, login: "tech1", role: "technologist" } } });
  renderAt("/orders");
  const nav = await screen.findByRole("navigation");
  const links = within(nav).getAllByRole("link");
  const orders = within(nav).getByRole("link", { name: t("nav.orders") });
  const inquiries = links[links.indexOf(orders) + 1];
  expect(inquiries?.textContent).toBe("Заявки");
  expect(inquiries?.getAttribute("href")).toBe("/inquiries");
  expect(within(nav).queryByRole("link", { name: t("nav.settings") })).toBeNull();
});

test("master is refused at the inquiries URL", async () => {
  setToken("master-token");
  const calls = stubFetch({ "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master" } } });
  renderAt("/inquiries");
  expect(await screen.findByText(t("auth.master_stub"))).toBeTruthy();
  expect(screen.queryByRole("navigation")).toBeNull();
  expect(calls.map((call) => call.key)).toEqual(["GET /auth/me"]);
});

test("401 returns to previous route after login", async () => {
  setToken("stale-token");
  let loggedIn = false;
  stubFetch({
    "GET /auth/me": () => (loggedIn ? { status: 200, body: authMe } : { status: 401, body: { error: "auth_required" } }),
    "POST /auth/login": () => {
      loggedIn = true;
      return { status: 200, body: login };
    },
  });
  renderAt("/money");
  await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/login?next=%2Fmoney"));
  const user = userEvent.setup();
  await user.type(screen.getByLabelText(t("auth.login_label")), "owner");
  await user.type(screen.getByLabelText(t("auth.password_label")), "demo-password-1");
  await user.click(screen.getByRole("button", { name: t("auth.submit") }));
  await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/money"));
  expect(await screen.findByRole("navigation")).toBeTruthy();
});

test("a 401 on an unrelated request clears the cached shop timezone", async () => {
  setToken("stale-token");
  let timezone = "Europe/Moscow";
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /shop": () => ({ status: 200, body: { timezone } }),
    "GET /money/profit": { status: 401, body: { error: "auth_required" } },
  });
  const auth = renderHook(() => useAuth(), { wrapper: AuthProvider });
  await waitFor(() => expect(auth.result.current.me).toEqual(authMe));
  const first = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(first.result.current.timezone).toBe("Europe/Moscow"));
  first.unmount();

  await act(async () => {
    await expect(apiFetch("/money/profit")).rejects.toMatchObject({ status: 401, code: "auth_required" });
  });
  expect(auth.result.current.hasToken).toBe(false);
  expect(auth.result.current.me).toBeNull();

  timezone = "Asia/Yekaterinburg";
  const next = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(next.result.current.timezone).toBe("Asia/Yekaterinburg"));
  expect(calls.map(({ key }) => key)).toEqual([
    "GET /auth/me", "GET /shop", "GET /money/profit", "GET /shop",
  ]);
});

test("403 shown as text by code", async () => {
  setToken("owner-token");
  stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /money/profit": { status: 403, body: { error: "role_forbidden" } },
  });
  function Probe() {
    const state = useApi<unknown>("/money/profit");
    return (
      <Block title={t("nav.money")} state={state} empty={() => false} emptyText={t("block.empty")}>
        {() => null}
      </Block>
    );
  }
  renderAt("/", <Probe />);
  expect(await screen.findByText(t("errors.role_forbidden"))).toBeTruthy();
  expect(screen.queryByText("role_forbidden")).toBeNull();
});
