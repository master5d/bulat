import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { type Me } from "../auth/auth-context";
import { isOffice } from "../auth/roles";
import { stubFetch as stubApiFetch, type StubRoutes } from "../test/fetch-stub";
import fixtures from "../test/fixtures/offers.json";
import { OfferActions } from "./offer-actions";
import { OfferTab } from "./offer-tab";
import type { Offer, OfferStatus } from "./offers-api";

const base = fixtures.versions.find(({ status }) => status === "issued") as Offer;
const offer = (status: OfferStatus): Offer => ({ ...base, id: "demo/offer", status, missing: [] });
const path = "/offers/demo%2Foffer";
const labels = ["Выпустить", "Скачать клиентский PDF", "Скачать внутренний PDF", "Скачать xlsx", "Отметить отправленным", "Принято", "Отклонено"];

function stubFetch(routes: StubRoutes) {
  return stubApiFetch({ "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } }, ...routes });
}

beforeEach(() => { stubFetch({}); });

function setup(status: OfferStatus = "issued", routes: StubRoutes = {}, value = offer(status)) {
  const calls = stubFetch(routes);
  const onChanged = vi.fn();
  const view = render(<MemoryRouter><OfferActions offer={value} onChanged={onChanged} /></MemoryRouter>);
  const posts = () => calls.filter(({ key }) => key.startsWith("POST")).map(({ key, init }) => ({
    key, body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
  }));
  return { ...view, calls, posts, onChanged, user: userEvent.setup() };
}

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

test.each([
  ["draft", [labels[0]]],
  ["issued", labels.slice(1)],
  ["sent", [...labels.slice(1, 4), ...labels.slice(5)]],
  ["accepted", labels.slice(1, 4)], ["declined", labels.slice(1, 4)], ["replaced", []],
] as const)("%s exposes exactly its actions", (status, expected) => {
  setup(status);
  expect(screen.queryAllByRole("button").map((button) => button.textContent)).toEqual(expected);
});

test.each([
  ["owner", true], ["staff", true], ["technologist", true], ["master", false], [null, false],
] as [Me["role"], boolean][])("role %s gets write controls: %s (master is foreman, null is worker equivalent)", (role, visible) => {
  render(<MemoryRouter><OfferTab inquiryId={base.inquiry_id} offers={[offer("issued")]}
    canWrite={isOffice(role)} onReload={vi.fn()} /></MemoryRouter>);
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  expect(detail.queryAllByRole("button").map((button) => button.textContent)).toEqual(visible ? labels.slice(1) : []);
});

test("missing fields disable issue and explain known, prefixed and unknown codes", async () => {
  const { user, posts } = setup("draft", {}, { ...offer("draft"), missing: [
    "price_net", "vat_rate", "valid_until", "payment_terms", "legal_entity", "legal.inn", "counterparty_id", "counterparty.address", "future_code",
  ] });
  const issue = screen.getByRole<HTMLButtonElement>("button", { name: "Выпустить" });
  expect(issue.disabled).toBe(true);
  const missing = within(document.getElementById(issue.getAttribute("aria-describedby")!)!);
  expect(missing.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "Не задано: цена без НДС", "Не задано: ставка НДС", "Не задано: действует до", "Не задано: этапы оплаты",
    "Не задано: юридическое лицо", "Не задано: реквизиты юридического лица — ИНН", "Не задано: контрагент",
    "Не задано: реквизиты контрагента — адрес", "Не задано: future_code",
  ]);
  await user.click(issue);
  expect(posts()).toEqual([]);
});

test.each([false, true])("draft keeps the address form after the issue description when issueBlocked is %s", (issueBlocked) => {
  const value = { ...offer("draft"), counterparty_id: "demo-counterparty", missing: ["counterparty.address", "price_net"] };
  render(<MemoryRouter><OfferActions offer={value} issueBlocked={issueBlocked} onChanged={vi.fn()} /></MemoryRouter>);
  const issue = screen.getByRole<HTMLButtonElement>("button", { name: "Выпустить" });
  expect(issue.disabled).toBe(true);
  const description = document.getElementById(issue.getAttribute("aria-describedby")!)!;
  const reason = within(description);
  const items = reason.getAllByRole("listitem");
  expect(items).toHaveLength(2);
  expect(items[0]!.textContent).toBe("Не задано: реквизиты контрагента — адрес");
  expect(items[1]!.textContent).toBe("Не задано: цена без НДС");
  expect(reason.queryByRole("form")).toBeNull();
  expect(reason.queryByRole("textbox")).toBeNull();
  const form = screen.getByRole("form", { name: "Адрес контрагента" });
  expect(description.nextElementSibling).toBe(form);
  expect(within(form).getByRole("textbox", { name: "Адрес контрагента" })).toBeTruthy();
  expect(reason.queryByText("Сохраните изменения перед выпуском") !== null).toBe(issueBlocked);
});

test("address input survives a refresh of the same counterparty and resets when the counterparty changes", async () => {
  const value = { ...offer("draft"), counterparty_id: "demo-counterparty", missing: ["counterparty.address"] };
  const onChanged = vi.fn();
  const onSaved = vi.fn();
  const view = render(<MemoryRouter><OfferActions offer={value} onChanged={onChanged} onRequisitesSaved={onSaved} /></MemoryRouter>);
  const input = screen.getByRole<HTMLInputElement>("textbox", { name: "Адрес контрагента" });
  fireEvent.change(input, { target: { value: "Демо-город, Примерная, 1" } });
  view.rerender(<MemoryRouter><OfferActions offer={{ ...value, note: "Уточнение" }} onChanged={onChanged} onRequisitesSaved={onSaved} /></MemoryRouter>);
  expect(screen.getByRole<HTMLInputElement>("textbox", { name: "Адрес контрагента" }).value).toBe("Демо-город, Примерная, 1");

  const changed = { ...value, counterparty_id: "demo-other-counterparty" };
  const put = "PUT /counterparties/demo-other-counterparty/requisites";
  const calls = stubFetch({ [put]: { status: 200, body: { id: changed.counterparty_id } } });
  view.rerender(<MemoryRouter><OfferActions offer={changed} onChanged={onChanged} onRequisitesSaved={onSaved} /></MemoryRouter>);
  const nextInput = screen.getByRole<HTMLInputElement>("textbox", { name: "Адрес контрагента" });
  expect(nextInput.value).toBe("");
  fireEvent.change(nextInput, { target: { value: "Демо-город, Образцовая, 2" } });
  await userEvent.setup().click(screen.getByRole("button", { name: "Сохранить адрес" }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(calls.map(({ key }) => key)).toEqual([put]);
  expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({ address: "Демо-город, Образцовая, 2" });
});

test.each([null, ""])("draft without a nonempty counterparty id (%j) keeps the address explanation", (counterparty_id) => {
  setup("draft", {}, { ...offer("draft"), counterparty_id, missing: ["counterparty.address", "price_net"] });
  expect(screen.queryByRole("form", { name: "Адрес контрагента" })).toBeNull();
  expect(screen.queryByRole("textbox", { name: "Адрес контрагента" })).toBeNull();
  expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "Не задано: реквизиты контрагента — адрес", "Не задано: цена без НДС",
  ]);
});

test.each([
  { missing: [] }, { missing: ["price_net"] }, { missing: ["counterparty.bank_name"] }, { missing: ["counterparty.address_extra"] },
])(
  "draft without the exact counterparty.address code ($missing) has no address form", ({ missing }) => {
    setup("draft", {}, { ...offer("draft"), counterparty_id: "demo-counterparty", missing });
    expect(screen.queryByRole("form", { name: "Адрес контрагента" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Адрес контрагента" })).toBeNull();
    expect(screen.queryAllByRole("listitem")).toHaveLength(missing.length);
  },
);

test.each(["issued", "sent", "accepted", "declined", "replaced"] as const)(
  "%s never shows the address form even with the missing code and counterparty id", (status) => {
    setup(status, {}, { ...offer(status), counterparty_id: "demo-counterparty", missing: ["counterparty.address"] });
    expect(screen.queryByRole("form", { name: "Адрес контрагента" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Адрес контрагента" })).toBeNull();
  },
);

test.each(["master", null] as Me["role"][])("role %s without write access gets no address form in OfferTab", (role) => {
  const value = { ...offer("draft"), counterparty_id: "demo-counterparty", missing: ["counterparty.address", "price_net"] };
  render(<MemoryRouter><OfferTab inquiryId={value.inquiry_id} offers={[value]}
    canWrite={isOffice(role)} onReload={vi.fn()} /></MemoryRouter>);
  expect(screen.queryByRole("form", { name: "Адрес контрагента" })).toBeNull();
  expect(screen.queryByRole("textbox", { name: "Адрес контрагента" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Сохранить адрес" })).toBeNull();
});

test("OfferTab reloads after saving the selected counterparty address and enables issue after refresh", async () => {
  const value = { ...offer("draft"), counterparty_id: "demo/counterparty", missing: ["counterparty.address"] };
  const address = "Демо-город, улица Примерная, 1";
  const put = "PUT /counterparties/demo%2Fcounterparty/requisites";
  const calls = stubFetch({ [put]: { status: 200, body: { id: value.counterparty_id, requisites: { address } } } });
  const onReload = vi.fn();
  const onAccepted = vi.fn();
  const view = (selected: Offer) => <MemoryRouter><OfferTab inquiryId={selected.inquiry_id} offers={[selected]}
    canWrite onReload={onReload} onAccepted={onAccepted} /></MemoryRouter>;
  const { rerender } = render(view(value));
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Выпустить" }).disabled).toBe(true);
  const form = within(screen.getByRole("form", { name: "Адрес контрагента" }));
  fireEvent.change(form.getByRole("textbox", { name: "Адрес контрагента" }), { target: { value: `  ${address}  ` } });
  expect(onReload).not.toHaveBeenCalled();
  await userEvent.setup().dblClick(form.getByRole("button", { name: "Сохранить адрес" }));
  await waitFor(() => expect(onReload).toHaveBeenCalledTimes(1));
  const writes = calls.filter(({ key }) => !key.startsWith("GET"));
  expect(writes.map(({ key }) => key)).toEqual([put]);
  expect(JSON.parse(String(writes[0]!.init?.body))).toEqual({ address });
  expect(onAccepted).not.toHaveBeenCalled();
  rerender(view({ ...value, missing: [] }));
  expect(screen.queryByRole("form", { name: "Адрес контрагента" })).toBeNull();
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Выпустить" }).disabled).toBe(false);
});

test("issue requires confirmation and posts once without a body, then refreshes", async () => {
  const { user, posts, onChanged } = setup("draft", { [`POST ${path}/issue`]: { status: 200, body: offer("issued") } });
  await user.click(screen.getByRole("button", { name: "Выпустить" }));
  expect(posts()).toEqual([]);
  await user.dblClick(within(screen.getByRole("dialog")).getByRole("button", { name: "Выпустить" }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(posts()).toEqual([{ key: `POST ${path}/issue`, body: undefined }]);
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("all required legal requisites have readable field names", () => {
  setup("draft", {}, { ...offer("draft"), missing: [
    "legal.address", "legal.bank_name", "legal.bank_account", "legal.bik", "legal.signer_name", "legal.signer_title",
  ] });
  expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "Не задано: реквизиты юридического лица — адрес",
    "Не задано: реквизиты юридического лица — наименование банка",
    "Не задано: реквизиты юридического лица — расчётный счёт",
    "Не задано: реквизиты юридического лица — БИК",
    "Не задано: реквизиты юридического лица — ФИО подписанта",
    "Не задано: реквизиты юридического лица — должность подписанта",
  ]);
});

test("cancelling a confirmation sends nothing", async () => {
  const { user, posts } = setup("draft");
  await user.click(screen.getByRole("button", { name: "Выпустить" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Отмена" }));
  expect(posts()).toEqual([]);
  expect(screen.queryByRole("dialog")).toBeNull();
});

test.each(["", "  Отправлено письмом  "])("send accepts optional note %j", async (note) => {
  const { user, posts, onChanged } = setup("issued", { [`POST ${path}/send`]: { status: 200, body: offer("sent") } });
  await user.click(screen.getByRole("button", { name: "Отметить отправленным" }));
  expect(posts()).toEqual([]);
  const dialog = within(screen.getByRole("dialog"));
  if (note) await user.type(dialog.getByRole("textbox", { name: "Примечание" }), note);
  await user.dblClick(dialog.getByRole("button", { name: "Отметить отправленным" }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(posts()).toEqual([{ key: `POST ${path}/send`, body: note ? { note: note.trim() } : {} }]);
});

test.each(["issued", "sent"] as const)("%s accept validates number and links to the returned order after refresh", async (status) => {
  const value = offer(status);
  const accepted = { ...value, status: "accepted" as const, order_id: "demo-order" };
  const { user, posts, onChanged, rerender } = setup(status, {
    [`POST ${path}/accept`]: { status: 201, body: { offer: accepted, order_id: "demo-order" } },
  });
  await user.click(screen.getByRole("button", { name: "Принято" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("Будет создан заказ и этапы оплаты")).toBeTruthy();
  const number = dialog.getByRole("textbox", { name: "Номер заказа" });
  await user.type(number, "   ");
  await user.click(dialog.getByRole("button", { name: "Принято" }));
  expect(number.getAttribute("aria-invalid")).toBe("true");
  expect(dialog.getByText("Заполните поле.")).toBeTruthy();
  expect(posts()).toEqual([]);
  await user.type(number, "ДЕМО-27");
  await user.dblClick(dialog.getByRole("button", { name: "Принято" }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(posts()).toEqual([{ key: `POST ${path}/accept`, body: { number: "ДЕМО-27" } }]);
  expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe("/orders/demo-order");
  rerender(<MemoryRouter><OfferActions offer={accepted} onChanged={onChanged} /></MemoryRouter>);
  expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe("/orders/demo-order");
  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(labels.slice(1, 4));
});

test.each(["issued", "sent"] as const)("%s decline requires a reason, sends once and refreshes", async (status) => {
  const { user, posts, onChanged } = setup(status, { [`POST ${path}/decline`]: { status: 200, body: offer("declined") } });
  await user.click(screen.getByRole("button", { name: "Отклонено" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.click(dialog.getByRole("button", { name: "Отклонено" }));
  expect(dialog.getByRole("textbox", { name: "Причина" }).getAttribute("aria-invalid")).toBe("true");
  expect(posts()).toEqual([]);
  await user.type(dialog.getByRole("textbox", { name: "Причина" }), "  Изменились сроки  ");
  await user.dblClick(dialog.getByRole("button", { name: "Отклонено" }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(posts()).toEqual([{ key: `POST ${path}/decline`, body: { reason: "Изменились сроки" } }]);
});

test("409 already accepted keeps a readable error and links to detail.order_id", async () => {
  const { user, onChanged } = setup("sent", {
    [`POST ${path}/accept`]: { status: 409, body: { error: "offer_already_accepted", detail: { order_id: "existing/order" } } },
  });
  await user.click(screen.getByRole("button", { name: "Принято" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByRole("textbox", { name: "Номер заказа" }), "ДЕМО-27");
  await user.click(dialog.getByRole("button", { name: "Принято" }));
  expect((await screen.findByRole("alert")).textContent).toContain("КП уже принято");
  expect(dialog.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe("/orders/existing%2Forder");
  expect(onChanged).not.toHaveBeenCalled();
});

test("an issue API failure stays in its confirmation without refreshing", async () => {
  const { user, onChanged } = setup("draft", {
    [`POST ${path}/issue`]: { status: 422, body: { error: "offer_incomplete" } },
  });
  await user.click(screen.getByRole("button", { name: "Выпустить" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Выпустить" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Заполните обязательные поля КП");
  expect(screen.getByRole("dialog")).toBeTruthy();
  expect(onChanged).not.toHaveBeenCalled();
});

test("two synchronous submissions while pending send one POST and block closing", async () => {
  const { user, posts, onChanged } = setup("issued", { [`POST ${path}/send`]: { status: 200 } });
  const original = vi.mocked(fetch).getMockImplementation()!;
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  vi.mocked(fetch).mockImplementation(async (input, init) => { const reply = original(input, init); await pending; return reply; });
  await user.click(screen.getByRole("button", { name: "Отметить отправленным" }));
  const form = screen.getByRole("dialog").querySelector("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(posts()).toHaveLength(1);
  expect(within(screen.getByRole("dialog")).getByRole<HTMLButtonElement>("button", { name: "Отмена" }).disabled).toBe(true);
  await user.keyboard("{Escape}");
  expect(screen.getByRole("dialog")).toBeTruthy();
  await act(async () => { finish(); });
  expect(onChanged).toHaveBeenCalledTimes(1);
});

test.each([
  ["issued", "Скачать клиентский PDF", "client", "pdf"],
  ["issued", "Скачать внутренний PDF", "internal", "pdf"],
  ["issued", "Скачать xlsx", "internal", "xlsx"],
  ["sent", "Скачать клиентский PDF", "client", "pdf"],
  ["sent", "Скачать внутренний PDF", "internal", "pdf"],
  ["sent", "Скачать xlsx", "internal", "xlsx"],
  ["accepted", "Скачать клиентский PDF", "client", "pdf"],
  ["declined", "Скачать внутренний PDF", "internal", "pdf"],
] as const)("%s download %s uses blob, exact query, fallback filename and cleans up", async (status, label, kind, format) => {
  const { calls, onChanged } = setup(status, { [`GET ${path}/document`]: { status: 200, body: "demo document" } });
  vi.useFakeTimers();
  const create = vi.fn((_blob: Blob) => "blob:demo");
  const revoke = vi.fn();
  vi.stubGlobal("URL", Object.assign(class extends URL {}, { createObjectURL: create, revokeObjectURL: revoke }));
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: label })); });
  expect(click).toHaveBeenCalledTimes(1);
  expect(calls.map(({ key }) => key)).toEqual([`GET ${path}/document`]);
  expect(String(vi.mocked(fetch).mock.calls[0]![0])).toBe(`/api/v1${path}/document?kind=${kind}&format=${format}`);
  expect(create.mock.calls[0]).toHaveLength(1);
  expect(create.mock.calls[0]![0]).toBeInstanceOf(Blob);
  const link = click.mock.instances[0] as HTMLAnchorElement;
  expect(link.download).toBe(`offer-${base.number}-v${base.version}.${format}`);
  expect(link.href).toBe("blob:demo");
  expect(document.body.contains(link)).toBe(false);
  expect(revoke).not.toHaveBeenCalled();
  await act(async () => { vi.advanceTimersByTime(999); });
  expect(revoke).not.toHaveBeenCalled();
  await act(async () => { vi.advanceTimersByTime(1); });
  expect(revoke).toHaveBeenCalledExactlyOnceWith("blob:demo");
  expect(onChanged).not.toHaveBeenCalled();
});

test.each([
  ['attachment; filename="demo-offer.pdf"', "demo-offer.pdf"],
  ["attachment; filename*=UTF-8''%D0%9A%D0%9F.pdf", "КП.pdf"],
])("download honors Content-Disposition %s", async (header, filename) => {
  const { user } = setup("issued", { [`GET ${path}/document`]: { status: 200 } });
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const response = await original(input, init);
    response.headers.set("Content-Disposition", header);
    return response;
  });
  vi.stubGlobal("URL", Object.assign(class extends URL {}, { createObjectURL: vi.fn(() => "blob:demo"), revokeObjectURL: vi.fn() }));
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  await user.click(screen.getByRole("button", { name: "Скачать клиентский PDF" }));
  await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
  expect((click.mock.instances[0] as HTMLAnchorElement).download).toBe(filename);
});

test("a document 4xx is an ErrorLine and never a downloaded error blob", async () => {
  const { user, onChanged } = setup("issued", {
    [`GET ${path}/document`]: { status: 409, body: { error: "offer_not_issued" } },
  });
  const create = vi.fn();
  vi.stubGlobal("URL", Object.assign(class extends URL {}, { createObjectURL: create, revokeObjectURL: vi.fn() }));
  await user.click(screen.getByRole("button", { name: "Скачать клиентский PDF" }));
  expect((await screen.findByRole("alert")).textContent).toContain("КП ещё не выпущено");
  expect(create).not.toHaveBeenCalled();
  expect(onChanged).not.toHaveBeenCalled();
});

test("OfferTab wires the selected version and reload, preserving acceptance feedback", async () => {
  const value = offer("issued");
  const accepted = { ...value, status: "accepted" as const, order_id: "demo-order" };
  const calls = stubFetch({ [`POST ${path}/accept`]: { status: 201, body: { offer: accepted, order_id: "demo-order" } } });
  const onReload = vi.fn();
  const view = (offers: Offer[]) => <MemoryRouter><OfferTab inquiryId={base.inquiry_id} offers={offers} canWrite onReload={onReload} /></MemoryRouter>;
  const { rerender } = render(view([value]));
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Принято" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByRole("textbox", { name: "Номер заказа" }), "ДЕМО-27");
  await user.click(dialog.getByRole("button", { name: "Принято" }));
  await waitFor(() => expect(onReload).toHaveBeenCalledTimes(1));
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop", `POST ${path}/accept`]);
  rerender(view([accepted]));
  expect(screen.getByRole("link", { name: "Открыть заказ" }).getAttribute("href")).toBe("/orders/demo-order");
});

test.each(["issued", "sent"] as const)("expiry blocks send and accept for %s with an accessible reason", async (status) => {
  const { user, posts } = setup(status, {}, { ...offer(status), expired: true });
  const names = status === "issued" ? [labels[4]!, labels[5]!] : [labels[5]!];
  for (const name of names) {
    const button = screen.getByRole<HTMLButtonElement>("button", { name });
    expect(button.disabled).toBe(true);
    expect(document.getElementById(button.getAttribute("aria-describedby")!)?.textContent)
      .toBe("Срок действия КП истёк; создайте новую версию");
    await user.click(button);
  }
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(posts()).toEqual([]);
});

test("accepting again with the same order number shows the same order on HTTP 200", async () => {
  const accepted = { ...offer("accepted"), order_id: "demo-existing-order" };
  let attempts = 0;
  const { user, posts } = setup("issued", {
    [`POST ${path}/accept`]: () => ++attempts === 1
      ? { status: 502, body: { error: "unexpected_error" } }
      : { status: 200, body: { offer: accepted, order_id: accepted.order_id } },
  });
  await user.click(screen.getByRole("button", { name: "Принято" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByRole("textbox", { name: "Номер заказа" }), "ДЕМО-27");
  await user.click(dialog.getByRole("button", { name: "Принято" }));
  expect(await dialog.findByRole("alert")).not.toBeNull();
  await user.click(dialog.getByRole("button", { name: "Принято" }));
  expect((await screen.findByRole("link", { name: "Открыть заказ" })).getAttribute("href")).toBe("/orders/demo-existing-order");
  expect(screen.queryByRole("alert")).toBeNull();
  const request = { key: `POST ${path}/accept`, body: { number: "ДЕМО-27" } };
  expect(posts()).toEqual([request, request]);
});

test("offer_stale on accept shows only the error without draft advice", async () => {
  const value = offer("issued");
  const calls = stubFetch({ [`POST ${path}/accept`]: { status: 409, body: { error: "offer_stale" } } });
  const onReload = vi.fn();
  render(<MemoryRouter><OfferTab inquiryId={base.inquiry_id} offers={[value]} canWrite onReload={onReload} /></MemoryRouter>);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Принято" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByRole("textbox", { name: "Номер заказа" }), "ДЕМО-28");
  await user.click(dialog.getByRole("button", { name: "Принято" }));
  expect((await dialog.findByRole("alert")).textContent).toBe("Предрасчёт изменился после подтверждения заявки.");
  expect(screen.queryByText(/Пересоздайте|Пересоздать|Подтвердите заявку заново/)).toBeNull();
  expect((dialog.getByLabelText("Номер заказа") as HTMLInputElement).value).toBe("ДЕМО-28");
  expect(calls.filter(({ key }) => key.startsWith("POST")).map(({ key }) => key)).toEqual([`POST ${path}/accept`]);
  expect(onReload).not.toHaveBeenCalled();
});

test("tax id warnings show beside issue but never block it (plan 40)", async () => {
  const { user } = setup("draft", {}, { ...offer("draft"), missing: [], warnings: ["legal.tax_id", "counterparty.tax_id", "future_warning"] });
  const issue = screen.getByRole<HTMLButtonElement>("button", { name: "Выпустить" });
  expect(issue.disabled).toBe(false);
  const list = screen.getByRole("list", { name: "Предупреждения к выпуску" });
  const items = within(list).getAllByRole("listitem");
  expect(items.map((item) => item.textContent)).toEqual([
    "ИНН юрлица не указан: документы выйдут без ИНН",
    "ИНН контрагента не указан: документы выйдут без ИНН",
    "Предупреждение: future_warning",
  ]);
  // Цвет не говорит один: у каждой строки значок и слова.
  for (const item of items) expect(item.querySelector("svg")).toBeTruthy();
  await user.click(issue);
  expect(screen.getByRole("dialog")).toBeTruthy();
});

test("issued offer shows no issue warnings", () => {
  setup("issued", {}, { ...offer("issued"), warnings: ["counterparty.tax_id"] });
  expect(screen.queryByRole("list", { name: "Предупреждения к выпуску" })).toBeNull();
});
