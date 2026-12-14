import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { ru } from "../i18n/ru";
import { stubFetch } from "../test/fetch-stub";
import { PartsImport } from "./parts-import";

const orderId = "order-1";
const orderPath = `/orders/${orderId}`;

function renderImport(basePath = orderPath) {
  const onImported = vi.fn();
  render(<PartsImport basePath={basePath} onImported={onImported} />);
  return onImported;
}

async function chooseFile(user: ReturnType<typeof userEvent.setup>) {
  await user.upload(screen.getByLabelText(t("materials.import.file")), new File(["parts"], "parts.xlsx"));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("imports a workbook, says how many parts were imported, and calls back", async () => {
  const user = userEvent.setup();
  const onImported = renderImport();
  const calls = stubFetch({
    [`POST /orders/${orderId}/parts-import`]: { status: 200, body: { parts: 7 } },
  });

  expect(screen.getByText(t("materials.import.replaces"))).toBeTruthy();
  const template = screen.getByRole("link", { name: t("materials.import.template") });
  expect(template.getAttribute("href")).toBe("/api/v1/templates/parts.xlsx");

  await chooseFile(user);
  await user.click(screen.getByRole("button", { name: t("materials.import.submit") }));

  expect((await screen.findByRole("status")).textContent).toContain(t("materials.import.done", { parts: 7 }));
  expect(onImported).toHaveBeenCalledOnce();
  expect(calls.map((call) => call.key)).toContain(`POST /orders/${orderId}/parts-import`);
});

test("uses the inquiry base path and uploads a multipart workbook", async () => {
  const user = userEvent.setup();
  const basePath = "/inquiries/inquiry-1";
  const route = `POST ${basePath}/parts-import`;
  const calls = stubFetch({ [route]: { status: 200, body: { parts: 3 } } });
  const onImported = renderImport(basePath);

  await chooseFile(user);
  await user.click(screen.getByRole("button", { name: t("materials.import.submit") }));

  expect((await screen.findByRole("status")).textContent).toContain(t("materials.import.done", { parts: 3 }));
  expect(onImported).toHaveBeenCalledOnce();
  expect(calls.map(({ key }) => key)).toEqual([route]);
  expect(calls[0]?.init?.body).toBeInstanceOf(FormData);
  const body = calls[0]?.init?.body as FormData;
  expect(body.get("file")).toBeInstanceOf(File);
  expect((body.get("file") as File).name).toBe("parts.xlsx");
});

test("two submit events before the form rerenders send only one workbook", async () => {
  const user = userEvent.setup();
  const onImported = renderImport();
  const calls = stubFetch({ [`POST ${orderPath}/parts-import`]: { status: 200, body: { parts: 7 } } });
  await chooseFile(user);
  const form = screen.getByRole<HTMLButtonElement>("button", { name: t("materials.import.submit") }).form!;

  act(() => {
    fireEvent.submit(form);
    fireEvent.submit(form);
  });

  expect((await screen.findByRole("status")).textContent).toContain(t("materials.import.done", { parts: 7 }));
  expect(calls.map(({ key }) => key)).toEqual([`POST ${orderPath}/parts-import`]);
  expect(onImported).toHaveBeenCalledOnce();
});

test("shows server row errors in order, calls row zero a table header, and limits a long list", async () => {
  const user = userEvent.setup();
  const onImported = renderImport();
  const rowNumbers = [7, 0, 3, 24, 1, 18, 5, 23, 2, 15, 8, 21, 4, 20, 6, 19, 9, 17, 10, 16, 11, 14, 12, 13, 25];
  const rows = rowNumbers.map((row) => ({
    row,
    code: row === 0 ? "header_missing" : "bad_length",
  }));
  stubFetch({
    [`POST /orders/${orderId}/parts-import`]: {
      status: 422,
      body: { error: "parts_import_error", detail: { rows } },
    },
  });

  await chooseFile(user);
  await user.click(screen.getByRole("button", { name: t("materials.import.submit") }));

  const list = await screen.findByRole("list", { name: t("materials.import.row_errors") });
  const items = within(list).getAllByRole("listitem");
  expect(items).toHaveLength(20);
  expect(items.map((item) => item.textContent)).toEqual(
    rows.slice(0, 20).map((item) =>
      t("materials.import.row_error", {
        row: item.row === 0 ? t("materials.import.header") : String(item.row),
        reason: item.row === 0 ? t("materials.row_error.header_missing") : t("materials.row_error.bad_length"),
      }),
    ),
  );
  expect(screen.getByText(t("materials.import.more_errors", { count: 5 }))).toBeTruthy();
  expect(onImported).not.toHaveBeenCalled();
});

test("uses ErrorLine when an import error has no row detail", async () => {
  const user = userEvent.setup();
  const onImported = renderImport();
  stubFetch({
    [`POST /orders/${orderId}/parts-import`]: { status: 413, body: { error: "file_too_large" } },
  });

  await chooseFile(user);
  await user.click(screen.getByRole("button", { name: t("materials.import.submit") }));

  expect((await screen.findByRole("alert")).textContent).toContain(t("errors.file_too_large"));
  expect(onImported).not.toHaveBeenCalled();
});

test("uses ErrorLine for order_closed without row detail", async () => {
  const user = userEvent.setup();
  const onImported = renderImport();
  stubFetch({
    [`POST /orders/${orderId}/parts-import`]: { status: 409, body: { error: "order_closed" } },
  });

  await chooseFile(user);
  await user.click(screen.getByRole("button", { name: t("materials.import.submit") }));

  expect((await screen.findByRole("alert")).textContent).toContain(t("errors.order_closed"));
  expect(screen.queryByRole("list", { name: t("materials.import.row_errors") })).toBeNull();
  expect(onImported).not.toHaveBeenCalled();
});

test("has a Russian message key for every parts table RowError code", () => {
  const source = readFileSync(resolve(import.meta.dirname, "../../../src/bulat/imports/parts_table.py"), "utf8");
  const codes = new Set([...source.matchAll(/RowError\([^,]+,\s*"([a-z_]+)"\)/g)].map((match) => match[1]));

  expect(codes.size).toBeGreaterThan(0);
  const missing = [...codes].filter((code) => !("materials.row_error." + code in ru));
  expect(missing).toEqual([]);
});
