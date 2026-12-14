import { Label } from "@desops/ui-kit/components/label";
import type { ReactNode } from "react";

import { FieldError } from "./field-error";

export type ControlAria = { id: string; "aria-invalid"?: true; "aria-describedby"?: string };

export type FormFieldProps = {
  id: string;
  label?: string;
  hint?: string;
  error: string | undefined;
  children: (aria: ControlAria) => ReactNode;
};

// One control with its label, hint and error. An error marks the control aria-invalid and joins its aria-describedby
// after the hint. A table cell passes no label: its control is named by aria-label.
export function FormField({ id, label, hint, error, children }: FormFieldProps) {
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const described = [hint === undefined ? null : hintId, error === undefined ? null : errorId].filter(
    (value): value is string => value !== null,
  );
  const aria: ControlAria = { id };
  if (error !== undefined) aria["aria-invalid"] = true;
  if (described.length > 0) aria["aria-describedby"] = described.join(" ");
  return (
    <div className="flex min-w-0 flex-col gap-1">
      {label !== undefined && <Label htmlFor={id}>{label}</Label>}
      {children(aria)}
      {hint !== undefined && (
        <p id={hintId} className="text-sm text-text-secondary">
          {hint}
        </p>
      )}
      <FieldError id={errorId} text={error} />
    </div>
  );
}
