import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { DemoModeProvider } from "../app/demo-mode";
import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { useShopTimezone } from "../inquiries/shop-timezone";
import { formatDate, formatRub, parseKopecks } from "../lib/format";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import actions from "../test/fixtures/actions.json";
import authMe from "../test/fixtures/auth-me.json";
import coefficients from "../test/fixtures/coefficients.json";
import holidays from "../test/fixtures/holidays.json";
import materialRules from "../test/fixtures/material-rules.json";
import payRates from "../test/fixtures/pay-rates.json";
import pieceRates from "../test/fixtures/piece-rates.json";
import quoteOperations from "../test/fixtures/quote-operations.json";
import sections from "../test/fixtures/sections.json";
import shop from "../test/fixtures/shop.json";
import tariffs from "../test/fixtures/tariffs.json";
import workers from "../test/fixtures/workers.json";

// A case the tests rely on must be in the fixture; a missing one fails loudly instead of testing nothing.
function pick<T>(items: readonly T[], wanted: (item: T) => boolean): T {
  const found = items.find(wanted);
  if (found === undefined) throw new Error("fixture case missing");
  return found;
}

const SECTION = pick(sections, (section) => section.position === 1);
const WORKER = pick(workers, (worker) => worker.archived_at === null);
const TAB_IDS = [
  "shop", "requisites", "sections", "workers", "users", "tablets", "coefficients", "materials", "tariffs", "quote-operations",
  "holidays", "order-types", "autonomy",
] as const;
const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;

const ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  "GET /shop": { status: 200, body: shop },
  "GET /sections": { status: 200, body: sections },
  [`GET /sections/${SECTION.id}/piece-rates`]: { status: 200, body: pieceRates },
  "GET /workers": { status: 200, body: workers },
  [`GET /workers/${WORKER.id}/pay-rates`]: { status: 200, body: payRates },
  "GET /coefficients": { status: 200, body: coefficients },
  "GET /settings/material-rules": { status: 200, body: materialRules },
  "GET /settings/tariffs": { status: 200, body: tariffs },
  "GET /settings/operations": { status: 200, body: quoteOperations },
  "GET /holidays": { status: 200, body: holidays },
  "GET /actions": { status: 200, body: actions },
  "GET /block-reasons": { status: 200, body: [] },
};

function renderAt(path: string, routes: StubRoutes = {}) {
  setToken("owner-token");
  const calls = stubFetch({ ...ROUTES, ...routes });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <DemoModeProvider><AppRoutes /></DemoModeProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
  return { calls, user };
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

// A day of a settings history is shown with its year: the history spans years.
function dayText(iso: string): string {
  return shown(t("settings.date", { date: formatDate(iso), year: iso.slice(0, 4) }));
}

// The row of an action in the autonomy table, found by the code of the action.
async function actionRow(name: string): Promise<HTMLElement> {
  return (await screen.findByText(name)).closest("tr") as HTMLElement;
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.removeItem("bulat.demo");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("owner only, including in demo mode", async () => {
  const { calls } = renderAt("/settings", {
    "GET /auth/me": { status: 200, body: { ...authMe, login: "staff1", role: "staff" } },
    "GET /health": { status: 200, body: { status: "ok", version: "test", demo: true } },
  });
  expect(await screen.findByText("ДЕМО — данные выдуманные")).toBeTruthy();
  expect(await screen.findByText(t("errors.role_forbidden"))).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Сбросить демо" })).toBeNull();
  expect(screen.queryByRole("tablist", { name: t("settings.tabs_label") })).toBeNull();
  // The page is not drawn for staff, so none of its reads leaves.
  expect(calls.filter((call) => call.key === "GET /shop" || call.key === "GET /actions")).toEqual([]);
  // Inside the shell the refusal is drawn bare: one main, one logout button (in the header), no settings link for staff.
  expect(screen.getAllByRole("main")).toHaveLength(1);
  expect(screen.getAllByRole("button", { name: t("auth.logout") })).toHaveLength(1);
  const nav = screen.getByRole("navigation", { name: t("nav.label") });
  expect(within(nav).queryByRole("link", { name: t("nav.settings") })).toBeNull();
});

test.each([true, false, undefined])("owner reset button with demo=%s", async (demo) => {
  if (!demo) localStorage.setItem("bulat.demo", "true");
  const { calls } = renderAt("/settings", {
    "GET /health": { status: 200, body: { status: "ok", version: "test", demo } },
  });
  await screen.findByLabelText(t("settings.shop.name"));
  await act(async () => {});
  expect(sent(calls, "GET /health")).toBe(1);
  if (demo) {
    expect(await screen.findByRole("button", { name: "Сбросить демо" })).toBeTruthy();
  } else {
    expect(localStorage.getItem("bulat.demo")).toBe("false");
    expect(screen.queryByRole("button", { name: "Сбросить демо" })).toBeNull();
  }
});

test("tab from query", async () => {
  renderAt("/settings?tab=sections");
  const tablist = await screen.findByRole("tablist", { name: t("settings.tabs_label") });
  const tabs = within(tablist).getAllByRole("tab");
  expect(tabs.map((tab) => tab.textContent)).toEqual(TAB_IDS.map((id) => t(`settings.tab.${id}`)));
  const selected = tabs.filter((tab) => tab.getAttribute("aria-selected") === "true");
  expect(selected.map((tab) => tab.textContent)).toEqual([t("settings.tab.sections")]);
  expect(await screen.findByText(SECTION.name)).toBeTruthy();
  // The command remains necessary for master accounts and worker bindings.
  expect(screen.getByText(t("settings.users_cli"))).toBeTruthy();
  // The owner has the settings in the navigation.
  const nav = screen.getByRole("navigation", { name: t("nav.label") });
  expect(within(nav).getByRole("link", { name: t("nav.settings") })).toBeTruthy();
});

test("materials tab comes after coefficients", async () => {
  renderAt("/settings?tab=materials");
  const tablist = await screen.findByRole("tablist", { name: t("settings.tabs_label") });
  const tabs = within(tablist).getAllByRole("tab");
  expect(tabs.map((tab) => tab.textContent)).toEqual(TAB_IDS.map((id) => t(`settings.tab.${id}`)));
  expect(await screen.findByRole("heading", { name: t("settings.material_rules.title") })).toBeTruthy();
});

test("requisites opens from its query and follows shop in the tabs", async () => {
  const { calls } = renderAt("/settings?tab=requisites", {
    "GET /legal-entities": { status: 200, body: [] },
  });
  expect(await screen.findByRole("tab", { name: "Реквизиты", selected: true })).toBeTruthy();
  const tabs = within(screen.getByRole("tablist", { name: t("settings.tabs_label") })).getAllByRole("tab");
  expect(tabs.map((tab) => tab.textContent)).toEqual(TAB_IDS.map((id) => t(`settings.tab.${id}`)));
  expect(await screen.findByText(t("settings.requisites.none"))).toBeTruthy();
  expect(sent(calls, "GET /legal-entities")).toBe(1);
  expect(sent(calls, "GET /shop")).toBe(0);
});

test("staff cannot open requisites or read legal entities", async () => {
  const { calls } = renderAt("/settings?tab=requisites", {
    "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } },
  });
  expect(await screen.findByText(t("errors.role_forbidden"))).toBeTruthy();
  expect(screen.queryByRole("tablist")).toBeNull();
  expect(sent(calls, "GET /legal-entities")).toBe(0);
});

test("owner opens users after workers from the query", async () => {
  const { calls } = renderAt("/settings?tab=users", { "GET /users": { status: 200, body: [] } });
  const tab = await screen.findByRole("tab", { name: "Пользователи", selected: true });
  const tabs = screen.getAllByRole("tab");
  expect(tabs[tabs.indexOf(tab) - 1]?.textContent).toBe(t("settings.tab.workers"));
  expect(await screen.findByRole("form", { name: "Добавить пользователя" })).toBeTruthy();
  await waitFor(() => expect(sent(calls, "GET /users")).toBe(1));
  expect(sent(calls, "GET /shop")).toBe(0);
});

test("staff cannot open users or send GET /users", async () => {
  const { calls } = renderAt("/settings?tab=users", {
    "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } },
  });
  expect(await screen.findByText(t("errors.role_forbidden"))).toBeTruthy();
  expect(screen.queryByRole("tablist")).toBeNull();
  expect(sent(calls, "GET /users")).toBe(0);
});

test.each([
  ["tariffs", "Тарифы", "GET /settings/tariffs"],
  ["quote-operations", "Операции предрасчёта", "GET /settings/operations"],
])("opens settings tab %s from the query", async (tab, label, request) => {
  const { calls } = renderAt(`/settings?tab=${tab}`);
  expect(await screen.findByRole("tab", { name: label, selected: true })).toBeTruthy();
  await waitFor(() => expect(sent(calls, request)).toBe(1));
});

test("hourly breaks join the list around the lunch and go with the shop save", async () => {
  const { calls, user } = renderAt("/settings", { "PUT /shop": { status: 200, body: { ...shop, id: 1 } } });
  await user.click(await screen.findByRole("button", { name: t("settings.shop.hourly_open") }));
  const hourly = screen.getByRole("group", { name: t("settings.shop.hourly_open") });
  fireEvent.change(within(hourly).getByLabelText(t("settings.shop.hourly_shift_start")), { target: { value: "10:00" } });
  fireEvent.change(within(hourly).getByLabelText(t("settings.shop.hourly_shift_end")), { target: { value: "14:00" } });
  const minutes = within(hourly).getByLabelText(t("settings.shop.hourly_minutes"));
  await user.clear(minutes);
  await user.type(minutes, "70");
  await user.click(within(hourly).getByRole("button", { name: t("settings.shop.hourly_add") }));
  expect((await screen.findByRole("alert")).textContent).toBe(t("settings.shop.hourly_invalid"));
  await user.clear(minutes);
  await user.type(minutes, "5");
  await user.click(within(hourly).getByRole("button", { name: t("settings.shop.hourly_add") }));
  expect(await screen.findByText(t("settings.shop.hourly_added", { count: 3 }))).toBeTruthy();
  await user.click(within(hourly).getByRole("button", { name: t("settings.shop.hourly_add") }));
  expect(await screen.findByText(t("settings.shop.hourly_none"))).toBeTruthy();
  await user.click(screen.getByRole("button", { name: t("settings.shop.save") }));
  await waitFor(() =>
    expect(bodies(calls, "PUT /shop")).toEqual([
      {
        name: shop.name,
        timezone: shop.timezone,
        shift_start: null,
        unpaid_breaks: [
          ["10:55", "11:00"],
          ["11:55", "12:00"],
          ["12:00", "13:00"],
          ["13:55", "14:00"],
        ],
      },
    ]),
  );
});

test("shift start saves in PUT /shop and prefills hourly breaks panel", async () => {
  const { calls, user } = renderAt("/settings", {
    "GET /shop": { status: 200, body: { ...shop, shift_start: "07:30" } },
    "PUT /shop": { status: 200, body: { ...shop, id: 1, shift_start: "08:30" } },
  });
  const shiftStart = (await screen.findByLabelText(t("settings.shop.shift_start"))) as HTMLInputElement;
  expect(shiftStart.value).toBe("07:30");

  await user.click(screen.getByRole("button", { name: t("settings.shop.hourly_open") }));
  const hourly = screen.getByRole("group", { name: t("settings.shop.hourly_open") });
  expect((within(hourly).getByLabelText(t("settings.shop.hourly_shift_start")) as HTMLInputElement).value).toBe("07:30");

  fireEvent.change(shiftStart, { target: { value: "08:30" } });
  await user.click(screen.getByRole("button", { name: t("settings.shop.save") }));
  await waitFor(() =>
    expect(bodies(calls, "PUT /shop")).toEqual([
      { name: shop.name, timezone: shop.timezone, shift_start: "08:30", unpaid_breaks: shop.unpaid_breaks },
    ]),
  );
});

test("shop save sends timezone", async () => {
  const { calls, user } = renderAt("/settings", {
    "PUT /shop": { status: 200, body: { ...shop, id: 1, timezone: "Asia/Yekaterinburg" } },
  });
  const zone = (await screen.findByLabelText(t("settings.shop.timezone"))) as HTMLInputElement;
  expect(zone.value).toBe(shop.timezone);
  await user.clear(zone);
  await user.type(zone, "Asia/Yekaterinburg");
  await user.click(screen.getByRole("button", { name: t("settings.shop.save") }));
  // PUT /shop takes {name, timezone, shift_start, unpaid_breaks}: the start date and the decision term have their own PUT.
  await waitFor(() =>
    expect(bodies(calls, "PUT /shop")).toEqual([
      { name: shop.name, timezone: "Asia/Yekaterinburg", shift_start: null, unpaid_breaks: shop.unpaid_breaks },
    ]),
  );
});

test("successful shop save resets the timezone cache for the next hook mount", async () => {
  let timezone = shop.timezone;
  const { calls, user } = renderAt("/settings", {
    "GET /shop": () => ({ status: 200, body: { ...shop, timezone } }),
    "PUT /shop": () => {
      timezone = "Asia/Yekaterinburg";
      return { status: 200, body: { ...shop, timezone } };
    },
  });
  const first = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(first.result.current.timezone).toBe(shop.timezone));
  first.unmount();
  const zone = await screen.findByLabelText(t("settings.shop.timezone"));
  await user.clear(zone);
  await user.type(zone, "Asia/Yekaterinburg");
  await user.click(screen.getByRole("button", { name: t("settings.shop.save") }));
  expect(await screen.findByText(t("editor.saved"))).toBeTruthy();
  const before = sent(calls, "GET /shop");
  const next = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(next.result.current.timezone).toBe("Asia/Yekaterinburg"));
  expect(sent(calls, "GET /shop")).toBe(before + 1);
});

test("failed shop save preserves the cached timezone", async () => {
  const { calls, user } = renderAt("/settings", {
    "PUT /shop": { status: 500, body: { error: "unexpected_error" } },
  });
  const first = renderHook(() => useShopTimezone(true));
  await waitFor(() => expect(first.result.current.timezone).toBe(shop.timezone));
  first.unmount();
  await user.click(await screen.findByRole("button", { name: t("settings.shop.save") }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  const before = sent(calls, "GET /shop");
  const next = renderHook(() => useShopTimezone(true));
  expect(next.result.current.timezone).toBe(shop.timezone);
  expect(sent(calls, "GET /shop")).toBe(before);
});

test("fresh shop is created from the form", async () => {
  let created = false;
  const { calls, user } = renderAt("/settings", {
    "GET /shop": () => (created ? { status: 200, body: shop } : { status: 404, body: { error: "not_found" } }),
    "PUT /shop": () => {
      created = true;
      return { status: 200, body: { ...shop, id: 1 } };
    },
  });
  // A fresh install has no shop: PUT /shop creates it, so the form starts empty instead of a "not found".
  expect(await screen.findByText(t("settings.shop.missing"))).toBeTruthy();
  expect(screen.queryByText(t("errors.not_found"))).toBeNull();
  // The start date and the term belong to a shop: they wait for it.
  expect(screen.getAllByText(t("settings.shop.after_shop"))).toHaveLength(2);
  expect(screen.queryByLabelText(t("settings.shop.started_on"))).toBeNull();
  const name = screen.getByLabelText(t("settings.shop.name")) as HTMLInputElement;
  expect(name.value).toBe("");
  await user.type(name, shop.name);
  await user.type(screen.getByLabelText(t("settings.shop.timezone")), shop.timezone);
  await user.click(screen.getByRole("button", { name: t("settings.shop.save") }));
  await waitFor(() =>
    expect(bodies(calls, "PUT /shop")).toEqual([
      { name: shop.name, timezone: shop.timezone, shift_start: null, unpaid_breaks: [] },
    ]),
  );
  // The shop is read again: the start date and the term open.
  expect(await screen.findByLabelText(t("settings.shop.started_on"))).toBeTruthy();
  expect(screen.queryByText(t("settings.shop.missing"))).toBeNull();
});

test("started on separate put", async () => {
  const { calls, user } = renderAt("/settings", {
    "PUT /shop/started-on": { status: 200, body: { ...shop, id: 1, started_on: "2026-09-01" } },
  });
  const day = (await screen.findByLabelText(t("settings.shop.started_on"))) as HTMLInputElement;
  expect(day.value).toBe(shop.started_on);
  // A term typed in its own block and not saved is neither sent nor lost when the start date is saved.
  const term = screen.getByLabelText(t("settings.shop.ttl")) as HTMLInputElement;
  await user.clear(term);
  await user.type(term, "14");
  fireEvent.change(day, { target: { value: "2026-09-01" } });
  await user.click(screen.getByRole("button", { name: t("settings.shop.started_on_save") }));
  await waitFor(() => expect(bodies(calls, "PUT /shop/started-on")).toEqual([{ started_on: "2026-09-01" }]));
  expect(sent(calls, "PUT /shop")).toBe(0);
  // The shop is read again (the saved block says so when the read is back); the term block stays as it was.
  expect(await screen.findByText(t("editor.saved"))).toBeTruthy();
  expect(sent(calls, "GET /shop")).toBe(2);
  expect(sent(calls, "PUT /shop/decision-ttl")).toBe(0);
  expect((screen.getByLabelText(t("settings.shop.ttl")) as HTMLInputElement).value).toBe("14");
});

test("decision ttl bounds", async () => {
  const { calls, user } = renderAt("/settings", { "PUT /shop/decision-ttl": { status: 200, body: { days: 365 } } });
  const days = (await screen.findByLabelText(t("settings.shop.ttl"))) as HTMLInputElement;
  expect(days.value).toBe(String(shop.decision_ttl_days));
  const save = screen.getByRole("button", { name: t("settings.shop.ttl_save") });
  for (const value of ["0", "366"]) {
    await user.clear(days);
    await user.type(days, value);
    await user.click(save);
    expect(days.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByText(t("settings.shop.ttl_range"))).toBeTruthy();
  }
  expect(sent(calls, "PUT /shop/decision-ttl")).toBe(0);
  // The bound itself is a valid term: it leaves as an integer.
  await user.clear(days);
  await user.type(days, "365");
  await user.click(save);
  await waitFor(() => expect(bodies(calls, "PUT /shop/decision-ttl")).toEqual([{ days: 365 }]));
});

test("section workdays checkboxes", async () => {
  const created = { ...SECTION, id: "00000000-0000-4000-8000-000000001341", name: "Обварка", position: 4 };
  const { calls, user } = renderAt("/settings?tab=sections", { "POST /sections": { status: 201, body: created } });
  const form = await screen.findByRole("form", { name: t("settings.sections.new") });
  await user.type(within(form).getByLabelText(t("settings.sections.name_label")), "Обварка");
  await user.type(within(form).getByLabelText(t("settings.sections.position_label")), "4");
  await user.type(within(form).getByLabelText(t("settings.sections.people_label")), "3");
  await user.type(within(form).getByLabelText(t("settings.sections.shift_hours")), "8.00");
  await user.type(within(form).getByLabelText(t("settings.sections.planned_rate_label")), "480.00");
  const days = within(form).getByRole("group", { name: t("settings.sections.workdays") });
  const boxes = within(days).getAllByRole("checkbox") as HTMLInputElement[];
  // Seven boxes, Monday first; a new section starts with Monday to Friday.
  expect(boxes.map((box) => box.labels?.[0]?.textContent)).toEqual(WEEKDAYS.map((day) => t(`settings.weekday.${day}`)));
  expect(boxes.map((box) => box.checked)).toEqual([true, true, true, true, true, false, false]);
  await user.click(within(days).getByRole("checkbox", { name: t("settings.weekday.4") }));
  await user.click(within(days).getByRole("checkbox", { name: t("settings.weekday.5") }));
  await user.click(within(form).getByRole("button", { name: t("settings.sections.create") }));
  await waitFor(() =>
    expect(bodies(calls, "POST /sections")).toEqual([
      {
        name: "Обварка",
        position: 4,
        people: 3,
        shift_hours: "8.00",
        workdays: [0, 1, 2, 3, 5],
        auto_approve: false,
        planned_rate: "480.00",
      },
    ]),
  );
});

test("piece rate history newest first", async () => {
  const { user } = renderAt("/settings?tab=sections");
  await user.click(await screen.findByRole("button", { name: t("settings.sections.rates_for", { name: SECTION.name }) }));
  const region = await screen.findByRole("region", { name: t("settings.piece_rates.title_of", { name: SECTION.name }) });
  const table = await within(region).findByRole("table");
  const cells = within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) => Array.from(row.querySelectorAll("td"), (cell) => shown(cell.textContent ?? "")));
  // The server sends the newest first; the cockpit keeps its order.
  const days = pieceRates.map((rate) => rate.valid_from);
  expect(days).toEqual([...days].sort().reverse());
  expect(cells).toEqual(
    pieceRates.map((rate) => [
      dayText(rate.valid_from),
      rate.unit,
      shown(formatRub(parseKopecks(rate.rate), { kopecks: true })),
    ]),
  );
});

test("pay rate amount as string", async () => {
  const key = `POST /workers/${WORKER.id}/pay-rates`;
  const added = { id: "00000000-0000-4000-8000-000000001351", valid_from: "2026-12-01", scheme: "hourly", amount: "350.00" };
  const { calls, user } = renderAt("/settings?tab=workers", { [key]: { status: 201, body: added } });
  await user.click(await screen.findByRole("button", { name: t("settings.workers.rates_for", { name: WORKER.full_name }) }));
  const form = await screen.findByRole("form", { name: t("settings.pay_rates.new") });
  fireEvent.change(within(form).getByLabelText(t("settings.pay_rates.valid_from")), { target: { value: "2026-12-01" } });
  await user.selectOptions(within(form).getByLabelText(t("settings.pay_rates.scheme")), "hourly");
  await user.type(within(form).getByLabelText(t("settings.pay_rates.amount")), "350.00");
  await user.click(within(form).getByRole("button", { name: t("settings.pay_rates.add") }));
  await waitFor(() =>
    expect(bodies(calls, key)).toEqual([{ valid_from: "2026-12-01", scheme: "hourly", amount: "350.00" }]),
  );
  // The amount is a JSON string, never a number.
  expect(String(calls.find((call) => call.key === key)?.init?.body)).toContain('"amount":"350.00"');
});

test("never action locked", async () => {
  renderAt("/settings?tab=autonomy");
  const create = pick(actions, (action) => action.name === "order.create");
  expect(create.never).not.toBeNull();
  const row = await actionRow(create.name);
  const stages = within(row).getByRole("tablist", { name: t("autonomy.stage_for", { title: create.title }) });
  expect(within(stages).getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
    t("autonomy.stage.0"),
    t("autonomy.stage.1"),
  ]);
  expect(within(row).queryByRole("tab", { name: t("autonomy.stage.2") })).toBeNull();
  expect(within(row).queryByRole("button", { name: t("autonomy.stage.2") })).toBeNull();
  // The lock is an icon with words, not a color.
  const never = within(row).getByText(t("autonomy.never"));
  expect(never.parentElement?.querySelector("svg")).not.toBeNull();
});

test("not for agents has no switch", async () => {
  renderAt("/settings?tab=autonomy");
  const human = pick(actions, (action) => action.stage === null);
  const row = await actionRow(human.name);
  expect(within(row).queryByRole("tablist")).toBeNull();
  expect(within(row).queryAllByRole("tab")).toEqual([]);
  expect(within(row).getByText(t("autonomy.not_for_agents"))).toBeTruthy();
});

test("stage arrows move focus only", async () => {
  const key = "PUT /actions/operation.allocate/stage";
  const { calls, user } = renderAt("/settings?tab=autonomy", {
    [key]: { status: 200, body: { name: "operation.allocate", stage: 2 } },
  });
  const allocate = pick(actions, (action) => action.name === "operation.allocate");
  const stages = within(await actionRow(allocate.name)).getAllByRole("tab");
  const picked = () => stages.map((tab) => tab.getAttribute("aria-selected"));
  const before = picked();
  const selected = stages.find((tab) => tab.getAttribute("aria-selected") === "true") as HTMLElement;
  // The stages are the tabs 0, 1, 2 in order: the selected one is the stage of the action.
  expect(stages.indexOf(selected)).toBe(allocate.stage);
  selected.focus();
  // An arrow only moves the focus to the neighbour stage: nothing is selected and nothing leaves.
  await user.keyboard("{ArrowRight}");
  const neighbour = stages[(stages.indexOf(selected) + 1) % stages.length] as HTMLElement;
  expect(document.activeElement).toBe(neighbour);
  expect(picked()).toEqual(before);
  expect(sent(calls, key)).toBe(0);
  // Enter chooses the stage in focus: exactly one PUT with it, then the actions are read again.
  await user.keyboard("{Enter}");
  await waitFor(() => expect(bodies(calls, key)).toEqual([{ stage: stages.indexOf(neighbour) }]));
  await waitFor(() => expect(sent(calls, "GET /actions")).toBe(2));
});

test("stage change puts", async () => {
  const allocate = "PUT /actions/operation.allocate/stage";
  const refused = "PUT /actions/order.create/stage";
  const { calls, user } = renderAt("/settings?tab=autonomy", {
    [allocate]: { status: 200, body: { name: "operation.allocate", stage: 2 } },
    [refused]: { status: 422, body: { error: "action_not_for_agents" } },
  });
  await user.click(within(await actionRow("operation.allocate")).getByRole("tab", { name: t("autonomy.stage.2") }));
  await waitFor(() => expect(bodies(calls, allocate)).toEqual([{ stage: 2 }]));
  await waitFor(() => expect(sent(calls, "GET /actions")).toBe(2));
  // A refusal of the server is said in words above the table, and the actions are read again.
  await user.click(within(await actionRow("order.create")).getByRole("tab", { name: t("autonomy.stage.0") }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(t("errors.action_not_for_agents"));
  expect(alert.compareDocumentPosition(screen.getByRole("table")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  await waitFor(() => expect(sent(calls, "GET /actions")).toBe(3));
  expect(bodies(calls, refused)).toEqual([{ stage: 0 }]);
});
