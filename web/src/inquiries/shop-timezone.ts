import { useCallback, useEffect, useState } from "react";

import { ApiError, apiFetch } from "../api/client";

let timezone: string | null = null;
let pending: Promise<string> | null = null;

export function resetShopTimezone(): void {
  timezone = null;
  pending = null;
}

function readTimezone(): Promise<string> {
  if (timezone !== null) return Promise.resolve(timezone);
  if (pending !== null) return pending;

  const request: Promise<string> = apiFetch<{ timezone: string }>("/shop").then((shop) => {
    // A response from before a reset must not populate the new session's cache.
    if (pending === request) timezone = shop.timezone;
    return shop.timezone;
  }).finally(() => {
    if (pending === request) pending = null;
  });
  pending = request;
  return request;
}

type TimezoneState = { timezone: string | null; loading: boolean; error: ApiError | null };

export function useShopTimezone(enabled: boolean): TimezoneState & { reload: () => void } {
  const [round, setRound] = useState(0);
  const [state, setState] = useState<TimezoneState>(() => ({
    timezone: enabled ? timezone : null,
    loading: enabled && timezone === null,
    error: null,
  }));

  useEffect(() => {
    if (!enabled) {
      setState({ timezone: null, loading: false, error: null });
      return;
    }
    if (timezone !== null) {
      setState({ timezone, loading: false, error: null });
      return;
    }
    let current = true;
    setState({ timezone: null, loading: true, error: null });
    readTimezone().then(
      (loaded) => {
        if (current) setState({ timezone: loaded, loading: false, error: null });
      },
      (caught: unknown) => {
        const error = caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null);
        if (current) setState({ timezone: null, loading: false, error });
      },
    );
    return () => { current = false; };
  }, [enabled, round]);

  const reload = useCallback(() => {
    if (!enabled) return;
    resetShopTimezone();
    setRound((value) => value + 1);
  }, [enabled]);

  // The module cache answers on the first enabled render; the effect only syncs state afterwards.
  const known = (enabled ? timezone : null) ?? state.timezone;
  const loading = enabled && known === null && state.error === null;
  return { ...state, timezone: known, loading, reload };
}
