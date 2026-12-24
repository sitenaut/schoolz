import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { SeoHead } from "../../components/SeoHead";
import { IconChevronLeft, IconPin, IconSearch, IconTent, IconX } from "../../components/icons";
import { type CampFilter, type CampItem, NO_FILTER, type PlacedCamp, SUBJECT_FILTERS, currentSeason, matchesFilter, orderCamps, searchCamps } from "../../lib/camps";
import { boxAround, useLocalzScope } from "../../lib/localzWhere";
import { usePrerenderReady } from "../../lib/prerenderReady";
import { ON_CAMPZ, listingPath } from "../../lib/sites";
import { CategoryIcon } from "./CategoryIcon";
import { SeasonTag, SubjectTags } from "./CampFacts";
import { useAgesLine, useOpensLine } from "./campLines";
import { LocationButton } from "./LocationButton";
import { RadiusChips } from "./RadiusChips";
import { useCampReminders } from "./useCampReminders";

const PAGE = 30;
const AGES = Array.from({ length: 16 }, (_, i) => i + 3);

/** /localz/camps - summer camps near you. Every camp in the visitor's coarse
 * box (or county) comes down once; the subject, age, cost and word filters
 * and the closest-first order all run on the device. */
export function LocalzCampsPage() {
  const { t } = useTranslation();
  const scope = useLocalzScope();
  const near = scope.near;
  const county = scope.county;
  const [items, setItems] = useState<CampItem[] | null>(null);
  const [error, setError] = useState(false);
  const [filter, setFilter] = useState<CampFilter>(NO_FILTER);
  const [draft, setDraft] = useState("");
  const [paging, setPaging] = useState({ sig: "", n: PAGE });
  const reminders = useCampReminders();

  const boxKey = near ? JSON.stringify(boxAround(near.lat, near.lon, near.miles)) : "";
  useEffect(() => {
    let cancelled = false;
    searchCamps({ county: county || undefined, box: boxKey ? JSON.parse(boxKey) : undefined })
      .then((rows) => {
        if (cancelled) return;
        setItems(rows);
        setError(false);
      })
      .catch(() => !cancelled && setError(true));
    return () => {
      cancelled = true;
    };
  }, [county, boxKey]);

  useEffect(() => {
    const id = setTimeout(() => setFilter((f) => ({ ...f, query: draft.trim() })), 250);
    return () => clearTimeout(id);
  }, [draft]);
  usePrerenderReady(items !== null || error);

  const ordered = useMemo(() => orderCamps((items ?? []).filter((c) => matchesFilter(c, filter)), near), [items, filter, near]);
  // "Show more" starts again from one page whenever what's listed changes.
  const sig = JSON.stringify([filter, boxKey, near?.lat, near?.lon, county]);
  const shown = paging.sig === sig ? paging.n : PAGE;
  const filtered = filter.subject !== "" || filter.age !== null || filter.freeOnly || filter.postedOnly || filter.query !== "";
  const set = (patch: Partial<CampFilter>) => setFilter((f) => ({ ...f, ...patch }));
  const ahead = currentSeason();

  return (
    <div>
      <SeoHead
        title={ON_CAMPZ ? t("Summer camps in South Jersey · Campz") : t("Summer camps · Localz")}
        description={t("Summer camps in Camden, Burlington and Gloucester counties: theatre, dance, sports, STEM and day camps, with ages, dates and prices.")}
        path="/localz/camps"
      />
      <div className="localz-nav-row">
        {!ON_CAMPZ && (
          <Link className="localz-back-link" to="/localz/kids-family">
            <IconChevronLeft />
            {t("Kids & Family")}
          </Link>
        )}
        <LocationButton />
      </div>
      <div className="localz-cat-head">
        {ON_CAMPZ ? <IconTent className="localz-cat-icon" /> : <CategoryIcon category="kids-family" className="localz-cat-icon" />}
        <div>
          <h2>{t("Summer camps")}</h2>
          <p className="localz-lede">
            {t("Camps in Camden, Burlington and Gloucester counties. Most haven't posted summer {{year}} yet, so you'll see last summer's details, labelled.", { year: ahead })}
          </p>
        </div>
      </div>

      {reminders.signedIn && reminders.reminders && reminders.reminders.length > 0 && (
        <section className="camp-reminders" aria-label={t("Your camp reminders")}>
          <h3>{t("Your reminders")}</h3>
          <ul>
            {reminders.reminders.map((r) => (
              <li key={r.resource_service_id}>
                <Link to={listingPath({ id: r.resource_service_id, is_camp: true })}>{r.name}</Link>
                <button
                  type="button"
                  className="btn icon"
                  onClick={() => reminders.toggle(r.resource_service_id, false)}
                  disabled={reminders.busy === r.resource_service_id}
                  aria-label={t("Stop reminders for {{name}}", { name: r.name })}
                >
                  <IconX />
                </button>
              </li>
            ))}
          </ul>
          <p className="localz-muted">{t("We'll email you when registration opens, or when the camp posts next summer's details.")}</p>
        </section>
      )}

      <RadiusChips />
      <div className="camp-subject-chips" role="group" aria-label={t("Kind of camp")}>
        {SUBJECT_FILTERS.map((s) => (
          <button type="button" key={s.key || "all"} className="chip" aria-pressed={filter.subject === s.key} onClick={() => set({ subject: s.key })}>
            {t(s.label)}
          </button>
        ))}
      </div>
      <div className="camp-filters">
        <div className="search">
          <IconSearch />
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={t("Search camps…")}
            aria-label={t("Search camps")}
            autoComplete="off"
            maxLength={100}
          />
          {draft && (
            <button className="search-clear" onClick={() => setDraft("")} aria-label={t("Clear search")}>
              <IconX />
            </button>
          )}
        </div>
        <label className="camp-age">
          <span>{t("Child's age")}</span>
          <select value={filter.age ?? ""} onChange={(e) => set({ age: e.target.value ? Number(e.target.value) : null })}>
            <option value="">{t("Any age")}</option>
            {AGES.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="chip" aria-pressed={filter.freeOnly} onClick={() => set({ freeOnly: !filter.freeOnly })}>
          {t("Free")}
        </button>
        <button type="button" className="chip" aria-pressed={filter.postedOnly} onClick={() => set({ postedOnly: !filter.postedOnly })}>
          {t("Summer {{year}} posted", { year: ahead })}
        </button>
      </div>

      {error ? (
        <p className="note">{t("Couldn't load these just now. Try again in a moment.")}</p>
      ) : items === null ? (
        <div className="localz-list" aria-hidden="true">
          {Array.from({ length: 4 }).map((_, i) => (
            <div className="localz-card skeleton" key={i}>
              <div className="shim line" style={{ width: "50%" }} />
              <div className="shim line" style={{ width: "75%", height: 10 }} />
            </div>
          ))}
        </div>
      ) : ordered.length === 0 ? (
        <p className="note">
          {items.length === 0 ? t("No camps listed here yet. We cover Camden, Burlington and Gloucester counties so far.") : t("No camps match these filters.")}{" "}
          {filtered && (
            <button
              type="button"
              className="btn ghost"
              onClick={() => {
                setFilter(NO_FILTER);
                setDraft("");
              }}
            >
              {t("Clear filters")}
            </button>
          )}
        </p>
      ) : (
        <>
          <div className="dir-count">{ordered.length === 1 ? t("1 camp") : t("{{total}} camps", { total: ordered.length })}</div>
          {near && <p className="localz-muted localz-radius-note">{t("Closest first, within {{miles}} miles. Camps we can't place on a map follow.", { miles: near.miles })}</p>}
          <div className="localz-list">
            {ordered.slice(0, shown).map((c) => (
              <CampCard key={c.id} c={c} />
            ))}
          </div>
          {ordered.length > shown && (
            <button className="btn localz-more" onClick={() => setPaging({ sig, n: shown + PAGE })}>
              {t("Show more")}
            </button>
          )}
        </>
      )}

      <p className="localz-footnote">
        {t("Camp details come from each camp's own website where we could read it, and otherwise from camp directories. Prices and dates change - check with the camp before you sign up.")}{" "}
        <Link to="/contact">{t("Something wrong or missing? Tell us.")}</Link> <Link to="/localz/providers">{t("Run a camp? Keep its listing up to date.")}</Link>
      </p>
    </div>
  );
}

function CampCard({ c }: { c: PlacedCamp }) {
  const { t } = useTranslation();
  const org = c.organization_name && c.organization_name !== c.name ? c.organization_name : null;
  const away = c.distance_miles === undefined ? null : c.distance_miles < 1 ? t("under 1 mi") : t("{{miles}} mi", { miles: Math.round(c.distance_miles) });
  const where = [c.city, away].filter(Boolean).join(" · ");
  const ages = useAgesLine(c);
  const opens = useOpensLine(c);
  return (
    <article className="localz-card camp-card">
      <Link className="localz-card-title" to={listingPath({ id: c.id, is_camp: true })}>
        {c.name}
      </Link>
      {org && <div className="localz-card-org">{org}</div>}
      {c.has_details ? (
        <>
          {c.summary && <p className="localz-card-desc">{c.summary}</p>}
          <div className="camp-tags">
            <SeasonTag season={c.season_year} />
            {c.free && <span className="tag localz-tag">{t("Free")}</span>}
            <SubjectTags subjects={c.subjects} />
          </div>
          <dl className="camp-facts">
            {ages && (
              <>
                <dt>{t("Ages")}</dt>
                <dd>{ages}</dd>
              </>
            )}
            {c.dates_text && (
              <>
                <dt>{t("Dates")}</dt>
                <dd>{c.dates_text}</dd>
              </>
            )}
            {c.price_text && !c.free && (
              <>
                <dt>{t("Price")}</dt>
                <dd>{c.price_text}</dd>
              </>
            )}
          </dl>
          {opens && <p className="camp-opens">{opens}</p>}
          {!c.confirmed && <p className="localz-card-note">{t("Details from a directory - check with the camp.")}</p>}
        </>
      ) : (
        <p className="localz-card-note">{t("Licensed youth camp - ask the camp for this summer's details.")}</p>
      )}
      <div className="localz-card-facts">
        {where && (
          <span>
            <IconPin />
            {where}
          </span>
        )}
      </div>
    </article>
  );
}
