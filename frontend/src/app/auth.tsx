// Session state. The session itself lives in the HttpOnly lf_session cookie set by
// the backend; the browser keeps only the /me result in memory (never localStorage).
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { authApi, type Me } from "../features/auth/api";
import { ApiError, isAbort, onPendingDeletion, onUnauthorized } from "../shared/api/client";

type AuthState =
  | { status: "loading" }
  | { status: "anonymous"; reason?: "expired" | "logged_out" }
  | { status: "authenticated"; user: Me }
  | { status: "error"; message: string };

interface AuthApi {
  state: AuthState;
  user: Me | null;
  setUser: (u: Me) => void;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
  /** Drop the in-memory user after the server has already revoked the session. */
  clear: (reason?: "expired" | "logged_out") => void;
}

const AuthContext = createContext<AuthApi | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const user = await authApi.me(signal);
      setState({ status: "authenticated", user });
    } catch (e) {
      if (isAbort(e)) return;
      if (e instanceof ApiError && e.status === 401) setState({ status: "anonymous" });
      else setState({ status: "error", message: "Can't reach LinkForge right now." });
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void refresh(ctrl.signal);
    return () => ctrl.abort();
  }, [refresh]);

  // Any API call that hits 401 (expired / revoked session) drops us to the login page.
  useEffect(
    () =>
      onUnauthorized(() =>
        setState((s) => (s.status === "authenticated" ? { status: "anonymous", reason: "expired" } : s)),
      ),
    [],
  );

  // A 403 account_pending_deletion means our cached /me is stale: re-read it, and the
  // route guard then shows the restore screen.
  useEffect(() => onPendingDeletion(() => void refresh()), [refresh]);

  const logout = useCallback(async () => {
    try {
      await authApi.logout(); // idempotent 204, clears the cookie
    } finally {
      setState({ status: "anonymous", reason: "logged_out" });
    }
  }, []);

  const value = useMemo<AuthApi>(
    () => ({
      state,
      user: state.status === "authenticated" ? state.user : null,
      setUser: (user) => setState({ status: "authenticated", user }),
      refresh: () => refresh(),
      logout,
      clear: (reason) => setState({ status: "anonymous", reason }),
    }),
    [state, refresh, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthApi {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
