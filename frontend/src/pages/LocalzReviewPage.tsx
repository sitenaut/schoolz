import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { DataTable, type Column } from "../components/ui/DataTable";
import { PageHeader } from "../components/ui/PageHeader";
import { useToast } from "../components/ui/Toast";
import { useAuth } from "../context/AuthContext";
import { can } from "../lib/permissions";
import {
  type HeldChange,
  type LiveListing,
  type QueueItem,
  type Suggestion,
  approveChange,
  fetchChanges,
  fetchCounts,
  fetchLiveListings,
  fetchQueue,
  fetchSuggestions,
  rejectChange,
  reviewSuggestion,
} from "../lib/localzReview";
import { ITEM_LABELS, STATUS_LABELS, type RequestStatus } from "../lib/providerPortal";

const STATES = [
  { key: "open", label: "Waiting" },
  { key: "changes_requested", label: "Changes requested" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
  { key: "withdrawn", label: "Withdrawn" },
  { key: "all", label: "All" },
];

const LISTING_STATES = [
  { key: "all", label: "All" },
  { key: "active", label: "Live" },
  { key: "hidden", label: "Hidden" },
  { key: "inactive", label: "Inactive" },
];

const SUGGESTION_STATES = [
  { key: "open", label: "To look at" },
  { key: "listed", label: "Listed" },
  { key: "dismissed", label: "Not a provider" },
  { key: "all", label: "All" },
];

const SUGGESTION_KINDS = [
  { key: "organization", label: "Organizations" },
  { key: "government", label: "Counties, towns and schools" },
  { key: "all", label: "Both" },
];

const FUNDING: Record<Suggestion["prime_or_sub"], string> = {
  prime: "federal grant",
  sub: "passed on by",
  both: "federal grant, and passed on by",
};

const dollars = (n: number) => n.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 0 });

const TABS = ["requests", "changes", "listings", "suggestions"] as const;
type Tab = (typeof TABS)[number];

const LISTING_STATUS: Record<string, { tone: "ok" | "bad" | "warn"; label: string }> = {
  active: { tone: "ok", label: "Live" },
  hidden: { tone: "bad", label: "Hidden" },
  inactive: { tone: "warn", label: "Inactive" },
};

const ORIGINS: Record<string, string> = { self_serve: "Portal", inquiry: "Ask to be listed", admin_assisted: "Admin-assisted" };

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "-");

const show = (v: unknown) => (v === null || v === undefined || v === "" ? "(empty)" : Array.isArray(v) ? v.join(", ") || "(empty)" : typeof v === "object" ? JSON.stringify(v) : String(v));

/** /admin/resources/onboarding - the Localz review queue: new listings
 * (oldest first), held edits to live ones, and the live listings providers
 * look after (least recently confirmed first). */
export function LocalzReviewPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const manage = can(user, "resources.manage");
  const [params, setParams] = useSearchParams();
  const tab: Tab = TABS.find((t) => t === params.get("tab")) ?? "requests";
  const setTab = (t: Tab) => setParams(t === "requests" ? {} : { tab: t }, { replace: true });
  const [listingState, setListingState] = useState("all");
  const [query, setQuery] = useState("");
  const [listings, setListings] = useState<LiveListing[] | null>(null);
  const [state, setState] = useState("open");
  const [rows, setRows] = useState<QueueItem[] | null>(null);
  const [changes, setChanges] = useState<HeldChange[] | null>(null);
  const [counts, setCounts] = useState<{ onboarding: number; changes: number; suggestions?: number }>({ onboarding: 0, changes: 0 });
  const [suggestionState, setSuggestionState] = useState("open");
  const [suggestionKind, setSuggestionKind] = useState("organization");
  const [suggestions, setSuggestions] = useState<Suggestion[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    fetchCounts().then(setCounts).catch(() => undefined);
    fetchQueue(state).then(setRows).catch(() => setRows([]));
    fetchChanges("pending").then(setChanges).catch(() => setChanges([]));
  }, [state]);
  useEffect(load, [load]);

  useEffect(() => {
    if (tab !== "suggestions") return;
    fetchSuggestions(suggestionState, suggestionKind).then(setSuggestions).catch(() => setSuggestions([]));
  }, [tab, suggestionState, suggestionKind]);

  const markSuggestion = async (s: Suggestion, status: Suggestion["review_status"]) => {
    setBusy(s.key);
    try {
      await reviewSuggestion(s.key, status);
      setSuggestions((rows) => (rows ?? []).filter((r) => suggestionState === "all" || r.key !== s.key).map((r) => (r.key === s.key ? { ...r, review_status: status } : r)));
      fetchCounts().then(setCounts).catch(() => undefined);
    } catch (err) {
      toast({ title: err instanceof Error ? err.message : "Failed", tone: "bad" });
    } finally {
      setBusy(null);
    }
  };

  useEffect(() => {
    if (tab !== "listings") return;
    // Typing waits a moment so each keystroke isn't a request.
    const timer = setTimeout(() => {
      fetchLiveListings(listingState, query).then(setListings).catch(() => setListings([]));
    }, 250);
    return () => clearTimeout(timer);
  }, [tab, listingState, query]);

  const decide = async (c: HeldChange, approve: boolean) => {
    setBusy(c.id);
    try {
      await (approve ? approveChange(c.id) : rejectChange(c.id));
      toast({ title: approve ? "Change published" : "Change refused - the old value stays", tone: "ok" });
      load();
    } catch (err) {
      toast({ title: err instanceof Error ? err.message : "Failed", tone: "bad" });
    } finally {
      setBusy(null);
    }
  };

  const columns: Column<QueueItem>[] = [
    {
      id: "org",
      header: "Organization",
      cell: (r) => (
        <span>
          <strong>{r.organization_name || "(no name)"}</strong>
          {r.town ? ` · ${r.town}` : ""}
          {r.claim && (
            <>
              {" "}
              <Badge tone="info" dot={false}>
                {r.claims && r.claims > 1 ? `Claim ×${r.claims}` : "Claim"}
              </Badge>
            </>
          )}
        </span>
      ),
      sortValue: (r) => r.organization_name ?? "",
    },
    { id: "origin", header: "From", cell: (r) => ORIGINS[r.origin] ?? r.origin },
    { id: "status", header: "Status", cell: (r) => STATUS_LABELS[r.status as RequestStatus] ?? r.status },
    {
      id: "complete",
      header: "Complete",
      cell: (r) => (
        <span title={r.missing_core.map((k) => ITEM_LABELS[k] ?? k).join(", ")}>
          {r.percent}%{r.missing_core.length ? ` · missing ${r.missing_core.length}` : ""}
        </span>
      ),
      sortValue: (r) => r.percent,
    },
    { id: "submitted", header: "Submitted", cell: (r) => when(r.submitted_at), sortValue: (r) => r.submitted_at ?? "" },
  ];

  const listingColumns: Column<LiveListing>[] = [
    {
      id: "name",
      header: "Listing",
      cell: (r) => (
        <span>
          <strong>{r.name}</strong>
          {r.organization_name && r.organization_name !== r.name ? ` · ${r.organization_name}` : ""}
          {r.city ? ` · ${r.city}` : ""}
        </span>
      ),
      sortValue: (r) => r.name,
    },
    {
      id: "status",
      header: "Status",
      cell: (r) => (
        <Badge tone={LISTING_STATUS[r.status]?.tone ?? "warn"} dot={false}>
          {LISTING_STATUS[r.status]?.label ?? r.status}
        </Badge>
      ),
      sortValue: (r) => r.status,
    },
    {
      id: "confirmed",
      header: "Last confirmed",
      cell: (r) => (r.last_assured_on ? new Date(`${r.last_assured_on}T12:00:00`).toLocaleDateString() : "never"),
      sortValue: (r) => r.last_assured_on ?? "",
    },
    { id: "managers", header: "Managers", cell: (r) => (r.members ? `${r.members} (${r.verified_members} verified)` : "none"), sortValue: (r) => r.members },
    { id: "source", header: "From", cell: (r) => (r.source === "provider" ? "Provider" : `${r.source}, claimed`) },
  ];

  return (
    <div>
      <PageHeader
        title="Localz listings"
        subtitle="Every new listing and every held edit is checked here before it goes live. Oldest first. Live listings can be edited, hidden or deleted."
      />
      <div className="tabs" role="tablist" style={{ marginBottom: 16 }}>
        <button type="button" className={`tab ${tab === "requests" ? "active" : ""}`} onClick={() => setTab("requests")}>
          New listings {counts.onboarding ? `(${counts.onboarding})` : ""}
        </button>
        <button type="button" className={`tab ${tab === "changes" ? "active" : ""}`} onClick={() => setTab("changes")}>
          Held edits {counts.changes ? `(${counts.changes})` : ""}
        </button>
        <button type="button" className={`tab ${tab === "listings" ? "active" : ""}`} onClick={() => setTab("listings")}>
          Live listings
        </button>
        <button type="button" className={`tab ${tab === "suggestions" ? "active" : ""}`} onClick={() => setTab("suggestions")}>
          Possible missing providers {counts.suggestions ? `(${counts.suggestions})` : ""}
        </button>
      </div>

      {tab === "suggestions" ? (
        <>
          <p className="note">
            NJ organizations paid by a federal family program (Head Start, WIC, LIHEAP, Emergency Solutions and others; USAspending, last two years) that no Localz listing names. Nothing here is published: invite one to list itself, or mark it.
            The address is where they&apos;re registered, often an office rather than where families go.
          </p>
          <div className="chips" style={{ marginBottom: 8 }}>
            {SUGGESTION_STATES.map((s) => (
              <button key={s.key} type="button" className="chip" aria-pressed={suggestionState === s.key} onClick={() => {
                  setSuggestions(null);
                  setSuggestionState(s.key);
                }}>
                {s.label}
              </button>
            ))}
          </div>
          <div className="chips" style={{ marginBottom: 12 }}>
            {SUGGESTION_KINDS.map((k) => (
              <button key={k.key} type="button" className="chip" aria-pressed={suggestionKind === k.key} onClick={() => {
                  setSuggestions(null);
                  setSuggestionKind(k.key);
                }}>
                {k.label}
              </button>
            ))}
          </div>
          {suggestions === null ? (
            <p className="note">Loading…</p>
          ) : suggestions.length === 0 ? (
            <p className="note">Nothing here.</p>
          ) : (
            suggestions.map((s) => (
              <section key={s.key} className="card" style={{ marginBottom: 12 }}>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <strong>{s.name}</strong>
                  <span className="note">{[s.street, s.city, s.postal_code].filter(Boolean).join(", ")}{s.county ? ` · ${s.county} County` : ""}</span>
                  {s.review_status !== "open" && (
                    <Badge tone={s.review_status === "listed" ? "ok" : "warn"} dot={false}>
                      {s.review_status === "listed" ? "Listed" : "Not a provider"}
                    </Badge>
                  )}
                </div>
                <div className="chips" style={{ marginTop: 8 }}>
                  {s.programs.map((p) => (
                    <Badge key={p.aln} tone="info" dot={false}>
                      {p.title} ({p.aln})
                    </Badge>
                  ))}
                </div>
                <p className="note" style={{ marginTop: 8 }}>
                  {dollars(s.amount)} · {FUNDING[s.prime_or_sub]}
                  {s.via.length ? ` ${s.via.join("; ")}` : ""}
                  {s.period_end ? ` · through ${new Date(`${s.period_end}T12:00:00`).toLocaleDateString()}` : ""}
                </p>
                {manage && (
                  <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                    {s.review_status === "open" ? (
                      <>
                        <button className="btn" disabled={busy === s.key} onClick={() => markSuggestion(s, "listed")}>
                          Now listed
                        </button>
                        <button className="btn" disabled={busy === s.key} onClick={() => markSuggestion(s, "dismissed")}>
                          Not a provider families need
                        </button>
                      </>
                    ) : (
                      <button className="btn" disabled={busy === s.key} onClick={() => markSuggestion(s, "open")}>
                        Put back
                      </button>
                    )}
                  </div>
                )}
              </section>
            ))
          )}
        </>
      ) : tab === "listings" ? (
        <>
          <p className="note">Listings providers look after. Least recently confirmed first - a program that closed without telling anyone stops confirming.</p>
          <div className="chips" style={{ marginBottom: 12, alignItems: "center" }}>
            {LISTING_STATES.map((s) => (
              <button key={s.key} type="button" className="chip" aria-pressed={listingState === s.key} onClick={() => setListingState(s.key)}>
                {s.label}
              </button>
            ))}
            <input type="search" aria-label="Search listings" placeholder="Search name, organization or town" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          <DataTable
            columns={listingColumns}
            rows={listings ?? []}
            loading={listings === null}
            getRowId={(r) => r.id}
            onRowClick={(r) => navigate(`/admin/resources/listings/${r.id}`)}
            empty="No listings."
          />
        </>
      ) : tab === "requests" ? (
        <>
          <div className="chips" style={{ marginBottom: 12 }}>
            {STATES.map((s) => (
              <button key={s.key} type="button" className="chip" aria-pressed={state === s.key} onClick={() => setState(s.key)}>
                {s.label}
              </button>
            ))}
          </div>
          <DataTable
            columns={columns}
            rows={rows ?? []}
            loading={rows === null}
            getRowId={(r) => r.id}
            onRowClick={(r) => navigate(`/admin/resources/onboarding/${r.id}`)}
            empty="Nothing waiting."
          />
        </>
      ) : changes === null ? (
        <p className="note">Loading…</p>
      ) : changes.length === 0 ? (
        <p className="note">No held edits.</p>
      ) : (
        changes.map((c) => (
          <section key={c.id} className="card" style={{ marginBottom: 12 }}>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <strong>{c.service?.name ?? "(listing gone)"}</strong>
              {c.service?.organization_name && <span className="note">{c.service.organization_name}</span>}
              <Badge tone={c.kind === "source_conflict" ? "warn" : "info"} dot={false}>
                {c.kind === "source_conflict" ? `${c.source ?? "Source"} disagrees with the provider` : "Provider edit"}
              </Badge>
              <span className="note">
                {c.requested_by ? `${c.requested_by} · ` : ""}
                {when(c.created_at)}
              </span>
            </div>
            <dl className="kv" style={{ marginTop: 10 }}>
              {Object.entries(c.changes).map(([field, value]) => (
                <div key={field} style={{ display: "contents" }}>
                  <dt>{field.replace(/_/g, " ")}</dt>
                  <dd>
                    <s className="note">{show(c.before[field])}</s> → {show(value)}
                  </dd>
                </div>
              ))}
              {c.has_private_address && (
                <>
                  <dt>private address</dt>
                  <dd>{c.private_address} (never published)</dd>
                </>
              )}
            </dl>
            <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
              {c.service && <Link to={`/localz/r/${c.service.id}`}>Public listing</Link>}
              {manage && (
                <>
                  <button className="btn btn-primary" disabled={busy === c.id} onClick={() => decide(c, true)}>
                    {c.kind === "source_conflict" ? "Use the source's value" : "Approve"}
                  </button>
                  <button className="btn" disabled={busy === c.id} onClick={() => decide(c, false)}>
                    {c.kind === "source_conflict" ? "Keep the provider's" : "Refuse"}
                  </button>
                </>
              )}
            </div>
          </section>
        ))
      )}
    </div>
  );
}
