import { Link, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { IconLink } from "../../components/icons";
import type { CampDetail } from "../../lib/camps";
import { SeasonTag, SubjectTags } from "./CampFacts";
import { useAgesLine, useOpensLine } from "./campLines";
import { useCampReminders } from "./useCampReminders";

/** A summer camp's details on its listing page: the season they're from,
 * who it's for, when, what it costs, where to sign up, and a reminder when
 * registration opens. */
export function CampSection({ id, camp, website }: { id: string; camp: CampDetail; website: string | null }) {
  const { t } = useTranslation();
  const location = useLocation();
  const reminders = useCampReminders();
  const ages = useAgesLine(camp);
  const opens = useOpensLine(camp);
  const register = camp.registration_url || website;
  const on = reminders.has(id);
  return (
    <section className="localz-detail-section camp-section">
      <h3>{t("Summer camp")}</h3>
      <div className="camp-tags">
        <SeasonTag season={camp.season_year} />
        {camp.free && <span className="tag localz-tag">{t("Free")}</span>}
        <SubjectTags subjects={camp.subjects} />
      </div>
      <dl className="camp-facts">
        {ages && (
          <>
            <dt>{t("Ages")}</dt>
            <dd>{ages}</dd>
          </>
        )}
        {camp.dates_text && (
          <>
            <dt>{t("Dates")}</dt>
            <dd>{camp.dates_text}</dd>
          </>
        )}
        {camp.hours_text && (
          <>
            <dt>{t("Hours")}</dt>
            <dd>{camp.hours_text}</dd>
          </>
        )}
        {(camp.price_text || camp.free) && (
          <>
            <dt>{t("Price")}</dt>
            <dd>
              {camp.free ? t("Free") : camp.price_text}
              {camp.price_notes && <div className="localz-muted">{camp.price_notes}</div>}
              {camp.financial_aid && <div className="localz-muted">{t("Financial aid available")}</div>}
            </dd>
          </>
        )}
      </dl>
      {opens && <p className="camp-opens">{opens}</p>}
      {camp.next_season_note && <p>{camp.next_season_note}</p>}
      {!camp.confirmed && <p className="localz-card-note">{t("Details from a directory - check with the camp.")}</p>}
      <div className="localz-detail-actions">
        {register && (
          <a className="btn btn-primary" href={register} target="_blank" rel="noopener noreferrer">
            <IconLink />
            {camp.registration_url ? t("Register") : t("Camp website")}
          </a>
        )}
        {reminders.signedIn ? (
          <button type="button" className="btn" aria-pressed={on} disabled={reminders.busy === id || reminders.reminders === null} onClick={() => reminders.toggle(id, !on)}>
            {on ? t("Reminder on - tap to stop") : t("Remind me when registration opens")}
          </button>
        ) : (
          <Link className="btn" to={`/login?next=${encodeURIComponent(location.pathname)}`}>
            {t("Sign in to get a reminder")}
          </Link>
        )}
      </div>
      {reminders.error === 409 && <p className="localz-card-note">{t("You have 50 camp reminders already. Remove one to add another.")}</p>}
      {reminders.error !== null && reminders.error !== 409 && <p className="localz-card-note">{t("Couldn't save that just now. Try again in a moment.")}</p>}
      {on && <p className="localz-muted">{t("We'll email you when registration opens, or when the camp posts next summer's details.")}</p>}
    </section>
  );
}
