import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { type StubCall, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import decisions from "../test/fixtures/decisions.json";
import morning from "../test/fixtures/morning.json";
import { DecisionActions } from "./decision-actions";
import { DecisionsPage } from "./decisions-page";

const PENDING = decisions[0] as (typeof decisions)[number];
const ID = PENDING.id;

function bodies(calls: StubCall[], key: string): unknown[] {
  return calls.filter((call) => call.key === key).map((call) => JSON.parse(String(call.init?.body)));
}

function renderActions(onDone = vi.fn()) {
  render(<DecisionActions decision={PENDING} onDone={onDone} />);
  return onDone;
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("approve with optional note", async () => {
  const calls = stubFetch({ [`POST /decisions/${ID}/approve`]: { status: 200, body: { ...PENDING, status: "approved" } } });
  const onDone = renderActions();
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: t("decisions.approve") }));
  await user.click(screen.getByRole("button", { name: t("decisions.confirm_approve") }));
  await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
  await user.click(screen.getByRole("button", { name: t("decisions.approve") }));
  await user.type(screen.getByLabelText(t("decisions.note")), "ок");
  await user.click(screen.getByRole("button", { name: t("decisions.confirm_approve") }));
  await waitFor(() => expect(onDone).toHaveBeenCalledTimes(2));
  expect(bodies(calls, `POST /decisions/${ID}/approve`)).toEqual([{}, { note: "ок" }]);
});

test("reject requires note", async () => {
  const calls = stubFetch({ [`POST /decisions/${ID}/reject`]: { status: 200, body: { ...PENDING, status: "rejected" } } });
  const onDone = renderActions();
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: t("decisions.reject") }));
  const confirm = screen.getByRole("button", { name: t("decisions.confirm_reject") });
  expect((confirm as HTMLButtonElement).disabled).toBe(true);
  await user.type(screen.getByLabelText(t("decisions.note")), "нет");
  expect((confirm as HTMLButtonElement).disabled).toBe(false);
  await user.click(confirm);
  await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
  expect(bodies(calls, `POST /decisions/${ID}/reject`)).toEqual([{ note: "нет" }]);
});

test("409 rereads and shows status", async () => {
  const calls = stubFetch({
    [`POST /decisions/${ID}/approve`]: { status: 409, body: { error: "decision_not_pending" } },
    [`GET /decisions/${ID}`]: { status: 200, body: { ...PENDING, status: "approved" } },
  });
  const onDone = renderActions();
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: t("decisions.approve") }));
  await user.click(screen.getByRole("button", { name: t("decisions.confirm_approve") }));
  await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
  expect(calls.map((call) => call.key)).toContain(`GET /decisions/${ID}`);
  expect(
    await screen.findByText(t("decisions.already", { status: t("decisions.status.approved") })),
  ).toBeTruthy();
});

test("status filter", async () => {
  stubFetch({
    "GET /decisions": { status: 200, body: decisions },
    "GET /actions": { status: 200, body: [{ name: "invoice.create", title: "Черновик счёта клиенту" }] },
  });
  render(
    <MemoryRouter>
      <DecisionsPage />
    </MemoryRouter>,
  );
  const urls = () => vi.mocked(fetch).mock.calls.map(([input]) => String(input));
  await waitFor(() => expect(urls()).toContain("/api/v1/decisions?status=pending"));
  await userEvent.setup().click(await screen.findByRole("tab", { name: t("decisions.tab.rejected") }));
  await waitFor(() => expect(urls()).toContain("/api/v1/decisions?status=rejected"));
});

test("actor shown in words", async () => {
  // An agent without words of its own in ru.ts is still named in words; another kind of actor stays as it came.
  const clerk = { ...PENDING, id: "00000000-0000-4000-8000-0000000000a9", proposed_by: "agent:clerk" };
  const seed = { ...PENDING, id: "00000000-0000-4000-8000-0000000000aa", proposed_by: "system:demo-seed" };
  stubFetch({ "GET /decisions": { status: 200, body: [...decisions, clerk, seed] } });
  render(
    <MemoryRouter>
      <DecisionsPage />
    </MemoryRouter>,
  );
  // decisions.json: both proposals come from agent:dispatcher, the rejected one was decided by human:owner.
  expect(await screen.findAllByText(t("decisions.proposed_by", { who: "Диспетчер" }))).toHaveLength(decisions.length);
  const decided = decisions[1] as (typeof decisions)[number];
  expect(decided.decided_by).toBe("human:owner");
  const day = formatDate((decided.decided_at as string).slice(0, 10));
  expect(screen.getByText(t("decisions.decided", { who: "owner", date: day }))).toBeTruthy();
  expect(screen.getByText(t("decisions.proposed_by", { who: t("actor.agent", { name: "clerk" }) }))).toBeTruthy();
  expect(screen.getByText(t("decisions.proposed_by", { who: seed.proposed_by }))).toBeTruthy();
  expect(document.body.textContent).not.toContain("agent:");
  expect(document.body.textContent).not.toContain("human:");
});

test("open from morning focuses the decision", async () => {
  setToken("owner-token");
  stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /reports/morning": { status: 200, body: morning },
    "GET /decisions": { status: 200, body: decisions },
  });
  render(
    <MemoryRouter initialEntries={["/"]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  // Every decision of the morning queue opens on the decisions page by its id.
  const queue = await screen.findByRole("region", { name: t("queue.title") });
  const items = await within(queue).findAllByRole("listitem");
  const links = items.map((item) => within(item).getByRole("link", { name: t("queue.open") }));
  expect(links.map((link) => link.getAttribute("href"))).toEqual(
    morning.pending.map((item) => `/decisions?id=${item.id}`),
  );
  // morning.json and decisions.json share the pending decision of the fixture: /decisions?id=<its id>.
  expect(morning.pending[0]?.id).toBe(ID);
  await userEvent.setup().click(links[0] as HTMLElement);
  const reason = await screen.findByText(t("decisions.reason", { reason: PENDING.reason }));
  const opened = reason.closest("li") as HTMLElement;
  expect(opened.getAttribute("aria-current")).toBe("true");
  await waitFor(() => expect(opened.contains(document.activeElement)).toBe(true));
  // Only this decision is marked.
  expect(document.querySelectorAll('[aria-current="true"]')).toHaveLength(1);

  // An id the list does not hold leaves the page as usual: nothing marked, the focus stays where it was.
  vi.unstubAllGlobals();
  cleanup();
  const missing = "00000000-0000-4000-8000-0000000000ff";
  expect(decisions.some((decision) => decision.id === missing)).toBe(false);
  stubFetch({ "GET /decisions": { status: 200, body: decisions } });
  render(
    <MemoryRouter initialEntries={[`/decisions?id=${missing}`]}>
      <DecisionsPage />
    </MemoryRouter>,
  );
  expect(await screen.findByText(t("decisions.reason", { reason: PENDING.reason }))).toBeTruthy();
  expect(document.querySelectorAll('[aria-current="true"]')).toHaveLength(0);
  expect(document.activeElement).toBe(document.body);
});
