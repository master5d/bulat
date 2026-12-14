import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import { STEP_KEYS, setupReply } from "../test/setup-reply";
import { SetupChecklist } from "./setup-checklist";

function renderChecklist(routes: StubRoutes) {
  setToken("owner-token");
  const calls = stubFetch({ "GET /auth/me": { status: 200, body: authMe }, ...routes });
  render(
    <MemoryRouter>
      <AuthProvider>
        <SetupChecklist />
      </AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

const region = () => screen.findByRole("region", { name: t("setup.title") });

beforeEach(() => sessionStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("empty shop: 0 of 7, every step with its reason and a button to its tab", async () => {
  renderChecklist({ "GET /setup": { status: 200, body: setupReply([]) } });
  const block = await region();
  expect(within(block).getByText(t("setup.progress", { done: 0, total: 7 }))).toBeTruthy();
  const items = within(within(block).getByRole("list")).getAllByRole("listitem");
  expect(items).toHaveLength(7);
  const tabs = ["shop", "requisites", "sections", "workers", "tariffs", "coefficients", "users"];
  STEP_KEYS.forEach((key, index) => {
    const item = items[index] as HTMLElement;
    expect(within(item).getByText(t(`setup.step.${key}`))).toBeTruthy();
    expect(within(item).getByText(t(`setup.why.${key}`))).toBeTruthy();
    expect(within(item).getByText(t("setup.status.todo"))).toBeTruthy();
    const link = within(item).getByRole("link", { name: `${t("setup.open")}: ${t(`setup.step.${key}`)}` });
    expect(link.getAttribute("href")).toBe(`/settings?tab=${tabs[index]}`);
  });
});

test("pricing leads to the first missing tab by the readiness order, not the answer order", async () => {
  renderChecklist({
    "GET /setup": { status: 200, body: setupReply([], { pricing: { missing: ["material_rules_empty", "operations_empty"] } }) },
  });
  const block = await region();
  const link = within(block).getByRole("link", { name: `${t("setup.open")}: ${t("setup.step.pricing")}` });
  expect(link.getAttribute("href")).toBe("/settings?tab=quote-operations");
});

test("pricing with only the rules missing leads to materials", async () => {
  renderChecklist({
    "GET /setup": { status: 200, body: setupReply([], { pricing: { missing: ["material_rules_empty"] } }) },
  });
  const block = await region();
  const link = within(block).getByRole("link", { name: `${t("setup.open")}: ${t("setup.step.pricing")}` });
  expect(link.getAttribute("href")).toBe("/settings?tab=materials");
});

test("pricing with an unknown code falls back to the settings page", async () => {
  renderChecklist({ "GET /setup": { status: 200, body: setupReply([], { pricing: { missing: ["something_new"] } }) } });
  const block = await region();
  const link = within(block).getByRole("link", { name: `${t("setup.open")}: ${t("setup.step.pricing")}` });
  expect(link.getAttribute("href")).toBe("/settings");
});

test("3 of 7: done steps say so in words, without a reason and a button; counts are shown", async () => {
  renderChecklist({
    "GET /setup": { status: 200, body: setupReply(["shop", "sections", "workers"], { sections: { count: 4 }, workers: { count: 12 } }) },
  });
  const block = await region();
  expect(within(block).getByText(t("setup.progress", { done: 3, total: 7 }))).toBeTruthy();
  const items = within(block).getAllByRole("listitem");
  const sections = items[2] as HTMLElement;
  expect(within(sections).getByText(t("setup.status.done"))).toBeTruthy();
  expect(within(sections).getByText(t("setup.count", { count: 4 }))).toBeTruthy();
  expect(within(sections).queryByText(t("setup.why.sections"))).toBeNull();
  expect(within(sections).queryByRole("link")).toBeNull();
  expect(within(items[3] as HTMLElement).getByText(t("setup.count", { count: 12 }))).toBeTruthy();
  expect(within(block).getAllByRole("link")).toHaveLength(4);
});

test("everything done: the block is not drawn, nor before the answer", async () => {
  const calls = renderChecklist({ "GET /setup": { status: 200, body: setupReply([...STEP_KEYS]) } });
  expect(screen.queryByText(t("setup.title"))).toBeNull();
  await waitFor(() => expect(calls.some((call) => call.key === "GET /setup")).toBe(true));
  await new Promise((resolve) => setTimeout(resolve, 30));
  expect(screen.queryByText(t("setup.title"))).toBeNull();
  expect(screen.queryByText(t("setup.progress", { done: 7, total: 7 }))).toBeNull();
});

test("not an owner: no /setup request and no block", async () => {
  const calls = renderChecklist({
    "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } },
    "GET /setup": { status: 200, body: setupReply([]) },
  });
  await waitFor(() => expect(calls.some((call) => call.key === "GET /auth/me")).toBe(true));
  await new Promise((resolve) => setTimeout(resolve, 30));
  expect(calls.some((call) => call.key === "GET /setup")).toBe(false);
  expect(screen.queryByText(t("setup.title"))).toBeNull();
});

test("a failed read shows one error line with retry; a good retry draws the block", async () => {
  let fail = true;
  renderChecklist({
    "GET /setup": () => (fail ? { status: 500, body: { error: "internal_error" } } : { status: 200, body: setupReply(["shop"]) }),
  });
  const block = await region();
  expect(within(block).getByText(t("setup.error"))).toBeTruthy();
  fail = false;
  await userEvent.click(within(block).getByRole("button", { name: t("block.retry") }));
  expect(await screen.findByText(t("setup.progress", { done: 1, total: 7 }))).toBeTruthy();
  expect(screen.queryByText(t("setup.error"))).toBeNull();
});

test("getting the focus back reads /setup again", async () => {
  let reply = setupReply([]);
  const calls = renderChecklist({ "GET /setup": () => ({ status: 200, body: reply }) });
  await screen.findByText(t("setup.progress", { done: 0, total: 7 }));
  const reads = () => calls.filter((call) => call.key === "GET /setup").length;
  const before = reads();
  reply = setupReply(["shop"]);
  window.dispatchEvent(new Event("focus"));
  await waitFor(() => expect(reads()).toBeGreaterThan(before));
  expect(await screen.findByText(t("setup.progress", { done: 1, total: 7 }))).toBeTruthy();
});
