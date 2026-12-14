import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { formatRub, parseKopecks } from "../lib/format";
import { Block, type BlockState } from "./block";

type Sum = { amount: string };

function Amount({ data }: { data: Sum }) {
  return <span>{formatRub(parseKopecks(data.amount), { kopecks: true })}</span>;
}

// A value the screen cannot draw: parseKopecks throws on "12,50" on purpose. Its read again brings a good value.
function BrokenBlock() {
  const [amount, setAmount] = useState("12,50");
  const state: BlockState<Sum> = { loading: false, error: null, data: { amount }, reload: () => setAmount("12.50") };
  return (
    <section aria-label={t("profit.title")}>
      <Block title={t("profit.title")} state={state} empty={() => false} emptyText={t("block.empty")}>
        {(data) => <Amount data={data} />}
      </Block>
    </section>
  );
}

// Text queries normalize the DOM text (NBSP becomes a space) but not the string they are given.
function rubText(value: string): string {
  return formatRub(parseKopecks(value), { kopecks: true }).replace(/\s+/g, " ");
}

afterEach(() => {
  vi.restoreAllMocks();
});

test("block survives a broken value", async () => {
  // React reports the error its boundary caught on the console; the test reads the screen.
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  const neighbour: BlockState<Sum> = { loading: false, error: null, data: { amount: "100.00" } };
  render(
    <>
      <BrokenBlock />
      <section aria-label={t("tiles.title")}>
        <Block title={t("tiles.title")} state={neighbour} empty={() => false} emptyText={t("block.empty")}>
          {(data) => <Amount data={data} />}
        </Block>
      </section>
    </>,
  );
  const broken = screen.getByRole("region", { name: t("profit.title") });
  expect(within(broken).getByRole("alert").textContent).toContain(t("errors.invalid_response"));
  // The neighbour block stands with its own value.
  const standing = screen.getByRole("region", { name: t("tiles.title") });
  expect(within(standing).getByText(rubText("100.00"))).toBeTruthy();
  // Retry clears the boundary and reads again: the new value is drawn in place of the error.
  await userEvent.setup().click(within(broken).getByRole("button", { name: t("block.retry") }));
  expect(within(broken).getByText(rubText("12.50"))).toBeTruthy();
  expect(within(broken).queryByRole("alert")).toBeNull();
});
