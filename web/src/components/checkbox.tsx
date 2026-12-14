import { cn } from "@desops/ui-kit/lib/utils";
import type { InputHTMLAttributes } from "react";

// Every prop of a native checkbox passes through (checked, onChange, name, disabled, aria-*…) except type.
export type CheckboxProps = Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & { label: string };

// The kit has no checkbox: a native one inside its label, so the words name the box and a click on them ticks it. The
// tick takes the accent of the contract and the focus gets the ring of the kit Input; there is no motion of its own.
// A candidate for the kit (logs/desops.log).
export function Checkbox({ label, className, ...props }: CheckboxProps) {
  return (
    <label className="inline-flex h-8 items-center gap-2 text-sm text-text-primary">
      <input
        type="checkbox"
        className={cn(
          "size-4 shrink-0 accent-primary focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50",
          className,
        )}
        {...props}
      />
      <span>{label}</span>
    </label>
  );
}
