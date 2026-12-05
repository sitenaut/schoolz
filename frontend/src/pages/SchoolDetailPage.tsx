import { can } from "../lib/permissions";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Trans, useTranslation } from "react-i18next";
import { apiFetch } from "../api";
import { AbsenceButton } from "../components/AbsenceButton";
import { BudgetSection } from "../components/BudgetSection";
import { ContactGrid, CurrentPeriodChip, DayBlocks, ItemRow, StatusPill, WeekStrip, contactHref, rotationLine } from "../components/today";
import { IconChevronLeft, IconPhone } from "../components/icons";
import { SeoHead } from "../components/SeoHead";
import { useAuth } from "../context/AuthContext";
import { useViewerEpoch, withoutViewerLayer } from "../lib/viewer";
import { localDateKey, schoolCalendarPath, telHref, todayKey } from "../lib/calendar";
import { isNoisyDistrictItem } from "../lib/districtItems";
import { CURRENT_LANG, localizedPath } from "../lib/i18n";
import { useMySchools } from "../lib/mySchools";
import { SchoolHoursModal } from "./schools/SchoolHoursModal";
import { usePrerenderReady } from "../lib/prerenderReady";
import { schoolTypeLabel } from "../lib/schoolType";
import { SITE_URL } from "../lib/site";
import { trackEvent, trackMeasurement } from "../lib/track";
import type { SaccProgram, SchoolBudget, SchoolClassYear, SchoolContentItem, SchoolDocument, SchoolToday, SchoolTransportation, StaffMember } from "../types";

type Newsletter = { id: string; label: string | null; url: string; latest_summary: string | null; last_scanned_at: string | null };
type StudentMini = { id: string; school_id: string | null; grad_year: number | null };

const MORE_SECTIONS: { category: string; title: string }[] = [
  { category: "program", title: "Programs" },
  { category: "org_club", title: "Clubs & organizations" },
  { category: "volunteer", title: "Volunteering" },
  { category: "busing", title: "Busing & arrival" },
  { category: "funding", title: "Funding & contributions" },
  { category: "policy_change", title: "Policy updates" },
  { category: "procedure", title: "Procedures" },
  { category: "merch_ad", title: "Spirit wear & local ads" },
  { category: "initiative", title: "Initiatives" },
];

function currentAcademicYear(): string {
  const d = new Date();
  const y = d.getMonth() >= 6 ? d.getFullYear() : d.getFullYear() - 1;
  return `${y}-${y + 1}`;
}

export function SchoolDetailPage() {
  const { t } = useTranslation();
  const { schoolId } = useParams<{ schoolId: string }>();
  const [today, setToday] = useState<SchoolToday | null>(null);
  const [items, setItems] = useState<SchoolContentItem[]>([]);
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [staffQuery, setStaffQuery] = useState("");
  const [documents, setDocuments] = useState<SchoolDocument[]>([]);
  const [sacc, setSacc] = useState<SaccProgram | null>(null);
  const [newsletters, setNewsletters] = useState<Newsletter[]>([]);
  const [transport, setTransport] = useState<SchoolTransportation | null>(null);
  const [budget, setBudget] = useState<SchoolBudget | null>(null);
  const [classYears, setClassYears] = useState<SchoolClassYear[]>([]);
  const [myStudents, setMyStudents] = useState<StudentMini[]>([]);
  const [missing, setMissing] = useState(false);
  // Not "missing": the school exists, the server just didn't answer (a
  // deploy outlasting apiFetch's one retry). Bumping `attempt` reads again.
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [editingHours, setEditingHours] = useState(false);
  const { user } = useAuth();
  const readyStart = useRef(performance.now());
  // Signing out or in on this page: the child layer goes at once, and the
  // page is read again as whoever is signed in now (lib/viewer.ts).
  const viewerEpoch = useViewerEpoch();
  const [todayEpoch, setTodayEpoch] = useState(viewerEpoch);
  if (todayEpoch !== viewerEpoch) {
    setTodayEpoch(viewerEpoch);
    setToday((td) => (td ? withoutViewerLayer(td) : td));
  }

  useEffect(() => {
    if (!schoolId) return;
    readyStart.current = performance.now();
    // A newer read (another school, another viewer) replaces this one.
    let current = true;
    // The page's sections: one that fails, even on the network, is left out
    // rather than holding the whole page on "Loading…".
    const section = <T,>(path: string, fallback: T): Promise<T> =>
      apiFetch(`/schools/${schoolId}/${path}`)
        .then((r) => (r.ok ? r.json() : fallback))
        .catch(() => fallback);
    Promise.all([
      // The school itself: only a 404 means there's no such school. Any other
      // failure rejects, so the page offers Try again instead of "not found".
      apiFetch(`/schools/${schoolId}/today`).then((r): Promise<SchoolToday> | null => {
        if (r.status === 404) return null;
        if (!r.ok) throw new Error(`today ${r.status}`);
        return r.json();
      }),
      section<SchoolContentItem[]>("content", []),
      section<StaffMember[]>("staff", []),
      section<SchoolDocument[]>("documents", []),
      section<SaccProgram | null>("sacc", null),
      section<Newsletter[]>("newsletters", []),
      section<SchoolTransportation | null>("transportation", null),
      // Cheap for a non-high-school too (the endpoint just returns []) -
      // fetched alongside everything else rather than gated on school_type,
      // which isn't known until `today` itself resolves.
      section<SchoolClassYear[]>("class-years", []),
      section<SchoolBudget | null>("budget", null),
    ]).then(([td, c, st, docs, sc, nl, tr, cy, bu]) => {
      if (!current) return;
      setFailed(false);
      setMissing(!td);
      setToday(td);
      setItems(c);
      setStaff(st);
      setDocuments(docs);
      setSacc(sc);
      setNewsletters(nl);
      setTransport(tr);
      setClassYears(cy);
      setBudget(bu);
      if (td) trackMeasurement("school_page_ready", performance.now() - readyStart.current, { school_slug: schoolId! });
    }, () => {
      if (!current) return;
      setMissing(false);
      setFailed(true);
    });
    return () => {
      current = false;
    };
  }, [schoolId, viewerEpoch, attempt]);

  // Only fetched when signed in - which class, if any, is highlighted
  // first in the strip.
  useEffect(() => {
    if (!user) return;
    apiFetch("/students")
      .then((r) => (r.ok ? r.json() : []))
      .then(setMyStudents);
  }, [user]);

  const { excludeDistrict, districtsById } = useMySchools();
  const tk = todayKey();
  const upcoming = useMemo(
    () =>
      items
        .filter(
          (i) =>
            ["event", "deadline", "initiative", "marking_period"].includes(i.category) &&
            i.start_date &&
            localDateKey(i.start_date) >= tk &&
            !/^Day \d$/.test(i.title) &&
            (!excludeDistrict || !isNoisyDistrictItem(i)),
        )
        .sort((a, b) => (a.start_date! < b.start_date! ? -1 : 1))
        .slice(0, 12),
    [items, tk, excludeDistrict],
  );
  const reminders = items.filter((i) => i.category === "reminder");
  const pta = items.filter((i) => i.category === "pta");
  const people = items.filter((i) => i.category === "person");
  const summary = newsletters.find((n) => n.latest_summary)?.latest_summary;
  const newsletterUrl = newsletters[0]?.url;

  // Whitespace tokens AND across name/title/department/email, same
  // matching rule as the district-wide directory - "beck math" narrows
  // rather than widening. Client-side since a single school's roster is a
  // few dozen rows already sitting in memory, not the ~1900-row case that
  // needs the server-side directory search.
  const filteredStaff = useMemo(() => {
    const tokens = staffQuery.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (tokens.length === 0) return staff;
    return staff.filter((m) => {
      const hay = [m.full_name, m.title, m.department, m.email].filter(Boolean).join(" ").toLowerCase();
      return tokens.every((tok) => hay.includes(tok));
    });
  }, [staff, staffQuery]);

  // Not on `failed`: a crawler's render would replace the stored snapshot
  // with the error, where a render that never gets ready keeps the old one.
  usePrerenderReady(!!today || missing);

  if (missing) return <div className="empty">{t("School not found.")}</div>;
  if (failed) {
    return (
      <div className="empty">
        <p>{t("Couldn't load this school just now.")}</p>
        <button
          type="button"
          className="btn"
          onClick={() => {
            setFailed(false);
            setAttempt((n) => n + 1);
          }}
        >
          {t("Try again")}
        </button>
      </div>
    );
  }
  if (!today) return <p className="note">{t("Loading…")}</p>;
  const s = today.school;
  const district = s.district_id ? districtsById.get(s.district_id) : undefined;
  const nurse = today.contacts.find((c) => c.role === "nurse");
  const counselor = today.contacts.find((c) => c.role === "counselor");
  const thisYear = currentAcademicYear();
  const track = (action: string, method: string) => trackEvent("action", { action, method, school_slug: s.slug });
  const typeLabel = schoolTypeLabel(s.school_type);
  const seoName = typeLabel ? t("{{name}} ({{type}})", { name: s.name, type: typeLabel }) : s.name;
  const seoDescription = [
    district?.towns.length ? t("{{name}} in {{town}}, NJ.", { name: seoName, town: district.towns[0] }) : `${seoName}.`,
    s.address,
    t("Bell schedule, absence reporting, lunch menu, bus info, and calendar dates."),
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <>
      <SeoHead
        title={t("{{name}} · schoolz", { name: s.name })}
        description={seoDescription}
        path={`/schools/${s.slug}`}
        image={s.logo_url ?? undefined}
        jsonLd={{
          "@context": "https://schema.org",
          "@type": "School",
          name: s.name,
          url: `${SITE_URL}${localizedPath(`/schools/${s.slug}`, CURRENT_LANG)}`,
          ...(s.address ? { address: s.address } : {}),
          ...(s.main_phone ? { telephone: s.main_phone } : {}),
          ...(s.website_url ? { sameAs: s.website_url } : {}),
          ...(s.logo_url ? { logo: s.logo_url } : {}),
        }}
      />
      <Link to="/" className="back-link">
        <IconChevronLeft /> {t("Today")}
      </Link>
      <div className="school-hd">
        <div className="eyebrow">{[schoolTypeLabel(s.school_type), district?.name].filter(Boolean).join(" · ")}</div>
        <h1>{s.name}</h1>
        <div className="meta">
          {s.address && (
            <a href={`https://maps.google.com/?q=${encodeURIComponent(s.address)}`} target="_blank" rel="noreferrer">
              {s.address}
            </a>
          )}
          {s.main_phone && <a href={telHref(s.main_phone)}>{s.main_phone}</a>}
          {s.website_url && (
            <a href={s.website_url} target="_blank" rel="noreferrer">
              {t("Website")}
            </a>
          )}
          {newsletterUrl && (
            <a href={newsletterUrl} target="_blank" rel="noreferrer">
              {t("Newsletter")}
            </a>
          )}
          {s.athletics_link && (
            <a href={s.athletics_link} target="_blank" rel="noreferrer">
              <span aria-hidden="true">🏀🎺</span> {t("Sports & band schedule")}
            </a>
          )}
        </div>
        <div style={{ marginTop: 8, display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <StatusPill status={today.status} label={today.status_label} hours={today.hours} />
          <CurrentPeriodChip period={today.current_period} />
          {today.rotation_day && <span className="note">{t("{{rotation}} today", { rotation: rotationLine(today.rotation_day, today.rotation_blocks, today.long_blocks) })}</span>}
        </div>
        <DayBlocks blocks={today.day_blocks} current={today.current_period} next={today.next_rotation} />
        {(s.start_time && s.end_time) || can(user, "schools.manage") ? (
          <p className="note" style={{ marginTop: 6 }}>
            {s.start_time && s.end_time ? (
              [
                t("Regular day {{start}}–{{end}}", { start: s.start_time, end: s.end_time }),
                s.early_dismissal_time && t("early dismissal ends {{time}}", { time: s.early_dismissal_time }),
                s.delayed_opening_time && t("delayed opening starts {{time}}", { time: s.delayed_opening_time }),
              ]
                .filter(Boolean)
                .join(" · ")
            ) : (
              t("No hours on file yet")
            )}
            {can(user, "schools.manage") && (
              <>
                {" · "}
                <button type="button" className="linklike" onClick={() => setEditingHours(true)}>
                  {s.start_time && s.end_time ? t("Edit") : t("Add hours & bell schedule")}
                </button>
              </>
            )}
          </p>
        ) : null}
      </div>

      {can(user, "schools.manage") && (
        <SchoolHoursModal
          open={editingHours}
          onClose={() => setEditingHours(false)}
          school={s}
          onSaved={(saved) => setToday((prev) => (prev ? { ...prev, school: saved } : prev))}
        />
      )}

      <div className="sticky-actions">
        <div className="actions bare">
          <AbsenceButton school={s} />
          {nurse && contactHref(nurse) && (
            <a className="action" href={contactHref(nurse)!.href} onClick={() => track("nurse", "tel")}>
              {t("Nurse")}
            </a>
          )}
          {counselor && contactHref(counselor) && (
            <a className="action" href={contactHref(counselor)!.href} onClick={() => track("counselor", "tel")}>
              {t("Counselor")}
            </a>
          )}
          {today.sacc?.site_phone && (
            <a className="action" href={telHref(today.sacc.site_phone)} onClick={() => track("sacc_late_line", "tel")}>
              {t("After-care late line")}
            </a>
          )}
          {s.main_phone && (
            <a className="action" href={telHref(s.main_phone)} onClick={() => track("main_office", "tel")}>
              {t("Main office")}
            </a>
          )}
          {transport?.district.office_phone && (
            <a
              className="action"
              href={telHref(transport.district.office_phone)}
              title={t("District transportation office")}
              onClick={() => track("bus_office", "tel")}
            >
              {t("Bus office")}
            </a>
          )}
          {s.athletics_link && (
            <a className="action" href={s.athletics_link} target="_blank" rel="noreferrer" onClick={() => track("sports", "link")}>
              <span aria-hidden="true">🏀🎺</span> {t("Sports & band")}
            </a>
          )}
        </div>
      </div>
      {s.absence_instructions && s.absence_method !== "portal" && <p className="note">{s.absence_instructions}</p>}

      {classYears.length > 0 && (
        <div className="tabs" style={{ margin: "12px 0" }}>
          {classYears.map((c) => {
            const isMine = !!user && myStudents.some((st) => st.school_id === s.id && st.grad_year === c.grad_year);
            return (
              <Link
                key={c.grad_year}
                className={`tab${isMine ? " active" : ""}`}
                to={`/schools/${s.slug}/class-of-${c.grad_year}`}
                onClick={() => track("class_strip", "link")}
              >
                {t("Class of {{year}}", { year: c.grad_year })}
              </Link>
            );
          })}
        </div>
      )}

      <div className="h-row">
        <h2>{t("This week")}</h2>
        <Link to={schoolCalendarPath(s.slug)}>{t("Full calendar")}</Link>
      </div>
      <WeekStrip week={today.week} schoolSlug={s.slug} specials={today.my_specials} />
      {today.lunch.source_pdf_url && (
        <p className="note" style={{ marginTop: 8 }}>
          <Trans
            i18nKey="Lunch from the district's <menu>monthly menu</menu>. <month>Whole month</month>"
            components={{
              // eslint-disable-next-line jsx-a11y-x/anchor-has-content -- Trans puts the link text in
              menu: <a href={today.lunch.source_pdf_url} target="_blank" rel="noreferrer" />,
              month: <Link to={`/lunch?school=${s.slug}`} />,
            }}
          />
        </p>
      )}

      {reminders.length > 0 && (
        <>
          <div className="h-row">
            <h2>{t("Reminders")}</h2>
          </div>
          <div className="list">
            {reminders.map((i) => (
              <ItemRow item={i} key={i.id} />
            ))}
          </div>
        </>
      )}

      <div className="h-row">
        <h2>{t("Coming up")}</h2>
        <Link to={schoolCalendarPath(s.slug)}>{t("All dates")}</Link>
      </div>
      {upcoming.length === 0 ? (
        <div className="empty">{t("Nothing dated yet. Check back after the next newsletter.")}</div>
      ) : (
        <div className="list">
          {upcoming.map((i) => (
            <ItemRow item={i} key={i.id} />
          ))}
        </div>
      )}

      {pta.length > 0 && (
        <>
          <div className="h-row">
            <h2>{t("PTA")}</h2>
          </div>
          <div className="list">
            {pta.map((i) => (
              <ItemRow item={i} key={i.id} />
            ))}
          </div>
        </>
      )}

      <div className="h-row">
        <h2>{t("Who to contact")}</h2>
      </div>
      <ContactGrid contacts={today.contacts} mainPhone={s.main_phone} />
      {staff.length > 0 && (
        <details className="acc" style={{ marginTop: 28 }}>
          <summary>{t("Full staff directory ({{n}})", { n: staff.length })}</summary>
          <div className="body">
            <input
              className="staff-search"
              placeholder={t("Search name, title, department…")}
              value={staffQuery}
              onChange={(e) => setStaffQuery(e.target.value)}
            />
            {filteredStaff.length === 0 ? (
              <div className="empty">{t('No one matches "{{query}}".', { query: staffQuery.trim() })}</div>
            ) : (
              <div className="people-grid">
                {filteredStaff.map((m) => (
                  <div className="person-card" key={m.id}>
                    <div className="person-name">{m.full_name}</div>
                    {m.title && <div className="person-title">{m.title}</div>}
                    {m.email && (
                      <div className="person-title">
                        <a href={`mailto:${m.email}`}>{m.email}</a>
                      </div>
                    )}
                    {m.phone && (
                      <div className="person-title">
                        <a
                          className="person-call"
                          href={telHref(m.phone)}
                          aria-label={t("Call {{name}}", { name: m.full_name })}
                          onClick={() => track("staff_call", "tel")}
                        >
                          <IconPhone /> {m.phone}
                        </a>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </details>
      )}

      {sacc && (
        <>
          <div className="h-row">
            <h2>{t("After-care")}</h2>
          </div>
          <div className="sacc">
            <div className="hours">
              {sacc.am_hours && (
                <div>
                  <b>{t("AM")}</b>
                  {sacc.am_hours}
                </div>
              )}
              {sacc.pm_hours && (
                <div>
                  <b>{t("PM")}</b>
                  {sacc.pm_hours}
                </div>
              )}
              {sacc.site_phone && (
                <div>
                  <b>{t("Site phone")}</b>
                  <a href={telHref(sacc.site_phone)}>{sacc.site_phone}</a>
                </div>
              )}
            </div>
            <ul className="qa">
              {(sacc.absence_form_url || sacc.absence_phone) && (
                <li>
                  <b>{t("Kid won't be at after-care today?")}</b>
                  {/* The 3:00 PM cutoff is Cherry Hill's own policy (the school that has the form). */}
                  {sacc.absence_form_url && (
                    <>
                      <span>{t("Report it by 3:00 PM. Telling the teacher or school office does not count - after-care doesn't cross-check.")}</span>{" "}
                      <a href={sacc.absence_form_url} target="_blank" rel="noreferrer">
                        {t("Report a PM absence")}
                      </a>
                    </>
                  )}
                  {sacc.absence_phone && (
                    <>
                      {" "}
                      {sacc.absence_form_url && "· "}
                      <a href={telHref(sacc.absence_phone)}>{t("After-care office {{phone}}", { phone: sacc.absence_phone })}</a>
                    </>
                  )}
                </li>
              )}
              {sacc.pickup_change_procedure && (
                <li>
                  <b>{t("Someone else picking up?")}</b>
                  <span>{sacc.pickup_change_procedure}</span>
                </li>
              )}
              {sacc.late_pickup_policy && (
                <li>
                  <b>{t("Running late?")}</b>
                  <span>{sacc.late_pickup_policy}</span>
                </li>
              )}
              {sacc.closures_notes && (
                <li>
                  <b>{t("Delays & early dismissals")}</b>
                  <span>{sacc.closures_notes}</span>
                </li>
              )}
              {sacc.handbook_url && (
                <li>
                  <a href={sacc.handbook_url} target="_blank" rel="noreferrer">
                    {t("After-care Family Handbook")}
                  </a>
                </li>
              )}
            </ul>
          </div>
        </>
      )}

      {transport && (
        <>
          <div className="h-row">
            <h2>{t("Buses & transportation")}</h2>
            {transport.district.main_url && (
              <a href={transport.district.main_url} target="_blank" rel="noreferrer">
                {t("District page")}
              </a>
            )}
          </div>
          <div className="sacc">
            {(transport.district.office_phone || transport.district.office_email || transport.district.office_hours || transport.late_bus) && (
              <div className="hours">
                {transport.district.office_phone && (
                  <div>
                    <b>{t("Transportation office")}</b>
                    <a href={telHref(transport.district.office_phone)}>{transport.district.office_phone}</a>
                  </div>
                )}
                {transport.district.office_email && (
                  <div>
                    <b>{transport.district.office_phone ? t("Email") : t("Transportation office")}</b>
                    <a href={`mailto:${transport.district.office_email}`}>{transport.district.office_email}</a>
                  </div>
                )}
                {transport.district.office_hours && (
                  <div>
                    <b>{t("Hours")}</b>
                    {transport.district.office_hours}
                  </div>
                )}
                {transport.late_bus && (
                  <div>
                    <b>{t("Late bus")}</b>
                    <a href={telHref(transport.late_bus.phone)}>{transport.late_bus.phone}</a>
                  </div>
                )}
              </div>
            )}
            <ul className="qa">
              {transport.district.daily_buses_note && (
                <li>
                  <b>{t("Daily buses")}</b>
                  <span>{transport.district.daily_buses_note}</span>
                </li>
              )}
              {(transport.district.office_phone || transport.district.delay_policy) && (
                <li>
                  <b>{t("Bus running late?")}</b>
                  <span>
                    {transport.district.office_phone &&
                      (transport.district.office_hours
                        ? t("Call the transportation office ({{hours}}).", { hours: transport.district.office_hours })
                        : t("Call the transportation office."))}
                    {transport.district.office_phone && transport.district.delay_policy ? " " : ""}
                    {transport.district.delay_policy}
                  </span>
                </li>
              )}
              {/* "No late bus here" only where the district lists which schools have one (Cherry Hill);
                  elsewhere the district's own words, or nothing. */}
              {(transport.late_bus || transport.district.late_bus_contractors.length > 0 || transport.district.late_bus_policy) && (
                <li>
                  <b>{t("Late bus after activities")}</b>
                  {transport.late_bus ? (
                    <span>
                      {t("{{contractor}} runs this school's late buses (routes {{routes}}). Ask the school secretary which route your child is on.", {
                        contractor: transport.late_bus.contractor,
                        routes: transport.late_bus.routes.join(", "),
                      })}{" "}
                      {transport.district.late_bus_policy}
                    </span>
                  ) : transport.district.late_bus_contractors.length > 0 ? (
                    <span>{t("Late buses only run for the middle and high schools; there is no late bus at this school.")}</span>
                  ) : (
                    <span>{transport.district.late_bus_policy}</span>
                  )}
                </li>
              )}
              {transport.district.bus_stop_change_procedure && (
                <li>
                  <b>{t("Need a different stop for today?")}</b>
                  <span>{transport.district.bus_stop_change_procedure}</span>
                </li>
              )}
              {(transport.district.bus_stop_change_deadline || transport.district.bus_stop_change_form_url) && (
                <li>
                  <b>{t("Changing your regular bus stop")}</b>
                  {transport.district.bus_stop_change_deadline && <span>{transport.district.bus_stop_change_deadline}</span>}{" "}
                  {transport.district.bus_stop_change_form_url && (
                    <a href={transport.district.bus_stop_change_form_url} target="_blank" rel="noreferrer">
                      {t("Bus stop change request form")}
                    </a>
                  )}
                </li>
              )}
              {transport.district.lost_items_policy && (
                <li>
                  <b>{t("Left something on the bus?")}</b>
                  <span>{transport.district.lost_items_policy}</span>{" "}
                  {transport.district.lost_items_url && (
                    <a href={transport.district.lost_items_url} target="_blank" rel="noreferrer">
                      {t("Lost items")}
                    </a>
                  )}
                </li>
              )}
              {transport.district.closing_info_url && (
                <li>
                  <b>{t("Weather closings & delays")}</b>
                  <a href={transport.district.closing_info_url} target="_blank" rel="noreferrer">
                    {t("School closing information")}
                  </a>
                </li>
              )}
            </ul>
            {transport.district.contacts.length > 0 && (
              <details className="acc" style={{ marginTop: 10 }}>
                <summary>{t("Transportation department staff ({{n}})", { n: transport.district.contacts.length })}</summary>
                <div className="body people-grid">
                  {transport.district.contacts.map((c) => (
                    <div className="person-card" key={c.email ?? c.name}>
                      <div className="person-name">{c.name}</div>
                      {c.title && <div className="person-title">{c.title}</div>}
                      {c.email && (
                        <div className="person-title">
                          <a href={`mailto:${c.email}`}>{c.email}</a>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
                {transport.district.office_address && <p className="note" style={{ margin: "8px 14px 0" }}>{transport.district.office_address}</p>}
              </details>
            )}
          </div>
        </>
      )}

      {documents.length > 0 && (
        <>
          <div className="h-row">
            <h2>{t("Documents")}</h2>
          </div>
          <div className="list docs">
            {documents.map((d) => {
              const stale = Boolean(d.academic_year && d.academic_year !== thisYear);
              return (
                <a
                  href={d.url}
                  target="_blank"
                  rel="noreferrer"
                  className={stale ? "stale" : ""}
                  key={d.id}
                  onClick={() => trackEvent("action", { action: "document_open", method: "link", school_slug: s.slug })}
                >
                  📄 {d.doc_type === "bell_schedule" ? t("Bell schedule") : d.title}
                  <small>{d.academic_year ? (stale ? t("{{year}} · may be outdated", { year: d.academic_year }) : d.academic_year) : d.source}</small>
                </a>
              );
            })}
          </div>
        </>
      )}

      {budget && <BudgetSection budget={budget} />}

      {(summary || people.length > 0 || MORE_SECTIONS.some((m) => items.some((i) => i.category === m.category))) && (
        <div className="h-row">
          <h2>{t("More from the newsletter")}</h2>
        </div>
      )}
      {summary && (
        <details className="acc">
          <summary>{t("Latest newsletter summary")}</summary>
          <div className="body">{summary}</div>
        </details>
      )}
      {MORE_SECTIONS.map(({ category, title }) => {
        const sectionItems = items.filter((i) => i.category === category);
        if (sectionItems.length === 0) return null;
        return (
          <details className="acc" key={category}>
            <summary>
              {t("{{title}} ({{n}})", { title: t(title), n: sectionItems.length })}
            </summary>
            <div className="body">
              <div className="list" style={{ boxShadow: "none", border: "1px solid var(--line)" }}>
                {sectionItems.map((i) => (
                  <ItemRow item={i} key={i.id} />
                ))}
              </div>
            </div>
          </details>
        );
      })}
      {people.length > 0 && (
        <details className="acc">
          <summary>{t("People mentioned ({{n}})", { n: people.length })}</summary>
          <div className="body people-grid">
            {people.map((p) => {
              const matched = staff.find((m) => m.id === p.staff_member_id);
              return (
                <div className="person-card" key={p.id}>
                  <div className="person-name">{p.person_name || p.title}</div>
                  {(matched?.title || p.person_title) && <div className="person-title">{matched?.title || p.person_title}</div>}
                  {matched?.email && (
                    <div className="person-title">
                      <a href={`mailto:${matched.email}`}>{matched.email}</a>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </details>
      )}
      <p className="fine">{t("Pulled from the school's newsletter and website, and the district calendar.")}</p>
    </>
  );
}
