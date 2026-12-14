import { useCallback, useEffect, useState } from "react";

import { ApiError, apiFetch } from "./client";

export type ApiState<T> = {
  loading: boolean;
  error: ApiError | null;
  data: T | null;
  // The path `data` was read from (null without data): tells a stale answer from a current one.
  dataPath?: string | null;
  reload: () => void;
};

function asApiError(caught: unknown): ApiError {
  return caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null);
}

// A read screen left open reads again on its own this often, while the page is visible.
export const REFRESH_EVERY_MS = 5 * 60 * 1000;
// Focus and visibility come in bursts (alt-tab, a tab switch fires both): one silent read per this window.
const REFRESH_GAP_MS = 10 * 1000;

export type UseApiOptions = {
  // Read screens only: read again silently on window focus, on the page becoming visible and every REFRESH_EVERY_MS.
  // Not for forms: a new answer would start their fields over.
  refresh?: boolean;
};

// Calls onRefresh when the window gets focus back, when the page becomes visible again and every REFRESH_EVERY_MS
// while it is visible; bursts closer than REFRESH_GAP_MS give one call.
export function useAutoRefresh(onRefresh: () => void, enabled = true): void {
  useEffect(() => {
    if (!enabled) return;
    let last = -Infinity;
    const fire = () => {
      if (document.visibilityState === "hidden") return;
      const now = Date.now();
      if (now - last < REFRESH_GAP_MS) return;
      last = now;
      onRefresh();
    };
    const onVisibility = () => {
      if (document.visibilityState !== "hidden") fire();
    };
    window.addEventListener("focus", fire);
    document.addEventListener("visibilitychange", onVisibility);
    const timer = window.setInterval(fire, REFRESH_EVERY_MS);
    return () => {
      window.removeEventListener("focus", fire);
      document.removeEventListener("visibilitychange", onVisibility);
      window.clearInterval(timer);
    };
  }, [onRefresh, enabled]);
}

// path === null loads nothing; a response for a stale path or an earlier reload is dropped. With refresh the read runs
// again silently: the shown data stays until the new answer, and a failed silent read changes nothing on screen.
export function useApi<T>(path: string | null, options: UseApiOptions = {}): ApiState<T> {
  const [round, setRound] = useState(0);
  const [silent, setSilent] = useState(0);
  const [state, setState] = useState<Omit<ApiState<T>, "reload">>({
    loading: path !== null,
    error: null,
    data: null,
    dataPath: null,
  });

  useEffect(() => {
    if (path === null) {
      setState({ loading: false, error: null, data: null, dataPath: null });
      return;
    }
    let current = true;
    setState((previous) => ({ ...previous, loading: true, error: null }));
    apiFetch<T>(path).then(
      (data) => {
        if (current) setState({ loading: false, error: null, data, dataPath: path });
      },
      (caught: unknown) => {
        if (current) setState({ loading: false, error: asApiError(caught), data: null, dataPath: null });
      },
    );
    return () => {
      current = false;
    };
  }, [path, round]);

  useEffect(() => {
    if (silent === 0 || path === null) return;
    let current = true;
    apiFetch<T>(path).then(
      (data) => {
        // A silent answer lands only over a settled read: a loud read in flight owns the state.
        if (current) setState((previous) => (previous.loading ? previous : { loading: false, error: null, data, dataPath: path }));
      },
      () => {
        // A failed silent read keeps what is on screen; the next trigger tries again.
      },
    );
    return () => {
      current = false;
    };
    // path is read here but a new path starts a loud read of its own; only a new silent round fires this effect.
  }, [silent]);

  const refreshSilently = useCallback(() => setSilent((value) => value + 1), []);
  useAutoRefresh(refreshSilently, options.refresh === true && path !== null);

  const reload = useCallback(() => setRound((value) => value + 1), []);
  return { ...state, reload };
}

// Retry of a block over several reads: the failed reads again, or every read when none failed (its body did).
export function reloadReads(reads: ReadonlyArray<Pick<ApiState<unknown>, "error" | "reload">>): void {
  const failed = reads.filter((read) => read.error !== null);
  for (const read of failed.length > 0 ? failed : reads) read.reload();
}
