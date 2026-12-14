import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t, tp } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import costLines from "../test/fixtures/cost-lines.json";
import counterparties from "../test/fixtures/counterparties.json";
import legalEntities from "../test/fixtures/legal-entities.json";
import orderSections from "../test/fixtures/order-sections.json";
import order from "../test/fixtures/order.json";
import paymentStages from "../test/fixtures/payment-stages.json";
import sections from "../test/fixtures/sections.json";

const ORDER = `/orders/${order.id}`;
const ENTITY = legalEntities[0] as (typeof legalEntities)[number];
const CLIENT = counterparties[1] as (typeof counterparties)[number];
const STAGE = paymentStages[0] as (typeof paymentStages)[number];
const CREATED = { ...order, id: "00000000-0000-4000-8000-000000000109", number: "00-0430", title: "Опоры галереи", status: "draft" };

const ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /legal-entities": { status: 200, body: legalEntities },
  "GET /counterparties": { status: 200, body: counterparties },
  "GET /sections": { status: 200, body: sections },
  [`GET ${ORDER}`]: { status: 200, body: order },
  [`GET ${ORDER}/sections`]: { status: 200, body: orderSections },
  [`GET ${ORDER}/cost-lines`]: { status: 200, body: costLines },
  [`GET ${ORDER}/payment-stages`]: { status: 200, body: paymentStages },
};

function renderAt(path: string, routes: StubRoutes = ROUTES) {
  setToken("owner-token");
  const calls = stubFetch(routes);
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

function bodies(calls: StubCall[], key: string): unknown[] {
  return calls.filter((call) => call.key === key).map((call) => JSON.parse(String(call.init?.body)));
}

// An editor cell has no visible label of its own: its name is the column and the row number.
function cell(column: string, row: number): string {
  return t("editor.cell", { column, row });
}

// Fills the new order form; the number is typed only when given, the money goes in as typed.
async function fillOrder(form: HTMLElement, number: string | null) {
  const user = userEvent.setup();
  if (number !== null) await user.type(within(form).getByLabelText(t("order_form.number")), number);
  await user.type(within(form).getByLabelText(t("order_form.title")), CREATED.title);
  await user.selectOptions(within(form).getByLabelText(t("order_form.legal_entity")), ENTITY.id);
  await user.selectOptions(within(form).getByLabelText(t("order_form.counterparty")), CLIENT.id);
  await user.type(within(form).getByLabelText(t("order_form.price_net")), "1250000.00");
  await user.type(within(form).getByLabelText(t("order_form.vat_rate")), "20");
  await user.click(within(form).getByRole("button", { name: t("order_form.submit") }));
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("create sends money as strings", async () => {
  const calls = renderAt("/orders/new", {
    ...ROUTES,
    "POST /orders": { status: 201, body: CREATED },
    [`GET /orders/${CREATED.id}`]: { status: 200, body: CREATED },
  });
  await fillOrder(await screen.findByRole("form", { name: t("screen.order_new") }), CREATED.number);
  // After 201 the cockpit opens the card of the new order.
  expect(await screen.findByRole("heading", { name: `${CREATED.number} ${CREATED.title}` })).toBeTruthy();
  const post = calls.find((call) => call.key === "POST /orders");
  expect(String(post?.init?.body)).toContain('"price_net":"1250000.00"');
  // The rate is typed in percent: 20 goes as the share 0.2.
  expect(String(post?.init?.body)).toContain('"vat_rate":"0.2"');
  // Empty optional fields are not sent: the input model forbids extra fields and fills its own defaults.
  expect(bodies(calls, "POST /orders")).toEqual([
    {
      number: CREATED.number,
      legal_entity_id: ENTITY.id,
      counterparty_id: CLIENT.id,
      title: CREATED.title,
      price_net: "1250000.00",
      vat_rate: "0.2",
    },
  ]);
});

test("create field error under field", async () => {
  renderAt("/orders/new", {
    ...ROUTES,
    "POST /orders": {
      status: 422,
      body: { error: "invalid_request", detail: [{ loc: ["body", "number"], type: "missing", msg: "Field required" }] },
    },
  });
  const form = await screen.findByRole("form", { name: t("screen.order_new") });
  await fillOrder(form, null);
  const number = within(form).getByLabelText(t("order_form.number"));
  await waitFor(() => expect(number.getAttribute("aria-invalid")).toBe("true"));
  const described = (number.getAttribute("aria-describedby") ?? "")
    .split(" ")
    .map((id) => document.getElementById(id)?.textContent);
  expect(described).toContain(t("field.missing"));
  // A field error stays at its field: nothing goes above the form.
  expect(within(form).queryByRole("alert")).toBeNull();
  expect(within(form).getByLabelText(t("order_form.title")).getAttribute("aria-invalid")).toBeNull();
});

test("staff can create master cannot", async () => {
  renderAt("/orders/new", { ...ROUTES, "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } } });
  const form = await screen.findByRole("form", { name: t("screen.order_new") });
  expect(within(form).getByRole("button", { name: t("order_form.submit") })).toBeTruthy();
  vi.unstubAllGlobals();
  cleanup();
  renderAt("/orders/new", { ...ROUTES, "GET /auth/me": { status: 200, body: { ...authMe, role: "master" } } });
  expect(await screen.findByText(t("auth.master_stub"))).toBeTruthy();
  expect(screen.queryByRole("form", { name: t("screen.order_new") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("order_form.submit") })).toBeNull();
});

test("sections editor round trips", async () => {
  const calls = renderAt(`${ORDER}/edit`, { ...ROUTES, [`PUT ${ORDER}/sections`]: { status: 200, body: [] } });
  const editor = await screen.findByRole("region", { name: t("sections_editor.title") });
  const end = await within(editor).findByLabelText(cell(t("sections_editor.planned_end"), 1));
  fireEvent.change(end, { target: { value: "2026-12-04" } });
  await userEvent.setup().click(within(editor).getByRole("button", { name: t("editor.save") }));
  // The array goes back as it was read: same names and values, completed_at (read-only) taken off, one date changed.
  const expected: Record<string, unknown>[] = orderSections.map((row) =>
    Object.fromEntries(Object.entries(row).filter(([key]) => key !== "completed_at")),
  );
  expected[0] = { ...expected[0], planned_end: "2026-12-04" };
  await waitFor(() => expect(bodies(calls, `PUT ${ORDER}/sections`)).toEqual([expected]));
  expect(await within(editor).findByText(t("editor.saved"))).toBeTruthy();
});

test("cost kinds from enum", async () => {
  const calls = renderAt(`${ORDER}/edit`, { ...ROUTES, [`PUT ${ORDER}/cost-lines`]: { status: 200, body: [] } });
  const editor = await screen.findByRole("region", { name: t("cost_lines_editor.title") });
  expect(within(editor).queryByRole("link", { name: t("cost_lines_editor.cutting_link") })).toBeNull();
  const kind = await within(editor).findByLabelText(cell(t("cost_lines_editor.kind"), 1));
  const values = within(kind)
    .getAllByRole("option")
    .map((option) => (option as HTMLOptionElement).value);
  // CostKind of the server, in its order.
  expect(values).toEqual(["materials", "purchased", "subcontract", "logistics"]);
  const user = userEvent.setup();
  await user.selectOptions(kind, "purchased");
  await user.click(within(editor).getByRole("button", { name: t("editor.save") }));
  // CostLineInput is kind and amount only: id and note of the read lines are taken off.
  const expected = costLines.map((line) => ({ kind: line.kind, amount: line.amount }));
  expected[0] = { kind: "purchased", amount: costLines[0]?.amount ?? "" };
  await waitFor(() => expect(bodies(calls, `PUT ${ORDER}/cost-lines`)).toEqual([expected]));
});

test("cutting line stays out of the editor", async () => {
  const cutting = {
    id: "00000000-0000-4000-8000-000000000599",
    kind: "materials",
    amount: "1.00",
    note: "Раскрой: со стыками",
    source: "cutting",
  };
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`GET ${ORDER}/cost-lines`]: { status: 200, body: [...costLines, cutting] },
    [`PUT ${ORDER}/cost-lines`]: { status: 200, body: [] },
  });
  const editor = await screen.findByRole("region", { name: t("cost_lines_editor.title") });
  await within(editor).findByLabelText(cell(t("cost_lines_editor.kind"), 1));
  expect(editor.textContent).toContain(
    `${t("cost_lines_editor.cutting_summary_start", { note: cutting.note, amount: "1,00 ₽" })}${t("cost_lines_editor.cutting_link")}${t("cost_lines_editor.cutting_summary_end")}`,
  );
  expect(within(editor).getByRole("link", { name: t("cost_lines_editor.cutting_link") }).getAttribute("href")).toBe(
    `${ORDER}?tab=materials`,
  );
  const user = userEvent.setup();
  await user.click(within(editor).getByRole("button", { name: t("editor.save") }));
  // The server keeps the cutting line itself: the PUT carries the manual lines only.
  const expected = costLines.map((line) => ({ kind: line.kind, amount: line.amount }));
  await waitFor(() => expect(bodies(calls, `PUT ${ORDER}/cost-lines`)).toEqual([expected]));
});

test("stages shares error on form", async () => {
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`PUT ${ORDER}/payment-stages`]: { status: 422, body: { error: "shares_must_sum_to_one" } },
  });
  const editor = await screen.findByRole("region", { name: t("stages_editor.title") });
  const share = await within(editor).findByLabelText(cell(t("stages_editor.share"), 1));
  const user = userEvent.setup();
  await user.clear(share);
  await user.type(share, "50");
  await user.click(within(editor).getByRole("button", { name: t("editor.save") }));
  const alert = await within(editor).findByRole("alert");
  expect(alert.textContent).toContain(t("errors.shares_must_sum_to_one"));
  // An error without a field stays above the form: no field is marked.
  expect(editor.querySelectorAll('[aria-invalid="true"]')).toHaveLength(0);
  // The body is {name, share, due_date}: id, position and amount of the read stages are taken off.
  expect(bodies(calls, `PUT ${ORDER}/payment-stages`)).toEqual([
    paymentStages.map((stage, index) => ({
      name: stage.name,
      share: index === 0 ? "0.5" : "0.7",
      due_date: stage.due_date,
    })),
  ]);
});

test("stages are edited in percent and go as shares", async () => {
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`GET ${ORDER}/payment-stages`]: {
      status: 200,
      body: [{ ...paymentStages[0], share: "0.1250" }, { ...paymentStages[1], share: "0.8750" }],
    },
    [`PUT ${ORDER}/payment-stages`]: { status: 200, body: [] },
  });
  const editor = await screen.findByRole("region", { name: t("stages_editor.title") });
  const first = await within(editor).findByLabelText<HTMLInputElement>(cell(t("stages_editor.share"), 1));
  const second = within(editor).getByLabelText<HTMLInputElement>(cell(t("stages_editor.share"), 2));
  // Shares read from the server are shown as percents to edit.
  expect([first.value, second.value]).toEqual(["12,5", "87,5"]);
  expect(editor.textContent).toContain(t("stages_editor.share_hint"));
  const user = userEvent.setup();
  await user.clear(first);
  await user.type(first, "30");
  await user.clear(second);
  await user.type(second, "70");
  await user.click(within(editor).getByRole("button", { name: t("editor.save") }));
  await waitFor(() =>
    expect(bodies(calls, `PUT ${ORDER}/payment-stages`)).toEqual([
      paymentStages.map((stage, index) => ({ name: stage.name, share: index === 0 ? "0.3" : "0.7", due_date: stage.due_date })),
    ]),
  );
  expect(await within(editor).findByText(t("editor.saved"))).toBeTruthy();
});

test("a third of a hundred in three stages goes as 0.3333 + 0.3333 + 0.3334", async () => {
  const last = paymentStages[1] as (typeof paymentStages)[number];
  const stages = [...paymentStages, { ...last, id: "00000000-0000-4000-8000-000000000403", position: 2, name: "Сдача" }];
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`GET ${ORDER}/payment-stages`]: { status: 200, body: stages },
    [`PUT ${ORDER}/payment-stages`]: { status: 200, body: [] },
  });
  const editor = await screen.findByRole("region", { name: t("stages_editor.title") });
  await within(editor).findByLabelText(cell(t("stages_editor.share"), 1));
  const user = userEvent.setup();
  for (const [row, percent] of [[1, "33,33"], [2, "33,33"], [3, "33,34"]] as const) {
    const input = within(editor).getByLabelText<HTMLInputElement>(cell(t("stages_editor.share"), row));
    await user.clear(input);
    await user.type(input, percent);
  }
  await user.click(within(editor).getByRole("button", { name: t("editor.save") }));
  const shares = ["0.3333", "0.3333", "0.3334"];
  await waitFor(() =>
    expect(bodies(calls, `PUT ${ORDER}/payment-stages`)).toEqual([
      stages.map((stage, index) => ({ name: stage.name, share: shares[index], due_date: stage.due_date })),
    ]),
  );
});

test("stages that do not make 100 % are refused in percent words", async () => {
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`PUT ${ORDER}/payment-stages`]: { status: 422, body: { error: "shares_must_sum_to_one" } },
  });
  const editor = await screen.findByRole("region", { name: t("stages_editor.title") });
  const second = await within(editor).findByLabelText<HTMLInputElement>(cell(t("stages_editor.share"), 2));
  const user = userEvent.setup();
  await user.clear(second);
  await user.type(second, "60");
  await user.click(within(editor).getByRole("button", { name: t("editor.save") }));
  const alert = await within(editor).findByRole("alert");
  expect(alert.textContent).toContain("100 %");
  // The typed shares stay as typed.
  expect(second.value).toBe("60");
  expect(bodies(calls, `PUT ${ORDER}/payment-stages`)).toEqual([
    paymentStages.map((stage, index) => ({ name: stage.name, share: index === 0 ? "0.3" : "0.6", due_date: stage.due_date })),
  ]);
});

test("a stage percent with more than two places stays at its cell", async () => {
  const calls = renderAt(`${ORDER}/edit`);
  const editor = await screen.findByRole("region", { name: t("stages_editor.title") });
  const first = await within(editor).findByLabelText(cell(t("stages_editor.share"), 1));
  const user = userEvent.setup();
  await user.clear(first);
  await user.type(first, "30,125");
  await user.click(within(editor).getByRole("button", { name: t("editor.save") }));
  await waitFor(() => expect(first.getAttribute("aria-invalid")).toBe("true"));
  expect(bodies(calls, `PUT ${ORDER}/payment-stages`)).toEqual([]);
});

test("estimate import multipart", async () => {
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`POST ${ORDER}/estimate-import`]: { status: 200, body: { sections: 3, cost_lines: 4 } },
  });
  const block = await screen.findByRole("region", { name: t("estimate.title") });
  const file = new File(["estimate"], "smeta.csv", { type: "text/csv" });
  const user = userEvent.setup();
  await user.upload(within(block).getByLabelText(t("estimate.file")), file);
  const sectionReads = () => calls.filter((call) => call.key === `GET ${ORDER}/sections`).length;
  await waitFor(() => expect(sectionReads()).toBe(1));
  await user.click(within(block).getByRole("button", { name: t("estimate.submit") }));
  const done = t("estimate.done", { sections: tp("estimate.sections", 3), cost_lines: tp("estimate.cost_lines", 4) });
  expect(await within(block).findByText(done)).toBeTruthy();
  const post = calls.find((call) => call.key === `POST ${ORDER}/estimate-import`);
  const body = post?.init?.body;
  expect(body).toBeInstanceOf(FormData);
  expect(((body as FormData).get("file") as File).name).toBe("smeta.csv");
  // The browser writes the multipart boundary itself: the client must not set a content type.
  expect(new Headers(post?.init?.headers).get("Content-Type")).toBeNull();
  // The import replaced the plan and the cost lines: the editors read them again.
  await waitFor(() => expect(sectionReads()).toBe(2));
});

test("template link", async () => {
  renderAt(`${ORDER}/edit`);
  const link = await screen.findByRole("link", { name: t("estimate.template") });
  expect(link.getAttribute("href")).toBe("/api/v1/templates/estimate.xlsx");
});

test("close order asks confirmation", async () => {
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`POST ${ORDER}/status`]: { status: 200, body: { ...order, status: "closed" } },
  });
  const posted = () => calls.filter((call) => call.key === `POST ${ORDER}/status`);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: t("order_status.to_closed") }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(t("order_status.confirm_title", { number: order.number }))).toBeTruthy();
  expect(posted()).toHaveLength(0);
  await user.click(within(dialog).getByRole("button", { name: t("order_status.cancel") }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(posted()).toHaveLength(0);
  await user.click(screen.getByRole("button", { name: t("order_status.to_closed") }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("order_status.confirm") }));
  await waitFor(() => expect(bodies(calls, `POST ${ORDER}/status`)).toEqual([{ status: "closed" }]));
});

test("activate asks confirmation", async () => {
  // A draft goes into work and never back: the move asks first, like closing.
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`GET ${ORDER}`]: { status: 200, body: { ...order, status: "draft" } },
    [`POST ${ORDER}/status`]: { status: 200, body: { ...order, status: "active" } },
  });
  const posted = () => calls.filter((call) => call.key === `POST ${ORDER}/status`);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: t("order_status.to_active") }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(t("order_status.activate_title", { number: order.number }))).toBeTruthy();
  expect(within(dialog).getByText(t("order_status.activate_text"))).toBeTruthy();
  expect(posted()).toHaveLength(0);
  await user.click(within(dialog).getByRole("button", { name: t("order_status.cancel") }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(posted()).toHaveLength(0);
  await user.click(screen.getByRole("button", { name: t("order_status.to_active") }));
  await user.click(
    within(await screen.findByRole("dialog")).getByRole("button", { name: t("order_status.activate_confirm") }),
  );
  await waitFor(() => expect(bodies(calls, `POST ${ORDER}/status`)).toEqual([{ status: "active" }]));
});

test("invoice from stage", async () => {
  const calls = renderAt(`${ORDER}/edit`, {
    ...ROUTES,
    [`POST ${ORDER}/invoices`]: { status: 201, body: { id: "00000000-0000-4000-8000-000000000601" } },
  });
  const editor = await screen.findByRole("region", { name: t("stages_editor.title") });
  const invoice = await within(editor).findByRole("button", { name: t("stages_editor.invoice_for", { name: STAGE.name }) });
  await userEvent.setup().click(invoice);
  await waitFor(() => expect(bodies(calls, `POST ${ORDER}/invoices`)).toEqual([{ payment_stage_id: STAGE.id }]));
  const urls = vi.mocked(fetch).mock.calls.map(([input]) => String(input));
  expect(urls).toContain(`/api/v1/orders/${order.id}/invoices`);
  // After 201 the card opens on its invoices tab.
  const tab = await screen.findByRole("tab", { name: t("order.tab.invoices") });
  expect(tab.getAttribute("aria-selected")).toBe("true");
  // The card of an order that is not closed offers the edit link to owner and staff.
  const edit = await screen.findByRole("link", { name: t("order.edit") });
  expect(edit.getAttribute("href")).toBe(`${ORDER}/edit`);
});
