import type { KeyboardEvent } from "react";

export type TabItem<Id extends string = string> = { id: Id; label: string };

type TabsProps<Id extends string> = {
  items: TabItem<Id>[];
  value: Id;
  onChange: (id: Id) => void;
  label?: string;
  activation?: "automatic" | "manual";
};

// Tabs without panels: the caller renders the content for the selected id. Two modes of the arrow keys (the WAI-ARIA
// tabs pattern): "automatic", the default, selects the neighbour tab at once, for tabs that only switch a view;
// "manual" only moves the focus to the neighbour of the tab in focus, and a click, Enter or Space selects it (the
// native behaviour of the button), for tabs whose choice is a write to the server.
export function Tabs<Id extends string>({ items, value, onChange, label, activation = "automatic" }: TabsProps<Id>) {
  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("[role=tab]"));
    const focused = buttons.findIndex((button) => button === event.target);
    const selected = items.findIndex((item) => item.id === value);
    const index = activation === "manual" && focused !== -1 ? focused : selected;
    const step = event.key === "ArrowRight" ? 1 : -1;
    const next = items[(index + step + items.length) % items.length];
    if (next === undefined) return;
    event.preventDefault();
    if (activation === "automatic") onChange(next.id);
    buttons[items.indexOf(next)]?.focus();
  }

  return (
    <div role="tablist" aria-label={label} className="flex flex-wrap gap-1" onKeyDown={onKeyDown}>
      {items.map((item) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            className={
              selected
                ? "h-8 rounded-md bg-accent px-3 text-sm font-medium text-text-primary focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
                : "h-8 rounded-md px-3 text-sm text-text-secondary hover:bg-surface-variant hover:text-text-primary focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
            }
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}
