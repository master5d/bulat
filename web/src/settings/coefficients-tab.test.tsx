import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import coefficients from "../test/fixtures/coefficients.json";
import shop from "../test/fixtures/shop.json";

const ADDED = { id: "00000000-0000-4000-8000-000000001303", valid_from: "2026-12-01", payroll_charges: "0.3000", overhead: "0.1250" };

function renderTab(routes: StubRoutes) {
  setToken("owner-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /shop": { status: 200, body: shop },
    "GET /coefficients": { status: 200, body: coefficients },
    ...routes,
  });
  render(
    <MemoryRouter initialEntries={["/settings?tab=coefficients"]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

function bodies(calls: StubCall[]): unknown[] {
  return calls.filter((call) => call.key === "POST /coefficients").map((call) => JSON.parse(String(call.init?.body)));
}

async function fill(charges: string, overhead: string) {
  const user = userEvent.setup();
  const form = await screen.findByRole("form", { name: t("settings.coefficients.new") });
  await user.type(within(form).getByLabelText(t("settings.coefficients.valid_from")), "2026-12-01");
  await user.type(within(form).getByLabelText(t("settings.coefficients.payroll_charges")), charges);
  await user.type(within(form).getByLabelText(t("settings.coefficients.overhead")), overhead);
  await user.click(within(form).getByRole("button", { name: t("settings.coefficients.add") }));
  return form;
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("percents go to the server as shares and the table shows percents", async () => {
  const calls = renderTab({ "POST /coefficients": { status: 201, body: ADDED } });
  const table = await screen.findByRole("table", { name: t("settings.coefficients.title") });
  // The pilot error: a share of 0.30 is shown as 30 %, not 3000 %.
  expect(table.textContent).toContain("30 %");
  expect(table.textContent).toContain("30,2 %");
  expect(table.textContent).not.toContain("3000");
  // "0,3" is 0,3 % (not 30 %): the hint says so at both fields.
  expect(screen.getAllByText(t("settings.coefficients.share_hint"))).toHaveLength(2);
  expect(t("settings.coefficients.share_hint")).toContain("0,3 — это 0,3 %");
  await fill("30", "0,3");
  await waitFor(() =>
    expect(bodies(calls)).toEqual([{ valid_from: "2026-12-01", payroll_charges: "0.3", overhead: "0.003" }]),
  );
});

test("more than two places of a percent stays in the form without a send", async () => {
  const calls = renderTab({ "POST /coefficients": { status: 201, body: ADDED } });
  const form = await fill("12,345", "12,5");
  const charges = within(form).getByLabelText(t("settings.coefficients.payroll_charges"));
  await waitFor(() => expect(charges.getAttribute("aria-invalid")).toBe("true"));
  expect(bodies(calls)).toEqual([]);
});

test("a server refusal above 500 % is said at the field and the typed text stays", async () => {
  renderTab({
    "POST /coefficients": {
      status: 422,
      body: {
        error: "invalid_request",
        detail: [{ loc: ["body", "payroll_charges"], type: "less_than_equal", msg: "Input should be less than or equal to 5" }],
      },
    },
  });
  const form = await fill("501", "40");
  const charges = within(form).getByLabelText<HTMLInputElement>(t("settings.coefficients.payroll_charges"));
  await waitFor(() => expect(charges.getAttribute("aria-invalid")).toBe("true"));
  expect(charges.value).toBe("501");
  expect(within(form).getByLabelText<HTMLInputElement>(t("settings.coefficients.overhead")).value).toBe("40");
  expect(within(form).queryByRole("alert")).toBeNull();
  // The words name the bound in percent, not a general "does not fit".
  expect(t("settings.coefficients.less_than_equal")).toBe("Не больше 500 %.");
  expect(within(form).getByText(t("settings.coefficients.less_than_equal"))).toBeTruthy();
  expect(within(form).queryByText(t("field.invalid"))).toBeNull();
});

test("a server refusal below 0 % is said at the field in percent words", async () => {
  renderTab({
    "POST /coefficients": {
      status: 422,
      body: {
        error: "invalid_request",
        detail: [{ loc: ["body", "overhead"], type: "greater_than_equal", msg: "Input should be greater than or equal to 0" }],
      },
    },
  });
  const form = await fill("30", "-1");
  const overhead = within(form).getByLabelText<HTMLInputElement>(t("settings.coefficients.overhead"));
  await waitFor(() => expect(overhead.getAttribute("aria-invalid")).toBe("true"));
  expect(t("settings.coefficients.greater_than_equal")).toBe("Не меньше 0 %.");
  expect(within(form).getByText(t("settings.coefficients.greater_than_equal"))).toBeTruthy();
  expect(within(form).queryByRole("alert")).toBeNull();
});
