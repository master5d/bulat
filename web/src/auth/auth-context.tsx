import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { ApiError, apiFetch, setUnauthorizedHandler } from "../api/client";
import { resetShopTimezone } from "../inquiries/shop-timezone";
import { clearToken, getToken, setToken } from "./session";

export type Role = "owner" | "staff" | "technologist" | "master";

export type Me = {
  kind: "human" | "agent";
  login: string | null;
  agent_name: string | null;
  role: Role | null;
  section_id: string | null;
  worker_id: string | null;
};

type LoginReply = { token: string; expires_at: string; user: { login: string; role: Role } };

type AuthState = {
  hasToken: boolean;
  me: Me | null;
  error: ApiError | null;
};

export type Auth = {
  me: Me | null;
  hasToken: boolean;
  error: ApiError | null;
  login(login: string, password: string): Promise<void>;
  logout(): Promise<void>;
  retry(): void;
};

const AuthContext = createContext<Auth | null>(null);

function asApiError(caught: unknown): ApiError {
  return caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>(() => ({ hasToken: getToken() !== null, me: null, error: null }));
  const [round, setRound] = useState(0);

  // Any 401: the client has already cleared the token; forgetting the user makes RequireRole send to /login?next=.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      resetShopTimezone();
      setState({ hasToken: false, me: null, error: null });
    });
    return () => setUnauthorizedHandler(() => {});
  }, []);

  const needsMe = state.hasToken && state.me === null && state.error === null;
  useEffect(() => {
    if (!needsMe) return;
    let current = true;
    apiFetch<Me>("/auth/me").then(
      (me) => {
        if (current) setState({ hasToken: true, me, error: null });
      },
      (caught: unknown) => {
        const error = asApiError(caught);
        if (current && error.status !== 401) setState((previous) => ({ ...previous, error }));
      },
    );
    return () => {
      current = false;
    };
  }, [needsMe, round]);

  const login = useCallback(async (loginName: string, password: string) => {
    const reply = await apiFetch<LoginReply>("/auth/login", {
      method: "POST",
      json: { login: loginName, password },
    });
    setToken(reply.token);
    const me = await apiFetch<Me>("/auth/me");
    setState({ hasToken: true, me, error: null });
  }, []);

  const logout = useCallback(async () => {
    try {
      await apiFetch<void>("/auth/logout", { method: "POST" });
    } catch {
      // The token is dropped locally even when the server cannot be reached.
    } finally {
      resetShopTimezone();
      clearToken();
      setState({ hasToken: false, me: null, error: null });
    }
  }, []);

  const retry = useCallback(() => {
    setState((previous) => ({ ...previous, error: null }));
    setRound((value) => value + 1);
  }, []);

  const value = useMemo<Auth>(
    () => ({ me: state.me, hasToken: state.hasToken, error: state.error, login, logout, retry }),
    [state, login, logout, retry],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (auth === null) throw new Error("auth_provider_missing");
  return auth;
}
