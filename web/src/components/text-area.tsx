import { cn } from "@desops/ui-kit/lib/utils";
import type { TextareaHTMLAttributes } from "react";

// The kit has no textarea: a native one with the look of the kit Input (text, focus ring), the frame on the outline
// token like TextInput and without the motion classes of the kit. A candidate for the kit (logs/desops.log).
export function TextArea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      className={cn(
        "flex min-h-24 w-full rounded-md border border-outline bg-transparent px-3 py-2 text-sm text-text-primary shadow-sm placeholder:text-text-secondary focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
