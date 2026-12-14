import { CircleAlert } from "lucide-react";

import { ApiError, errorText } from "../api/client";

// Why an order has no economics, in words by code, in place of its sums (the list of orders and the morning): the
// color sits on the icon, the words stay primary text, and no zero stands in for a missing number.
export function EconomicsError({ code }: { code: string }) {
  return (
    <span className="inline-flex items-center gap-1 font-sans text-text-primary">
      <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
      <span>{errorText(new ApiError(0, code, null))}</span>
    </span>
  );
}
