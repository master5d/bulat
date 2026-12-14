import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { setUnauthorizedHandler } from "../api/client";
import { clearToken, getToken, setToken } from "../auth/session";
import { t } from "../i18n/t";
import { type StubCall, stubFetch } from "../test/fetch-stub";
import intakeView from "../test/fixtures/inquiry-intake.json";
import operations from "../test/fixtures/inquiry-operations.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import { fork, tonnes } from "./format";
import { MetalBlock } from "./metal-block";
import type { InquiryCard } from "./types";

const card = tonnage as InquiryCard;
const basePath = `/inquiries/${card.inquiry.id}`;
const computeLabel = "Рассчитать раскрой";
const downloadLabel = "Скачать потребность, xlsx";
const manualLabel = "Металл суммой, ₽";
const manualSave = "Сохранить сумму";

test("element marks show pricing and hide manual metal", () => {
  const body = manualCard();
  body.metal.elements = [{ mark: "К1", profile: "Двутавр", steel: "С245", total_kg: "1000", price_per_tonne: "50000", price_source: "rule", amount: "52500" }];
  body.metal.km_waste = "0.0500";
  body.quote.metal = [{ label: "metal_elements", origin: "reference", base_min: "57750", base_max: "57750", amount_min: "57750", amount_max: "57750", factored: false, missing: null }];
  renderMetal(body);
  expect(screen.getByText("К1")).toBeTruthy();
  expect(screen.getByText(/по правилу/)).toBeTruthy();
  expect(screen.queryByRole("textbox", { name: manualLabel })).toBeNull();
  const compute = screen.getByRole<HTMLButtonElement>("button", { name: computeLabel });
  expect(compute.disabled).toBe(true);
  expect(compute.title).toBe(t("errors.inquiry_has_no_parts"));
  expect(screen.getByText("С отходом 5 % и наценкой 0 %: 57 750,00 ₽").textContent).toBe("С отходом 5 % и наценкой 0 %: 57 750,00 ₽");
});

test("an element without a price shows a warning and no total", () => {
  const body = manualCard();
  body.metal.elements = [{ mark: "К2", profile: "Лист", steel: "С245", total_kg: "10", price_per_tonne: null, price_source: "none", amount: null }];
  body.quote.metal = [];
  renderMetal(body);
  expect(screen.getByText("нет цены тонны")).toBeTruthy();
  expect(screen.queryByText(/С отходом/)).toBeNull();
});

test("precise element price and tiny mass render", () => {
  const body = manualCard();
  body.metal.elements = [{ mark: "К3", profile: "Лист", steel: "С245", total_kg: "0.0000001", price_per_tonne: "50000.125", price_source: "default", amount: "0.00" }];
  renderMetal(body);
  const row = screen.getByRole("row", { name: /К3/ });
  expect(within(row).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["К3", "Лист", "С245", "0,0", "50 000,125 ₽ · по умолчанию", "0,00 ₽"]);
});

test("unexpected exponential mass and price render as supplied", () => {
  const body = manualCard();
  body.metal.elements = [{ mark: "К4", profile: "Лист", steel: "С245", total_kg: "1E-7", price_per_tonne: "1E-7", price_source: "rule", amount: "0.00" }];
  renderMetal(body);
  const cells = within(screen.getByRole("row", { name: /К4/ })).getAllByRole("cell");
  expect(cells[3]?.textContent).toBe("1E-7 кг");
  expect(cells[4]?.textContent).toBe("1E-7 ₽ · по правилу");
});

test("mixed priced and unpriced marks show their cells and no misleading total", () => {
  const body = manualCard();
  body.metal.elements = [
    { mark: "К1", profile: "Балка", steel: "С245", total_kg: "1000", price_per_tonne: "50000", price_source: "rule", amount: "52500.00" },
    { mark: "К2", profile: "Лист", steel: "С345", total_kg: "10", price_per_tonne: null, price_source: "none", amount: null },
  ];
  body.quote.metal = [{ label: "metal_elements", origin: "reference", base_min: "0.00", base_max: "0.00", amount_min: "0.00", amount_max: "0.00", factored: false, missing: "no_metal_price" }];
  renderMetal(body);
  const first = screen.getByRole("row", { name: /К1/ });
  const second = screen.getByRole("row", { name: /К2/ });
  expect(within(first).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["К1", "Балка", "С245", "1 000,0", "50 000 ₽ · по правилу", "52 500,00 ₽"]);
  expect(within(second).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["К2", "Лист", "С345", "10,0", "—нет цены тонны", "—"]);
  expect(screen.queryByText(/С отходом/)).toBeNull();
});

test("old snapshot without element fields still renders", () => {
  const body = manualCard();
  delete body.metal.elements;
  delete body.metal.km_waste;
  delete body.metal.elements_purchase;
  renderMetal(body);
  expect(screen.getByRole("textbox", { name: manualLabel })).toBeTruthy();
});

function manualCard(manual_amount: string | null = "525.25"): InquiryCard {
  return {
    ...card,
    status: "draft",
    inquiry: { ...card.inquiry, status: "draft", metal_mode: "shop" },
    metal: { ...card.metal, mode: "shop", parts: 0, plan: null, need: [], need_total_t: null, manual_amount },
  };
}

function renderMetal(value = card, canEdit = true, onStale = vi.fn()) {
  const onChanged = vi.fn();
  render(<MemoryRouter><MetalBlock card={value} canEdit={canEdit} onChanged={onChanged} onStale={onStale} /></MemoryRouter>);
  return onChanged;
}

// The block also reads the last intake of the inquiry for its status line; that read is not what these tests count.
function withoutIntakeRead(calls: StubCall[]): string[] {
  return calls.map(({ key }) => key).filter((key) => !key.endsWith("/intake"));
}

function stubObjectURLs() {
  const createObjectURL = vi.fn(() => "blob:test-workbook");
  const revokeObjectURL = vi.fn();
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL = createObjectURL;
    static revokeObjectURL = revokeObjectURL;
  });
  return { createObjectURL, revokeObjectURL };
}

afterEach(() => {
  cleanup();
  clearToken();
  setUnauthorizedHandler(() => {});
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test.each([["1000,50", "1000.50"], ["0", "0"], ["", null]] as const)(
  "saves manual metal input %j as %j with the current revision",
  async (input, amount) => {
    const user = userEvent.setup();
    const body = manualCard();
    const onChanged = renderMetal(body);
    const route = `PUT ${basePath}/metal`;
    const calls = stubFetch({ [route]: { status: 204 } });

    expect(screen.getByText("Ведомости деталей нет — металл вводится вручную")).not.toBeNull();
    const field = screen.getByRole<HTMLInputElement>("textbox", { name: manualLabel });
    expect(field.value).toBe("525.25");
    await user.clear(field);
    if (input !== "") await user.type(field, input);
    await user.click(screen.getByRole("button", { name: manualSave }));

    await waitFor(() => expect(onChanged).toHaveBeenCalledOnce());
    expect(calls.map(({ key }) => key)).toEqual([route]);
    expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({
      mode: "shop", variant: "splice", revision: body.inquiry.revision, manual_amount: amount,
    });
  },
);

test.each(["review", "confirmed"] as const)("the manual amount is read-only in %s", (status) => {
  const body = manualCard("0.00");
  renderMetal({ ...body, status, inquiry: { ...body.inquiry, status } });

  const field = screen.getByRole<HTMLInputElement>("textbox", { name: manualLabel });
  expect(field.value).toBe("0.00");
  expect(field.readOnly).toBe(true);
  expect(screen.queryByRole("button", { name: manualSave })).toBeNull();
});

test("shop metal with a parts list has no manual amount field", () => {
  renderMetal({ ...card, metal: { ...card.metal, mode: "shop" } });
  expect(screen.queryByRole("textbox", { name: manualLabel })).toBeNull();
});

test.each(["operations", "customer"])("shows the metal subtotal for %s without parts", (scenario) => {
  const body = scenario === "operations" ? operations as InquiryCard : {
    ...card,
    metal: { ...card.metal, parts: 0, plan: null, need: [], need_total_t: null },
    quote: { ...card.quote, metal: [] },
  };
  renderMetal(body);

  if (scenario === "customer") expect(screen.queryByRole("textbox", { name: manualLabel })).toBeNull();
  const amount = fork(body.quote.metal_total, body.quote.metal_total);
  expect(screen.getByText("Металл в цене", { selector: "dt" }).nextElementSibling?.textContent).toBe(
    scenario === "customer" ? `${amount}, металл даёт заказчик` : amount,
  );
});

test.each([true, false])("qualifies the server need total only for the selected uncuttable variant (selected: %s)", async (selected) => {
  const body = structuredClone(card);
  const variant = body.metal.plan!.variants.find(({ key }) => (key === body.metal.variant) === selected)!;
  variant.uncuttable = [9];
  renderMetal(body);

  await userEvent.setup().click(screen.getByText("Потребность", { selector: "summary" }));
  const table = within(screen.getByRole("table", { name: "Потребность" }));
  const total = within(table.getByRole("row", { name: /Итого, т/ }));
  expect(total.getByRole("cell", { name: tonnes(tonnage.metal.need_total_t) })).not.toBeNull();
  const warning = total.queryByText("без нераскраиваемых позиций");
  if (selected) {
    expect(warning).not.toBeNull();
    expect(warning!.parentElement?.querySelector(".lucide-triangle-alert")).not.toBeNull();
  } else {
    expect(warning).toBeNull();
  }
});

test.each([
  {
    current: t("inquiry.card.metal.mode.customer"),
    next: t("inquiry.card.metal.mode.shop"),
    body: { mode: "shop", variant: "splice", manual_amount: null },
  },
  {
    current: t("materials.variant.splice"),
    next: t("materials.variant.no_splice"),
    body: { mode: "customer", variant: "no_splice", manual_amount: null },
  },
])("changing to $next preserves the other setting and reloads after the PUT", async ({ current, next, body }) => {
  const user = userEvent.setup();
  const onChanged = renderMetal();
  let finish!: (response: Response) => void;
  const fetchMock = vi.fn((_input: RequestInfo | URL, _init?: RequestInit) =>
    new Promise<Response>((resolve) => { finish = resolve; }),
  );
  vi.stubGlobal("fetch", fetchMock);
  const currentButton = screen.getByRole("button", { name: current, pressed: true });
  const nextButton = screen.getByRole("button", { name: next, pressed: false });

  await user.click(currentButton);
  expect(fetchMock).not.toHaveBeenCalled();
  await user.dblClick(nextButton);
  expect(fetchMock).toHaveBeenCalledOnce();
  const [url, init] = fetchMock.mock.calls[0]!;
  expect(url).toBe(`/api/v1${basePath}/metal`);
  expect(init?.method).toBe("PUT");
  expect(JSON.parse(String(init?.body))).toEqual({ ...body, revision: card.inquiry.revision });
  expect(onChanged).not.toHaveBeenCalled();

  finish(new Response(null, { status: 204 }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledOnce());
});

test("a metal revision conflict is reported to the card without reloading or repeating the PUT", async () => {
  const user = userEvent.setup();
  const onStale = vi.fn();
  const onChanged = renderMetal(card, true, onStale);
  const route = `PUT ${basePath}/metal`;
  const detail = { revision: card.inquiry.revision + 1 };
  const calls = stubFetch({
    [route]: { status: 409, body: { error: "inquiry_stale", detail } },
  });
  await user.click(screen.getByRole("button", { name: t("inquiry.card.metal.mode.shop") }));

  await waitFor(() => expect(onStale).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
    status: 409, code: "inquiry_stale", detail,
  })));
  expect(onChanged).not.toHaveBeenCalled();
  expect(calls.map(({ key }) => key)).toEqual([route]);
});

test.each([
  { button: t("materials.variant.no_splice"), mode: "shop", variant: "no_splice", manual_amount: "0.00" },
  { button: t("inquiry.card.metal.mode.customer"), mode: "customer", variant: "splice", manual_amount: null },
])("changing metal to $button keeps or clears an existing manual amount", async ({ button, ...body }) => {
  const value: InquiryCard = {
    ...card,
    inquiry: { ...card.inquiry, metal_mode: "shop" },
    metal: { ...card.metal, mode: "shop", plan: null, parts: 0, manual_amount: "0.00" },
  };
  renderMetal(value);
  const route = `PUT ${basePath}/metal`;
  const calls = stubFetch({ [route]: { status: 204 } });

  await userEvent.setup().click(screen.getByRole("button", { name: button }));

  expect(calls.map(({ key }) => key)).toEqual([route]);
  expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({ ...body, revision: value.inquiry.revision });
});

test("calculates a missing plan once and disables the button until the POST completes", async () => {
  const user = userEvent.setup();
  const onChanged = renderMetal({ ...card, metal: { ...card.metal, plan: null } });
  let finish!: (response: Response) => void;
  const fetchMock = vi.fn((_input: RequestInfo | URL, _init?: RequestInit) =>
    new Promise<Response>((resolve) => { finish = resolve; }),
  );
  vi.stubGlobal("fetch", fetchMock);
  const button = screen.getByRole<HTMLButtonElement>("button", { name: computeLabel });

  await user.click(button);
  expect(button.disabled).toBe(true);
  await user.click(button);
  expect(fetchMock).toHaveBeenCalledOnce();
  expect(fetchMock).toHaveBeenCalledWith(`/api/v1${basePath}/cutting-plan`, expect.objectContaining({ method: "POST" }));
  expect(onChanged).not.toHaveBeenCalled();

  finish(new Response(null, { status: 204 }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledOnce());
  expect(button.disabled).toBe(false);
});

test("recalculation aborts at 120 seconds, explains the timeout, and allows a retry", async () => {
  vi.useFakeTimers();
  const onChanged = renderMetal();
  const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
    new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), { once: true });
    }),
  );
  vi.stubGlobal("fetch", fetchMock);
  const button = screen.getByRole<HTMLButtonElement>("button", { name: t("materials.recompute") });

  fireEvent.click(button);
  await act(() => vi.advanceTimersByTimeAsync(119_999));
  expect(button.disabled).toBe(true);
  expect(fetchMock.mock.calls[0]?.[1]?.signal?.aborted).toBe(false);
  expect(screen.queryByRole("alert")).toBeNull();

  await act(() => vi.advanceTimersByTimeAsync(1));
  expect(fetchMock.mock.calls[0]?.[1]?.signal?.aborted).toBe(true);
  expect(screen.getByRole("alert").textContent).toContain(t("errors.network_timeout"));
  expect(button.disabled).toBe(false);
  expect(onChanged).not.toHaveBeenCalled();
});

test("explains when parts disappeared after opening the card", async () => {
  const onChanged = renderMetal({ ...operations, metal: { ...operations.metal, parts: 1 } } as InquiryCard);
  const path = `/inquiries/${operations.inquiry.id}/cutting-plan`;
  const calls = stubFetch({ [`POST ${path}`]: { status: 422, body: { error: "inquiry_has_no_parts" } } });

  await userEvent.setup().click(screen.getByRole("button", { name: computeLabel }));

  expect((await screen.findByRole("alert")).textContent).toContain(t("errors.inquiry_has_no_parts"));
  expect(calls.map(({ key }) => key)).toEqual([`POST ${path}`]);
  expect(onChanged).not.toHaveBeenCalled();
});

test.each([true, false])("inquiry workbook upload reports the result (success: %s)", async (success) => {
  const user = userEvent.setup();
  const onChanged = renderMetal();
  const route = `POST ${basePath}/parts-import`;
  const calls = stubFetch({
    [route]: success
      ? { status: 200, body: { parts: 3 } }
      : { status: 422, body: { error: "parts_import_error", detail: { rows: [{ row: 7, code: "bad_length" }] } } },
  });

  await user.click(screen.getByRole("button", { name: t("materials.import.open") }));
  const dialog = screen.getByRole("dialog", { name: t("materials.import.title") });
  await user.upload(within(dialog).getByLabelText(t("materials.import.file")), new File(["parts"], "parts.xlsx"));
  await user.click(within(dialog).getByRole("button", { name: t("materials.import.submit") }));

  if (success) {
    await waitFor(() => expect(onChanged).toHaveBeenCalledOnce());
    expect(screen.queryByRole("dialog")).toBeNull();
  } else {
    const errors = await within(dialog).findByRole("list", { name: t("materials.import.row_errors") });
    expect(within(errors).getByRole("listitem").textContent).toBe(
      t("materials.import.row_error", { row: "7", reason: t("materials.row_error.bad_length") }),
    );
    expect(onChanged).not.toHaveBeenCalled();
  }
  expect(calls.map(({ key }) => key)).toEqual([route]);
});

test.each(["close button", "Escape", "outside click"] as const)(
  "an inquiry upload prevents dismissal by %s and a second POST until the server replies",
  async (dismissal) => {
    const user = userEvent.setup();
    const onChanged = renderMetal();
    let finish!: (response: Response) => void;
    const fetchMock = vi.fn(() => new Promise<Response>((resolve) => { finish = resolve; }));
    vi.stubGlobal("fetch", fetchMock);

    const open = screen.getByRole<HTMLButtonElement>("button", { name: t("materials.import.open") });
    await user.click(open);
    const dialog = screen.getByRole("dialog", { name: t("materials.import.title") });
    const close = within(dialog).getByRole("button", { name: t("dialog.close") });
    const overlay = dialog.previousElementSibling!;
    const fileInput = within(dialog).getByLabelText(t("materials.import.file"));
    await user.upload(fileInput, new File(["parts"], "parts.xlsx"));
    const submit = within(dialog).getByRole<HTMLButtonElement>("button", { name: t("materials.import.submit") });
    await user.click(submit);

    async function dismiss() {
      if (dismissal === "close button") await user.click(close);
      else if (dismissal === "Escape") await user.keyboard("{Escape}");
      else await user.click(overlay);
    }

    try {
      await dismiss();
      expect(screen.getByRole("dialog", { name: t("materials.import.title") })).toBe(dialog);
      expect(open.disabled).toBe(true);
      expect(submit.disabled).toBe(true);
      await user.click(submit);
      expect(fetchMock).toHaveBeenCalledExactlyOnceWith(
        `/api/v1${basePath}/parts-import`, expect.objectContaining({ method: "POST" }),
      );
      expect(onChanged).not.toHaveBeenCalled();
    } finally {
      await act(async () => {
        finish(Response.json({ error: "parts_import_error", detail: { rows: [{ row: 7, code: "bad_length" }] } }, { status: 422 }));
      });
    }

    expect(within(dialog).getByRole("list", { name: t("materials.import.row_errors") })).not.toBeNull();
    expect(open.disabled).toBe(false);
    expect(submit.disabled).toBe(false);
    await dismiss();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onChanged).not.toHaveBeenCalled();
  },
);

test("downloads the current need via authenticated GET and releases the object URL", async () => {
  setToken("test-token");
  const onChanged = renderMetal(card, false);
  const type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  const body = "workbook";
  const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
    new Response(body, { headers: { "Content-Type": type } }),
  );
  vi.stubGlobal("fetch", fetchMock);
  const { createObjectURL, revokeObjectURL } = stubObjectURLs();
  const downloads: { href: string; name: string }[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    downloads.push({ href: this.href, name: this.download });
  });

  await userEvent.setup().click(screen.getByRole("button", { name: downloadLabel }));

  await waitFor(() => expect(downloads).toEqual([{ href: "blob:test-workbook", name: "metal-need.xlsx" }]));
  expect(fetchMock).toHaveBeenCalledOnce();
  const [url, init] = fetchMock.mock.calls[0]!;
  expect(url).toBe(`/api/v1${basePath}/metal-need.xlsx`);
  expect(init?.method ?? "GET").toBe("GET");
  expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer test-token");
  expect(createObjectURL).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ type, size: body.length }));
  await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledExactlyOnceWith("blob:test-workbook"));
  expect(onChanged).not.toHaveBeenCalled();
});

test("a 401 during a need download clears the session and calls the unauthorized handler", async () => {
  setToken("expired-token");
  const unauthorized = vi.fn();
  setUnauthorizedHandler(unauthorized);
  const route = `GET ${basePath}/metal-need.xlsx`;
  const calls = stubFetch({ [route]: { status: 401, body: { error: "auth_required" } } });
  const { createObjectURL } = stubObjectURLs();
  renderMetal(card, false);

  await userEvent.setup().click(screen.getByRole("button", { name: downloadLabel }));

  expect((await screen.findByRole("alert")).textContent).toContain(t("errors.auth_required"));
  expect(withoutIntakeRead(calls)).toEqual([route]);
  expect(getToken()).toBeNull();
  expect(unauthorized).toHaveBeenCalledOnce();
  expect(createObjectURL).not.toHaveBeenCalled();
});

test("explains a stale export response and does not create an object URL", async () => {
  const route = `GET ${basePath}/metal-need.xlsx`;
  const calls = stubFetch({ [route]: { status: 409, body: { error: "cutting_plan_stale" } } });
  const { createObjectURL } = stubObjectURLs();
  renderMetal();

  await userEvent.setup().click(screen.getByRole("button", { name: downloadLabel }));

  expect((await screen.findByRole("alert")).textContent).toContain(t("errors.cutting_plan_stale"));
  expect(withoutIntakeRead(calls)).toEqual([route]);
  expect(createObjectURL).not.toHaveBeenCalled();
});

test.each(["stale", "missing"])("a %s plan has no export button", (status) => {
  const current = card.metal.plan;
  if (current === null) throw new Error("plan_missing");
  const plan = status === "stale" ? { ...current, stale: true } : null;
  renderMetal({ ...card, metal: { ...card.metal, plan } });

  expect(screen.queryByRole("button", { name: downloadLabel })).toBeNull();
});

test("a read-only card offers only the download action", () => {
  renderMetal(card, false);

  expect(screen.getAllByRole("button")).toEqual([screen.getByRole("button", { name: downloadLabel })]);
  expect(screen.getByText(t("inquiry.card.metal.mode.customer"))).toBeTruthy();
});

const projectLabel = "Загрузить проект";
const intakeRoute = `GET ${basePath}/intake`;

test("an editable inquiry has the project upload button next to the parts import", () => {
  renderMetal();

  expect(screen.getByRole("button", { name: projectLabel })).not.toBeNull();
  expect(screen.getByRole("button", { name: t("materials.import.open") })).not.toBeNull();
});

test("a read-only inquiry has no project upload button", () => {
  renderMetal(card, false);

  expect(screen.queryByRole("button", { name: projectLabel })).toBeNull();
});

test("a finished project upload goes to the intake page", async () => {
  const user = userEvent.setup();
  stubFetch({
    [intakeRoute]: { status: 404, body: { error: "not_found" } },
    [`POST ${basePath}/project-files`]: { status: 201, body: { file_id: "f1", intake_id: "k1" } },
  });
  let location = "";
  function Where() {
    location = useLocation().pathname;
    return null;
  }
  render(<MemoryRouter><Where />
    <MetalBlock card={card} canEdit onChanged={vi.fn()} onStale={vi.fn()} /></MemoryRouter>);

  await user.click(screen.getByRole("button", { name: projectLabel }));
  await user.upload(screen.getByLabelText(t("intake.upload.file")), new File(["%PDF-1.4"], "p.pdf", { type: "application/pdf" }));
  await user.click(screen.getByRole("button", { name: t("intake.upload.submit") }));

  await waitFor(() => expect(location).toBe(`${basePath}/intake`));
});

test("the status line shows the intake status and counters from the view", async () => {
  stubFetch({ [intakeRoute]: { status: 200, body: { ...intakeView, summary: { ...intakeView.summary, flagged_rows: 4, blocking: 2 } } } });
  renderMetal();

  expect(await screen.findByText(t("intake.status.open"))).not.toBeNull();
  expect(screen.getByText("помечено 4, блокирует 2")).not.toBeNull();
  expect(screen.getByRole("link", { name: t("intake.line.open") }).getAttribute("href")).toBe(`${basePath}/intake`);
});

test("without an intake there is no status line", async () => {
  const calls = stubFetch({ [intakeRoute]: { status: 404, body: { error: "not_found" } } });
  renderMetal();

  await waitFor(() => expect(calls.some(({ key }) => key === intakeRoute)).toBe(true));
  expect(screen.queryByRole("group", { name: t("intake.line.label") })).toBeNull();
  expect(screen.queryByText(t("intake.line.open"))).toBeNull();
});
