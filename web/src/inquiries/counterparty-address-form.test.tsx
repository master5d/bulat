import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import { CounterpartyAddressForm } from "./counterparty-address-form";

const ID = "demo-counterparty";
const PUT = `PUT /counterparties/${ID}/requisites`;
const ADDRESS = "Демо-город, улица Примерная, 1";

function setup(routes: StubRoutes = {}) {
  const calls = stubFetch({ [PUT]: { status: 200, body: { id: ID, requisites: { address: ADDRESS } } }, ...routes });
  const onSaved = vi.fn();
  render(<CounterpartyAddressForm counterpartyId={ID} onSaved={onSaved} />);
  const input = screen.getByRole<HTMLInputElement>("textbox", { name: "Адрес контрагента" });
  const button = screen.getByRole<HTMLButtonElement>("button", { name: "Сохранить адрес" });
  return { calls, onSaved, input, button, user: userEvent.setup() };
}

function fieldError(input: HTMLInputElement, message: string) {
  expect(input.getAttribute("aria-invalid")).toBe("true");
  const ids = input.getAttribute("aria-describedby")?.split(" ") ?? [];
  expect(ids.map((id) => document.getElementById(id)?.textContent)).toContain(message);
  expect(document.activeElement).toBe(input);
  expect(screen.queryByRole("alert")).toBeNull();
}

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

test("the sm+ control row aligns the button with the input without the label, hint or field error", async () => {
  const { input, button, user } = setup();
  const row = input.parentElement!;
  expect(row.classList.contains("sm:flex-row")).toBe(true);
  expect(row.classList.contains("sm:items-end")).toBe(true);
  expect(row.contains(button)).toBe(true);
  expect(row.querySelector("label")).toBeNull();
  const hint = document.getElementById(input.getAttribute("aria-describedby")!)!;
  expect(hint.textContent).toBe(t("offer.counterparty_address.hint"));
  expect(row.contains(hint)).toBe(false);
  await user.click(button);
  fieldError(input, t("field.missing"));
  const errorId = input.getAttribute("aria-describedby")!.split(" ").at(-1)!;
  const error = document.getElementById(errorId)!;
  expect(error.textContent).toBe(t("field.missing"));
  expect(row.contains(error)).toBe(false);
});

test.each(["", "   "])("rejects empty or whitespace address %j without a request", async (value) => {
  const { calls, onSaved, input, button, user } = setup();
  fireEvent.change(input, { target: { value } });
  await user.click(button);
  fieldError(input, t("field.missing"));
  expect(calls).toHaveLength(0);
  expect(onSaved).not.toHaveBeenCalled();
});

test("rejects 256 characters at the field without a request", async () => {
  const { calls, onSaved, input, button, user } = setup();
  fireEvent.change(input, { target: { value: "а".repeat(256) } });
  await user.click(button);
  fieldError(input, "Адрес не длиннее 255 символов.");
  expect(calls).toHaveLength(0);
  expect(onSaved).not.toHaveBeenCalled();
});

test.each([ADDRESS, "а".repeat(255)])("sends only the trimmed address and calls onSaved once: %s", async (address) => {
  const { calls, onSaved, input, button, user } = setup();
  fireEvent.change(input, { target: { value: `  ${address}  ` } });
  await user.click(button);
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(calls.map(({ key }) => key)).toEqual([PUT]);
  expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({ address });
  expect(screen.queryByText(t("editor.saved"))).toBeNull();
});

test("concurrent clicks and submits send one PUT and wait for success before onSaved", async () => {
  const { calls, onSaved, input, button } = setup();
  const originalFetch = vi.mocked(globalThis.fetch).getMockImplementation();
  if (originalFetch === undefined) throw new Error("fetch stub missing");
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const response = originalFetch(url, init);
    await pending;
    return response;
  }));
  fireEvent.change(input, { target: { value: ADDRESS } });
  const form = input.closest("form")!;
  act(() => {
    fireEvent.click(button);
    fireEvent.click(button);
    fireEvent.submit(form);
    fireEvent.submit(form);
  });
  expect(calls.map(({ key }) => key)).toEqual([PUT]);
  expect(button.disabled).toBe(true);
  expect(onSaved).not.toHaveBeenCalled();
  await act(async () => release());
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(calls).toHaveLength(1);
  expect(button.disabled).toBe(false);
});

test("a double click sends one PUT even if the response is immediate", async () => {
  const { calls, onSaved, input, button, user } = setup();
  fireEvent.change(input, { target: { value: ADDRESS } });
  await user.dblClick(button);
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(calls.map(({ key }) => key)).toEqual([PUT]);
});

test.each([
  ["too_long", "Значение не должно быть длиннее 255 символов."],
  ["invalid", t("field.invalid")],
  ["unknown_field", t("field.invalid")],
] as const)("422 address / %s marks the field and keeps the draft", async (reason, message) => {
  const { calls, onSaved, input, button, user } = setup({
    [PUT]: { status: 422, body: { error: "requisites_invalid", detail: { field: "address", reason } } },
  });
  fireEvent.change(input, { target: { value: `  ${ADDRESS}  ` } });
  await user.click(button);
  await waitFor(() => fieldError(input, message));
  expect(input.value).toBe(`  ${ADDRESS}  `);
  expect(calls.map(({ key }) => key)).toEqual([PUT]);
  expect(onSaved).not.toHaveBeenCalled();
  expect(button.disabled).toBe(false);
});

test.each([{ reason: "invalid" }, null, { field: "bank_name", reason: "invalid" }])(
  "422 without a displayed field stays above the form controls: %j", async (detail) => {
    const { onSaved, input, button, user } = setup({
      [PUT]: { status: 422, body: { error: "requisites_invalid", detail } },
    });
    fireEvent.change(input, { target: { value: ADDRESS } });
    await user.click(button);
    const error = await screen.findByRole("alert");
    expect(error.textContent).toContain(t("errors.requisites_invalid"));
    expect(error.compareDocumentPosition(input) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(input.hasAttribute("aria-invalid")).toBe(false);
    expect(input.value).toBe(ADDRESS);
    expect(onSaved).not.toHaveBeenCalled();
  },
);

test("network failure stays above the controls, preserves input and allows retry", async () => {
  let failed = true;
  const { calls, onSaved, input, button, user } = setup({ [PUT]: () => {
    if (failed) throw new TypeError("demo offline");
    return { status: 200, body: { id: ID } };
  } });
  fireEvent.change(input, { target: { value: ADDRESS } });
  await user.click(button);
  const error = await screen.findByRole("alert");
  expect(error.textContent).toContain(t("errors.network_error"));
  expect(error.compareDocumentPosition(input) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(input.value).toBe(ADDRESS);
  expect(input.hasAttribute("aria-invalid")).toBe(false);
  expect(onSaved).not.toHaveBeenCalled();
  expect(button.disabled).toBe(false);
  failed = false;
  await user.click(button);
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(calls.map(({ key }) => key)).toEqual([PUT, PUT]);
  expect(screen.queryByRole("alert")).toBeNull();
});
