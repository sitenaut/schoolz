import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { apiFetch } from "../api";
import { Badge, type Tone } from "../components/ui/Badge";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { Field } from "../components/ui/Field";
import { PageHeader } from "../components/ui/PageHeader";
import { SectionCard } from "../components/ui/SectionCard";
import { useAuth } from "../context/AuthContext";
import { errorDetail } from "../lib/errorDetail";
import { fmtDateTime } from "../lib/format";
import { LOCALE } from "../lib/i18n";
import { can } from "../lib/permissions";
import styles from "./ChecksPage.module.css";

type MenuDay = { date: string; items: string };

/** What the menu site returned for an answer (backend services/checks.py). */
type Evidence = {
  account_name?: string | null;
  menu_name?: string | null;
  grades?: string | null;
  calendar_url?: string | null;
  days?: MenuDay[] | null;
  names_agree?: boolean | null;
};

type TestResult = Evidence & { ok: boolean; problem: string | null };

export type Check = {
  id: string;
  kind: string;
  kind_label: string;
  question: string;
  status: "open" | "waiting" | "applied" | "cant_find" | "closed";
  note: string | null;
  issue_url: string | null;
  school: {
    id: string;
    slug: string;
    name: string;
    website_url: string | null;
    district_name: string | null;
    district_website_url: string | null;
  } | null;
  answer: { value: string; pasted: string } | null;
  answer_note: string | null;
  evidence: Evidence | null;
  answered_by: string | null;
  answered_at: string | null;
  applied_at: string | null;
  reverted_at: string | null;
  created_at: string;
};

export const CHECK_STATUS: Record<Check["status"], { tone: Tone; label: string }> = {
  open: { tone: "info", label: "To do" },
  waiting: { tone: "warn", label: "Needs an admin's OK" },
  cant_find: { tone: "bad", label: "Couldn't find it" },
  applied: { tone: "ok", label: "Saved" },
  closed: { tone: "muted", label: "Closed" },
};

const WAITING: Check["status"][] = ["open", "waiting", "cant_find"];

/** "Monday, December 7" for a YYYY-MM-DD menu day. Noon UTC shown in UTC, so
 * the day never slips whatever timezone the browser is in. */
export function menuDay(key: string): string {
  const d = new Date(`${key.slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(d.getTime())) return key;
  return d.toLocaleDateString(LOCALE, { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" });
}

const schoolName = (c: Check) => c.school?.name ?? "A school that is no longer listed";

async function post(path: string, body?: object): Promise<{ ok: boolean; status: number; body: unknown }> {
  try {
    const res = await apiFetch(path, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) });
    return { ok: res.ok, status: res.status, body: await res.json().catch(() => null) };
  } catch {
    return { ok: false, status: 0, body: null };
  }
}

async function fetchChecks(): Promise<Check[] | null> {
  try {
    const res = await apiFetch("/admin/checks");
    return res.ok ? ((await res.json()) as Check[]) : null;
  } catch {
    return null;
  }
}

/** Admin -> Checks: questions a person answers by looking something up. A
 * helper pastes what they found, sees what it leads to, and saves it; the
 * server tests the answer again before anything reaches a school. */
export function ChecksPage() {
  const { user } = useAuth();
  const canAnswer = can(user, "checks.manage");
  const canDecide = can(user, "schools.manage");
  const [rows, setRows] = useState<Check[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ id: string; text: string } | null>(null);

  /** A failed read keeps whatever list is already on screen. */
  const load = useCallback(
    () =>
      fetchChecks().then((list) => {
        if (list) setRows(list);
        setLoadFailed(list === null);
      }),
    [],
  );

  useEffect(() => {
    void load();
  }, [load]);

  /** An action's answer is the check as it now stands: shown at once, then
   * the list is read again so it lands in the right section and order. */
  const changed = (check: Check, text: string) => {
    setRows((cur) => (cur ? cur.map((c) => (c.id === check.id ? check : c)) : cur));
    setNotice({ id: check.id, text });
    setOpenId(check.id);
    void load();
  };

  const toggle = (id: string) => {
    setOpenId((cur) => (cur === id ? null : id));
    setNotice(null);
  };

  const section = (list: Check[], empty: string) =>
    list.length === 0 ? (
      <p className="note" style={{ margin: 0 }}>
        {empty}
      </p>
    ) : (
      <ul className={styles.list}>
        {list.map((c) => (
          <CheckRow
            key={c.id}
            check={c}
            open={openId === c.id}
            notice={notice?.id === c.id ? notice.text : null}
            canAnswer={canAnswer}
            canDecide={canDecide}
            onToggle={() => toggle(c.id)}
            onChanged={changed}
            onStale={() => void load()}
          />
        ))}
      </ul>
    );

  const waiting = (rows ?? []).filter((c) => WAITING.includes(c.status));
  const done = (rows ?? []).filter((c) => !WAITING.includes(c.status));

  return (
    <div>
      <PageHeader
        title="Checks"
        subtitle="Questions that need a person to look something up. Open one, find the answer, test it, and save it."
      />
      {loadFailed && (
        <div className="form-error" role="alert">
          This list didn't load.{" "}
          <button className="btn sm" onClick={() => void load()}>
            Try again
          </button>
        </div>
      )}
      {rows === null ? (
        !loadFailed && <p className="note">Loading…</p>
      ) : (
        <>
          <SectionCard title="Waiting" description="Still needs an answer, or an admin's OK.">
            {section(waiting, "Nothing is waiting. Thank you!")}
          </SectionCard>
          <SectionCard title="Done" description="Answered and saved, or closed.">
            {section(done, "Nothing here yet.")}
          </SectionCard>
        </>
      )}
    </div>
  );
}

type RowProps = {
  check: Check;
  open: boolean;
  notice: string | null;
  canAnswer: boolean;
  canDecide: boolean;
  onToggle: () => void;
  onChanged: (check: Check, text: string) => void;
  onStale: () => void;
};

function CheckRow({ check, open, notice, canAnswer, canDecide, onToggle, onChanged, onStale }: RowProps) {
  const row = useRef<HTMLLIElement>(null);
  const name = schoolName(check);
  const unanswered = check.status === "open" || check.status === "cant_find";
  // The rows this person can do something about stand out.
  const theirs = (unanswered && canAnswer) || (check.status === "waiting" && canDecide);

  // A saved check moves to another section: keep its message on screen.
  useEffect(() => {
    if (notice) row.current?.scrollIntoView?.({ block: "nearest" });
  }, [notice]);

  return (
    <li className={styles.item} ref={row}>
      <div className={styles.head}>
        <div className={styles.titles}>
          <div className={styles.name}>
            <span>{name}</span>
            <Badge tone={CHECK_STATUS[check.status].tone}>{CHECK_STATUS[check.status].label}</Badge>
          </div>
          {check.school?.district_name && <div className={styles.district}>{check.school.district_name}</div>}
          <p className={styles.question}>{check.question}</p>
          {check.note && <p className={styles.opener}>{check.note}</p>}
          {check.issue_url && (
            <a href={check.issue_url} target="_blank" rel="noopener noreferrer" style={{ fontSize: 13 }}>
              Discussion
            </a>
          )}
        </div>
        <button className={`btn sm ${theirs && !open ? "btn-primary" : ""}`} aria-expanded={open} aria-label={`${open ? "Hide" : "Open"} ${name}`} onClick={onToggle}>
          {open ? "Hide" : "Open"}
        </button>
      </div>
      {open && (
        <div className={styles.panel}>
          {notice && (
            <div className="form-ok" role="status">
              {notice}
            </div>
          )}
          <SiteLinks check={check} />
          {unanswered ? (
            <>
              <LastTry check={check} />
              {canAnswer ? (
                // Keyed on the status too: sending a check back starts the form clean.
                <AnswerForm key={`${check.id}:${check.status}`} check={check} onChanged={onChanged} onStale={onStale} />
              ) : (
                <p className="note">Your account can see checks but can't answer them. Ask an admin if you'd like to help with these.</p>
              )}
            </>
          ) : (
            <Answered check={check} />
          )}
          {canDecide && <AdminActions check={check} onChanged={onChanged} onStale={onStale} />}
        </div>
      )}
    </li>
  );
}

function SiteLinks({ check }: { check: Check }) {
  const school = check.school;
  if (!school?.website_url && !school?.district_website_url) return null;
  return (
    <div className={styles.links}>
      {school.website_url && (
        <a href={school.website_url} target="_blank" rel="noopener noreferrer">
          {school.name}'s website
        </a>
      )}
      {school.district_website_url && (
        <a href={school.district_website_url} target="_blank" rel="noopener noreferrer">
          {school.district_name ?? "The district"}'s website
        </a>
      )}
    </div>
  );
}

/** What happened to this check before it came back to the queue. */
function LastTry({ check }: { check: Check }) {
  if (check.status === "cant_find") {
    return (
      <>
        <p>
          {check.answered_by ?? "Someone"} looked{check.answered_at ? ` on ${fmtDateTime(check.answered_at)}` : ""} and couldn't find it. If you can, answer
          below.
        </p>
        {check.answer_note && <p>Where they looked: "{check.answer_note}"</p>}
      </>
    );
  }
  if (check.reverted_at) return <p>An admin undid the last answer on {fmtDateTime(check.reverted_at)}, so this needs answering again.</p>;
  return null;
}

/** The menu the site returned: what it calls it, a few days of lunches, and
 * the way to see the same thing on the site itself. */
function MenuPreview({ evidence }: { evidence: Evidence }) {
  const days = evidence.days ?? [];
  const extra = [evidence.menu_name, evidence.grades ? `grades ${evidence.grades}` : null].filter(Boolean).join(", ");
  return (
    <>
      <p>
        {evidence.account_name ? (
          <>
            The menu site calls this: <b>{evidence.account_name}</b>
          </>
        ) : (
          "The menu site doesn't give this menu a name."
        )}
        {extra && ` (${extra})`}
      </p>
      {days.length > 0 ? (
        <ul className={styles.days}>
          {days.map((d) => (
            <li key={d.date}>
              <b>{menuDay(d.date)}</b>
              <span>{d.items}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="note">The menu site lists no lunches for these weeks.</p>
      )}
      {evidence.calendar_url && (
        <p>
          <a href={evidence.calendar_url} target="_blank" rel="noopener noreferrer">
            Open this menu on the site
          </a>
        </p>
      )}
    </>
  );
}

function AnswerForm({ check, onChanged, onStale }: { check: Check; onChanged: RowProps["onChanged"]; onStale: () => void }) {
  const name = schoolName(check);
  const [answer, setAnswer] = useState("");
  const [note, setNote] = useState("");
  // The result belongs to the exact text that was tested: any edit drops it,
  // so nothing untested can be saved.
  const [tested, setTested] = useState<{ answer: string; result: TestResult } | null>(null);
  const [busy, setBusy] = useState<"test" | "save" | "cant" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cantOpen, setCantOpen] = useState(false);
  const [cantNote, setCantNote] = useState("");
  const current = useRef("");

  const edit = (value: string) => {
    current.current = value.trim();
    setAnswer(value);
    setTested(null);
    setError(null);
  };

  const test = async (e: FormEvent) => {
    e.preventDefault();
    const sent = answer.trim();
    if (!sent || busy) return;
    setBusy("test");
    setError(null);
    setTested(null);
    const res = await post(`/admin/checks/${check.id}/test`, { answer: sent });
    setBusy(null);
    // Edited while the test was running: this result is for something else.
    if (current.current !== sent) return;
    if (!res.ok) {
      setError(errorDetail(res.body, "The test didn't run. Try again in a minute."));
      if (res.status === 409) onStale();
      return;
    }
    setTested({ answer: sent, result: res.body as TestResult });
  };

  const save = async () => {
    if (!tested?.result.ok || busy) return;
    setBusy("save");
    setError(null);
    const res = await post(`/admin/checks/${check.id}/answer`, { answer: tested.answer, ...(note.trim() ? { note: note.trim() } : {}) });
    setBusy(null);
    if (!res.ok) {
      // The server tests the answer itself; if that fails, it has to be tested here again too.
      setTested(null);
      setError(errorDetail(res.body, "That didn't save. Try again in a minute."));
      if (res.status === 409) onStale();
      return;
    }
    const saved = res.body as Check;
    onChanged(saved, saved.status === "applied" ? `Saved. ${name}'s page will show its lunch menu within a few minutes.` : "Sent to an admin to check.");
  };

  const cantFind = async () => {
    setBusy("cant");
    setError(null);
    const res = await post(`/admin/checks/${check.id}/cant-find`, { note: cantNote.trim() });
    setBusy(null);
    setCantOpen(false);
    if (!res.ok) {
      setError(errorDetail(res.body, "That didn't send. Try again in a minute."));
      if (res.status === 409) onStale();
      return;
    }
    onChanged(res.body as Check, "Thanks for looking. We've passed on where you looked.");
  };

  const result = tested?.result;
  const district = check.school?.district_name;

  return (
    <>
      <p>
        Find this school's lunch menu on fdmealplanner.com. A web search for the district's name plus 'fdmealplanner' usually gets there. Open the
        school's menu, then copy the address from the address bar and paste it here.
      </p>
      <form onSubmit={test}>
        <Field label="Address of the school's menu page" hint="The three numbers from that address also work, like 9/91/426.">
          <input
            type="text"
            value={answer}
            onChange={(e) => edit(e.target.value)}
            placeholder="https://www.fdmealplanner.com/…"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
          />
        </Field>
        <Field label="Note (optional)" hint="Anything we should know, e.g. it shares a menu with another school">
          <textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
        </Field>
        <div className={styles.actions}>
          <button type="submit" className={`btn ${result?.ok ? "" : "btn-primary"}`} disabled={!answer.trim() || busy !== null}>
            {busy === "test" ? "Testing…" : "Test"}
          </button>
          {check.status === "open" && (
            <button
              type="button"
              className="btn"
              disabled={busy !== null}
              onClick={() => {
                setCantNote(note);
                setCantOpen(true);
              }}
            >
              I couldn't find it
            </button>
          )}
        </div>
      </form>

      {error && (
        <div className="form-error" role="alert" style={{ marginTop: 12 }}>
          {error}
        </div>
      )}
      {result && !result.ok && (
        <div className="form-error" role="alert" style={{ marginTop: 12 }}>
          {result.problem ?? "That didn't work. Check the address and try again."}
        </div>
      )}
      {result?.ok && (
        <div className={styles.result}>
          <MenuPreview evidence={result} />
          {result.names_agree === false && (
            <div className="banner" role="note">
              <span>
                That name doesn't look like {name}
                {district ? ` or ${district}` : ""}. If you're sure it's right, save it and an admin will check it before it goes live.
              </span>
            </div>
          )}
          <div className={styles.actions}>
            <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={save}>
              {busy === "save" ? "Saving…" : `Yes, this is ${name}'s menu - save`}
            </button>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={cantOpen}
        title="Couldn't find it?"
        description="Tell us where you looked, so the next person doesn't look in the same places."
        confirmLabel="Send"
        busy={busy === "cant"}
        disabled={cantNote.trim().length < 3}
        onConfirm={cantFind}
        onCancel={() => setCantOpen(false)}
      >
        <Field label="Where you looked">
          <textarea value={cantNote} onChange={(e) => setCantNote(e.target.value)} maxLength={2000} />
        </Field>
      </ConfirmDialog>
    </>
  );
}

/** A check someone has answered (or an admin closed): what they found. */
function Answered({ check }: { check: Check }) {
  const name = schoolName(check);
  const district = check.school?.district_name;
  const who = check.answered_by ?? "Someone";
  if (!check.evidence) {
    return <p>{check.status === "closed" ? "An admin closed this one. It doesn't need an answer." : "Nothing more to show for this one."}</p>;
  }
  return (
    <>
      <MenuPreview evidence={check.evidence} />
      {check.status === "waiting" && check.evidence.names_agree === false && (
        <div className="banner" role="note">
          <span>
            That name doesn't look like {name}
            {district ? ` or ${district}` : ""}, so an admin has to check it before it goes live.
          </span>
        </div>
      )}
      <p>
        Answered by {who}
        {check.answered_at ? ` on ${fmtDateTime(check.answered_at)}` : ""}.
        {check.status === "applied" && check.applied_at ? ` Saved to ${name} on ${fmtDateTime(check.applied_at)}.` : ""}
      </p>
      {check.answer_note && <p>Their note: "{check.answer_note}"</p>}
    </>
  );
}

type AdminAction = { path: "approve" | "reopen" | "revert" | "close"; label: string; done: string; primary?: boolean; confirm?: boolean };

function adminActions(check: Check): AdminAction[] {
  const name = schoolName(check);
  const sendBack: AdminAction = { path: "reopen", label: "Send back", done: "Sent back. It's waiting for an answer again." };
  // Not just "Close": that reads as shutting the panel, which is the Hide button.
  const close: AdminAction = { path: "close", label: "Close this check", done: "Closed. It's out of the queue." };
  switch (check.status) {
    case "open":
      return [close];
    case "waiting":
      return [{ path: "approve", label: "Approve", done: `Approved. ${name}'s page will show its lunch menu within a few minutes.`, primary: true }, sendBack, close];
    case "cant_find":
      return [sendBack, close];
    case "applied":
      return [{ path: "revert", label: "Undo", done: `Undone. ${name}'s menu is back to what it was before.`, confirm: true }];
    case "closed":
      return [{ ...sendBack, label: "Reopen", done: "Reopened. It's waiting for an answer again." }];
  }
}

/** Only for someone who can edit schools: they stand behind what is saved. */
function AdminActions({ check, onChanged, onStale }: { check: Check; onChanged: RowProps["onChanged"]; onStale: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<AdminAction | null>(null);

  const run = async (action: AdminAction) => {
    setBusy(true);
    setError(null);
    const res = await post(`/admin/checks/${check.id}/${action.path}`);
    setBusy(false);
    setConfirming(null);
    if (!res.ok) {
      setError(errorDetail(res.body, "That didn't work. Try again in a minute."));
      if (res.status === 409) onStale();
      return;
    }
    onChanged(res.body as Check, action.done);
  };

  return (
    <div className={styles.admin}>
      {error && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      <div className={styles.actions}>
        {adminActions(check).map((a) => (
          <button
            key={a.path}
            type="button"
            className={`btn ${a.primary ? "btn-primary" : ""}`}
            disabled={busy}
            onClick={() => (a.confirm ? setConfirming(a) : void run(a))}
          >
            {a.label}
          </button>
        ))}
      </div>
      <ConfirmDialog
        open={confirming !== null}
        title="Undo this answer?"
        description={`Put ${schoolName(check)}'s menu back to what it was before?`}
        confirmLabel="Undo"
        danger
        busy={busy}
        onConfirm={() => confirming && void run(confirming)}
        onCancel={() => setConfirming(null)}
      />
    </div>
  );
}
