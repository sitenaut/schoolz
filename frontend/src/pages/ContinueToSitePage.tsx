import { useState } from "react";
import { Navigate, useLocation, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { continueTo, siteName } from "../lib/siteSessions";

const CHALLENGE = /^[A-Za-z0-9_-]{43}$/;

/** "Continue to Campz as you@example.com?": where our other sites send
 * someone to sign in (docs/SITES_DESIGN.md). Nothing is handed over until
 * they press Continue, and the address they go back to comes from the API,
 * never from this link. */
export function ContinueToSitePage({ go = (url: string) => window.location.replace(url) }: { go?: (url: string) => void }) {
  const { user, loading, logout } = useAuth();
  const location = useLocation();
  const [params] = useSearchParams();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const site = params.get("site") ?? "";
  const challenge = params.get("challenge") ?? "";
  const state = params.get("state") ?? "";
  const name = siteName(site);

  if (!name || !CHALLENGE.test(challenge) || !state) {
    return (
      <div className="page">
        <h1>Sign in</h1>
        <div className="empty">This sign-in link isn't complete. Go back to the site you came from and press Sign in again.</div>
      </div>
    );
  }
  if (loading) return <p className="note" style={{ margin: "3rem" }}>Loading…</p>;
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />;

  const onContinue = async () => {
    setBusy(true);
    setFailed(false);
    try {
      go(await continueTo(site, challenge, state));
    } catch {
      setFailed(true);
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <div className="eyebrow">Sign in with schoolz</div>
      <h1>Continue to {name}?</h1>
      <div className="card">
        <p style={{ marginTop: 0 }}>
          You'll be signed in to {name} as <strong>{user.email}</strong>.
        </p>
        <p className="note">
          {name} can only use your account for its own features. It can't see your children or their schoolwork. You can sign
          it out any time under Account, then Security.
        </p>
        {failed && <div className="banner bad">Couldn't sign you in to {name} just now. Try again.</div>}
        <div className="actions bare" style={{ marginTop: 12 }}>
          <button className="action primary" disabled={busy} onClick={onContinue}>
            {busy ? "Continuing…" : `Continue to ${name}`}
          </button>
          <button className="action" disabled={busy} onClick={() => void logout()}>
            Use a different account
          </button>
        </div>
      </div>
    </div>
  );
}
