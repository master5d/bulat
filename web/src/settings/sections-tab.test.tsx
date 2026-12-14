import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import sections from "../test/fixtures/sections.json";
import { type Section, SectionsTab } from "./sections-tab";

const LIST: Section[] = sections;
const SECTION = LIST.find((item) => item.position === 1) as Section;
const OTHER = LIST.find((item) => item.position === 2) as Section;
const PUT = `PUT /sections/${SECTION.id}`;
const TITLE = t("settings.sections.edit_title", { name: SECTION.name });

// GET /sections answers with the list as it stands: a successful PUT replaces its row, as the server does.
function setup(put: StubRoutes[string] = { status: 200, body: SECTION }) {
  sessionStorage.clear();
  setToken("demo-token");
  let list = LIST;
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    "GET /sections": () => ({ status: 200, body: list }),
    [PUT]: (init) => {
      const reply = typeof put === "function" ? put(init) : put;
      if (reply.status === 200) list = list.map((item) => (item.id === SECTION.id ? (reply.body as Section) : item));
      return reply;
    },
  });
  render(
    <AuthProvider>
      <SectionsTab />
    </AuthProvider>,
  );
  return { calls, user: userEvent.setup() };
}

function sent(calls: StubCall[], key: string): StubCall[] {
  return calls.filter((call) => call.key === key);
}

function bodies(calls: StubCall[], key: string): unknown[] {
  return sent(calls, key).map((call) => JSON.parse(String(call.init?.body)));
}

function control(form: HTMLElement, label: string): HTMLInputElement {
  return within(form).getByLabelText(label) as HTMLInputElement;
}

async function openEdit(user: ReturnType<typeof userEvent.setup>): Promise<HTMLElement> {
  await user.click(await screen.findByRole("button", { name: t("settings.sections.edit_for", { name: SECTION.name }) }));
  return screen.findByRole("form", { name: TITLE });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

test("edit button opens the form filled with the section", async () => {
  const { user } = setup();
  const form = await openEdit(user);
  expect(screen.getByRole("heading", { name: TITLE })).toBeTruthy();
  expect(control(form, t("settings.sections.name_label")).value).toBe(SECTION.name);
  expect(control(form, t("settings.sections.position_label")).value).toBe(String(SECTION.position));
  expect(control(form, t("settings.sections.people_label")).value).toBe(String(SECTION.people));
  expect(control(form, t("settings.sections.shift_hours")).value).toBe(SECTION.shift_hours);
  expect(control(form, t("settings.sections.planned_rate_label")).value).toBe(SECTION.planned_rate);
  const days = within(form).getByRole("group", { name: t("settings.sections.workdays") });
  const boxes = within(days).getAllByRole("checkbox") as HTMLInputElement[];
  expect(boxes.map((box) => box.checked)).toEqual([0, 1, 2, 3, 4, 5, 6].map((day) => SECTION.workdays.includes(day)));
  expect(control(form, t("settings.sections.auto_approve_label")).checked).toBe(SECTION.auto_approve);
  expect(within(form).getByRole("button", { name: t("settings.sections.save") })).toBeTruthy();
  expect(within(form).getByRole("button", { name: t("settings.sections.cancel") })).toBeTruthy();
  expect(within(form).queryByRole("button", { name: t("settings.sections.create") })).toBeNull();
  // The form of a new section stays as it was.
  expect(screen.getByRole("form", { name: t("settings.sections.new") })).toBeTruthy();
});

// The words read with a control: the texts of the elements of its aria-describedby.
function described(input: HTMLInputElement): string {
  const ids = input.getAttribute("aria-describedby")?.split(" ") ?? [];
  return ids.map((id) => document.getElementById(id)?.textContent ?? "").join(" ");
}

test("rate hint is shown in edit mode only", async () => {
  const { user } = setup();
  const created = await screen.findByRole("form", { name: t("settings.sections.new") });
  const hint = t("settings.sections.rate_edit_hint");
  expect(described(control(created, t("settings.sections.planned_rate_label")))).not.toContain(hint);
  const form = await openEdit(user);
  expect(described(control(form, t("settings.sections.planned_rate_label")))).toContain(hint);
});

test("save sends PUT with the changed field and the table shows the new value", async () => {
  const updated: Section = { ...SECTION, people: 6 };
  const { calls, user } = setup({ status: 200, body: updated });
  const form = await openEdit(user);
  const people = control(form, t("settings.sections.people_label"));
  await user.clear(people);
  await user.type(people, "6");
  await user.click(within(form).getByRole("button", { name: t("settings.sections.save") }));
  await waitFor(() =>
    expect(bodies(calls, PUT)).toEqual([
      {
        name: SECTION.name,
        position: SECTION.position,
        people: 6,
        shift_hours: SECTION.shift_hours,
        workdays: SECTION.workdays,
        auto_approve: SECTION.auto_approve,
        planned_rate: SECTION.planned_rate,
      },
    ]),
  );
  // The list is read again and the form closes.
  await waitFor(() => expect(sent(calls, "GET /sections")).toHaveLength(2));
  await waitFor(() => expect(screen.queryByRole("form", { name: TITLE })).toBeNull());
  const row = (await screen.findByText(SECTION.name)).closest("tr") as HTMLElement;
  await waitFor(() => expect(within(row).getByText("6")).toBeTruthy());
});

test("cancel sends nothing and closes the form", async () => {
  const { calls, user } = setup();
  const form = await openEdit(user);
  await user.type(control(form, t("settings.sections.name_label")), " цех");
  await user.click(within(form).getByRole("button", { name: t("settings.sections.cancel") }));
  expect(screen.queryByRole("form", { name: TITLE })).toBeNull();
  expect(screen.getByRole("table", { name: t("settings.sections.title") })).toBeTruthy();
  expect(sent(calls, PUT)).toEqual([]);
  expect(sent(calls, "GET /sections")).toHaveLength(1);
});

test("taken name stays in the form at the name field", async () => {
  const { calls, user } = setup({ status: 409, body: { error: "conflict" } });
  const form = await openEdit(user);
  const name = control(form, t("settings.sections.name_label"));
  await user.clear(name);
  await user.type(name, OTHER.name);
  await user.click(within(form).getByRole("button", { name: t("settings.sections.save") }));
  await waitFor(() => expect(name.getAttribute("aria-invalid")).toBe("true"));
  expect(within(form).getByText(t("settings.sections.taken"))).toBeTruthy();
  expect(name.value).toBe(OTHER.name);
  expect(screen.getByRole("form", { name: TITLE })).toBe(form);
  expect(sent(calls, "GET /sections")).toHaveLength(1);
});

test("422 at name stays in the form with the typed values", async () => {
  const { user } = setup({
    status: 422,
    body: { error: "invalid_request", detail: [{ loc: ["body", "name"], type: "string_too_short" }] },
  });
  const form = await openEdit(user);
  const people = control(form, t("settings.sections.people_label"));
  await user.clear(people);
  await user.type(people, "7");
  const name = control(form, t("settings.sections.name_label"));
  await user.clear(name);
  await user.type(name, "  ");
  await user.click(within(form).getByRole("button", { name: t("settings.sections.save") }));
  await waitFor(() => expect(name.getAttribute("aria-invalid")).toBe("true"));
  expect(people.value).toBe("7");
  expect(name.value).toBe("  ");
  expect(screen.getByRole("form", { name: TITLE })).toBe(form);
});

test("edit form keeps the typed values when the list read fails", async () => {
  sessionStorage.clear();
  setToken("demo-token");
  let reads = 0;
  const created: Section = { ...OTHER, id: "00000000-0000-4000-8000-0000000000f5", name: "Резка", position: 9 };
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: authMe },
    // The first read shows the list; the read after the new section fails, so the list has no data.
    "GET /sections": () => (++reads === 1 ? { status: 200, body: LIST } : { status: 500, body: { error: "internal" } }),
    "POST /sections": { status: 201, body: created },
  });
  render(
    <AuthProvider>
      <SectionsTab />
    </AuthProvider>,
  );
  const user = userEvent.setup();
  const form = await openEdit(user);
  const people = control(form, t("settings.sections.people_label"));
  await user.clear(people);
  await user.type(people, "7");
  const fresh = screen.getByRole("form", { name: t("settings.sections.new") });
  await user.type(control(fresh, t("settings.sections.name_label")), created.name);
  await user.type(control(fresh, t("settings.sections.position_label")), String(created.position));
  await user.type(control(fresh, t("settings.sections.people_label")), String(created.people));
  await user.type(control(fresh, t("settings.sections.shift_hours")), created.shift_hours);
  await user.type(control(fresh, t("settings.sections.planned_rate_label")), created.planned_rate);
  await user.click(within(fresh).getByRole("button", { name: t("settings.sections.create") }));
  await waitFor(() => expect(sent(calls, "GET /sections")).toHaveLength(2));
  await waitFor(() => expect(screen.queryByRole("table", { name: t("settings.sections.title") })).toBeNull());
  // The section under edit is held by the tab itself: the form and its typed value outlive the failed read.
  expect(screen.getByRole("form", { name: TITLE })).toBe(form);
  expect(people.value).toBe("7");
});
