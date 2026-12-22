import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setSessionExpiredHandler, tokens } from "@/api/client";
import { qk, useMe } from "@/api/hooks";
import type { AuthResponse, LoginResponse, User } from "@/api/types";

interface AuthValue {
  user: User | null;
  /** True while a stored session is being validated on first load. */
  loading: boolean;
  /** Resolves to {mfaToken} when the account has two-step verification on; call completeMfa to finish. */
  login: (email: string, password: string) => Promise<{ mfaToken: string | null }>;
  completeMfa: (mfaToken: string, code: string) => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<void>;
  /** Public demo only: starts an isolated guest session with a sample complaint. Resolves to that complaint's id. */
  startDemo: (scenario?: string, options?: { prerun?: boolean }) => Promise<string>;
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
    const r = await api<LoginResponse>("/auth/login", { method: "POST", body: { email, password }, auth: false });
    if (r.mfa_required && r.mfa_token) return { mfaToken: r.mfa_token };
    if (!r.tokens || !r.user) throw new Error("Unexpected sign-in response");
    accept({ user: r.user, tokens: r.tokens });
    return { mfaToken: null };
  }, [accept]);

  const completeMfa = useCallback(async (mfaToken: string, code: string) => {
    accept(await api<AuthResponse>("/auth/mfa/verify", { method: "POST", body: { mfa_token: mfaToken, code }, auth: false }));
  }, [accept]);

  const register = useCallback(async (name: string, email: string, password: string) => {
    accept(await api<AuthResponse>("/auth/register", { method: "POST", body: { name, email, password }, auth: false }));
  }, [accept]);

  const startDemo = useCallback(async (scenario?: string, options?: { prerun?: boolean }) => {
    const r = await api<AuthResponse & { complaint_id: string }>("/demo/session", { method: "POST", body: { ...(scenario ? { scenario } : {}), ...(options?.prerun ? { prerun: true } : {}) }, auth: false });
    qc.clear();
    accept(r);
    return r.complaint_id;
  }, [accept, qc]);

  const value = useMemo<AuthValue>(() => ({
    user: hasToken ? (me.data ?? null) : null,
    loading: hasToken && me.isPending,
    login, completeMfa, register, startDemo, logout,
  }), [hasToken, me.data, me.isPending, login, completeMfa, register, startDemo, logout]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside <AuthProvider>");
  return v;
}
