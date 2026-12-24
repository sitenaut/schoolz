import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { apiFetch } from "../api";
import { setInternalTraffic } from "../lib/analytics";
import { SIGNED_OUT_EVENT, dropSiteKey, getSiteKey } from "../lib/siteSignIn";
import { AuthContext, type AuthContextValue, type CurrentUser } from "./authContextValue";

type SelfOut = { site: string; email: string; preferred_language: string | null; staff: boolean };

/** Who is signed in to a site other than schoolz. All it knows is what its
 * header shows: an address with most of it hidden, and no permissions,
 * whoever it is. */
function asUser(me: SelfOut): CurrentUser {
  return {
    id: me.email,
    email: me.email,
    username: me.email,
    is_admin: false,
    permissions: [],
    auth_mode: "site",
    preferred_language: me.preferred_language,
    sign_in_method: "password",
    created_at: null,
    student_profile_id: null,
  };
}

const elsewhere = async () => {
  throw new Error("Accounts are managed on schoolz");
};

export function SiteAuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  // Only the newest check, or a sign-out, may set the user.
  const latest = useRef(0);

  const refresh = useCallback(async () => {
    const mine = ++latest.current;
    let next: CurrentUser | null = null;
    if (getSiteKey()) {
      try {
        const res = await apiFetch("/site-sessions/self");
        if (res.ok) {
          const me: SelfOut = await res.json();
          // Counts this browser's visits as the team's, as a staff sign-in
          // does on schoolz: the flag is kept per address.
          if (me.staff) setInternalTraffic(true);
          next = asUser(me);
        }
      } catch {
        // Unreachable: shown as signed out until the next load. The key stays.
      }
    }
    if (mine !== latest.current) return;
    setUser(next);
    setLoading(false);
  }, []);

  useEffect(() => {
    void refresh();
    const signedOut = () => {
      latest.current += 1;
      setUser(null);
      setLoading(false);
    };
    window.addEventListener(SIGNED_OUT_EVENT, signedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signedOut);
  }, [refresh]);

  const logout = async () => {
    try {
      await apiFetch("/site-sessions/self/revoke", { method: "POST" });
    } catch {
      /* unreachable: signed out here all the same */
    }
    dropSiteKey();
  };

  const value: AuthContextValue = {
    user,
    loading,
    authTimedOut: false,
    error: null,
    logout,
    refresh,
    registerLocal: elsewhere,
    loginLocal: elsewhere,
    loginWithGoogle: elsewhere,
    loginWithPasswordSupabase: elsewhere,
    registerWithPasswordSupabase: elsewhere,
    resendConfirmationEmailSupabase: elsewhere,
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
