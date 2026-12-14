import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { Tabs } from "./tabs";

const ITEMS = [
  { id: "first", label: "First" },
  { id: "second", label: "Second" },
  { id: "third", label: "Third" },
];

test("automatic activation selects on arrow", async () => {
  const onChange = vi.fn();
  const user = userEvent.setup();
  render(<Tabs label="Views" items={ITEMS} value="first" onChange={onChange} />);
  screen.getByRole("tab", { name: "First" }).focus();
  // By default an arrow selects the neighbour tab at once.
  await user.keyboard("{ArrowRight}");
  expect(onChange.mock.calls).toEqual([["second"]]);
});

test("manual activation moves focus, Enter selects", async () => {
  const onChange = vi.fn();
  const user = userEvent.setup();
  render(<Tabs label="Stages" items={ITEMS} value="first" onChange={onChange} activation="manual" />);
  screen.getByRole("tab", { name: "First" }).focus();
  // An arrow only moves the focus; the choice is Enter (or a click, or Space) on the tab in focus.
  await user.keyboard("{ArrowRight}");
  expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Second" }));
  expect(onChange).not.toHaveBeenCalled();
  await user.keyboard("{Enter}");
  expect(onChange.mock.calls).toEqual([["second"]]);
});
