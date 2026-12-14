import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { stubFetch } from "../test/fetch-stub";
import { ReadinessBlock } from "./readiness-block";

afterEach(() => vi.unstubAllGlobals());
function show(body: unknown) {
  stubFetch({ "GET /settings/offer-readiness": { status: 200, body } });
  render(<MemoryRouter><ReadinessBlock /></MemoryRouter>);
}
test("готовность показывает одну строку со значком", async () => {
  show({ ready: true, items: [] });
  const label = await screen.findByText("Готово к расчёту и КП");
  expect(label.parentElement?.querySelector("svg")).toBeTruthy();
});
test("показывает пункты в порядке ответа, реквизиты и ссылки по кодам", async () => {
  const codes = ["tariffs_empty", "operations_empty", "material_rules_empty", "legal_entity_none", "legal_requisites_incomplete", "other"];
  const items = codes.map((code, i) => ({ code, scope: i === 4 ? "legal_entity" : "shop", entity_id: i === 4 ? "123" : null, entity_name: i === 4 ? "Демо ООО" : null, missing: i === 4 ? ["address", "bik", "demo_field"] : [], where: "/incorrect", what: `Пункт ${i}` }));
  show({ ready: false, items });
  const region = await screen.findByRole("region", { name: "Отчёт готовности" });
  const list = within(region).getAllByRole("list")[0]!;
  const rows = Array.from(list.children) as HTMLElement[];
  expect(rows.map(row => row.querySelector("span")?.textContent)).toEqual([
    "Задать тарифы за тонну", "Задать операции и ставки", "Задать правила материалов",
    "Добавить юрлицо цеха", "Заполнить реквизиты юрлица", "Неизвестный пункт: other",
  ]);
  expect(within(region).queryByText(/Пункт \d/)).toBeNull();
  expect(rows[4]?.textContent).toContain("Демо ООО");
  expect(within(rows[4]!).getByText("Не хватает:")).not.toBeNull();
  expect(within(rows[4]!).getAllByRole("listitem").map(li => li.textContent))
    .toEqual(["адрес", "БИК", "Не задано: demo_field"]);
  expect(rows.map(row => within(row).getByRole("link").getAttribute("href"))).toEqual(["/settings?tab=tariffs", "/settings?tab=quote-operations", "/settings?tab=materials", "/settings", "/settings?tab=requisites", "/settings"]);
  expect(within(rows[4]!).getByRole("link").textContent).toBe("Открыть настройки");
  expect(screen.getByText("Не хватает для расчёта и КП").parentElement?.querySelector("svg")).toBeTruthy();
});

test.each(["legal_requisites_incomplete", "other", "tariffs_empty"])("ссылка юрлица с кодом %s ведёт на реквизиты, цеха — на тарифы", async (code) => {
  show({ ready: false, items: [
    { code, scope: "legal_entity", entity_id: "123", entity_name: "Демо ООО", missing: [] },
    { code: "tariffs_empty", scope: "shop", entity_id: null, entity_name: null, missing: [] },
  ] });
  const region = await screen.findByRole("region", { name: "Отчёт готовности" });
  expect(within(region).getByRole("link", { name: "Открыть настройки" }).getAttribute("href"))
    .toBe("/settings?tab=requisites");
  expect(within(region).getByRole("link", { name: "Задать в настройках" }).getAttribute("href"))
    .toBe("/settings?tab=tariffs");
});

test("предупреждения готовности видны и при ready, выпуск не блокируют (план 40)", async () => {
  show({ ready: true, items: [], warnings: [
    { code: "legal_tax_id_missing", scope: "legal_entity", entity_id: "123", entity_name: "Демо ООО", missing: ["tax_id"] },
    { code: "future_warning", scope: "shop", entity_id: null, entity_name: null, missing: [] },
  ] });
  const region = await screen.findByRole("region", { name: "Отчёт готовности" });
  expect(within(region).getByText("Готово к расчёту и КП")).toBeTruthy();
  const list = within(region).getByRole("list", { name: "Предупреждения" });
  const rows = within(list).getAllByRole("listitem");
  expect(rows.map((row) => row.textContent)).toEqual([
    "ИНН юрлица не указан: документы выйдут без ИНН — Демо ООО",
    "Предупреждение: future_warning",
  ]);
  for (const row of rows) expect(row.querySelector("svg")).toBeTruthy();
});

test("ответ без warnings (старый сервер) не ломает отчёт", async () => {
  show({ ready: true, items: [] });
  await screen.findByText("Готово к расчёту и КП");
  expect(screen.queryByRole("list", { name: "Предупреждения" })).toBeNull();
});
