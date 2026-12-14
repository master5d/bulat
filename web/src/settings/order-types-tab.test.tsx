import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { DemoModeProvider } from "../app/demo-mode";
import { AuthProvider } from "../auth/auth-context";
import { t } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import orderTypes from "../test/fixtures/order-types.json";
import { SettingsPage } from "./settings-page";

const [first, second] = [orderTypes[0]!, orderTypes[1]!];
const archived = { id: "archived-demo", name: "Стойки выставки", position: 2, archived: true };

function renderTab(initial = [first, archived, { ...second, position: 3 }]) {
  let types = [...initial];
  const calls = stubFetch({
    "GET /order-types": () => ({ status: 200, body: types }),
    "POST /order-types": (request) => {
      const { name } = JSON.parse(String(request?.body));
      if (types.some((type) => type.name === name)) {
        return { status: 409, body: { error: "order_type_exists" } };
      }
      const added = { id: "added-demo", name, position: types.length + 1, archived: false };
      types.push(added);
      return { status: 201, body: added };
    },
    ...Object.fromEntries(initial.map((type) => [`PATCH /order-types/${type.id}`, (request: RequestInit) => {
      const changes = JSON.parse(String(request.body));
      const index = types.findIndex((item) => item.id === type.id);
      const updated = { ...types[index]!, ...changes };
      types.splice(index, 1);
      types.splice(updated.position - 1, 0, updated);
      types = types.map((item, rank) => ({ ...item, position: rank + 1 }));
      return { status: 200, body: updated };
    }])),
  });
  render(
    <MemoryRouter initialEntries={["/settings?tab=order-types"]}>
      <AuthProvider><DemoModeProvider><SettingsPage /></DemoModeProvider></AuthProvider>
    </MemoryRouter>,
  );
  const bodies = (key: string) => calls.filter((call) => call.key === key).map((call) => JSON.parse(String(call.init?.body)));
  return { user: userEvent.setup(), bodies };
}

async function rowFor(name: string) {
  return within((await screen.findByText(name)).closest("tr")!);
}

afterEach(() => vi.unstubAllGlobals());

test("lists active types, adds a type and shows an API duplicate error", async () => {
  const { user, bodies } = renderTab();
  await rowFor(first.name);
  await rowFor(second.name);
  expect(screen.queryByText(archived.name)).toBeNull();
  const name = screen.getByLabelText("Название нового типа");
  const add = screen.getByRole("button", { name: "Добавить тип" });
  await user.type(name, "Опоры стенда");
  await user.click(add);
  await rowFor("Опоры стенда");
  await user.type(name, first.name);
  await user.click(add);
  expect((await screen.findByRole("alert")).textContent).toContain(t("errors.order_type_exists"));
  expect(bodies("POST /order-types")).toEqual([{ name: "Опоры стенда" }, { name: first.name }]);
});

test("renames and moves a type using positions that include hidden archived types", async () => {
  const { user, bodies } = renderTab();
  const key = `PATCH /order-types/${first.id}`;
  const firstRow = await rowFor(first.name);
  await user.click(firstRow.getByRole("button", { name: "Переименовать" }));
  const input = firstRow.getByLabelText("Название типа");
  await user.clear(input);
  await user.type(input, "Опоры макетов");
  await user.click(firstRow.getByRole("button", { name: "Сохранить" }));
  const renamed = await rowFor("Опоры макетов");
  await user.click(renamed.getByRole("button", { name: "Ниже" }));
  const secondRow = await rowFor(second.name);
  const raised = await rowFor("Опоры макетов");
  expect(secondRow.getByText(second.name).compareDocumentPosition(raised.getByText("Опоры макетов"))
    & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  await user.click(raised.getByRole("button", { name: "Выше" }));
  await rowFor("Опоры макетов");
  expect(bodies(key)).toEqual([{ name: "Опоры макетов" }, { position: 3 }, { position: 2 }]);
});

test("archives a type and restores it from the archive view", async () => {
  const { user, bodies } = renderTab();
  const key = `PATCH /order-types/${first.id}`;
  await user.click((await rowFor(first.name)).getByRole("button", { name: "В архив" }));
  await rowFor(second.name);
  expect(screen.queryByText(first.name)).toBeNull();
  const toggle = screen.getByRole("checkbox", { name: "Показать архив" });
  await user.click(toggle);
  await rowFor(archived.name);
  const archivedRow = await rowFor(first.name);
  expect(archivedRow.getByText("В архиве")).toBeTruthy();
  await user.click(archivedRow.getByRole("button", { name: "Вернуть из архива" }));
  expect((await rowFor(first.name)).queryByText("В архиве")).toBeNull();
  await user.click(toggle);
  expect(screen.queryByText(archived.name)).toBeNull();
  expect(bodies(key)).toEqual([{ archived: true }, { archived: false }]);
});

test("explains an empty list and still offers to add a type", async () => {
  renderTab([]);
  expect(await screen.findByText("Типов заказов пока нет.")).toBeTruthy();
  expect(screen.getByLabelText("Название нового типа")).toBeTruthy();
});
