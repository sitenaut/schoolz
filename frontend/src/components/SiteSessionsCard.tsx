import { useEffect, useState } from "react";
import { type SiteSession, endAllSiteSessions, endSiteSession, fetchSiteSessions, siteName } from "../lib/siteSessions";
import { IconShield } from "./icons";
import { SectionCard } from "./ui/SectionCard";
import { useToast } from "./ui/Toast";

const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });

/** Our other sites this account is signed in to, each on its own device
 * (docs/SITES_DESIGN.md). Nothing shows until there's something to list. */
export function SiteSessionsCard() {
  const toast = useToast();
  const [sessions, setSessions] = useState<SiteSession[]>([]);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    fetchSiteSessions().then(
      (list) => alive && setSessions(list),
      () => alive && setFailed(true),
    );
    return () => {
      alive = false;
    };
  }, []);

  if (failed) {
    return (
      <SectionCard title="Other sites" icon={<IconShield />}>
        <p className="note">Couldn't load where else you're signed in. Reload the page to try again.</p>
      </SectionCard>
    );
  }
  if (!sessions.length) return null;

  const end = async (request: Promise<boolean>, left: SiteSession[]) => {
    setBusy(true);
    const ok = await request;
    setBusy(false);
    if (ok) setSessions(left);
    toast(ok ? { title: "Signed out", tone: "ok" } : { title: "Couldn't sign out. Try again.", tone: "bad" });
  };

  return (
    <SectionCard title="Other sites" description="Where else you're signed in with this account." icon={<IconShield />}>
      {sessions.map((s) => {
        const name = siteName(s.site) ?? s.site;
        return (
          <div className="info-row" key={s.id}>
            <span className="ico">
              <IconShield />
            </span>
            <div className="txt">
              <b>
                {name}
                {s.device ? ` on ${s.device}` : ""}
              </b>
              <small>
                Signed in {day(s.created_at)} · last used {day(s.last_used_at)}
              </small>
            </div>
            <button
              className="btn sm"
              disabled={busy}
              aria-label={`Sign out of ${name}${s.device ? ` on ${s.device}` : ""}`}
              onClick={() => void end(endSiteSession(s.id), sessions.filter((x) => x.id !== s.id))}
            >
              Sign out
            </button>
          </div>
        );
      })}
      {sessions.length > 1 && (
        <div className="sc-ft" style={{ marginTop: 4 }}>
          <button className="btn" disabled={busy} onClick={() => void end(endAllSiteSessions(), [])}>
            Sign out of all of these
          </button>
        </div>
      )}
    </SectionCard>
  );
}
