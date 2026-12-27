"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { useRouter } from "next/navigation";
import {
  ApiError,
  clearStoredToken,
  fetchCurrentUser,
  getStoredToken,
  loginApi,
  registerApi,
  storeToken,
} from "@/lib/api";
import { RegisterPayload, UserProfile } from "@/lib/types";

interface AuthContextValue {
  user: UserProfile | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: RegisterPayload) => Promise<void>;
  logout: (reason?: "expired" | "manual") => void;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<UserProfile | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const logout = useCallback(
    (reason: "expired" | "manual" = "manual") => {
      clearStoredToken();
      setToken(null);
      setUser(null);
      router.replace(reason === "expired" ? "/login?expired=1" : "/login");
    },
    [router],
  );

  const refreshUser = useCallback(async () => {
    const activeToken = getStoredToken();
    if (!activeToken) {
      setToken(null);
      setUser(null);
      setLoading(false);
      return;
    }

    try {
      const profile = await fetchCurrentUser(activeToken);
      setToken(activeToken);
      setUser(profile);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearStoredToken();
        setToken(null);
        setUser(null);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    const activeToken = getStoredToken();
    if (!activeToken) {
      Promise.resolve().then(() => {
        if (!cancelled) {
          setToken(null);
          setUser(null);
          setLoading(false);
        }
      });
      return () => {
        cancelled = true;
      };
    }

    fetchCurrentUser(activeToken)
      .then((profile) => {
        if (!cancelled) {
          setToken(activeToken);
          setUser(profile);
        }
      })
      .catch((err) => {
        if (!cancelled && err instanceof ApiError && err.status === 401) {
          clearStoredToken();
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const auth = await loginApi(email, password);
    storeToken(auth.access_token);
    setToken(auth.access_token);
    setUser(auth.user);
  }, []);

  const register = useCallback(async (payload: RegisterPayload) => {
    await registerApi(payload);
    // Register returns UserOut; authenticate immediately to obtain a Bearer JWT.
    const auth = await loginApi(payload.email, payload.password);
    storeToken(auth.access_token);
    setToken(auth.access_token);
    setUser(auth.user);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        loading,
        login,
        register,
        logout,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside <AuthProvider>.");
  }
  return ctx;
}
