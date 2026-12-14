import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AppRoutes } from "../app/routes";
import { AuthProvider } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { formatDate } from "../lib/format";
import { orderLink } from "../qr/links";
import { type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import orderSections from "../test/fixtures/order-sections.json";
import order from "../test/fixtures/order.json";
import sections from "../test/fixtures/sections.json";

const ROUTES: StubRoutes = {
  "GET /auth/me": { status: 200, body: authMe },
  [`GET /orders/${order.id}`]: { status: 200, body: { ...order, mass_t: "12.500" } },
  [`GET /orders/${order.id}/sections`]: { status: 200, body: [...orderSections].reverse() },
  "GET /sections": { status: 200, body: sections },
};

function renderAt(path: string, routes: StubRoutes = ROUTES) {
  setToken("owner-token");
  stubFetch(routes);
  render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("route sheet shows qr and sections without money", async () => {
  renderAt(`/orders/${order.id}/route-sheet`);

  // Order number and title
  expect(await screen.findByText(new RegExp(order.number), {}, { timeout: 3000 })).toBeTruthy();
  expect(screen.getByText(new RegExp(order.title))).toBeTruthy();

  // Mass formatted with formatQuantity
  expect(screen.getByText("Масса: 12,5 т")).toBeTruthy();

  // Sections by position
  const table = await screen.findByRole("table");
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows).toHaveLength(3);

  expect(within(rows[0]!).getByText("Сборка")).toBeTruthy();
  expect(within(rows[0]!).getByText("10 т")).toBeTruthy();
  expect(
    within(rows[0]!).getByText(`${formatDate("2026-11-10")} — ${formatDate("2026-11-29")}`),
  ).toBeTruthy();

  expect(within(rows[1]!).getByText("Заготовка")).toBeTruthy();
  expect(within(rows[2]!).getByText("Покраска")).toBeTruthy();

  // No raw 10.000 or 2026-11-10 in table
  expect(within(table).queryByText("10.000")).toBeNull();
  expect(within(table).queryByText("2026-11-10")).toBeNull();

  // No money sign '₽' and no price from fixture ("1250000.00" or rubles)
  expect(document.body.textContent).not.toContain("₽");
  expect(document.body.textContent).not.toContain("1250000");
  expect(document.body.textContent).not.toContain("1 250 000");

  // SVG role="img" with aria-label
  const svg = document.querySelector('svg[role="img"]');
  expect(svg).toBeTruthy();
  expect(svg?.getAttribute("aria-label")).toBeTruthy();
});

test("route sheet qr encodes order link of current origin", async () => {
  renderAt(`/orders/${order.id}/route-sheet`);

  const expectedLink = orderLink(window.location.origin, order.id);
  const svg = await screen.findByRole("img");
  expect(svg.getAttribute("data-qr-text")).toBe(expectedLink);

  // Address printed under QR
  expect(screen.getByText(expectedLink)).toBeTruthy();
});

test("print css sets A4", () => {
  const css = readFileSync(resolve(import.meta.dirname, "../styles/print.css"), "utf8");
  expect(css).toContain("size: A4");
});
