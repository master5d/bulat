import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { Table } from "./table";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const columns = [{ key: "a", label: "A" }, { key: "b", label: "B" }, { key: "c", label: "C" }];
const rows = [{ a: "a1", b: "b1", c: "c1" }, { a: "a2", b: "b2", c: "c2" }];
const WRAPPER = "overflow-x-auto data-[scroll-more=true]:[mask-image:linear-gradient(to_right,black_calc(100%-1.5rem),transparent)] print:[mask-image:none]";

function mockDimensions(scrollWidth: number, clientWidth: number) {
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(scrollWidth);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(clientWidth);
}

function setDimensions(wrapper: HTMLElement, scrollWidth: number, clientWidth: number, scrollLeft = 0) {
  Object.defineProperties(wrapper, {
    scrollWidth: { configurable: true, value: scrollWidth },
    clientWidth: { configurable: true, value: clientWidth },
    scrollLeft: { configurable: true, value: scrollLeft },
  });
}

test.each([
  { scrollWidth: 640, clientWidth: 390, expected: "true" },
  { scrollWidth: 390, clientWidth: 390, expected: "false" },
  { scrollWidth: 300, clientWidth: 390, expected: "false" },
])("initial measurement sets scroll-more=$expected for $scrollWidth/$clientWidth", ({ scrollWidth, clientWidth, expected }) => {
  mockDimensions(scrollWidth, clientWidth);
  render(<Table columns={columns} rows={rows} />);
  expect(screen.getByRole("table").parentElement?.getAttribute("data-scroll-more")).toBe(expected);
});

test("scrolling hides the fade within one pixel of the end and restores it on scrolling back", () => {
  mockDimensions(640, 390);
  render(<Table columns={columns} rows={rows} />);
  const wrapper = screen.getByRole("table").parentElement!;
  expect(wrapper.getAttribute("data-scroll-more")).toBe("true");

  for (const [scrollLeft, expected] of [[248.5, "true"], [249, "false"], [250, "false"], [0, "true"]] as const) {
    fireEvent.scroll(wrapper, { target: { scrollLeft } });
    expect(wrapper.getAttribute("data-scroll-more")).toBe(expected);
  }
});

test("ResizeObserver updates the fade for viewport and content changes and disconnects on unmount", () => {
  const observe = vi.fn();
  const disconnect = vi.fn();
  let notifyResize = () => {};
  vi.stubGlobal("ResizeObserver", vi.fn(function (callback: ResizeObserverCallback) {
    const observer = { observe, unobserve: vi.fn(), disconnect };
    notifyResize = () => callback([], observer);
    return observer;
  }));
  mockDimensions(640, 390);
  const { unmount } = render(<Table columns={columns} rows={rows} />);
  const table = screen.getByRole("table");
  const wrapper = table.parentElement!;
  expect(observe).toHaveBeenCalledWith(wrapper);
  expect(observe).toHaveBeenCalledWith(table);
  expect(wrapper.getAttribute("data-scroll-more")).toBe("true");

  setDimensions(wrapper, 640, 1024);
  act(() => notifyResize());
  expect(wrapper.getAttribute("data-scroll-more")).toBe("false");
  setDimensions(wrapper, 1200, 1024);
  act(() => notifyResize());
  expect(wrapper.getAttribute("data-scroll-more")).toBe("true");

  const removeListener = vi.spyOn(wrapper, "removeEventListener");
  unmount();
  expect(disconnect).toHaveBeenCalledTimes(1);
  expect(removeListener).toHaveBeenCalledWith("scroll", expect.any(Function));
});

test("without ResizeObserver window resize updates the fade and its listener is removed on unmount", () => {
  vi.stubGlobal("ResizeObserver", undefined);
  mockDimensions(640, 390);
  const addListener = vi.spyOn(window, "addEventListener");
  const removeListener = vi.spyOn(window, "removeEventListener");
  const { unmount } = render(<Table columns={columns} rows={rows} />);
  const wrapper = screen.getByRole("table").parentElement!;
  expect(wrapper.getAttribute("data-scroll-more")).toBe("true");
  const resizeListener = addListener.mock.calls.find(([event]) => event === "resize")?.[1];
  expect(resizeListener).toEqual(expect.any(Function));

  setDimensions(wrapper, 640, 1024);
  fireEvent.resize(window);
  expect(wrapper.getAttribute("data-scroll-more")).toBe("false");
  setDimensions(wrapper, 640, 390);
  fireEvent.resize(window);
  expect(wrapper.getAttribute("data-scroll-more")).toBe("true");

  unmount();
  expect(removeListener).toHaveBeenCalledWith("resize", resizeListener);
});

test("without minWidth the table keeps its classes and the wrapper masks only when scroll-more is true", () => {
  render(<Table columns={columns} rows={rows} />);
  const table = screen.getByRole("table");
  expect(table.className).toBe("w-full border-collapse text-dense text-text-primary");
  expect(table.parentElement?.className).toBe(WRAPPER);
  expect(table.parentElement?.getAttribute("data-scroll-more")).toBe("false");
});

test("minWidth applies the supplied class to the table inside the scroll wrapper", () => {
  render(<Table columns={columns} rows={rows} minWidth="min-w-[40rem]" />);
  const table = screen.getByRole("table");
  expect(table.classList.contains("min-w-[40rem]")).toBe(true);
  expect(table.classList.contains("w-full")).toBe(true);
  expect(table.parentElement?.className).toBe(WRAPPER);
  expect(within(table).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
    "a1", "b1", "c1", "a2", "b2", "c2",
  ]);
});

test("without details the markup is one row per data row", () => {
  render(<Table columns={columns} rows={rows} rowKeys={["r1", "r2"]} />);
  expect(screen.getAllByRole("row")).toHaveLength(3);
  expect(screen.getAllByRole("cell")).toHaveLength(6);
});

test("a detail goes in one extra row under its data row, across all columns", () => {
  render(<Table columns={columns} rows={rows} rowKeys={["r1", "r2"]} details={[null, <p key="d">форма</p>]} />);
  const all = screen.getAllByRole("row");
  expect(all).toHaveLength(4);
  const detail = all[3] as HTMLElement;
  const cells = within(detail).getAllByRole("cell");
  expect(cells).toHaveLength(1);
  expect(cells[0]?.getAttribute("colspan")).toBe("3");
  expect(cells[0]?.textContent).toBe("форма");
  expect(all[2]?.textContent).toContain("a2");
});

test("reordering the rows carries the detail with its row", () => {
  const detailOf = (text: string) => <p>{text}</p>;
  const { rerender } = render(
    <Table columns={columns} rows={rows} rowKeys={["r1", "r2"]} details={[detailOf("one"), null]} />,
  );
  const before = screen.getByText("one");
  expect(screen.getAllByRole("row")[2]?.textContent).toBe("one");
  rerender(
    <Table columns={columns} rows={[rows[1] as (typeof rows)[number], rows[0] as (typeof rows)[number]]} rowKeys={["r2", "r1"]} details={[null, detailOf("one")]} />,
  );
  const all = screen.getAllByRole("row");
  expect(all).toHaveLength(4);
  expect(all[1]?.textContent).toContain("a2");
  expect(all[2]?.textContent).toContain("a1");
  expect(all[3]?.textContent).toBe("one");
  expect(screen.getByText("one")).toBe(before);
});

test("a column with a header puts it inside its own th under the label; one without keeps the old markup", () => {
  render(
    <Table
      columns={[{ key: "a", label: "A", header: <button type="button">выбор</button> }, { key: "b", label: "B" }]}
      rows={[{ a: "a1", b: "b1" }]}
    />,
  );
  const [first, second] = screen.getAllByRole("columnheader") as HTMLElement[];
  expect(within(first as HTMLElement).getByRole("button", { name: "выбор" })).not.toBeNull();
  expect(first?.firstChild?.textContent).toBe("A");
  expect(first?.lastElementChild?.tagName).toBe("DIV");
  expect(second?.innerHTML).toBe("B");
  expect(screen.getByRole("columnheader", { name: "A" })).toBe(first);
});
