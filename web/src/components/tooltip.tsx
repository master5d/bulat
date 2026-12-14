import { type KeyboardEvent, type ReactNode, useId, useState } from "react";

// A hint on focus and on hover: role="tooltip", tied to its trigger by aria-describedby, Escape closes it while
// the focus stays on the trigger. Motion 2: it appears and disappears at once, without an entrance effect.
export function Tooltip({ content, children }: { content: string; children: ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);

  function onKeyDown(event: KeyboardEvent<HTMLSpanElement>) {
    if (event.key === "Escape" && open) {
      event.stopPropagation();
      setOpen(false);
    }
  }

  return (
    <span
      className="relative inline-flex"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      onKeyDown={onKeyDown}
    >
      <span
        tabIndex={0}
        aria-describedby={open ? id : undefined}
        className="cursor-help rounded-sm underline decoration-dotted underline-offset-2 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
      >
        {children}
      </span>
      {open && (
        <span
          role="tooltip"
          id={id}
          className="absolute right-0 top-full z-10 mt-1 w-max max-w-64 rounded-md border border-surface-variant bg-surface px-2 py-1 text-left font-sans text-dense text-text-primary"
        >
          {content}
        </span>
      )}
    </span>
  );
}
