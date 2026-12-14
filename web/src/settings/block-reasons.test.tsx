import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { AuthProvider, useAuth } from "../auth/auth-context";
import { setToken } from "../auth/session";
import { t } from "../i18n/t";
import type { BlockReason } from "../tasks/tasks-api";
import { type StubCall, type StubRoutes, stubFetch } from "../test/fetch-stub";
import authMe from "../test/fixtures/auth-me.json";
import { BlockReasonsBlock } from "./block-reasons-block";

const REASONS: BlockReason[] = [
  {
    id: "00000000-0000-4000-8000-000000008001",
    code: "no_parts",
    name: "Нет деталей или материала",
    position: 1,
    active: true,
    requires_note: false,
  },
  {
    id: "00000000-0000-4000-8000-000000008002",
    code: "other",
    name: "Другое",
    position: 2,
    active: true,
    requires_note: true,
  },
];

function RoleProbe() {
  const { me } = useAuth();
  return <span data-testid="role-probe">{me?.role ?? ""}</span>;
}

function renderReasons(routes: StubRoutes = {}, role: "owner" | "staff" | "technologist" = "owner") {
  setToken("token");
  const calls = stubFetch({
    "GET /auth/me": { status: 200, body: { ...authMe, role } },
    "GET /block-reasons": { status: 200, body: REASONS },
    ...routes,
  });
  const user = userEvent.setup();
  render(
    <AuthProvider>
      <RoleProbe />
      <BlockReasonsBlock />
    </AuthProvider>,
  );
  return { calls, user };
}

function bodies(calls: StubCall[], key: string): unknown[] {
  return calls.filter((call) => call.key === key).map((call) => JSON.parse(String(call.init?.body)));
}

beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("owner can add, rename, and disable block reasons", async () => {
  const added: BlockReason = {
    id: "00000000-0000-4000-8000-000000008003",
    code: "no_crane",
    name: "Занят кран",
    position: 3,
    active: true,
    requires_note: false,
  };
  const patchKey = `PATCH /block-reasons/${REASONS[0]!.id}`;
  const { calls, user } = renderReasons({
    "POST /block-reasons": { status: 201, body: added },
    [patchKey]: { status: 200, body: { ...REASONS[0]!, name: "Нет металла", active: false } },
  });

  expect(await screen.findByText("Нет деталей или материала")).toBeTruthy();

  // Add
  await user.type(screen.getByLabelText(t("settings.block_reasons.code")), "no_crane");
  await user.type(screen.getByLabelText(t("settings.block_reasons.name")), "Занят кран");
  await user.click(screen.getByRole("button", { name: t("settings.block_reasons.add") }));
  await waitFor(() =>
    expect(bodies(calls, "POST /block-reasons")).toEqual([
      { code: "no_crane", name: "Занят кран", requires_note: false },
    ]),
  );

  // Rename
  const row = screen.getByText("Нет деталей или материала").closest("tr")!;
  await user.click(within(row).getByRole("button", { name: t("settings.block_reasons.rename") }));
  const renameInput = within(row).getByRole("textbox");
  await user.clear(renameInput);
  await user.type(renameInput, "Нет металла");
  await user.click(within(row).getByRole("button", { name: t("settings.block_reasons.save") }));
  await waitFor(() => expect(bodies(calls, patchKey)).toContainEqual({ name: "Нет металла" }));

  // Disable
  await user.click(within(row).getByRole("button", { name: t("settings.block_reasons.disable") }));
  await waitFor(() => expect(bodies(calls, patchKey)).toContainEqual({ active: false }));
});

test("server error is shown via errorText and typed values stay", async () => {
  const { user } = renderReasons({
    "POST /block-reasons": { status: 409, body: { error: "duplicate_reference" } },
  });
  await screen.findByText("Нет деталей или материала");
  const codeInput = screen.getByLabelText(t("settings.block_reasons.code")) as HTMLInputElement;
  const nameInput = screen.getByLabelText(t("settings.block_reasons.name")) as HTMLInputElement;
  await user.type(codeInput, "no_parts");
  await user.type(nameInput, "Повтор");
  await user.click(screen.getByRole("button", { name: t("settings.block_reasons.add") }));

  expect(await screen.findByText(t("errors.duplicate_reference"))).toBeTruthy();
  expect(codeInput.value).toBe("no_parts");
  expect(nameInput.value).toBe("Повтор");
});

test("hidden for non-owner and does not fetch", async () => {
  const { calls } = renderReasons({}, "staff");
  await waitFor(() => expect(calls.some((c) => c.key === "GET /auth/me")).toBe(true));
  // the role is applied once the probe, which only a loaded profile fills, shows it
  await waitFor(() => expect(screen.getByTestId("role-probe").textContent).toBe("staff"));
  expect(screen.queryByText(t("settings.block_reasons.title"))).toBeNull();
  expect(calls.filter((c) => c.key === "GET /block-reasons")).toHaveLength(0);
});

test("Выше renumbers equal positions 1..N and patches only changed rows", async () => {
  const equal: BlockReason[] = [
    { ...REASONS[0]!, position: 1 },
    { ...REASONS[1]!, position: 1 },
  ];
  const first = `PATCH /block-reasons/${REASONS[0]!.id}`;
  const second = `PATCH /block-reasons/${REASONS[1]!.id}`;
  const { calls, user } = renderReasons({
    "GET /block-reasons": { status: 200, body: equal },
    [first]: { status: 200, body: equal[0]! },
    [second]: { status: 200, body: equal[1]! },
  });
  const row = (await screen.findByText("Другое")).closest("tr")!;
  await user.click(within(row).getByRole("button", { name: t("settings.block_reasons.up") }));
  await waitFor(() => expect(bodies(calls, first)).toEqual([{ position: 2 }]));
  expect(bodies(calls, second)).toEqual([]);
});
