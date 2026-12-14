import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { clearToken, setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import morning from "../test/fixtures/morning.json";
import { flagText } from "./labels";
import type { IntakeEditView, IntakeView } from "./types";

const id = tonnage.inquiry.id;
const editsKey = `POST /inquiries/${id}/intake/edits`;

afterEach(() => {
  cleanup();
  clearToken();
  vi.unstubAllGlobals();
});

function stepView(): IntakeView {
  return {
    id: "k-step",
    status: "open",
    revision: 1,
    file: { id: "f-step", name: "frame.step", size: 4096, pages: 1 },
    summary: {
      pages: 1,
      unread_pages: [],
      tables: 1,
      unknown_tables: 0,
      rows: 2,
      flagged_rows: 2,
      blocking: 1,
      waiting_model: 0,
      model_failed: 0,
    },
    vision: {},
    tables: [
      {
        id: "t1",
        page: 1,
        title: "STEP",
        kind: "spec",
        header: ["Поз.", "Профиль", "ГОСТ", "Марка стали", "Длина, мм", "Кол-во", "Масса ед., кг", "Масса общ., кг"],
        mapping: { position: 0, profile: 1, standard: 2, steel: 3, length: 4, quantity: 5, weight: 6, total: 7 },
        mapped_by: "step",
        mark: null,
        mark_count: null,
        no_mark: true,
        excluded: false,
        declared_total: null,
        rows: [
          {
            id: "t1r1",
            page: 1,
            cells: ["1", "Уголок 75x75x6", "", "", "1000", "2", "6.890", "13.780"],
            fields: {
              position: "1",
              profile: "Уголок 75x75x6",
              standard: "",
              steel: "",
              length: "1000",
              quantity: "2",
              weight: "6.890",
              total: "13.780",
            },
            origin: "step",
            edited: false,
            confirmed: false,
            excluded: false,
            note: "Уголок 75x75x6 стойка",
            material: "Сталь",
          },
          {
            id: "t1r2",
            page: 1,
            cells: ["2", "-10x200", "", "С255", "400", "1", "6.280", "6.280"],
            fields: {
              position: "2",
              profile: "-10x200",
              standard: "",
              steel: "С255",
              length: "400",
              quantity: "1",
              weight: "6.280",
              total: "6.280",
            },
            origin: "step",
            edited: false,
            confirmed: false,
            excluded: false,
            note: "Пластина опорная",
            material: "Бетон B25",
          },
        ],
      },
    ],
    flags: [
      { code: "steel_missing", blocking: true, table: "t1", row: "t1r1", page: 1 },
      { code: "step_mass_from_geometry", blocking: false, table: "t1", row: "t1r1", page: 1 },
      { code: "step_mass_from_geometry", blocking: false, table: "t1", row: "t1r2", page: 1 },
      { code: "material_not_steel", blocking: false, table: "t1", row: "t1r2", page: 1 },
    ],
    can_accept: false,
    result: null,
  };
}

function renderStepPage(routes: StubRoutes = {}, intake: IntakeView = stepView()) {
  setToken("demo-token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role: "staff" } },
    "GET /reports/morning": { status: 200, body: morning },
    [`GET /inquiries/${id}`]: { status: 200, body: tonnage },
    [`GET /inquiries/${id}/intake`]: { status: 200, body: intake },
    ...routes,
  });
  render(
    <MemoryRouter initialEntries={[`/inquiries/${id}/intake`]}>
      <AuthProvider><AppRoutes /></AuthProvider>
    </MemoryRouter>,
  );
  return calls;
}

test("STEP rows show 'деталь N' instead of 'Стр.', part name from note, and STEP flags", async () => {
  renderStepPage();
  const table = await screen.findByRole("table", { name: "STEP" });
  const section = table.closest("section") as HTMLElement;

  expect(within(section).queryByRole("columnheader", { name: t("intake.col.page") })).toBeNull();
  expect(within(section).getByRole("columnheader", { name: t("intake.col.part") })).toBeTruthy();

  const rows = within(table).getAllByRole("row");
  const first = rows.find((row) => row.textContent?.includes("Уголок 75x75x6 стойка"));
  const second = rows.find((row) => row.textContent?.includes("Пластина опорная"));
  expect(first).toBeTruthy();
  expect(second).toBeTruthy();

  expect(first?.textContent).toContain("деталь 1");
  expect(second?.textContent).toContain("деталь 2");
  expect(within(first as HTMLElement).queryByRole("link")).toBeNull();
  expect(second?.textContent).toContain("Бетон B25");

  expect(first?.textContent).toContain(flagText("step_mass_from_geometry"));
  expect(second?.textContent).toContain(flagText("material_not_steel"));
});

test("button 'Заполнить пустые' sends fill_empty with chosen field and value and updates the table", async () => {
  const user = userEvent.setup();
  const updated: IntakeEditView = {
    ...stepView(),
    revision: 2,
    reset_tables: [],
    remember_skipped: [],
    can_accept: true,
    summary: { ...stepView().summary, blocking: 0 },
    flags: stepView().flags.filter((flag) => flag.code !== "steel_missing"),
    tables: stepView().tables.map((table) => ({
      ...table,
      rows: table.rows.map((row) =>
        row.id === "t1r1"
          ? { ...row, edited: true, fields: { ...row.fields, steel: "С255" } }
          : row,
      ),
    })),
  };
  const calls = renderStepPage({
    [editsKey]: { status: 200, body: updated },
  });

  const table = await screen.findByRole("table", { name: "STEP" });
  const section = table.closest("section") as HTMLElement;

  await user.click(within(section).getByRole("button", { name: "Заполнить пустые" }));
  await user.selectOptions(within(section).getByLabelText(t("intake.fill_empty.field")), "steel");
  await user.type(within(section).getByLabelText(t("intake.fill_empty.value")), "С255");
  await user.click(within(section).getByRole("button", { name: t("intake.fill_empty.submit") }));

  await waitFor(() => {
    const edits = calls.filter(({ key }) => key === editsKey);
    expect(edits).toHaveLength(1);
    expect(JSON.parse(String(edits[0]?.init?.body))).toEqual({
      revision: 1,
      ops: [{ op: "fill_empty", table: "t1", field: "steel", value: "С255" }],
    });
  });

  await waitFor(() => {
    const firstRow = within(table).getAllByRole("row").find((row) => row.textContent?.includes("Уголок 75x75x6 стойка"));
    expect(firstRow?.textContent).toContain("С255");
    expect(firstRow?.textContent).not.toContain(flagText("steel_missing"));
  });
});

test("button 'Заполнить пустые' is hidden on read-only view", async () => {
  renderStepPage({}, { ...stepView(), status: "accepted" });
  const table = await screen.findByRole("table", { name: "STEP" });
  const section = table.closest("section") as HTMLElement;
  expect(within(section).queryByRole("button", { name: "Заполнить пустые" })).toBeNull();
});
