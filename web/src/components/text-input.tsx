import { Input, type InputProps } from "@desops/ui-kit/components/input";
import { cn } from "@desops/ui-kit/lib/utils";
import { forwardRef } from "react";

// The text field of the cockpit: the kit Input with its frame on the outline token. The kit frames the field with
// border-surface, which is the panel color on the light theme, so the field would show by its shadow alone. The kit
// cn is twMerge: the border color given later wins and the copy of the kit stays as it is. Every prop and the ref
// pass through; a class of the caller comes after the frame. A candidate for the kit (logs/desops.log).
export const TextInput = forwardRef<HTMLInputElement, InputProps>(({ className, ...props }, ref) => (
  <Input ref={ref} className={cn("border-outline", className)} {...props} />
));

TextInput.displayName = "TextInput";
