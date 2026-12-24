import { createContext } from "react";

export type CurrentUser = {
  id: string;
  email: string;
  username: string;
  /** Super admin: every permission, and manages users/roles. */
  is_admin: boolean;
  permissions: string[];
  auth_mode: string;
  preferred_language?: string | null;
  sign_in_method: "password" | "google";
  // Two-step sign-in for admins (SZ-18, components/MfaGate.tsx).
  mfa_required?: boolean;
  mfa_passed?: boolean;
  mfa_enforced?: boolean;
  created_at: string | null;
  // Set when this login belongs to a student (not a guardian) - see
  // backend routers/student_accounts.py.
  student_profile_id: string | null;
  // Gradez's To do length, kept per account. Null until the person picks one.
  todo_view?: "next" | "week" | null;
};

export type AuthContextValue = {
  user: CurrentUser | null;
  loading: boolean;
  /** True once the auth check has been stuck long enough that the UI
   * should stop pretending it's still about to finish. */
  authTimedOut: boolean;
  error: string | null;
  /** These resolve true once signed in; on failure they set `error` and resolve false. */
  registerLocal: (email: string, username: string, password: string) => Promise<boolean>;
  loginLocal: (usernameOrEmail: string, password: string) => Promise<boolean>;
  loginWithGoogle: (returnTo?: string) => Promise<void>;
  loginWithPasswordSupabase: (email: string, password: string) => Promise<boolean>;
  registerWithPasswordSupabase: (email: string, password: string, returnTo?: string) => Promise<boolean>;
  resendConfirmationEmailSupabase: (email: string, returnTo?: string) => Promise<boolean>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
};

export const AuthContext = createContext<AuthContextValue | null>(null);
