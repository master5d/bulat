import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";

import { ApiError, apiFetch } from "../api/client";
import { useAutoRefresh } from "../api/use-api";

export type ShopDate = { on: string | null; error: ApiError | null };

const ShopDateContext = createContext<ShopDate | null>(null);

function asApiError(caught: unknown): ApiError {
  return caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null);
}

// The shop date: a /reports/morning request (field on); if it fails, as_of from /money/profit. It is read again with the
// read screens (focus, visibility, every few minutes), so a screen left open overnight moves to the new day; a failed
// read again keeps a known date.
export function ShopDateProvider({ children }: { children: ReactNode }) {
  const [value, setValue] = useState<ShopDate>({ on: null, error: null });
  const [round, setRound] = useState(0);
  const again = useCallback(() => setRound((previous) => previous + 1), []);
  useAutoRefresh(again);

  useEffect(() => {
    let current = true;
    apiFetch<{ on: string }>("/reports/morning")
      .then(
        (morning) => morning.on,
        () => apiFetch<{ as_of: string }>("/money/profit").then((profit) => profit.as_of),
      )
      .then(
        (on) => {
          if (current) setValue((previous) => (previous.on === on && previous.error === null ? previous : { on, error: null }));
        },
        (caught: unknown) => {
          if (current) setValue((previous) => (round > 0 && previous.on !== null ? previous : { on: null, error: asApiError(caught) }));
        },
      );
    return () => {
      current = false;
    };
  }, [round]);

  return <ShopDateContext.Provider value={value}>{children}</ShopDateContext.Provider>;
}

export function useShopDate(): ShopDate {
  const value = useContext(ShopDateContext);
  if (value === null) throw new Error("shop_date_provider_missing");
  return value;
}
