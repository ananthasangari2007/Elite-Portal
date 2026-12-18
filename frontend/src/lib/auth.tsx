import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError, clearCsrf, ensureCsrf, hasSessionCandidate, setCsrfToken, setStoredToken } from "./api";
import {
  getFirebaseCurrentUserIdToken,
  mapFirebaseAuthError,
  signInWithGoogleAndGetIdToken,
  signOutFirebase,
  type GoogleProfileInfo,
} from "./firebase";
import { invalidateCache } from "./hooks";

export type Role = "student" | "coordinator" | "faculty" | "admin";
export type LoginPortal = Role | "assessment" | "staff";

export type User = {
  id: number;
  name: string;
  email: string;
  role: Role;
  phone?: string | null;
  phone_number?: string | null;
  roll_number?: string | null;
  register_number?: string | null;
  department?: string | null;
  year?: number | null;
  section?: string | null;
  designation?: string | null;
  employee_id?: string | null;
  linkedin_url?: string | null;
  github_url?: string | null;
  leetcode_url?: string | null;
  avatar_url?: string | null;
  handle?: string | null;
  headline?: string | null;
  profile_completed?: boolean;
  domain_selection_completed?: boolean;
  approval_status?: string;
  is_active?: boolean;
};

export type PendingOnboarding = {
  googleProfile: GoogleProfileInfo;
  existingProfile?: Partial<User> | null;
};

export type GoogleLoginOutcome =
  | { status: "authenticated"; user: User; redirect: string }
  | { status: "profile_required"; onboarding: PendingOnboarding };

export type CompleteProfileInput = {
  name: string;
  register_number: string;
  department: string;
  year: number;
  section?: string;
  phone_number?: string;
  linkedin_url?: string;
  github_url?: string;
  leetcode_url?: string;
  remember?: boolean;
};

type AuthState = {
  user: User | null;
  loading: boolean;
  /** Set when the session could not be verified because of a network/server problem (not a 401). */
  authError: string | null;
  pendingOnboarding: PendingOnboarding | null;
  login: (email: string, password: string, portal: LoginPortal, remember?: boolean) => Promise<User>;
  loginWithGoogle: (remember?: boolean) => Promise<GoogleLoginOutcome>;
  completeProfile: (payload: CompleteProfileInput) => Promise<User>;
  clearPendingOnboarding: () => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  setUser: (user: User | null) => void;
  hasRole: (...roles: Role[]) => boolean;
};

const AuthContext = createContext<AuthState | null>(null);

const ONBOARDING_STORAGE_KEY = "elite_pending_onboarding";

export const PORTAL_HOME: Record<Role, string> = {
  student: "/student",
  coordinator: "/assessment",
  faculty: "/assessment",
  admin: "/admin",
};

function readStoredOnboarding(): PendingOnboarding | null {
  try {
    const raw = sessionStorage.getItem(ONBOARDING_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as PendingOnboarding) : null;
  } catch {
    return null;
  }
}

function writeStoredOnboarding(value: PendingOnboarding | null) {
  try {
    if (value) sessionStorage.setItem(ONBOARDING_STORAGE_KEY, JSON.stringify(value));
    else sessionStorage.removeItem(ONBOARDING_STORAGE_KEY);
  } catch {
    // Ignore sessionStorage restrictions.
  }
}

// Shared across StrictMode double-mounts so only one /auth/me request is in flight.
let activeRefresh: Promise<{ user: User | null; error: string | null }> | null = null;

function checkSession(): Promise<{ user: User | null; error: string | null }> {
  if (activeRefresh) return activeRefresh;
  activeRefresh = (async () => {
    // Signed-out visitors: skip the probe entirely (previously every visit logged a 401).
    if (!hasSessionCandidate()) return { user: null, error: null };
    try {
      const res = await api.get<{ user: User; csrf_token?: string }>("/auth/me");
      if (res?.csrf_token) setCsrfToken(res.csrf_token);
      return { user: res?.user ?? null, error: null };
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        // Genuinely signed out / deactivated: clear client state once; no retry loop.
        setStoredToken(null);
        clearCsrf();
        return { user: null, error: null };
      }
      // Network failure, timeout or 5xx: keep the stored session and let the user retry.
      return { user: null, error: err instanceof ApiError ? err.message : "Could not verify your session." };
    } finally {
      activeRefresh = null;
    }
  })();
  return activeRefresh;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [pendingOnboarding, setPendingOnboarding] = useState<PendingOnboarding | null>(() => readStoredOnboarding());

  const refresh = useCallback(async () => {
    setLoading(true);
    const result = await checkSession();
    setUser(result.user);
    setAuthError(result.error);
    setLoading(false);
  }, []);

  useEffect(() => {
    let active = true;
    checkSession().then((result) => {
      if (!active) return;
      setUser(result.user);
      setAuthError(result.error);
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const handler = () => {
      clearCsrf();
      setStoredToken(null);
      invalidateCache();
      setUser(null);
    };
    window.addEventListener("elite:unauthorized", handler);
    return () => window.removeEventListener("elite:unauthorized", handler);
  }, []);

  const completeSession = useCallback(async (data: { user: User; csrf_token?: string; token?: string }) => {
    invalidateCache();
    setStoredToken(data.token ?? null);
    if (data.csrf_token) {
      setCsrfToken(data.csrf_token);
    } else {
      await ensureCsrf(true);
    }
    writeStoredOnboarding(null);
    setPendingOnboarding(null);
    setAuthError(null);
    setUser(data.user);
    return data.user;
  }, []);

  const login = useCallback(
    async (email: string, password: string, portal: LoginPortal, remember = false) => {
      const data = await api.post<{ user: User; csrf_token?: string; token?: string }>("/auth/login", {
        email,
        password,
        portal,
        remember,
      });
      return completeSession(data);
    },
    [completeSession]
  );

  const loginWithGoogle = useCallback(
    async (remember = true): Promise<GoogleLoginOutcome> => {
      let idToken: string;
      try {
        idToken = await signInWithGoogleAndGetIdToken();
      } catch (err) {
        throw new ApiError(mapFirebaseAuthError(err), 401, "firebase_client_error");
      }

      try {
        const data = await api.post<{
          profile_required?: boolean;
          redirect?: string;
          google_profile?: GoogleProfileInfo;
          existing_profile?: Partial<User> | null;
          user?: User;
          csrf_token?: string;
          token?: string;
        }>("/auth/firebase-google", {
          id_token: idToken,
          remember,
        });

        if (data.profile_required || !data.user) {
          const onboarding: PendingOnboarding = {
            googleProfile: data.google_profile || { email: "", name: "", picture: null },
            existingProfile: data.existing_profile ?? null,
          };
          writeStoredOnboarding(onboarding);
          setPendingOnboarding(onboarding);
          return { status: "profile_required", onboarding };
        }

        const authedUser = await completeSession({
          user: data.user,
          csrf_token: data.csrf_token,
          token: data.token,
        });
        return {
          status: "authenticated",
          user: authedUser,
          redirect: data.redirect || PORTAL_HOME[authedUser.role],
        };
      } catch (err) {
        await signOutFirebase();
        throw err;
      }
    },
    [completeSession]
  );

  const completeProfile = useCallback(
    async (payload: CompleteProfileInput) => {
      const fb = await getFirebaseCurrentUserIdToken();
      if (!fb?.idToken && !user) {
        throw new ApiError("Your Google sign-in session expired. Please sign in again.", 401, "unauthenticated");
      }
      const data = await api.post<{ user: User; csrf_token?: string; token?: string }>("/auth/complete-profile", {
        ...payload,
        id_token: fb?.idToken,
        remember: payload.remember ?? true,
      });
      return completeSession(data);
    },
    [completeSession, user]
  );

  const clearPendingOnboarding = useCallback(async () => {
    writeStoredOnboarding(null);
    setPendingOnboarding(null);
    await signOutFirebase();
  }, []);

  const logout = useCallback(async () => {
    try {
      const data = await api.post<{ csrf_token?: string }>("/auth/logout");
      if (data?.csrf_token) setCsrfToken(data.csrf_token);
      else clearCsrf();
    } catch {
      clearCsrf();
    } finally {
      writeStoredOnboarding(null);
      setPendingOnboarding(null);
      await signOutFirebase();
      setStoredToken(null);
      invalidateCache();
      setUser(null);
    }
  }, []);

  const hasRole = useCallback((...roles: Role[]) => !!user && roles.includes(user.role), [user]);

  const value = useMemo(
    () => ({
      user,
      loading,
      authError,
      pendingOnboarding,
      login,
      loginWithGoogle,
      completeProfile,
      clearPendingOnboarding,
      logout,
      refresh,
      setUser,
      hasRole,
    }),
    [
      user,
      loading,
      authError,
      pendingOnboarding,
      login,
      loginWithGoogle,
      completeProfile,
      clearPendingOnboarding,
      logout,
      refresh,
      hasRole,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
