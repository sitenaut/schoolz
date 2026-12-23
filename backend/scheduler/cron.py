import hashlib

from croniter import croniter

# The public-source scans used to all start at :00 every 12h, ~85 of them in
# the same minute against one 1GB Chromium, and the heaviest sites (West,
# Knight, Beck, Carusi, Kilmer) routinely timed out mid-burst while
# succeeding every time on a manual run. Each job gets its own fixed minute,
# derived from what it scans so it's stable across restarts.
#
# Spreading the minute wasn't enough: the per-school documents/school-info/
# staff-roster scans still added up to ~6.6h of job time per 12h cycle
# through a 3-slot scraper client, so every cycle queued for ~2h and the
# roster scans (no fallback scraper for /fetch-paginated) failed in the
# tail. Those pages change a few times a year, so they run weekly, each on
# its own night and hour. Menus run daily. Calendar feeds are cheap plain
# HTTP where a reschedule matters the same day, so they keep 12h.

# Heavy Chromium scans of pages that change around August-September and
# rarely otherwise. Edit a school and use run-now when something's urgent.
WEEKLY_KINDS = frozenset({
    "marking_period.scan",
    "preschool_locations.scan",
    "preschool_team.scan",
    "transportation.scan",
    "hs_rotation.scan",
    # A year's calendar file, replaced a few times a year. It was read every
    # 12h with the calendar feeds until Finalsite's bot check began refusing
    # the download on and off (2026-12-02): twice a day was 14 requests a
    # week to a site that was challenging us, for a file that hadn't changed.
    "district_calendar_pdf.scan",
})

# The per-school scans that were weekly and were still ~375 job-minutes a
# week. Handbooks and rosters change a few times a year, and a school's
# address and phone almost never do. Cron has no "every 2 weeks", so
# biweekly is two days of the month 14 apart (the gap across a month end is
# 14-17 days) and monthly is one. Run-now covers anything urgent.
BIWEEKLY_KINDS = frozenset({
    "documents.scan",
    "staff_roster.scan",
})
MONTHLY_KINDS = frozenset({
    "school_info.scan",
})

# Published monthly or weekly; daily still catches a new month's file the
# night it appears.
DAILY_KINDS = frozenset({
    "lunch_menu.scan",
    "schoolcafe_menu.scan",
    "fdmealplanner_menu.scan",
    "healthepro_menu.scan",
    "myschoolplate_menu.scan",
    "nutrislice_menu.scan",
    "presence_menu.scan",
    "givebacks.scan",
    "hs_activities_site.scan",
})

# America/New_York hours. 1-2 AM are skipped on purpose: the March DST
# change has no 2:xx and the November one repeats 1:xx.
_WEEKLY_HOURS = (0, 3, 4, 5, 22, 23)
_DAILY_HOURS = (3, 4, 5)
_ANY_HOUR = (0, *range(3, 24))


# Smore stays weekly on Monday morning by explicit instruction, but all of
# them used to fire at exactly 8:00 against the same Chromium.
DEFAULT_SMORE_CRON = "0 8 * * 1"


def smore_scan_cron(newsletter_id: str) -> str:
    minute = int(hashlib.sha256(f"smore.scan:{newsletter_id}".encode()).hexdigest(), 16) % 60
    return f"{minute} 8 * * 1"


def spread_default_smore_cron(cron_expr: str, newsletter_id: str) -> str:
    """The form and importer default every newsletter to Monday 8:00; give
    that default its own minute, and leave any cron someone chose alone."""
    return smore_scan_cron(newsletter_id) if cron_expr == DEFAULT_SMORE_CRON else cron_expr


def public_scan_cron(kind: str, target_id: str) -> str:
    h = int(hashlib.sha256(f"{kind}:{target_id}".encode()).hexdigest(), 16)
    minute = h % 60
    if kind in BIWEEKLY_KINDS:
        hour = _WEEKLY_HOURS[(h // 60) % len(_WEEKLY_HOURS)]
        day = 1 + (h // 3600) % 14
        return f"{minute} {hour} {day},{day + 14} * *"
    if kind in MONTHLY_KINDS:
        hour = _WEEKLY_HOURS[(h // 60) % len(_WEEKLY_HOURS)]
        return f"{minute} {hour} {1 + (h // 3600) % 28} * *"
    if kind in WEEKLY_KINDS:
        hour = _WEEKLY_HOURS[(h // 60) % len(_WEEKLY_HOURS)]
        return f"{minute} {hour} * * {(h // 3600) % 7}"
    if kind in DAILY_KINDS:
        return f"{minute} {_DAILY_HOURS[(h // 60) % len(_DAILY_HOURS)]} * * *"
    return f"{minute} */12 * * *"


def spread_daily_cron(kind: str, target_id: str) -> str:
    """Once a day at any hour but 1-2 AM, for a source that asks us to go
    slowly: its scans wait on each other, so they can't share one hour."""
    h = int(hashlib.sha256(f"{kind}:{target_id}".encode()).hexdigest(), 16)
    return f"{h % 60} {_ANY_HOUR[(h // 60) % len(_ANY_HOUR)]} * * *"


def cron_problem(cron_expr: str) -> str | None:
    """Why a crontab can't be saved, or None.

    Cron and croniter (catch-up, next_run_at) run a job on a day matching
    *either* the day of the month or the day of the week once both are
    restricted; APScheduler, which fires the real runs, only on a day matching
    both, and has no way to say "either". "0 6 1 * 1" is the 1st plus every
    Monday to one and only a Monday the 1st to the other. No default or
    generated cron restricts both; a hand-typed one could."""
    if not croniter.is_valid(cron_expr):
        return f"Invalid cron expression: {cron_expr}"
    fields = cron_expr.split()
    if len(fields) == 5 and fields[2] not in ("*", "?") and fields[4] not in ("*", "?"):
        return f"Restrict the day of the month or the day of the week, not both: {cron_expr}"
    return None
