import asyncio
import hashlib
import logging
import os
import time
import traceback
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from croniter import croniter
from opentelemetry import trace
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import observability
from database import SessionLocal
from models import JobRun, ScheduledJob
from scheduler import backoff, progress
from scheduler.cron import cron_problem
from scheduler.errors import classify_exception, parse_warning
from scheduler.registry import registry

_tracer = trace.get_tracer("schoolz.scheduler")
logger = logging.getLogger(__name__)

_ADVISORY_LOCK_NAMESPACE = 42

# Same cutoff as entrypoint.STUCK_RUN_THRESHOLD_MINUTES (not imported: that
# module imports this one).
STUCK_RUN_THRESHOLD_MINUTES = 45

# Every job that fires opens its own DB session (below, plus another one
# in _finalize) - with dozens of independent cron jobs able to land in the
# same wall-clock minute (the 12h scan cadence), nothing previously
# stopped all of them from opening a session at once, well past what the
# shared connection budget allows (see database.py's pool_size comment).
# This caps how many jobs actually run their handler concurrently *within
# this process* - queued jobs just wait their turn rather than every one
# of them racing for a connection and getting an EMAXCONNSESSION/
# QueuePool-timeout error instead of ever running.
_concurrency_limit: asyncio.Semaphore | None = None


def _get_concurrency_limit() -> asyncio.Semaphore:
    global _concurrency_limit
    if _concurrency_limit is None:
        _concurrency_limit = asyncio.Semaphore(int(os.getenv("JOB_CONCURRENCY", "3")))
    return _concurrency_limit


async def has_live_run(db: AsyncSession, job_id: str) -> bool:
    """A `running` row not yet old enough for the reaper. Run-now endpoints use
    it to answer "already running" instead of queueing a run that would only be
    recorded as skipped."""
    live = await db.execute(
        select(JobRun.id)
        .where(
            JobRun.job_id == job_id,
            JobRun.status == "running",
            func.coalesce(JobRun.last_progress_at, JobRun.started_at) > func.now() - timedelta(minutes=STUCK_RUN_THRESHOLD_MINUTES),
        )
        .limit(1)
    )
    return live.first() is not None


async def _already_running(db: AsyncSession, job_id: str, lock_key: int) -> bool:
    """True if another run of this job is live; call inside the transaction
    that will insert this run's own `running` row.

    Serialises on a *transaction*-level advisory lock, so the check and the
    insert it guards can't interleave. The old session-level lock was tied to
    one connection, but the session commits (returning that connection to the
    pool) before the handler runs, and prod's pooler hands each transaction to
    any backend - so a second run of the same job never saw it held (a
    create-then-Run click ran one Smore scan twice and the loser hit a unique
    violation). A run counts as live until the reaper would reap it."""
    await db.execute(text("SELECT pg_advisory_xact_lock(:ns, :job_id)"), {"ns": _ADVISORY_LOCK_NAMESPACE, "job_id": lock_key})
    return await has_live_run(db, job_id)


def _lock_key(job_id: str) -> int:
    # Postgres advisory locks take a bigint - fold the string uuid down to
    # a stable int. MUST be deterministic across processes (the API process
    # and the separate scheduler process both compute this for the same
    # job_id and need to agree) - Python's built-in hash() is randomized
    # per-process for strings, so it cannot be used here.
    digest = hashlib.sha256(job_id.encode()).digest()
    return int.from_bytes(digest[:4], "big") % (2**31)


async def _finalize(
    job_id: str,
    run_id: str,
    *,
    status: str,
    error: str | None,
    error_code: str | None,
    error_stage: str | None,
    log_excerpt: str | None,
    started_at: datetime,
) -> None:
    async with SessionLocal() as db:
        duration_ms = int((datetime.now(UTC) - started_at).total_seconds() * 1000)

        run = (await db.execute(select(JobRun).where(JobRun.id == run_id))).scalar_one_or_none()
        if run:
            run.status = status
            run.finished_at = datetime.now(UTC)
            run.duration_ms = duration_ms
            run.error = error
            run.error_code = error_code
            run.error_stage = error_stage
            run.log_excerpt = log_excerpt

        job = (await db.execute(select(ScheduledJob).where(ScheduledJob.id == job_id))).scalar_one_or_none()
        if job:
            job.last_run_at = started_at
            job.last_status = status
            job.last_error = error
            job.last_error_code = error_code
            job.last_duration_ms = duration_ms
            if job.run_once:
                # One-shot job: this was its only run, win or lose - turn
                # it off rather than leaving it enabled to retry a URL
                # that's likely already dead (a new Smore issue replaces
                # its predecessor's URL entirely, it doesn't keep serving
                # the old one).
                job.enabled = False
                job.next_run_at = None
            elif job.enabled:
                try:
                    tz = ZoneInfo(job.timezone)
                    job.next_run_at = croniter(job.cron_expr, datetime.now(tz)).get_next(datetime)
                except Exception:
                    job.next_run_at = None
        await db.commit()


async def _execute(job_id: str, *, triggered_by: str, requested_at: datetime | None = None) -> None:
    # job_kind isn't known yet (needs a DB lookup), so the queue-wait metric
    # is recorded with no job.kind attribute for the wait itself - fine,
    # since the point is the aggregate burst-queueing picture.
    wait_start = time.perf_counter()
    async with _get_concurrency_limit():
        queue_wait_s = time.perf_counter() - wait_start
        await _execute_locked(job_id, triggered_by=triggered_by, queue_wait_s=queue_wait_s, requested_at=requested_at)


async def _execute_locked(
    job_id: str, *, triggered_by: str, queue_wait_s: float = 0.0, requested_at: datetime | None = None,
) -> None:
    started_at = datetime.now(UTC)
    lock_key = _lock_key(job_id)

    async with SessionLocal() as db:
        try:
            job = (await db.execute(select(ScheduledJob).where(ScheduledJob.id == job_id))).scalar_one_or_none()
            if not job:
                return
            # The request this run answers is done; a newer click stays set.
            # Every path below commits, which saves it.
            if requested_at is not None and job.run_requested_at is not None and job.run_requested_at <= requested_at:
                job.run_requested_at = None
            recent = [
                (status, code, started)
                for status, code, started in (
                    await db.execute(
                        select(JobRun.status, JobRun.error_code, JobRun.started_at)
                        .where(JobRun.job_id == job_id, JobRun.status != "skipped")
                        .order_by(JobRun.started_at.desc())
                        .limit(backoff.STREAK_LENGTH)
                    )
                ).all()
            ] if job.kind in backoff.EMPTY_CODES and triggered_by in backoff.BACKOFF_TRIGGERS else []
            skip_reason = backoff.back_off_reason(job.kind, triggered_by, recent, started_at)
            if skip_reason:
                db.add(JobRun(job_id=job_id, status="skipped", triggered_by=triggered_by, finished_at=datetime.now(UTC), log_excerpt=skip_reason))
                await db.commit()
                observability.job_runs_total.add(1, {"job.kind": job.kind, "status": "skipped", "triggered_by": triggered_by})
                return
            spec = registry.get(job.kind)
            if not spec:
                run = JobRun(
                    job_id=job_id,
                    status="error",
                    triggered_by=triggered_by,
                    error=f"Unknown job kind: {job.kind}",
                    error_code="unknown_job_kind",
                )
                db.add(run)
                await db.commit()
                observability.job_runs_total.add(1, {"job.kind": job.kind, "status": "error", "triggered_by": triggered_by})
                return

            if await _already_running(db, job_id, lock_key):
                db.add(
                    JobRun(
                        job_id=job_id,
                        status="skipped",
                        triggered_by=triggered_by,
                        finished_at=datetime.now(UTC),
                        log_excerpt="another run of this job is already in progress",
                    )
                )
                await db.commit()
                return
            run = JobRun(job_id=job_id, status="running", triggered_by=triggered_by, machine_id=os.getenv("FLY_MACHINE_ID"))
            db.add(run)
            job.last_status = "running"
            await db.commit()
            await db.refresh(run)
            run_id = run.id
            # Read now: a failed handler's rollback expires `job`, and a lazy
            # reload in the finally below raises MissingGreenlet, losing the
            # error run's metrics and log line.
            job_kind = job.kind

            observability.job_queue_wait_seconds.record(queue_wait_s, {"job.kind": job.kind})
            observability.job_in_flight.add(1, {"job.kind": job.kind})
            handler_start = time.perf_counter()

            error_code: str | None = None
            error_stage: str | None = None
            caught_exc: Exception | None = None
            progress_token = progress.bind(run_id)
            try:
                with _tracer.start_as_current_span(
                    "job.run",
                    attributes={"job.kind": job.kind, "job.id": job.id, "job.triggered_by": triggered_by},
                ) as span:
                    # Committed immediately (not batched with the handler's
                    # own work) so it survives even if the handler later
                    # raises and its transaction rolls back - it's the
                    # pointer a person follows into Grafana to find out
                    # what actually happened.
                    span_ctx = span.get_span_context()
                    if span_ctx.trace_id:
                        run.trace_id = format(span_ctx.trace_id, "032x")
                        await db.commit()
                    log_excerpt = await spec.handler(db, dict(job.params or {}))
                await db.commit()
                # A handler signals a non-fatal partial result (e.g. "found
                # the site but no address on it") by prefixing its returned
                # message with "WARNING:" - it didn't raise, so it isn't an
                # "error", but silently calling it "success" would hide
                # exactly the kind of gap this scan exists to catch.
                warning_code = parse_warning(log_excerpt)
                run_status = "warning" if warning_code else "success"
                error_code = warning_code
                await _finalize(
                    job_id,
                    run_id,
                    status=run_status,
                    error=None,
                    error_code=error_code,
                    error_stage=None,
                    log_excerpt=log_excerpt,
                    started_at=started_at,
                )
            except Exception as exc:
                await db.rollback()
                run_status = "error"
                caught_exc = exc
                error_code, error_stage = classify_exception(exc)
                await _finalize(
                    job_id,
                    run_id,
                    status=run_status,
                    error=f"{type(exc).__name__}: {exc}",
                    error_code=error_code,
                    error_stage=error_stage,
                    log_excerpt=traceback.format_exc()[-4000:],
                    started_at=started_at,
                )
            finally:
                progress.unbind(progress_token)
                observability.job_in_flight.add(-1, {"job.kind": job_kind})
                duration_s = time.perf_counter() - handler_start
                observability.job_duration_seconds.record(duration_s, {"job.kind": job_kind, "status": run_status})
                observability.job_runs_total.add(
                    1,
                    {
                        "job.kind": job_kind,
                        "status": run_status,
                        "error_code": error_code or "",
                        # Carried so the dashboard can group failures by where
                        # they happened (fetch/parse/llm/db) from metrics alone,
                        # rather than needing a SQL query against job_runs.
                        # Small fixed set - classify_exception() is the only
                        # thing that sets it.
                        "error_stage": error_stage or "",
                        "triggered_by": triggered_by,
                    },
                )
                log_level = {"success": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}[run_status]
                logger.log(
                    log_level,
                    "job_finished",
                    extra={
                        "job_id": job_id,
                        "run_id": run_id,
                        "job_kind": job_kind,
                        "status": run_status,
                        "error_code": error_code,
                        "error_stage": error_stage,
                        "duration_ms": round(duration_s * 1000, 1),
                        "queue_wait_ms": round(queue_wait_s * 1000, 1),
                        "triggered_by": triggered_by,
                    },
                    exc_info=caught_exc,
                )
        finally:
            await db.commit()


# asyncio only holds a weak reference to tasks created via create_task - with
# nothing else referencing this fire-and-forget task, it can be garbage
# collected mid-run, abandoning the DB session before its `finally` releases
# the Postgres advisory lock (leaking it on that pooled connection forever).
_background_tasks: set[asyncio.Task] = set()

# Catch-up and first runs are queued all at once - after a deploy that is
# every fire the restart swallowed (13 rosters at once failed Beck's scan with
# a 502 on 2026-10-07), after an import every new school. Starting them this
# far apart lets the scraper's three slots keep up instead of queueing behind
# each other; a cron fire is already spread by its own minute.
LAUNCH_SPACING_S = float(os.getenv("JOB_LAUNCH_SPACING_S", "20"))


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def launch_staggered(job_ids: list[str], triggered_by: str, spacing_s: float | None = None) -> None:
    """Starts each job `spacing_s` after the previous one, in the order given."""
    if not job_ids:
        return
    gap = LAUNCH_SPACING_S if spacing_s is None else spacing_s

    async def _launch() -> None:
        for index, job_id in enumerate(job_ids):
            if index and gap:
                await asyncio.sleep(gap)
            _spawn(_execute(job_id, triggered_by=triggered_by))

    _spawn(_launch())


# On Fly, a run-now started inside the API process died with no error
# whenever Fly auto-stopped that idle web machine mid-run (a local-events
# refresh, 2026-10-18, stopped at 54 of 65 sources and then blocked every
# retry as "already running" for 45 minutes). With this set, a run-now only
# records the request and the scheduler process - its own machine, never
# auto-stopped - starts it (claim_requested_runs). Off, the run starts here,
# as it always did: locally the scheduler is opt-in and would never claim it.
RUN_NOW_VIA_SCHEDULER = os.getenv("RUN_NOW_VIA_SCHEDULER", "").strip().lower() in ("1", "true", "yes", "on")

_REQUEST_RUN_SQL = text(
    """
    UPDATE scheduled_jobs SET
        run_requested_at = now(),
        last_status = CASE WHEN last_status = 'running' THEN last_status ELSE 'queued' END
    WHERE id = :job_id
    """
)

# Job ids this process has started a requested run for and not finished.
_requested_in_flight: set[str] = set()


async def run_job_now(job_id: str) -> None:
    """Starts a manual run and returns immediately; the result shows up later
    via GET .../runs. See RUN_NOW_VIA_SCHEDULER for where it runs."""
    if not RUN_NOW_VIA_SCHEDULER:
        _spawn(_execute(job_id, triggered_by="manual"))
        return
    async with SessionLocal() as db:
        await db.execute(_REQUEST_RUN_SQL, {"job_id": job_id})
        await db.commit()


async def claim_requested_runs() -> int:
    """Scheduler side: starts every requested run-now, oldest request first.

    The request stays set until _execute_locked actually starts the run, not
    just until it's queued here: a run waiting behind the concurrency limit
    when a deploy restarts this process is picked up again by the next one.
    Two processes starting the same request (a deploy overlap) is harmless -
    the advisory lock records the second as skipped."""
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(ScheduledJob.id, ScheduledJob.run_requested_at)
                .where(ScheduledJob.run_requested_at.is_not(None))
                .order_by(ScheduledJob.run_requested_at)
            )
        ).all()
    started = 0
    for job_id, requested_at in rows:
        if job_id in _requested_in_flight:
            continue
        _requested_in_flight.add(job_id)
        task = asyncio.create_task(_execute(job_id, triggered_by="manual", requested_at=requested_at))
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
        task.add_done_callback(lambda _t, job_id=job_id: _requested_in_flight.discard(job_id))
        started += 1
    return started


# A fire this close to now will happen on schedule anyway; catching it up
# too would just run the job twice back to back.
CATCH_UP_SKIP_IF_NEXT_WITHIN_S = 30 * 60


def missed_fire_time(job: ScheduledJob, now: datetime) -> datetime | None:
    """The most recent scheduled fire this job never started, or None.

    A fire is lost whenever the scheduler process dies with jobs still
    queued behind the concurrency limit (an OOM kill or a deploy mid-burst -
    confirmed on prod 2026-10-03, where a 12h burst runs well past its hour
    through three slots), and APScheduler never re-fires a past time on a
    fresh start. Without this, every crash costs the jobs at the back of the
    queue a whole cycle, and the same minutes lose out every time.

    Pure, so it's unit-testable without a scheduler or a DB."""
    if not job.enabled or job.run_once or cron_problem(job.cron_expr):
        # A cron cron_trigger refuses is never scheduled, so it misses nothing.
        return None
    try:
        tz = ZoneInfo(job.timezone)
        local_now = now.astimezone(tz)
        prev_fire = croniter(job.cron_expr, local_now).get_prev(datetime)
        next_fire = croniter(job.cron_expr, local_now).get_next(datetime)
    except Exception:
        return None
    if (next_fire - local_now).total_seconds() < CATCH_UP_SKIP_IF_NEXT_WITHIN_S:
        return None
    if job.last_run_at is not None:
        # A run that started late (queued) still started after its fire time.
        return None if job.last_run_at >= prev_fire else prev_fire
    # Never run: only missed if the job already existed when it was due.
    if job.created_at is not None and job.created_at < prev_fire:
        return prev_fire
    return None


async def queue_missed_runs() -> int:
    """Queues one catch-up run for every job whose last scheduled fire never
    started, oldest miss first. Called once when the scheduler starts. Runs
    go through the same concurrency limit and advisory lock as cron runs, so
    a job a run-now already holds is just recorded as skipped."""
    now = datetime.now(UTC)
    async with SessionLocal() as db:
        jobs = (await db.execute(select(ScheduledJob).where(ScheduledJob.enabled.is_(True)))).scalars().all()
        missed = [(fire, job.id) for job in jobs if (fire := missed_fire_time(job, now)) is not None]
    missed.sort()
    _first_runs_queued.update(job_id for _fire, job_id in missed)
    launch_staggered([job_id for _fire, job_id in missed], "catchup")
    return len(missed)


# A brand-new job whose first fire is further off than this runs right away
# instead. The heavy per-school scans are weekly, so without it a newly
# onboarded school's contacts/documents/address could sit empty for 7 days.
FIRST_RUN_IF_NEXT_BEYOND_S = 12 * 3600

# Job ids this process already queued a first or catch-up run for. last_run_at
# is only written when a run finishes, so a job waiting behind the
# concurrency limit still looks never-run on the next reconcile tick.
_first_runs_queued: set[str] = set()


def first_run_due(job: ScheduledJob, now: datetime) -> bool:
    """True for an enabled job that has never run and whose first scheduled
    fire is more than FIRST_RUN_IF_NEXT_BEYOND_S away. Pure, like
    missed_fire_time()."""
    if not job.enabled or job.run_once or job.last_run_at is not None:
        return False
    try:
        next_fire = croniter(job.cron_expr, now.astimezone(ZoneInfo(job.timezone))).get_next(datetime)
    except Exception:
        return False
    return (next_fire - now).total_seconds() > FIRST_RUN_IF_NEXT_BEYOND_S


async def queue_first_runs() -> int:
    """Queues one run for every never-run job first_run_due() picks out.
    Called on every reconcile tick, so a job created through the API or an
    import gets its first run within ~30s."""
    now = datetime.now(UTC)
    async with SessionLocal() as db:
        jobs = (
            await db.execute(
                select(ScheduledJob).where(ScheduledJob.enabled.is_(True), ScheduledJob.last_run_at.is_(None))
            )
        ).scalars().all()
        due = [job.id for job in jobs if job.id not in _first_runs_queued and first_run_due(job, now)]
    _first_runs_queued.update(due)
    launch_staggered(due, "first_run")
    return len(due)


_WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")


def cron_trigger(cron_expr: str, tz: ZoneInfo):
    """A CronTrigger that fires on the weekdays the crontab actually names.

    CronTrigger.from_crontab passes the day-of-week field straight through,
    and APScheduler numbers weekdays from Monday=0 where cron (and croniter,
    which the catch-up and next_run_at use) numbers them from Sunday=0. So
    every weekly job fired a day late, and a scheduler restart inside that
    day saw a "missed" fire, ran a catch-up, and the job ran again the next
    morning. Numbers are rewritten as names, which both sides agree on;
    ranges are expanded because "sun-sat" is backwards in APScheduler's order,
    and so are steps, which APScheduler counts from Monday ("*/2" is
    Sun/Tue/Thu/Sat to cron, Mon/Wed/Fri/Sun to it).

    A crontab restricting both the day of the month and the day of the week
    is refused (scheduler/cron.py:cron_problem): APScheduler can only AND them.
    """
    from apscheduler.triggers.cron import CronTrigger  # noqa: TID251 (this is the one place triggers are built)

    problem = cron_problem(cron_expr)
    if problem:
        raise ValueError(problem)
    minute, hour, day, month, dow = cron_expr.split()
    parts = []
    for part in dow.split(","):
        span, _, step = part.partition("/")
        if span == "*" and step:
            parts.extend(_WEEKDAYS[n] for n in range(0, 7, int(step)))
            continue
        if not span[0].isdigit():  # "*" or already a name
            parts.append(part)
            continue
        first, _, last = span.partition("-")
        # A bare "N/step" means "from N on", as in cron, whose weekdays run
        # to 7 (Sunday again): "1/3" is Mon/Thu/Sun.
        end = int(last) if last else (7 if step else int(first))
        parts.extend(_WEEKDAYS[n % 7] for n in range(int(first), end + 1, int(step or 1)))
    return CronTrigger(minute=minute, hour=hour, day=day, month=month,
                       day_of_week=",".join(dict.fromkeys(parts)), timezone=tz)


# What each job is currently scheduled as, so a reconcile only touches the
# ones that changed.
_scheduled_as: dict[str, tuple[str, str]] = {}


def forget_apscheduler_job(apscheduler_job_id: str) -> None:
    _scheduled_as.pop(apscheduler_job_id, None)


def build_apscheduler_job(scheduler, job: ScheduledJob) -> None:
    """Puts one job's trigger into APScheduler, or leaves it alone if it is
    already there unchanged.

    The reconcile runs every 30s over every job. Removing and re-adding all
    of them each time logged two lines per job (most of the scheduler's log
    volume) and recomputed every next fire from "now", so a job that came due
    while the loop was running lost that fire.
    """
    apscheduler_job_id = f"job-{job.id}"
    existing = scheduler.get_job(apscheduler_job_id)
    wanted = (job.cron_expr, job.timezone) if job.enabled else None
    if existing and wanted and _scheduled_as.get(apscheduler_job_id) == wanted:
        return
    if existing:
        scheduler.remove_job(apscheduler_job_id)
    _scheduled_as.pop(apscheduler_job_id, None)
    if not job.enabled:
        return

    trigger = cron_trigger(job.cron_expr, ZoneInfo(job.timezone))
    scheduler.add_job(
        _execute,
        trigger=trigger,
        id=apscheduler_job_id,
        kwargs={"job_id": job.id, "triggered_by": "cron"},
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    _scheduled_as[apscheduler_job_id] = (job.cron_expr, job.timezone)
