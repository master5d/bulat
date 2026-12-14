import { cn } from "@desops/ui-kit/lib/utils";
import type { SelectHTMLAttributes } from "react";

// The kit has no select: a native one with the look of the kit Input (height, text, focus ring), the frame on the
// outline token like TextInput and without the motion classes of the kit. A candidate for the kit (logs/desops.log).
export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      className={cn(
        "flex h-9 w-full rounded-md border border-outline bg-transparent px-3 py-1 text-sm text-text-primary shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
