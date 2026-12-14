import { getDefaultNormalizer, render, screen, waitFor, within, act } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { formatDateWithYear, formatRub, parseKopecks } from "../lib/format";
import { percentText } from "../lib/percent";
import fixtures from "../test/fixtures/offers.json";
import { stubFetch as stubApiFetch, type StubRoutes } from "../test/fetch-stub";
import { useApi } from "../api/use-api";
import { shopDay } from "../worker/shop-day";
import { OfferStatusBadge } from "./offer-status";
import { OfferTab } from "./offer-tab";
import { type Offer, offerPath, offersPath } from "./offers-api";

const exactText = { normalizer: getDefaultNormalizer({ collapseWhitespace: false }) };
const versions = fixtures.versions as Offer[];

function stubFetch(routes: StubRoutes) {
  return stubApiFetch({ "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } }, ...routes });
}

beforeEach(() => { stubFetch({}); });
afterEach(() => { vi.unstubAllGlobals(); });

function show(offers: Offer[] = versions, canWrite = true) {
  return render(<OfferTab inquiryId={versions[0]!.inquiry_id} canWrite={canWrite} offers={offers} onReload={vi.fn()} />);
}

test("offer paths escape identifiers", () => {
  expect(offersPath("demo/id")).toBe("/inquiries/demo%2Fid/offers");
  expect(offerPath("demo/id")).toBe("/offers/demo%2Fid");
});

test("an empty version list says КП ещё нет", () => {
  show([]);
  expect(screen.getByText("КП ещё нет")).not.toBeNull();
});

test("versions descend by version, select the latest and show dates, prices and labelled status", async () => {
  const user = userEvent.setup();
  const originalOrder = versions.map(({ id }) => id);
  show();
  const list = within(screen.getByRole("list", { name: "Версии КП" }));
  const rows = list.getAllByRole("button");
  expect(rows.map((row) => row.getAttribute("aria-pressed"))).toEqual(["true", "false", "false"]);
  expect(rows.map((row) => within(row).getByText(/ · v\d/).textContent)).toEqual([
    "ДЕМО-КП-27 · v3", "ДЕМО-КП-27 · v2", "ДЕМО-КП-27 · v1",
  ]);
  const sorted = [...versions].sort((a, b) => b.version - a.version);
  for (const [index, offer] of sorted.entries()) {
    const row = within(rows[index]!);
    expect(await row.findByText(formatDateWithYear(shopDay("Europe/Moscow", Date.parse(offer.issued_at!))))).not.toBeNull();
    expect(row.getByText(formatRub(parseKopecks(offer.price_gross!), { kopecks: true }), exactText)).not.toBeNull();
    const status = row.getByText(offer.status === "issued" ? "Выпущено" : "Заменено");
    expect(status.parentElement!.querySelector("svg[aria-hidden=true]")).not.toBeNull();
  }
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v3" })).not.toBeNull();
  expect(screen.getByText("Изготовление за 14 дней")).not.toBeNull();
  await user.click(rows[1]!);
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v2" })).not.toBeNull();
  expect(screen.getByText("Изготовление за 21 день")).not.toBeNull();
  expect(screen.queryByText("Изготовление за 14 дней")).toBeNull();
  expect(rows[1]!.getAttribute("aria-pressed")).toBe("true");
  expect(versions.map(({ id }) => id)).toEqual(originalOrder);
});

test("the selected version shows exact API amounts, payment shares and days, validity and note", () => {
  show();
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  for (const [label, value] of [["Цена без НДС", "123\u00a0456,78\u00a0₽"], ["Сумма НДС", "24\u00a0691,36\u00a0₽"], ["Цена с НДС", "148\u00a0148,14\u00a0₽"]]) {
    expect(detail.getByText(label!, { selector: "dt" }).nextElementSibling?.textContent).toBe(value);
  }
  expect(detail.getByText("Ставка НДС", { selector: "dt" }).nextElementSibling?.textContent).toBe("20\u00a0%");
  expect(detail.getByText(formatDateWithYear("2026-12-15"))).not.toBeNull();
  expect(detail.getByText("Демонстрационное предложение, версия 3")).not.toBeNull();
  expect(detail.getByText("50 % · 0 дн.")).not.toBeNull();
  expect(detail.getByText("50 % · 14 дн.")).not.toBeNull();
});

test.each([
  {
    payment_terms: [{ share: "50.00", days: 0 }, { share: "30.00", days: 10 }, { share: "20.00", days: 20 }],
    expected: ["50 % · 0 дн.", "30 % · 10 дн.", "20 % · 20 дн."],
  },
  {
    payment_terms: [{ share: "33.33", days: 10 }, { share: "66.67", days: 20 }],
    expected: ["33.33 % · 10 дн.", "66.67 % · 20 дн."],
  },
  {
    payment_terms: [{ share: "100.00", days: 10 }],
    expected: ["100 % · 10 дн."],
  },
])("payment stages preserve API shares and days, trim .00 and use the regular font: $expected", ({ payment_terms, expected }) => {
  show([{ ...versions[1]!, payment_terms }]);
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  const stages = detail.getByRole("list");
  expect(within(stages).getAllByRole("listitem").map((stage) => stage.textContent)).toEqual(expected);
  expect(stages.closest(".font-mono")).toBeNull();
  expect(stages.querySelector(".font-mono")).toBeNull();
});

test.each([["0.0000", "0\u00a0%"], ["0.2000", "20\u00a0%"]])("API VAT ratio %s displays as %s", (vat_rate, expected) => {
  show([{ ...versions[1]!, vat_rate: vat_rate! }]);
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  expect(detail.getByText("Ставка НДС", { selector: "dt" }).nextElementSibling?.textContent).toBe(expected);
});

test("fixtures use serialized API ratios, payment shares and draft missing codes", () => {
  for (const offer of [...fixtures.versions, ...fixtures.samples]) {
    if (offer.vat_rate !== null) expect(offer.vat_rate).toMatch(/^0\.(0000|2000)$/);
    for (const stage of offer.payment_terms) expect(stage.share).toMatch(/^\d+\.\d{2}$/);
    if (offer.vat_rate === "0.0000") {
      expect(offer.vat_amount).toBe("0.00");
      expect(offer.price_gross).toBe(offer.price_net);
    }
  }
  expect(fixtures.samples.find(({ status }) => status === "draft")!.missing).toEqual([
    "price_net", "vat_rate", "valid_until", "payment_terms", "counterparty_id",
  ]);
});

test.each([
  ["draft", "Черновик", "text-text-secondary"],
  ["issued", "Выпущено", "text-status-good"],
  ["sent", "Отправлено", "text-status-good"],
  ["accepted", "Принято", "text-status-good"],
  ["declined", "Отклонено", "text-status-critical"],
  ["replaced", "Заменено", "text-text-secondary"],
] as const)("%s has a labelled, coloured icon", (status, label, color) => {
  render(<OfferStatusBadge offer={{ status, expired: false }} />);
  const badge = screen.getByText(label).parentElement!;
  expect(badge.querySelector("svg[aria-hidden=true]")?.classList.contains(color)).toBe(true);
  expect(screen.queryByText("Срок действия истёк")).toBeNull();
});

test.each([["issued", "Выпущено"], ["sent", "Отправлено"]] as const)("expiry is an additional warning alongside %s", (status, label) => {
  show([{ ...versions[1]!, status, expired: true }]);
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  expect(detail.getByText(label)).not.toBeNull();
  expect(detail.getByText("Срок действия истёк").parentElement!.querySelector("svg")?.classList.contains("text-status-warning")).toBe(true);
});

test.each([true, false])("replaced offers are read-only (canWrite=%s)", (canWrite) => {
  show([versions.find(({ status }) => status === "replaced")!], canWrite);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("spinbutton")).toBeNull();
  expect(screen.queryByRole("button", { name: /Изменить|Сохранить|Выпустить/ })).toBeNull();
});

test("a partially empty draft displays missing values without invented prices or dates", () => {
  show([fixtures.samples.find(({ status }) => status === "draft") as Offer], false);
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  for (const label of ["Цена без НДС", "Сумма НДС", "Цена с НДС", "Срок изготовления", "Действует до", "Примечание"]) {
    expect(detail.getByText(label, { selector: "dt" }).nextElementSibling?.textContent).toBe("—");
  }
  expect(detail.queryByText(/₽/)).toBeNull();
});

test.each([
  fixtures.samples.find(({ status }) => status === "draft") as Offer,
  { ...versions[1]!, status: "draft", issued_at: null } as Offer,
])("office draft $id shows the form prefilled from the API", (draft) => {
  show([draft]);
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  for (const [label, value] of [
    ["Цена без НДС", draft.price_net], ["Ставка НДС", draft.vat_rate === null ? null : percentText(draft.vat_rate)], ["Действует до", draft.valid_until],
    ["Срок изготовления", draft.lead_time], ["Примечание", draft.note],
  ]) {
    expect((detail.getByLabelText(label!) as HTMLInputElement).value).toBe(value ?? "");
  }
  expect(detail.queryAllByLabelText("Доля, %").map((input) => (input as HTMLInputElement).value)).toEqual(draft.payment_terms.map(({ share }) => share));
  expect(detail.queryAllByLabelText("Дни").map((input) => (input as HTMLInputElement).value)).toEqual(draft.payment_terms.map(({ days }) => String(days)));
  expect(detail.getByRole("button", { name: "Сохранить" })).not.toBeNull();
});

test("new-version errors clear when selecting a different version", async () => {
  const user = userEvent.setup();
  stubFetch({ [`POST ${offersPath(versions[0]!.inquiry_id)}`]: { status: 503, body: { error: "unavailable" } } });
  show();
  await user.click(screen.getByRole("button", { name: "Новая версия" }));
  expect(await screen.findByRole("alert")).not.toBeNull();
  const rows = within(screen.getByRole("list", { name: "Версии КП" })).getAllByRole("button");
  await user.click(rows[1]!);
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v2" })).not.toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
  await user.click(rows[0]!);
  expect(screen.queryByRole("alert")).toBeNull();
});

test("new-version errors clear after a successful retry", async () => {
  const user = userEvent.setup();
  const onReload = vi.fn();
  let attempts = 0;
  const created: Offer = { ...versions[1]!, id: "demo-retry-draft", version: 4, status: "draft", issued_at: null };
  const post = `POST ${offersPath(created.inquiry_id)}`;
  const calls = stubFetch({ [post]: () => ++attempts === 1
    ? { status: 503, body: { error: "unavailable" } } : { status: 201, body: created } });
  const view = render(<OfferTab inquiryId={created.inquiry_id} canWrite offers={versions} onReload={onReload} />);
  await user.click(screen.getByRole("button", { name: "Новая версия" }));
  expect(await screen.findByRole("alert")).not.toBeNull();
  expect(onReload).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Новая версия" }));
  await waitFor(() => expect(onReload).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop", post, post]);
  view.rerender(<OfferTab inquiryId={created.inquiry_id} canWrite offers={[...versions, created]} onReload={onReload} />);
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v4" })).not.toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

test.each(fixtures.samples)("the $status sample is readable without write controls", (sample) => {
  show([sample as Offer], false);
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  expect(detail.getByRole("heading", { name: `${sample.number} · v${sample.version}` })).not.toBeNull();
  expect(detail.queryByRole("button")).toBeNull();
  expect(detail.queryByRole("textbox")).toBeNull();
  if (sample.price_net !== null) {
    expect(detail.getByText("Цена без НДС", { selector: "dt" }).nextElementSibling?.textContent).toBe("100\u00a0000,00\u00a0₽");
    expect(detail.getByText("Цена с НДС", { selector: "dt" }).nextElementSibling?.textContent).toBe("100\u00a0000,00\u00a0₽");
    expect(detail.getByText("Сумма НДС", { selector: "dt" }).nextElementSibling?.textContent).toBe("0,00\u00a0₽");
  }
});

test("selection survives reload and falls back to the latest when the selected version disappears", async () => {
  const user = userEvent.setup();
  const view = show();
  await user.click(within(screen.getByRole("list", { name: "Версии КП" })).getAllByRole("button")[1]!);
  view.rerender(<OfferTab inquiryId={versions[0]!.inquiry_id} canWrite offers={structuredClone(versions)} onReload={vi.fn()} />);
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v2" })).not.toBeNull();
  view.rerender(<OfferTab inquiryId={versions[0]!.inquiry_id} canWrite offers={versions.filter(({ version }) => version !== 2)} onReload={vi.fn()} />);
  expect(screen.getByRole("heading", { name: "ДЕМО-КП-27 · v3" })).not.toBeNull();
});

const readyDraft: Offer = { ...versions[1]!, status: "draft", issued_at: null, missing: [] };

test.each([true, false])("issue waits for the save response (dirty=%s)", async (dirty) => {
  const user = userEvent.setup();
  const saved = { ...readyDraft, note: "Уточнение поставки", vat_amount: "1.23", price_gross: "456.78" };
  const onReload = vi.fn();
  let respond!: (response: Response) => void;
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => { respond = resolve; })));
  render(<OfferTab inquiryId={saved.inquiry_id} canWrite offers={[readyDraft]} onReload={onReload} />);
  const issue = screen.getByRole<HTMLButtonElement>("button", { name: "Выпустить" });
  expect(issue.disabled).toBe(false);
  if (dirty) {
    const note = screen.getByLabelText("Примечание");
    await user.clear(note);
    await user.type(note, saved.note);
    expect(issue.disabled).toBe(true);
    expect(document.getElementById(issue.getAttribute("aria-describedby")!)?.textContent)
      .toContain("Сохраните изменения перед выпуском");
  }
  await user.click(screen.getByRole("button", { name: "Сохранить" }));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(issue.disabled).toBe(true);
  await act(async () => respond(Response.json(saved)));
  expect(onReload).toHaveBeenCalledTimes(1);
  expect(issue.disabled).toBe(false);
  const detail = within(screen.getByRole("region", { name: "Выбранное КП" }));
  expect(detail.getByText("Сумма НДС", { selector: "dt" }).nextElementSibling?.textContent).toBe("1,23\u00a0₽");
  expect(detail.getByText("Цена с НДС", { selector: "dt" }).nextElementSibling?.textContent).toBe("456,78\u00a0₽");
});

test.each(["issue", "save"])("offer_stale on %s lets the office recreate the draft and reload versions", async (action) => {
  const user = userEvent.setup();
  const list = offersPath(readyDraft.inquiry_id);
  const created = { ...readyDraft, id: "new-demo-draft", version: 4 };
  const post = `POST ${list}`;
  let reads = 0;
  const calls = stubFetch({
    [`GET ${list}`]: () => ({ status: 200, body: ++reads === 1 ? [readyDraft] : [created] }),
    [action === "issue" ? `POST ${offerPath(readyDraft.id)}/issue` : `PUT ${offerPath(readyDraft.id)}`]:
      { status: 409, body: { error: "offer_stale" } },
    [post]: { status: 201, body: created },
  });
  function TabWithVersions() {
    const request = useApi<Offer[]>(list);
    return request.data && <OfferTab inquiryId={readyDraft.inquiry_id} canWrite inquiryConfirmed offers={request.data} onReload={request.reload} />;
  }
  render(<MemoryRouter><TabWithVersions /></MemoryRouter>);
  if (action === "issue") {
    await user.click(await screen.findByRole("button", { name: "Выпустить" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Выпустить" }));
  } else {
    await user.type(await screen.findByLabelText("Примечание"), "Уточнение");
    await user.click(screen.getByRole("button", { name: "Сохранить" }));
  }
  expect((await screen.findByRole("alert")).textContent)
    .toBe("Предрасчёт изменился после подтверждения заявки.");
  await user.click(screen.getByRole("button", { name: "Пересоздать черновик" }));
  expect(calls.some(({ key }) => key === post)).toBe(false);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Пересоздать черновик" }));
  expect(await screen.findByRole("heading", { name: `${created.number} · v4` })).not.toBeNull();
  expect(calls.slice(-2).map(({ key }) => key)).toEqual([post, `GET ${list}`]);
  expect(JSON.parse(String(calls.find(({ key }) => key === post)?.init?.body))).toEqual({ vat_rate: null });
  expect(screen.queryByRole("alert")).toBeNull();
});

test("issue date uses the shop timezone across the UTC day boundary", async () => {
  stubFetch({ "GET /shop": { status: 200, body: { timezone: "Europe/Moscow" } } });
  const issued = { ...versions[1]!, issued_at: "2026-11-28T22:30:00Z" };
  render(<OfferTab inquiryId={issued.inquiry_id} canWrite={false} offers={[issued]} onReload={vi.fn()} />);
  const row = within(screen.getByRole("list", { name: "Версии КП" }));
  const date = await row.findByText("29 ноября 2026 г.");
  expect(date.tagName).toBe("TIME");
  expect(date.getAttribute("datetime")).toBe(issued.issued_at);
  expect(row.queryByText("28 ноября 2026 г.")).toBeNull();
});

test("issued date shows ellipsis and screen reader loading text until the shop responds", async () => {
  let respond!: (response: Response) => void;
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => { respond = resolve; })));
  const issued = { ...versions[1]!, issued_at: "2026-11-28T22:30:00Z" };
  show([issued], false);
  const row = within(within(screen.getByRole("list", { name: "Версии КП" })).getByRole("button"));
  expect(row.getByText("…")).not.toBeNull();
  expect(row.getByText("Загрузка").classList.contains("sr-only")).toBe(true);
  expect(row.queryByText("—")).toBeNull();
  await act(async () => { respond(Response.json({ timezone: "Europe/Moscow" })); });
  expect(row.getByText("29 ноября 2026 г.").tagName).toBe("TIME");
  expect(row.queryByText("…")).toBeNull();
  expect(row.queryByText("Загрузка")).toBeNull();
});

test("a shop error leaves a dash and retry loads the issued date", async () => {
  const user = userEvent.setup();
  let failed = true;
  const calls = stubFetch({ "GET /shop": () => failed
    ? { status: 500, body: { error: "unexpected_error" } }
    : { status: 200, body: { timezone: "Europe/Moscow" } } });
  show([versions[1]!], false);
  const row = within(within(screen.getByRole("list", { name: "Версии КП" })).getByRole("button"));
  const alert = await screen.findByRole("alert");
  expect(row.getByText("—")).not.toBeNull();
  expect(row.queryByText("…")).toBeNull();
  expect(row.queryByText("Загрузка")).toBeNull();
  failed = false;
  await user.click(within(alert).getByRole("button", { name: "Повторить" }));
  expect(await row.findByText(formatDateWithYear(shopDay("Europe/Moscow", Date.parse(versions[1]!.issued_at!))))).not.toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop", "GET /shop"]);
});

test("reopening the offer tab reuses the shop timezone", async () => {
  const calls = stubFetch({});
  const first = show([versions[1]!], false);
  const date = formatDateWithYear(shopDay("Europe/Moscow", Date.parse(versions[1]!.issued_at!)));
  expect(await within(screen.getByRole("list", { name: "Версии КП" })).findByText(date)).not.toBeNull();
  first.unmount();
  show([versions[1]!], false);
  expect(await within(screen.getByRole("list", { name: "Версии КП" })).findByText(date)).not.toBeNull();
  expect(calls.map(({ key }) => key)).toEqual(["GET /shop"]);
});

test("an unissued draft does not request the shop and keeps the date dash", () => {
  const calls = stubFetch({});
  show([{ ...versions[1]!, status: "draft", issued_at: null }], false);
  const row = within(within(screen.getByRole("list", { name: "Версии КП" })).getByRole("button"));
  expect(row.getByText("—")).not.toBeNull();
  expect(row.queryByText("…")).toBeNull();
  expect(row.queryByText("Загрузка")).toBeNull();
  expect(calls).toEqual([]);
});

test("stale advice to confirm the inquiry is hidden from a role that can create but cannot confirm", async () => {
  const user = userEvent.setup();
  stubFetch({ [`POST ${offerPath(readyDraft.id)}/issue`]: { status: 409, body: { error: "offer_stale" } } });
  render(<OfferTab inquiryId={readyDraft.inquiry_id} canWrite canCreate canConfirm={false} inquiryConfirmed={false} offers={[readyDraft]} onReload={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "Выпустить" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Выпустить" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Предрасчёт изменился после подтверждения заявки.");
  expect(screen.queryByText("Подтвердите заявку заново и пересоздайте черновик")).toBeNull();
});

test.each([
  { action: "issue", canCreate: true }, { action: "save", canCreate: true },
  { action: "issue", canCreate: false }, { action: "save", canCreate: false },
])("stale $action on an unconfirmed inquiry shows confirmation advice only with canCreate=$canCreate", async ({ action, canCreate }) => {
  const user = userEvent.setup();
  const calls = stubFetch({
    [action === "issue" ? `POST ${offerPath(readyDraft.id)}/issue` : `PUT ${offerPath(readyDraft.id)}`]:
      { status: 409, body: { error: "offer_stale" } },
  });
  render(<OfferTab inquiryId={readyDraft.inquiry_id} canWrite canCreate={canCreate} inquiryConfirmed={false} offers={[readyDraft]} onReload={vi.fn()} />);
  if (action === "issue") {
    await user.click(screen.getByRole("button", { name: "Выпустить" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Выпустить" }));
  } else {
    await user.type(screen.getByLabelText("Примечание"), "Уточнение");
    await user.click(screen.getByRole("button", { name: "Сохранить" }));
  }
  expect((await screen.findByRole("alert")).textContent).toBe("Предрасчёт изменился после подтверждения заявки.");
  expect(screen.queryByRole("button", { name: "Пересоздать черновик" })).toBeNull();
  expect(screen.queryByText("Подтвердите заявку заново и пересоздайте черновик") !== null).toBe(canCreate);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Выпустить" }).disabled).toBe(true);
  expect(calls.map(({ key }) => key)).toEqual([
    action === "issue" ? `POST ${offerPath(readyDraft.id)}/issue` : `PUT ${offerPath(readyDraft.id)}`,
  ]);
});
