"use client";
// Session context: single source of truth for login state across pages.
// Wraps the app in layout (Module 4+ will add profile editing on top).
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { authApi, clearSession, loadSession, saveSession, type SessionUser } from "@/lib/auth";

type Ctx = {
  token: string | null;
  user: SessionUser | null;
  ready: boolean;
  error: string | null;
  login: (phone: string, password: string, role?: string) => Promise<void>;
  register: (b: { phone: string; email?: string; password: string; full_name: string; roles: ("driver" | "passenger")[]; mileage?: number; available_seats?: number; avatar_url?: string; vehicle_make?: string; vehicle_model?: string; vehicle_year?: number; vehicle_color?: string; vehicle_plate_no?: string; vehicle_seats_total?: number; vehicle_fuel_type?: string; vehicle_image_url?: string }) => Promise<void>;
  logout: () => void;
  refresh: () => Promise<void>;
  setVerified: () => void;
};

const SessionCtx = createContext<Ctx | null>(null);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<SessionUser | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const sync = () => {
      const s = loadSession();
      setToken(s.token);
      setUser(s.user);
    };
    sync();
    setReady(true);
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);

  const login = useCallback(async (identifier: string, password: string, role?: string) => {
    setError(null);
    try {
      const r = await authApi.login({ phone: identifier, password, role });
      saveSession(r.access_token, r.user);
      setToken(r.access_token);
      setUser(r.user);
    } catch (e: unknown) {
      // Clear any stale session so a failed login doesn't leave an invalid
      // token that would cause 401s on every subsequent authenticated request.
      clearSession();
      setToken(null);
      setUser(null);
      setError(e instanceof Error ? e.message : "Login failed");
      throw e;
    }
  }, []);

  const register = useCallback(async (b: { phone: string; email?: string; password: string; full_name: string; roles: ("driver" | "passenger")[]; mileage?: number }) => {
    setError(null);
    try {
      const r = await authApi.register(b);
      saveSession(r.access_token, r.user);
      setToken(r.access_token);
      setUser(r.user);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Register failed");
      throw e;
    }
  }, []);

  const logout = useCallback(() => {
    clearSession();
    setToken(null);
    setUser(null);
  }, []);

  const refresh = useCallback(async () => {
    if (!loadSession().token) return;
    const u = await authApi.me();
    const s = loadSession();
    if (s.token) saveSession(s.token, u);
    setUser(u);
  }, []);

  const setVerified = useCallback(() => {
    setUser((u) => {
      if (!u) return u;
      const nu = { ...u, phone_verified: true };
      const s = loadSession();
      if (s.token) saveSession(s.token, nu);
      return nu;
    });
  }, []);

  return (
    <SessionCtx.Provider value={{ token, user, ready, error, login, register, logout, refresh, setVerified }}>
      {children}
    </SessionCtx.Provider>
  );
}

export function useSession() {
  const c = useContext(SessionCtx);
  if (!c) throw new Error("useSession must be used inside SessionProvider");
  return c;
}
