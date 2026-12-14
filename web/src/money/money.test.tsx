import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AccountsTab } from "./accounts-tab";
import type { Invoice } from "./invoices-tab";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { formatDate, formatPercent, formatRub, parseKopecks } from "../lib/format";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import accounts from "../test/fixtures/accounts.json";
import rules from "../test/fixtures/allocation-rules.json";
import authMe from "../test/fixtures/auth-me.json";
import counterparties from "../test/fixtures/counterparties.json";
import invoices from "../test/fixtures/invoices.json";
import operations from "../test/fixtures/operations.json";
import order from "../test/fixtures/order.json";
import report from "../test/fixtures/statement-report.json";
import statements from "../test/fixtures/statements.json";

// A case the tests rely on must be in the fixture; a missing one fails loudly instead of testing nothing.
function pick<T>(items: readonly T[], wanted: (item: T) => boolean): T {
  const found = items.find(wanted);
  if (found === undefined) throw new Error("fixture case missing");
  return found;
}

type Operation = (typeof operations)[number];

const ACCOUNT = pick(accounts, (account) => account.kind === "bank");
const STATEMENT = pick(statements, (statement) => statement.account_id === ACCOUNT.id);
const ALLOCATED = pick(operations, (operation) => operation.status === "allocated");
const RECEIPT = pick(operations, (operation) => operation.status === "unallocated" && operation.direction === "in");
const DELIVERY = pick(operations, (operation) => operation.status === "unallocated" && operation.direction === "out");
const DRAFT = pick(invoices, (invoice) => invoice.status === "draft");
// The invoices a client receipt can pay: issued and with something left to pay.
const OPEN = invoices.filter((invoice) => invoice.status === "issued" && parseKopecks(invoice.outstanding) > 0n);
const ISSUED = pick(OPEN, (invoice) => parseKopecks(invoice.paid) === 0n);
const ACTIVE = rules.filter((rule) => rule.active);
const REPORT_KEYS = ["by_rules", "by_agent", "manual", "queue", "proposed", "agent_approved"] as const;
const TAB_LABELS = [t("money.tab.accounts"), t("money.tab.operations"), t("money.tab.invoices"), t("money.tab.rules")];

const ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /accounts": { status: 200, body: accounts },
  [`GET /accounts/${ACCOUNT.id}/statements`]: { status: 200, body: statements },
  [`GET /statements/${STATEMENT.id}/report`]: { status: 200, body: report },
  "GET /operations": { status: 200, body: operations },
  "GET /invoices": { status: 200, body: invoices },
  "GET /allocation-rules": { status: 200, body: rules },
  // GET /orders lists rows of the same form as GET /orders/{id}.
  "GET /orders": { status: 200, body: [order] },
  [`GET /orders/${order.id}`]: { status: 200, body: order },
  "GET /counterparties": { status: 200, body: counterparties },
  "GET /integrations": { status: 200, body: { elba: false } },
};

function renderAt(path: string, routes: StubRoutes = {}) {
  setToken("owner-token");
  const calls = stubFetch({ ...ROUTES, ...routes });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  return { calls, user };
}

function urls(): string[] {
  return vi.mocked(fetch).mock.calls.map(([input]) => String(input));
}

function sent(calls: StubCall[], key: string): number {
  return calls.filter((call) => call.key === key).length;
}

function bodies(calls: StubCall[], key: string): unknown[] {
  return calls.filter((call) => call.key === key).map((call) => JSON.parse(String(call.init?.body)));
}

// Text queries normalize the DOM text (NBSP becomes a space) but not the string they are given.
function shown(text: string): string {
  return text.replace(/\s+/g, " ");
}

function rub(kopecks: bigint): string {
  return formatRub(kopecks, { kopecks: true });
}

// The operation amount is positive; the direction gives the sign.
function signed(operation: Operation): string {
  const kopecks = parseKopecks(operation.amount);
  return operation.direction === "out" ? rub(-kopecks) : `+${rub(kopecks)}`;
}

function operationButton(key: "money.operations.allocate_for" | "money.operations.unallocate_for", operation: Operation) {
  return { name: t(key, { day: formatDate(operation.day), amount: signed(operation) }) };
}

async function openStatements(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: t("money.accounts.show_for", { name: ACCOUNT.name }) }));
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("tab from query", async () => {
  renderAt("/money?tab=operations&status=unallocated");
  const tablist = await screen.findByRole("tablist", { name: t("money.tabs_label") });
  const selected = within(tablist)
    .getAllByRole("tab")
    .filter((tab) => tab.getAttribute("aria-selected") === "true");
  expect(selected.map((tab) => tab.textContent)).toEqual([t("money.tab.operations")]);
  await waitFor(() => expect(urls()).toContain("/api/v1/operations?status=unallocated"));
  expect((screen.getByLabelText(t("money.operations.status")) as HTMLSelectElement).value).toBe("unallocated");
});

test("statements of account", async () => {
  const { user } = renderAt("/money");
  const show = await screen.findByRole("button", { name: t("money.accounts.show_for", { name: ACCOUNT.name }) });
  expect(urls().filter((url) => url.includes("/statements"))).toEqual([]);
  await user.click(show);
  await waitFor(() => expect(urls()).toContain(`/api/v1/accounts/${ACCOUNT.id}/statements`));
  const region = await screen.findByRole("region", { name: t("money.statements.title_of", { name: ACCOUNT.name }) });
  expect(await within(region).findByText(STATEMENT.source_doc ?? "")).toBeTruthy();
});

test("statement report six counters", async () => {
  const { user } = renderAt("/money");
  await openStatements(user);
  const period = t("money.period", { start: formatDate(STATEMENT.period_start), end: formatDate(STATEMENT.period_end) });
  await user.click(await screen.findByRole("button", { name: t("money.statements.show_for", { period }) }));
  const region = await screen.findByRole("region", { name: t("money.report.title", { period }) });
  const terms = await within(region).findAllByRole("term");
  expect(terms.map((term) => term.textContent)).toEqual(REPORT_KEYS.map((key) => t(`money.report.${key}`)));
  // proposed and agent_approved are named in words, not by the keys of the report.
  expect(within(region).queryByText(/proposed|agent_approved/)).toBeNull();
  for (const key of REPORT_KEYS) {
    const tile = within(region).getByText(t(`money.report.${key}`)).parentElement as HTMLElement;
    expect(within(tile).getByText(String(report[key]))).toBeTruthy();
    expect(within(tile).getByText(shown(formatPercent(report.shares[key])))).toBeTruthy();
  }
  expect(within(region).getByText(t("money.report.total", { count: report.total }))).toBeTruthy();
});

test("operation sign in words", async () => {
  renderAt("/money?tab=operations");
  const outgoing = (await screen.findByText(DELIVERY.purpose)).closest("tr") as HTMLElement;
  const minus = shown(rub(-parseKopecks(DELIVERY.amount)));
  expect(minus.startsWith("−")).toBe(true);
  expect(within(outgoing).getByText(minus)).toBeTruthy();
  expect(within(outgoing).getByText(t("money.direction.out"))).toBeTruthy();
  const incoming = screen.getByText(RECEIPT.purpose).closest("tr") as HTMLElement;
  expect(within(incoming).getByText(shown(`+${rub(parseKopecks(RECEIPT.amount))}`))).toBeTruthy();
  expect(within(incoming).getByText(t("money.direction.in"))).toBeTruthy();
});

test("allocate one line full amount", async () => {
  const key = `PUT /operations/${DELIVERY.id}/allocation`;
  const { calls, user } = renderAt("/money?tab=operations", { [key]: { status: 200, body: [] } });
  await user.click(await screen.findByRole("button", operationButton("money.operations.allocate_for", DELIVERY)));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).queryByLabelText(t("money.allocate.order"))).toBeNull();
  await user.selectOptions(within(dialog).getByLabelText(t("money.allocate.category")), "materials");
  await user.selectOptions(await within(dialog).findByLabelText(t("money.allocate.order")), order.id);
  expect(within(dialog).queryByLabelText(t("money.allocate.invoice"))).toBeNull();
  await user.click(within(dialog).getByRole("button", { name: t("money.allocate.submit") }));
  await waitFor(() =>
    expect(bodies(calls, key)).toEqual([[{ amount: "15000.00", category: "materials", order_id: order.id }]]),
  );
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

test("client receipt asks invoice", async () => {
  const key = `PUT /operations/${RECEIPT.id}/allocation`;
  const { calls, user } = renderAt("/money?tab=operations", { [key]: { status: 200, body: [] } });
  await user.click(await screen.findByRole("button", operationButton("money.operations.allocate_for", RECEIPT)));
  const dialog = await screen.findByRole("dialog");
  const category = within(dialog).getByLabelText(t("money.allocate.category"));
  await user.selectOptions(category, "materials");
  expect(within(dialog).queryByLabelText(t("money.allocate.invoice"))).toBeNull();
  await user.selectOptions(category, "client_receipt");
  const invoice = await within(dialog).findByLabelText(t("money.allocate.invoice"));
  const offered = within(invoice)
    .getAllByRole("option")
    .map((option) => (option as HTMLOptionElement).value)
    .filter((value) => value !== "");
  expect(offered).toEqual(OPEN.map((item) => item.id));
  expect(offered).not.toContain(DRAFT.id);
  await user.selectOptions(invoice, ISSUED.id);
  await user.click(within(dialog).getByRole("button", { name: t("money.allocate.submit") }));
  await waitFor(() =>
    expect(bodies(calls, key)).toEqual([
      [{ amount: RECEIPT.amount, category: "client_receipt", order_id: ISSUED.order_id, invoice_id: ISSUED.id }],
    ]),
  );
});

test("unallocate confirms", async () => {
  const key = `DELETE /operations/${ALLOCATED.id}/allocation`;
  const { calls, user } = renderAt("/money?tab=operations", { [key]: { status: 204 } });
  const button = operationButton("money.operations.unallocate_for", ALLOCATED);
  await user.click(await screen.findByRole("button", button));
  const dialog = await screen.findByRole("dialog");
  expect(sent(calls, key)).toBe(0);
  await user.click(within(dialog).getByRole("button", { name: t("money.unallocate.keep") }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(calls, key)).toBe(0);
  await user.click(screen.getByRole("button", button));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("money.unallocate.confirm") }));
  await waitFor(() => expect(sent(calls, key)).toBe(1));
});

test("issue draft invoice", async () => {
  // The invoices tab of the order card shows the same table, read with the order_id of the order.
  const key = `POST /invoices/${DRAFT.id}/issue`;
  const { calls, user } = renderAt(`/orders/${order.id}?tab=invoices`, {
    [key]: { status: 200, body: { ...DRAFT, status: "issued" } },
  });
  await user.click(await screen.findByRole("button", { name: t("money.invoices.issue_for", { number: DRAFT.number }) }));
  await waitFor(() => expect(sent(calls, key)).toBe(1));
  expect(urls()).toContain(`/api/v1/invoices?order_id=${order.id}`);
  for (const other of invoices.filter((invoice) => invoice.status !== "draft")) {
    expect(screen.queryByRole("button", { name: t("money.invoices.issue_for", { number: other.number }) })).toBeNull();
  }
});

test("reminder sends subject and body", async () => {
  const key = `POST /invoices/${ISSUED.id}/reminders`;
  const { calls, user } = renderAt("/money?tab=invoices", { [key]: { status: 201, body: [] } });
  await user.click(await screen.findByRole("button", { name: t("money.invoices.remind_for", { number: ISSUED.number }) }));
  const dialog = await screen.findByRole("dialog");
  const subject = within(dialog).getByLabelText(t("money.reminder.subject")) as HTMLInputElement;
  const body = within(dialog).getByLabelText(t("money.reminder.body")) as HTMLTextAreaElement;
  expect(subject.value).toBe(t("money.reminder.subject_default", { number: ISSUED.number }));
  await user.clear(subject);
  await user.type(subject, "Оплата счёта № 1");
  await user.clear(body);
  await user.type(body, "Просим оплатить остаток по счёту.");
  await user.click(within(dialog).getByRole("button", { name: t("money.reminder.send") }));
  await waitFor(() =>
    expect(bodies(calls, key)).toEqual([{ subject: "Оплата счёта № 1", body: "Просим оплатить остаток по счёту." }]),
  );
  expect(await screen.findByText(t("money.reminder.queued", { number: ISSUED.number }))).toBeTruthy();
});

test("cancel invoice confirms", async () => {
  const key = `POST /invoices/${ISSUED.id}/cancel`;
  const { calls, user } = renderAt("/money?tab=invoices", {
    [key]: { status: 200, body: { ...ISSUED, status: "cancelled" } },
  });
  const button = { name: t("money.invoices.cancel_for", { number: ISSUED.number }) };
  await user.click(await screen.findByRole("button", button));
  const dialog = await screen.findByRole("dialog");
  expect(sent(calls, key)).toBe(0);
  await user.click(within(dialog).getByRole("button", { name: t("money.cancel.keep") }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(calls, key)).toBe(0);
  await user.click(screen.getByRole("button", button));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("money.cancel.confirm") }));
  await waitFor(() => expect(sent(calls, key)).toBe(1));
});

test("rules move up", async () => {
  const second = ACTIVE[1] as (typeof rules)[number];
  const key = `POST /allocation-rules/${second.id}/move`;
  const { calls, user } = renderAt("/money?tab=rules", {
    [key]: { status: 200, body: { ...second, position: second.position - 1 } },
  });
  await user.click(await screen.findByRole("button", { name: t("money.rules.up_for", { name: second.name }) }));
  await waitFor(() => expect(bodies(calls, key)).toEqual([{ position: second.position - 1 }]));
});

test("first rule cannot move up", async () => {
  renderAt("/money?tab=rules");
  const first = ACTIVE[0] as (typeof rules)[number];
  const last = ACTIVE[ACTIVE.length - 1] as (typeof rules)[number];
  const up = (await screen.findByRole("button", { name: t("money.rules.up_for", { name: first.name }) })) as HTMLButtonElement;
  expect(up.disabled).toBe(true);
  const down = screen.getByRole("button", { name: t("money.rules.down_for", { name: first.name }) }) as HTMLButtonElement;
  expect(down.disabled).toBe(false);
  const lastDown = screen.getByRole("button", { name: t("money.rules.down_for", { name: last.name }) }) as HTMLButtonElement;
  expect(lastDown.disabled).toBe(true);
  // A switched-off rule stands apart with its words and without buttons: the server refuses to move it.
  const off = pick(rules, (rule) => !rule.active);
  const row = screen.getByText(off.name).closest("tr") as HTMLElement;
  expect(within(row).getByText(t("money.rules.inactive"))).toBeTruthy();
  expect(within(row).queryAllByRole("button")).toEqual([]);
});

test("run rules shows result", async () => {
  const run = {
    ...report,
    statement_id: null,
    total: 5,
    by_rules: 3,
    by_agent: 0,
    manual: 0,
    queue: 2,
    proposed: 0,
    agent_approved: 0,
    run_id: "00000000-0000-4000-8000-000000001101",
    initiated_by: "human:owner",
  };
  const { calls, user } = renderAt("/money?tab=rules", { "POST /allocation/run": { status: 200, body: run } });
  await user.click(await screen.findByRole("button", { name: t("money.rules.run") }));
  expect(await screen.findByText(t("money.run.result", { total: 5, by_rules: 3, queue: 2 }))).toBeTruthy();
  expect(sent(calls, "POST /allocation/run")).toBe(1);
});

test("staff sees money master does not", async () => {
  renderAt("/money", { "GET /auth/me": { status: 200, body: { ...authMe, login: "staff1", role: "staff" } } });
  const tablist = await screen.findByRole("tablist", { name: t("money.tabs_label") });
  expect(within(tablist).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(TAB_LABELS);
  vi.unstubAllGlobals();
  cleanup();
  renderAt("/money", { "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master" } } });
  expect(await screen.findByText(t("auth.master_stub"))).toBeTruthy();
  expect(screen.queryByRole("tablist")).toBeNull();
  expect(urls().filter((url) => url.includes("/accounts"))).toEqual([]);
});

test("uploads client-bank file and shows report per account", async () => {
  const uploadResult = [
    {
      account_id: ACCOUNT.id,
      statement: STATEMENT,
      created: 3,
      duplicates: 1,
      report: {
        ...report,
        total: 4,
        by_rules: 2,
        by_agent: 1,
        manual: 0,
        queue: 1,
        proposed: 0,
        agent_approved: 0,
        shares: {
          by_rules: "0.5000",
          by_agent: "0.2500",
          manual: "0.0000",
          queue: "0.2500",
          proposed: "0.0000",
          agent_approved: "0.0000",
        },
      },
    },
  ];

  const key = "POST /statements/client-bank";
  const { calls, user } = renderAt("/money", {
    [key]: { status: 201, body: uploadResult },
  });

  await openStatements(user);
  await waitFor(() => expect(sent(calls, `GET /accounts/${ACCOUNT.id}/statements`)).toBe(1));

  await user.click(await screen.findByRole("button", { name: t("money.upload.button") }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(t("money.upload.title"))).toBeTruthy();

  const file = new File(["1CClientBankExchange\nКодировка=Windows\n..."], "kl_to_1c.txt", { type: "text/plain" });
  const input = within(dialog).getByLabelText(t("money.upload.file")) as HTMLInputElement;
  await user.upload(input, file);

  await user.click(within(dialog).getByRole("button", { name: t("money.upload.submit") }));

  await waitFor(() => expect(sent(calls, key)).toBe(1));
  const call = calls.find((c) => c.key === key);
  expect(call?.init?.body).toBeInstanceOf(FormData);
  const formData = call?.init?.body as FormData;
  expect(formData.get("file")).toBeInstanceOf(File);
  expect((formData.get("file") as File).name).toBe("kl_to_1c.txt");

  // After upload statements list is reloaded
  await waitFor(() => expect(sent(calls, `GET /accounts/${ACCOUNT.id}/statements`)).toBe(2));

  // Shows report per account with duplicates count and run counters
  expect(await within(dialog).findByText(new RegExp(ACCOUNT.name))).toBeTruthy();
  expect(within(dialog).getByText(t("money.upload.duplicates", { count: 1 }))).toBeTruthy();
  expect(within(dialog).getByText(t("money.report.by_rules"))).toBeTruthy();
  expect(within(dialog).getByText(t("money.report.by_agent"))).toBeTruthy();
  expect(within(dialog).getByText(t("money.report.queue"))).toBeTruthy();
});

test("shows unknown account numbers", async () => {
  const unknown = "00909999999999999999";
  const key = "POST /statements/client-bank";
  const { user } = renderAt("/money", {
    [key]: {
      status: 422,
      body: { error: "unknown_account", detail: { numbers: [unknown] } },
    },
  });

  await user.click(await screen.findByRole("button", { name: t("money.upload.button") }));
  const dialog = await screen.findByRole("dialog");
  const file = new File(["dummy"], "bad_acc.txt", { type: "text/plain" });
  await user.upload(within(dialog).getByLabelText(t("money.upload.file")), file);
  await user.click(within(dialog).getByRole("button", { name: t("money.upload.submit") }));

  const alert = await within(dialog).findByRole("alert");
  expect(alert.textContent).toContain(unknown);
  expect(alert.textContent).toContain(t("errors.unknown_account", { numbers: unknown }));
});

test("hides upload for master", async () => {
  renderAt("/money");
  expect(await screen.findByRole("button", { name: t("money.upload.button") })).toBeTruthy();
  vi.unstubAllGlobals();
  cleanup();

  renderAt("/money", { "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master" } } });
  expect(await screen.findByText(t("auth.master_stub"))).toBeTruthy();
  expect(screen.queryByRole("button", { name: t("money.upload.button") })).toBeNull();

  cleanup();
  setToken("master-token");
  stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, login: "master1", role: "master" } },
    "GET /accounts": { status: 200, body: accounts },
  });
  render(
    <MemoryRouter>
      <AuthProvider>
        <AccountsTab />
      </AuthProvider>
    </MemoryRouter>,
  );
  await screen.findByRole("table");
  expect(screen.queryByRole("button", { name: t("money.upload.button") })).toBeNull();
});

test("maps file errors", async () => {
  const errorCases: Array<{ code: string; status: number }> = [
    { code: "not_client_bank", status: 422 },
    { code: "truncated", status: 422 },
    { code: "totals_mismatch", status: 422 },
    { code: "file_too_large", status: 413 },
  ];

  for (const { code, status } of errorCases) {
    vi.unstubAllGlobals();
    cleanup();
    const key = "POST /statements/client-bank";
    const { user } = renderAt("/money", {
      [key]: { status, body: { error: code, detail: null } },
    });

    await user.click(await screen.findByRole("button", { name: t("money.upload.button") }));
    const dialog = await screen.findByRole("dialog");
    const file = new File(["content"], "test.txt", { type: "text/plain" });
    await user.upload(within(dialog).getByLabelText(t("money.upload.file")), file);
    await user.click(within(dialog).getByRole("button", { name: t("money.upload.submit") }));

    const alert = await within(dialog).findByRole("alert");
    const expected = t(`errors.${code}` as any);
    expect(alert.textContent).toContain(expected);
    expect(alert.textContent).not.toContain(code);
    expect(alert.textContent).not.toContain(t("errors.unknown", { code }));
  }
});

test("shows elba column when enabled", async () => {
  const elbaInvoices: Invoice[] = [
    {
      ...DRAFT,
      status: "draft",
      id: "00000000-0000-4000-8000-000000000902",
      number: "4",
      elba: null,
    },
    {
      ...ISSUED,
      status: "issued",
      id: "00000000-0000-4000-8000-000000000911",
      number: "11",
      elba: { status: "notPaid", paid: "0.00", number: "11", synced_at: "2026-11-02T08:00:00Z" },
    },
    {
      ...ISSUED,
      status: "issued",
      id: "00000000-0000-4000-8000-000000000912",
      number: "12",
      elba: { status: "partiallyPaid", paid: "50000.00", number: "12", synced_at: "2026-11-02T08:00:00Z" },
    },
    {
      ...ISSUED,
      status: "issued",
      id: "00000000-0000-4000-8000-000000000913",
      number: "13",
      elba: { status: "paid", paid: "450000.00", number: "13", synced_at: "2026-11-02T08:00:00Z" },
    },
    {
      ...ISSUED,
      status: "issued",
      id: "00000000-0000-4000-8000-000000000914",
      number: "14",
      elba: { status: "rejected", paid: "0.00", number: "14", synced_at: "2026-11-02T08:00:00Z" },
    },
    {
      ...ISSUED,
      status: "issued",
      id: "00000000-0000-4000-8000-000000000915",
      number: "15",
      elba: { status: "overdue", paid: "0.00", number: "15", synced_at: "2026-11-02T08:00:00Z" },
    },
  ];

  renderAt("/money?tab=invoices", {
    "GET /integrations": { status: 200, body: { elba: true } },
    "GET /invoices": { status: 200, body: elbaInvoices },
  });

  expect(await screen.findByRole("columnheader", { name: t("money.invoices.elba") })).toBeTruthy();
  expect(screen.getByText(t("money.elba.not_exported"))).toBeTruthy();
  expect(screen.getByText(t("money.elba.status.notPaid"))).toBeTruthy();
  expect(screen.getByText(t("money.elba.status.partiallyPaid"))).toBeTruthy();
  expect(screen.getByText(t("money.elba.status.paid"))).toBeTruthy();
  expect(screen.getByText(t("money.elba.status.rejected"))).toBeTruthy();
  expect(screen.getByText(t("money.elba.status.overdue"))).toBeTruthy();

  const paidLabels = screen.getAllByText(/оплачено по Эльбе/);
  expect(paidLabels).toHaveLength(2);
  expect(shown(paidLabels[0]!.textContent ?? "")).toContain("50 000,00");
  expect(shown(paidLabels[1]!.textContent ?? "")).toContain("450 000,00");
});

test("hides elba when disabled", async () => {
  renderAt("/money?tab=invoices", {
    "GET /integrations": { status: 200, body: { elba: false } },
  });

  await screen.findByRole("table");
  expect(screen.queryByRole("columnheader", { name: t("money.invoices.elba") })).toBeNull();
  expect(screen.queryByText(t("money.invoices.elba"))).toBeNull();
  expect(screen.queryByText(t("money.elba.not_exported"))).toBeNull();
  expect(screen.queryByRole("button", { name: t("money.invoices.export_for", { number: ISSUED.number }) })).toBeNull();
});

test("exports invoice", async () => {
  const invoiceToExport = { ...ISSUED, elba: null };
  const exportedInvoice = {
    ...invoiceToExport,
    elba: { status: "notPaid", paid: "0.00", number: invoiceToExport.number, synced_at: "2026-11-05T10:00:00Z" },
  };

  let getInvoicesCount = 0;
  const key = `POST /invoices/${invoiceToExport.id}/export`;
  const { calls, user } = renderAt("/money?tab=invoices", {
    "GET /integrations": { status: 200, body: { elba: true } },
    "GET /invoices": () => {
      getInvoicesCount++;
      return { status: 200, body: getInvoicesCount === 1 ? [invoiceToExport, DRAFT] : [exportedInvoice, DRAFT] };
    },
    [key]: { status: 200, body: { id: "link-1", status: "notPaid", paid: "0.00" } },
  });

  expect(screen.queryByRole("button", { name: t("money.invoices.export_for", { number: DRAFT.number }) })).toBeNull();

  const exportBtn = await screen.findByRole("button", {
    name: t("money.invoices.export_for", { number: invoiceToExport.number }),
  });
  await user.click(exportBtn);

  await waitFor(() => expect(sent(calls, key)).toBe(1));
  expect(await screen.findByText(t("money.elba.status.notPaid"))).toBeTruthy();
  expect(screen.queryByRole("button", { name: t("money.invoices.export_for", { number: invoiceToExport.number }) })).toBeNull();
});

test("maps elba errors", async () => {
  const errorCodes = ["elba_tariff", "elba_auth_failed", "elba_unavailable", "elba_organization_not_found"];

  for (const code of errorCodes) {
    vi.unstubAllGlobals();
    cleanup();
    const key = `POST /invoices/${ISSUED.id}/export`;
    const { user } = renderAt("/money?tab=invoices", {
      "GET /integrations": { status: 200, body: { elba: true } },
      "GET /invoices": { status: 200, body: [{ ...ISSUED, elba: null }] },
      [key]: { status: 422, body: { error: code, detail: null } },
    });

    const exportBtn = await screen.findByRole("button", {
      name: t("money.invoices.export_for", { number: ISSUED.number }),
    });
    await user.click(exportBtn);

    const alert = await screen.findByRole("alert");
    const expected = t(`errors.${code}` as any);
    expect(alert.textContent).toContain(expected);
    expect(alert.textContent).not.toContain(code);
    expect(alert.textContent).not.toContain(t("errors.unknown", { code }));
  }
});
