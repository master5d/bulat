import { Button } from "@desops/ui-kit/components/button";
import { cn } from "@desops/ui-kit/lib/utils";
import type { ComponentProps } from "react";

// The danger look of a button for a step that cannot be taken back (cancel an invoice, switch a rule off). The kit Button
// has no danger variant (a candidate for the kit, logs/desops.log), so the look is set here and only here: the error
// token of the contract as the fill, on-primary as the text and, on hover, the opacity change of the default variant of
// the kit, without motion. When the kit gets variant="danger", this becomes a thin wrapper over it: one place to change.
const DANGER = "bg-error text-on-primary hover:opacity-90";

// Every prop of the kit Button passes through (size, type, disabled, onClick, ref, className…) except variant: the
// danger look is the variant.
export type DangerButtonProps = Omit<ComponentProps<typeof Button>, "variant">;

export function DangerButton({ className, ...props }: DangerButtonProps) {
  return <Button {...props} variant="default" className={cn(DANGER, className)} />;
}
