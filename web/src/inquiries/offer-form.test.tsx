import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import fixtures from "../test/fixtures/offers.json";
import { stubFetch as stubApiFetch, type StubRoutes } from "../test/fetch-stub";
import { OfferForm } from "./offer-form";
import { OfferTab } from "./offer-tab";
import type { Offer } from "./offers-api";

const draft: Offer = { ...fixtures.versions[1] as Offer, status: "draft", issued_at: null, revision: 7 };
const issued = fixtures.versions[1] as Offer;
const put = `PUT /offers/${draft.id}`;

function stubFetch(routes: StubRoutes) {
  return stubApiFetch({ "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } }, ...routes });
}

beforeEach(() => { stubFetch({}); });
afterEach(() => { vi.unstubAllGlobals(); });

function showForm(offer = draft, onSaved = vi.fn()) {
  return render(<OfferForm offer={offer} onSaved={onSaved} />);
}

function showTab(offers: Offer[], canWrite = true, onReload = vi.fn()) {
  return render(<MemoryRouter><OfferTab inquiryId={draft.inquiry_id} offers={offers} canWrite={canWrite} onReload={onReload} /></MemoryRouter>);
}

test("draft fields are prefilled with exact API values and VAT is shown in percent", () => {
  showForm();
  for (const [label, value] of [["Цена без НДС", "123456.78"], ["Ставка НДС", "20"],
    ["Действует до", "2026-12-15"], ["Срок изготовления", "Изготовление за 14 дней"],
    ["Примечание", "Демонстрационное предложение, версия 3"]]) {
    expect((screen.getByLabelText(label!) as HTMLInputElement).value).toBe(value);
  }
  expect(screen.getByText("В процентах: 20 — это 20 %.")).not.toBeNull();
  expect(screen.getAllByLabelText("Доля, %").map((input) => (input as HTMLInputElement).value)).toEqual(["50.00", "50.00"]);
  expect(screen.getAllByLabelText("Дни").map((input) => (input as HTMLInputElement).value)).toEqual(["0", "14"]);
});

test("save sends revision and only changed fields, normalizing comma decimal text", async () => {
  const user = userEvent.setup();
  const onSaved = vi.fn();
  const calls = stubFetch({ [put]: { status: 200, body: { ...draft, price_net: "1250.25", revision: 8 } } });
  showForm(draft, onSaved);
  await user.clear(screen.getByLabelText("Цена без НДС"));
  await user.type(screen.getByLabelText("Цена без НДС"), "1 250,25");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(calls.map(({ key }) => key)).toEqual([put]);
  expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ revision: 7, price_net: "1250.25" });
});

test("clearing nullable fields sends null and reverted edits are omitted", async () => {
  const user = userEvent.setup();
  const calls = stubFetch({ [put]: { status: 200, body: { ...draft, note: null, revision: 8 } } });
  showForm();
  await user.type(screen.getByLabelText("Срок изготовления"), "!");
  await user.keyboard("{Backspace}");
  await user.clear(screen.getByLabelText("Примечание"));
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ revision: 7, note: null });
});

test("VAT percent goes as the share and validity edits are sent exactly; optional lead time can be cleared", async () => {
  const user = userEvent.setup();
  const calls = stubFetch({ [put]: { status: 200, body: { ...draft, revision: 8 } } });
  showForm();
  await user.clear(screen.getByLabelText("Ставка НДС"));
  await user.type(screen.getByLabelText("Ставка НДС"), "22");
  await user.clear(screen.getByLabelText("Действует до"));
  await user.type(screen.getByLabelText("Действует до"), "2027-01-15");
  await user.clear(screen.getByLabelText("Срок изготовления"));
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ revision: 7, vat_rate: "0.22", valid_until: "2027-01-15", lead_time: null });
});

test("payment stages can be added and removed; the sum hint does not block server validation", async () => {
  const user = userEvent.setup();
  const calls = stubFetch({ [put]: { status: 422, body: { error: "offer_terms_invalid", detail: { reason: "sum_not_100", sum: "90" } } } });
  showForm();
  expect(screen.getByText("Сумма долей: 100 %")).not.toBeNull();
  await user.click(screen.getByRole("button", { name: "Добавить этап" }));
  expect(screen.getAllByLabelText("Доля, %")).toHaveLength(3);
  await user.type(screen.getAllByLabelText("Доля, %")[2]!, "10,00");
  await user.clear(screen.getAllByLabelText("Дни")[2]!);
  await user.type(screen.getAllByLabelText("Дни")[2]!, "30");
  await user.click(screen.getAllByRole("button", { name: "Удалить этап" })[0]!);
  await user.clear(screen.getAllByLabelText("Доля, %")[0]!);
  await user.type(screen.getAllByLabelText("Доля, %")[0]!, "80.00");
  expect(screen.getByText("Сумма долей: 90 % — должна быть 100 %")).not.toBeNull();
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ revision: 7, payment_terms: [{ share: "80.00", days: 14 }, { share: "10.00", days: 30 }] });
  expect(await screen.findByText("Проверьте условия и этапы оплаты КП.")).not.toBeNull();
});

test("409 preserves values and the original revision through parent reloads; reread explicitly resets", async () => {
  const user = userEvent.setup();
  const fresh = { ...draft, price_net: "999.00", revision: 8 };
  const onSaved = vi.fn();
  const calls = stubFetch({ [put]: { status: 409, body: { error: "offer_revision_conflict" } },
    [`GET /offers/${draft.id}`]: { status: 200, body: fresh } });
  const view = showForm(draft, onSaved);
  await user.clear(screen.getByLabelText("Цена без НДС"));
  await user.type(screen.getByLabelText("Цена без НДС"), "777,00");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(await screen.findByRole("button", { name: "Перечитать" })).not.toBeNull();
  view.rerender(<OfferForm offer={fresh} onSaved={onSaved} />);
  expect((screen.getByLabelText("Цена без НДС") as HTMLInputElement).value).toBe("777,00");
  expect(calls).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(JSON.parse(String(calls[1]!.init?.body)).revision).toBe(7);
  await user.click(screen.getByRole("button", { name: "Перечитать" }));
  await waitFor(() => expect((screen.getByLabelText("Цена без НДС") as HTMLInputElement).value).toBe("999.00"));
  expect(calls[2]!.key).toBe(`GET /offers/${draft.id}`);
  expect(screen.queryByRole("button", { name: "Перечитать" })).toBeNull();
  await user.type(screen.getByLabelText("Примечание"), "!");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(JSON.parse(String(calls[3]!.init?.body))).toEqual({ revision: 8, note: `${draft.note}!` });
});

test("failed reread preserves typed values and leaves the retry available", async () => {
  const user = userEvent.setup();
  stubFetch({ [put]: { status: 409, body: { error: "offer_revision_conflict" } },
    [`GET /offers/${draft.id}`]: { status: 503, body: { error: "unavailable" } } });
  showForm();
  await user.type(screen.getByLabelText("Примечание"), "!");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  await user.click(await screen.findByRole("button", { name: "Перечитать" }));
  expect(await screen.findByRole("alert")).not.toBeNull();
  expect((screen.getByLabelText("Примечание") as HTMLTextAreaElement).value).toBe(`${draft.note}!`);
  expect(screen.getByRole("button", { name: "Перечитать" })).not.toBeNull();
});

test.each([
  ["invalid_price", null, "Цена без НДС"],
  ["invalid_vat_rate", null, "Ставка НДС"],
  ["invalid_request", [{ loc: ["body", "price_net"], type: "decimal_parsing" }], "Цена без НДС"],
  ["invalid_request", [{ loc: ["body", "payment_terms", 0, "share"], type: "decimal_parsing" }], "Доля, %"],
] as const)("server %s errors are associated with the appropriate field", async (error, detail, label) => {
  const user = userEvent.setup();
  stubFetch({ [put]: { status: 422, body: { error, detail } } });
  showForm();
  await user.type(screen.getByLabelText("Примечание"), "!");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  const input = screen.getAllByLabelText(label)[0]!;
  await waitFor(() => expect(input.getAttribute("aria-invalid")).toBe("true"));
  expect(document.getElementById(input.getAttribute("aria-describedby")!.split(" ").at(-1)!)?.textContent).toBeTruthy();
});

test("published offers have no form, and draft editors are restricted to office users", () => {
  const view = showForm(issued);
  expect(screen.queryByRole("textbox")).toBeNull();
  view.unmount();
  const readonly = showTab([draft], false);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button", { name: "Новая версия" })).toBeNull();
  readonly.unmount();
  showTab([draft]);
  expect(screen.getByLabelText("Цена без НДС")).not.toBeNull();
});

test.each([{ offers: [] }, { offers: [issued] }])("new version posts null VAT and reloads, including an empty list ($offers.length)", async ({ offers }) => {
  const user = userEvent.setup();
  const onReload = vi.fn();
  const post = `POST /inquiries/${draft.inquiry_id}/offers`;
  const calls = stubFetch({ [post]: { status: 201, body: draft } });
  showTab(offers, true, onReload);
  await user.dblClick(screen.getByRole("button", { name: "Новая версия" }));
  await waitFor(() => expect(onReload).toHaveBeenCalledTimes(1));
  expect(calls.map(({ key }) => key)).toEqual(offers.length > 0 ? ["GET /shop", post] : [post]);
  expect(JSON.parse(String(calls.at(-1)!.init?.body))).toEqual({ vat_rate: null });
});

test("any existing draft replaces new version even while another version is selected", async () => {
  const user = userEvent.setup();
  showTab([{ ...draft, id: "demo-draft", version: 4 }, issued]);
  await user.click(within(screen.getByRole("list", { name: "Версии КП" })).getAllByRole("button")[1]!);
  expect(screen.queryByRole("button", { name: "Новая версия" })).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
});

test("a concurrent draft creation error is visible and reloads the version list", async () => {
  const user = userEvent.setup();
  const onReload = vi.fn();
  stubFetch({ [`POST /inquiries/${draft.inquiry_id}/offers`]: { status: 409, body: { error: "offer_draft_exists" } } });
  const view = showTab([], true, onReload);
  await user.click(screen.getByRole("button", { name: "Новая версия" }));
  expect(await screen.findByRole("alert")).not.toBeNull();
  expect(onReload).toHaveBeenCalledTimes(1);
  view.rerender(<MemoryRouter><OfferTab inquiryId={draft.inquiry_id} offers={[draft]} canWrite onReload={onReload} /></MemoryRouter>);
  expect(screen.queryByRole("button", { name: "Новая версия" })).toBeNull();
  expect((screen.getByLabelText("Цена без НДС") as HTMLInputElement).value).toBe(draft.price_net);
});

test.each(["offer_not_draft", "offer_stale", "unknown_offer_conflict"])("409 %s preserves edits until an explicit reread", async (error) => {
  const user = userEvent.setup();
  const onSaved = vi.fn();
  const fresh = { ...draft, revision: 8, note: "Свежие условия" };
  const calls = stubFetch({ [put]: { status: 409, body: { error } },
    [`GET /offers/${draft.id}`]: { status: 200, body: fresh } });
  showForm(draft, onSaved);
  await user.type(screen.getByLabelText("Примечание"), "!");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(await screen.findByRole("alert")).not.toBeNull();
  expect((screen.getByLabelText("Примечание") as HTMLTextAreaElement).value).toBe(`${draft.note}!`);
  expect(calls.map(({ key }) => key)).toEqual([put]);
  expect(onSaved).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Перечитать" }));
  await waitFor(() => expect((screen.getByLabelText("Примечание") as HTMLTextAreaElement).value).toBe("Свежие условия"));
  expect(calls.map(({ key }) => key)).toEqual([put, `GET /offers/${draft.id}`]);
  expect(onSaved).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: "Перечитать" })).toBeNull();
});

test("removing a payment stage clears only payment errors and preserves other field errors", async () => {
  const user = userEvent.setup();
  stubFetch({ [put]: { status: 422, body: { error: "invalid_request", detail: [
    { loc: ["body", "price_net"], type: "decimal_parsing" },
    { loc: ["body", "vat_rate"], type: "decimal_parsing" },
    { loc: ["body", "valid_until"], type: "date_parsing" },
    { loc: ["body", "payment_terms"], type: "value_error" },
    { loc: ["body", "payment_terms", 0, "share"], type: "decimal_parsing" },
    { loc: ["body", "payment_terms", 1, "days"], type: "int_parsing" },
  ] } } });
  showForm();
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  const otherFields = ["Цена без НДС", "Ставка НДС", "Действует до"];
  await waitFor(() => expect(screen.getByLabelText("Цена без НДС").getAttribute("aria-invalid")).toBe("true"));
  const messages = otherFields.map((label) => {
    const control = screen.getByLabelText(label);
    expect(control.getAttribute("aria-invalid")).toBe("true");
    return control.getAttribute("aria-describedby");
  });
  expect(screen.getByLabelText("Этапы оплаты").getAttribute("aria-invalid")).toBe("true");
  expect(screen.getAllByLabelText("Доля, %")[0]!.getAttribute("aria-invalid")).toBe("true");
  expect(screen.getAllByLabelText("Дни")[1]!.getAttribute("aria-invalid")).toBe("true");
  await user.click(screen.getAllByRole("button", { name: "Удалить этап" })[0]!);
  expect(screen.getAllByLabelText("Доля, %")).toHaveLength(1);
  expect(screen.getByLabelText("Доля, %").getAttribute("aria-invalid")).toBeNull();
  expect(screen.getByLabelText("Дни").getAttribute("aria-invalid")).toBeNull();
  expect(screen.getByLabelText("Этапы оплаты").getAttribute("aria-invalid")).toBeNull();
  for (const [index, label] of otherFields.entries()) {
    const control = screen.getByLabelText(label);
    expect(control.getAttribute("aria-invalid")).toBe("true");
    expect(control.getAttribute("aria-describedby")).toBe(messages[index]);
    expect(document.getElementById(messages[index]!.split(" ").at(-1)!)?.textContent).toBeTruthy();
  }
});

test.each([
  { code: "price_outside_quote", label: "Цена без НДС" },
  { code: "invalid_vat_rate", label: "Ставка НДС" },
  { code: "offer_terms_invalid", label: "Этапы оплаты" },
])("server $code is placed at its field", async ({ code, label }) => {
  const user = userEvent.setup();
  stubFetch({ [put]: { status: 400, body: { error: code, detail: { reason: "out_of_range" } } } });
  showForm();
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  const control = await screen.findByLabelText(label);
  await waitFor(() => expect(control.getAttribute("aria-invalid")).toBe("true"));
  expect(document.getElementById(control.getAttribute("aria-describedby")!.split(" ").at(-1)!)?.textContent).toBeTruthy();
});

test("422 body paths mark price and individual payment-stage fields", async () => {
  const user = userEvent.setup();
  stubFetch({ [put]: { status: 422, body: { error: "invalid_request", detail: [
    { loc: ["body", "price_net"], type: "decimal_parsing" },
    { loc: ["body", "payment_terms", 1, "days"], type: "int_parsing" },
  ] } } });
  showForm();
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  await waitFor(() => expect(screen.getByLabelText("Цена без НДС").getAttribute("aria-invalid")).toBe("true"));
  expect(screen.getAllByLabelText("Дни")[1]!.getAttribute("aria-invalid")).toBe("true");
  expect(screen.getAllByLabelText("Дни")[0]!.getAttribute("aria-invalid")).toBeNull();
});

test("empty draft fields remain empty and can be saved without invented defaults", async () => {
  const empty = fixtures.samples.find(({ status }) => status === "draft") as Offer;
  const user = userEvent.setup();
  const key = `PUT /offers/${empty.id}`;
  const calls = stubFetch({ [key]: { status: 200, body: empty } });
  showForm(empty);
  for (const label of ["Цена без НДС", "Ставка НДС", "Действует до", "Срок изготовления", "Примечание"]) {
    expect((screen.getByLabelText(label) as HTMLInputElement).value).toBe("");
  }
  expect(screen.queryByLabelText("Доля, %")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ revision: empty.revision });
});

test("save double click sends once and the next save uses the returned revision", async () => {
  const user = userEvent.setup();
  const onSaved = vi.fn();
  const calls = stubFetch({ [put]: { status: 200, body: { ...draft, revision: 8 } } });
  showForm(draft, onSaved);
  await user.dblClick(screen.getByRole("button", { name: "Сохранить" }));
  expect(calls).toHaveLength(1);
  expect(onSaved).toHaveBeenCalledTimes(1);
  await user.type(screen.getByLabelText("Срок изготовления"), "!");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(JSON.parse(String(calls[1]!.init?.body))).toEqual({ revision: 8, lead_time: `${draft.lead_time}!` });
});

test("draft totals show API zero VAT and omit a missing gross amount", () => {
  showForm({ ...draft, vat_rate: "0.0000", vat_amount: "0.00", price_gross: null });
  expect(screen.getByText("Сумма НДС", { selector: "dt" }).nextElementSibling?.textContent).toBe("0,00\u00a0₽");
  expect(screen.queryByText("Цена с НДС", { selector: "dt" })).toBeNull();
});

test("the share total is ordinary text described by every share field", async () => {
  const user = userEvent.setup();
  showForm();
  const hint = screen.getByText("Сумма долей: 100 %");
  expect(hint.getAttribute("role")).toBeNull();
  expect(hint.closest("[aria-live]")).toBeNull();
  expect(hint.id).not.toBe("");
  for (const input of screen.getAllByLabelText("Доля, %")) {
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(hint.id);
  }
  await user.clear(screen.getAllByLabelText("Доля, %")[0]!);
  await user.type(screen.getAllByLabelText("Доля, %")[0]!, "40");
  expect(hint.textContent).toBe("Сумма долей: 90 % — должна быть 100 %");
});

test.each(["", "0", "0,00", "-1", "100.01", "101", "abc", "NaN", "Infinity", "1e2", "33,3.3"])(
  "invalid stage share %s stays at its row without a request", async (share) => {
    const user = userEvent.setup();
    const calls = stubFetch({});
    showForm();
    const inputs = screen.getAllByLabelText("Доля, %");
    await user.clear(inputs[1]!);
    if (share !== "") await user.type(inputs[1]!, share);
    await user.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(calls).toEqual([]);
    expect(inputs[0]!.getAttribute("aria-invalid")).toBeNull();
    expect(inputs[1]!.getAttribute("aria-invalid")).toBe("true");
    const descriptions = inputs[1]!.getAttribute("aria-describedby")!.split(" ");
    expect(descriptions.map((id) => document.getElementById(id)?.textContent)).toContain("Значение не подходит.");
    expect(document.activeElement).toBe(inputs[1]);
    expect((inputs[1] as HTMLInputElement).value).toBe(share);
  },
);

test.each(["50", "33.33", "33,33", "100"])("valid stage share %s reaches server validation", async (share) => {
  const user = userEvent.setup();
  const calls = stubFetch({ [put]: { status: 400, body: { error: "offer_terms_invalid" } } });
  showForm();
  await user.clear(screen.getAllByLabelText("Доля, %")[0]!);
  await user.type(screen.getAllByLabelText("Доля, %")[0]!, share);
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(calls.map(({ key }) => key)).toEqual([put]);
  expect(JSON.parse(String(calls[0]!.init?.body)).payment_terms[0]).toEqual({ share: share.replace(",", "."), days: 0 });
  expect(await screen.findByText("Проверьте условия и этапы оплаты КП.")).not.toBeNull();
});

test("price outside the quote uses the shared offer and order wording at the price field", async () => {
  const user = userEvent.setup();
  stubFetch({ [put]: { status: 400, body: { error: "price_outside_quote" } } });
  showForm();
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  const error = await screen.findByText("Цена вне подтверждённого предрасчёта.");
  expect(screen.getByLabelText("Цена без НДС").getAttribute("aria-describedby")?.split(" ")).toContain(error.closest("[id]")?.id);
});

test("an unchanged VAT percent is not sent; a percent with more than two places stays at the field", async () => {
  const user = userEvent.setup();
  const calls = stubFetch({ [put]: { status: 200, body: { ...draft, revision: 8 } } });
  showForm();
  const vat = screen.getByLabelText("Ставка НДС");
  await user.clear(vat);
  await user.type(vat, "20,00");
  await user.type(screen.getByLabelText("Срок изготовления"), "!");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ revision: 7, lead_time: `${draft.lead_time}!` });
  await user.clear(vat);
  await user.type(vat, "20,125");
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  await waitFor(() => expect(vat.getAttribute("aria-invalid")).toBe("true"));
  expect(calls).toHaveLength(1);
});
