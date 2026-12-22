import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setSessionExpiredHandler, tokens } from "@/api/client";
import { qk, useMe } from "@/api/hooks";
import type { AuthResponse, User } from "@/api/types";

interface AuthValue {
  user: User | null;
  /** True while a stored session is being validated on first load. */
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<void>;
  logout: () => void;
}

const Ctx = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [hasToken, setHasToken] = useState(() => !!tokens.access);
  const me = useMe(hasToken);

  const logout = useCallback(() => {
    if (tokens.cookieMode) void api("/auth/logout", { method: "POST", auth: false }).catch(() => undefined); // clears the HttpOnly cookie
    tokens.clear();
    setHasToken(false);
    qc.clear(); // never leave one user's data in the cache for the next sign-in
  }, [qc]);

  useEffect(() => { setSessionExpiredHandler(logout); }, [logout]);
  useEffect(() => { if (me.isError) logout(); }, [me.isError, logout]);

  const accept = useCallback((r: AuthResponse) => {
    tokens.set(r.tokens.access_token, r.tokens.refresh_token);
    qc.setQueryData(qk.me, r.user);
    setHasToken(true);
  }, [qc]);

  const login = useCallback(async (email: string, password: string) => {
    accept(await api<AuthResponse>("/auth/login", { method: "POST", body: { email, password }, auth: false }));
  }, [accept]);

  const register = useCallback(async (name: string, email: string, password: string) => {
    accept(await api<AuthResponse>("/auth/register", { method: "POST", body: { name, email, password }, auth: false }));
  }, [accept]);

  const value = useMemo<AuthValue>(() => ({
    user: hasToken ? (me.data ?? null) : null,
    loading: hasToken && me.isPending,
    login, register, logout,
  }), [hasToken, me.data, me.isPending, login, register, logout]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside <AuthProvider>");
  return v;
}
