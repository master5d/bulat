import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { MaterialRulesTab } from "./material-rules-tab";
import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import rules from "../test/fixtures/material-rules.json";

function renderTab(routes: StubRoutes = {}) {
  const calls = stubFetch({
    "GET /settings/material-rules": { status: 200, body: rules },
    "PUT /settings/material-rules": { status: 200, body: rules },
    ...routes,
  });
  const user = userEvent.setup();
  const view = render(<MaterialRulesTab />);
  return { calls, user, unmount: view.unmount };
}

function bodies(calls: StubCall[]): unknown[] {
  return calls
    .filter((call) => call.key === "PUT /settings/material-rules")
    .map((call) => JSON.parse(String(call.init?.body)));
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("opens fixture values and saves a complete body without changing string fields", async () => {
  const { calls, user } = renderTab();
  const form = await screen.findByRole("form", { name: t("settings.material_rules.default") });
  const price = within(form).getByLabelText(t("settings.material_rules.price_per_tonne")) as HTMLInputElement;
  expect(price.value).toBe(rules.default.price_per_tonne);
  expect((within(form).getByLabelText(t("settings.material_rules.stock_lengths_mm")) as HTMLInputElement).value).toBe("12000");
  expect((within(form).getByLabelText(t("settings.material_rules.flat_allowance")) as HTMLInputElement).value).toBe("3");
  await user.clear(price);
  await user.type(price, "91000");
  await user.click(within(form).getByRole("button", { name: t("editor.save") }));
  await waitFor(() =>
    expect(bodies(calls)).toEqual([
      {
        ...rules,
        default: { ...rules.default, price_per_tonne: "91000" },
      },
    ]),
  );
  expect(String(calls.find((call) => call.key === "PUT /settings/material-rules")?.init?.body)).toContain('"flat_allowance":"0.03"');
  expect(await screen.findByText(t("editor.saved"))).toBeTruthy();
  expect(screen.getByText(t("settings.material_rules.stale_hint"))).toBeTruthy();
});

test("adds and removes a profile rule", async () => {
  const { calls, user, unmount } = renderTab();
  await screen.findByRole("form", { name: t("settings.material_rules.default") });
  await user.click(screen.getByRole("button", { name: t("settings.material_rules.add_rule") }));
  const groups = screen.getAllByLabelText(t("settings.material_rules.group")) as HTMLInputElement[];
  await user.type(groups.at(-1) as HTMLInputElement, "I30B1");
  await user.click(screen.getByRole("button", { name: t("editor.save") }));
  await waitFor(() => {
    const body = bodies(calls)[0] as { rules: Array<{ group: string }> };
    expect(body.rules.map((rule) => rule.group)).toEqual([...rules.rules.map((rule) => rule.group), "I30B1"]);
  });

  unmount();
  const removed = renderTab();
  await screen.findByRole("form", { name: t("settings.material_rules.default") });
  await removed.user.click(screen.getAllByRole("button", { name: t("settings.material_rules.remove_rule") })[0] as HTMLElement);
  await removed.user.click(screen.getByRole("button", { name: t("editor.save") }));
  await waitFor(() => {
    const body = bodies(removed.calls)[0] as { rules: Array<{ group: string }> };
    expect(body.rules.map((rule) => rule.group)).toEqual(rules.rules.slice(1).map((rule) => rule.group));
  });
});

test("empty price becomes null and valid stock lengths become numbers", async () => {
  const { calls, user } = renderTab();
  const form = await screen.findByRole("form", { name: t("settings.material_rules.default") });
  const price = within(form).getByLabelText(t("settings.material_rules.price_per_tonne"));
  const lengths = within(form).getByLabelText(t("settings.material_rules.stock_lengths_mm"));
  await user.clear(price);
  await user.clear(lengths);
  await user.type(lengths, "12000, 11700");
  await user.click(within(form).getByRole("button", { name: t("editor.save") }));
  await waitFor(() =>
    expect(bodies(calls)).toEqual([
      {
        ...rules,
        default: { ...rules.default, price_per_tonne: null, stock_lengths_mm: [12000, 11700] },
      },
    ]),
  );
});

test("invalid stock lengths do not leave and a server refusal keeps the draft", async () => {
  const { calls, user } = renderTab({
    "PUT /settings/material-rules": { status: 422, body: { error: "material_rules_invalid" } },
  });
  const form = await screen.findByRole("form", { name: t("settings.material_rules.default") });
  const lengths = within(form).getByLabelText(t("settings.material_rules.stock_lengths_mm")) as HTMLInputElement;
  await user.clear(lengths);
  await user.type(lengths, "12 m");
  await user.click(within(form).getByRole("button", { name: t("editor.save") }));
  expect(lengths.getAttribute("aria-invalid")).toBe("true");
  expect(screen.getByText(t("settings.material_rules.stock_lengths_invalid"))).toBeTruthy();
  expect(bodies(calls)).toEqual([]);

  fireEvent.change(lengths, { target: { value: "12000" } });
  await user.click(within(form).getByRole("button", { name: t("editor.save") }));
  expect(await screen.findByText(t("errors.material_rules_invalid"))).toBeTruthy();
  expect(lengths.value).toBe("12000");
});

test("invalid stock lengths in an added profile rule stay on that rule", async () => {
  const { calls, user } = renderTab();
  const form = await screen.findByRole("form", { name: t("settings.material_rules.default") });
  await user.click(screen.getByRole("button", { name: t("settings.material_rules.add_rule") }));
  const addedLengths = screen.getByLabelText(
    t("editor.cell", { column: t("settings.material_rules.stock_lengths_mm"), row: rules.rules.length + 1 }),
  ) as HTMLInputElement;
  await user.clear(addedLengths);
  await user.type(addedLengths, "12 m");
  await user.click(within(form).getByRole("button", { name: t("editor.save") }));

  await waitFor(() => expect(addedLengths.getAttribute("aria-invalid")).toBe("true"));
  expect(document.activeElement).toBe(addedLengths);
  expect(within(form).getByLabelText(t("settings.material_rules.stock_lengths_mm")).getAttribute("aria-invalid")).toBeNull();
  expect(bodies(calls)).toEqual([]);
});

test("invalid numeric text in a profile rule stays on that rule", async () => {
  const { calls, user } = renderTab();
  const form = await screen.findByRole("form", { name: t("settings.material_rules.default") });
  const kerf = screen.getByLabelText(
    t("editor.cell", { column: t("settings.material_rules.kerf_mm"), row: 2 }),
  ) as HTMLInputElement;
  await user.clear(kerf);
  await user.type(kerf, "three");
  await user.click(within(form).getByRole("button", { name: t("editor.save") }));

  await waitFor(() => expect(kerf.getAttribute("aria-invalid")).toBe("true"));
  expect(document.activeElement).toBe(kerf);
  expect(within(form).getByLabelText(t("settings.material_rules.kerf_mm")).getAttribute("aria-invalid")).toBeNull();
  expect(bodies(calls)).toEqual([]);
});
