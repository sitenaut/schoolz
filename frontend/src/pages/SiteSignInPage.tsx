import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { safeNext } from "../lib/safeNext";
import { HOME, SITE, SITE_NAME, isOnAnotherSite } from "../lib/sites";
import { finishSignIn, signInAddress } from "../lib/siteSignIn";

const goTo = (href: string) => window.location.assign(href);

function ContinueWithSchoolz({ next, go }: { next: string; go: (href: string) => void }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const start = async () => {
    setBusy(true);
    setFailed(false);
    try {
      go(await signInAddress(next));
    } catch {
      // This browser keeps nothing for the site, so the answer couldn't be checked.
      setFailed(true);
      setBusy(false);
    }
  };
  return (
    <>
      {failed && <div className="banner bad">{t("Your browser is blocking storage for this site, so signing in can't work here.")}</div>}
      <button className="btn btn-primary" disabled={busy} onClick={() => void start()}>
        {t("Continue with schoolz")}
      </button>
    </>
  );
}

/** /login on our other sites. Always a button to press: no site signs anyone
 * in without them knowing. */
export function SiteSignInPage({ go = goTo }: { go?: (href: string) => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [params] = useSearchParams();
  const asked = safeNext(params.get("next"));
  const next = isOnAnotherSite(asked) ? HOME : asked;
  if (user) return <Navigate to={next} replace />;
  return (
    <div className="page page-narrow">
      <h1>{t("Sign in to {{site}}", { site: SITE_NAME[SITE] })}</h1>
      <p>{t("{{site}} uses your schoolz account. You'll sign in on schoolz, then come back here.", { site: SITE_NAME[SITE] })}</p>
      <ContinueWithSchoolz next={next} go={go} />
    </div>
  );
}

// Once per address, not per mount: a code works once, and React's StrictMode
// runs an effect twice in development.
let finishing: { hash: string; result: Promise<string | null> } | null = null;

/** /signed-in#code=...: where schoolz sends someone back to. */
export function SignedInPage({ go = goTo }: { go?: (href: string) => void }) {
  const { t } = useTranslation();
  const { refresh } = useAuth();
  const navigate = useNavigate();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    const { hash, pathname } = window.location;
    if (hash || !finishing) finishing = { hash, result: finishSignIn(hash) };
    // The code is spent by now or never will be: out of the address bar.
    if (hash) window.history.replaceState(window.history.state, "", pathname);
    void finishing.result.then(async (next) => {
      if (!live) return;
      if (next === null) return setFailed(true);
      await refresh();
      navigate(next, { replace: true });
    });
    return () => {
      live = false;
    };
  }, [navigate, refresh]);

  if (!failed) return <p className="note">{t("Signing you in…")}</p>;
  return (
    <div className="page page-narrow">
      <h1>{t("That sign-in didn't work")}</h1>
      <p>{t("It may have taken too long. Try again.")}</p>
      <ContinueWithSchoolz next={HOME} go={go} />
    </div>
  );
}
