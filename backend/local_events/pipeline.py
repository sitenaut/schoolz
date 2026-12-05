"""Orchestrates fetch -> normalize -> dedupe -> upsert for all configured sources.

Sources are configured via the scheduled job's `params` JSON so admins can
add/remove feeds from the UI without code changes. Example params:

    {
      "ical_sources": [
        {"name": "cherryhill_township",
         "url": "https://www.cherryhill-nj.com/calendar.ics",
         "default_categories": ["municipal", "family"]}
      ],
      "deyra_schedule_sources": [
        {"name": "mt_laurel_ymca_group_exercise",
         "url": "https://www.philaymca.org/locations/mt-laurel-ymca/schedules/group-exercise",
         "venue_name": "Mt. Laurel YMCA",
         "venue_address": "59 Centerton Road, Mt. Laurel, NJ 08054",
         "default_categories": ["fitness", "group-exercise", "ymca"],
         "days_ahead": 14}
      ]
    }
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import LocalEvent as Event
from scheduler import progress

from .deduper import find_duplicate, merge_into
from .filters import apply_filters, filters_by_source, is_excluded
from .locate import locate_events
from .normalizer import normalize
from .school_sync import group_by_school, sync_school_content
from .sources.base import RawEvent, Source
from .sources.bibliocommons import BiblioCommonsSource
from .sources.ccls import DEFAULT_CCLS_PAUSE, CCLSSource
from .sources.deyra_schedule import DeyraScheduleSource
from .sources.dostuff import DoStuffSource
from .sources.drupal_fullcalendar import DrupalFullCalendarSource
from .sources.event_pages import EventPageSource
from .sources.evvnt import EvvntSource
from .sources.gcal import GoogleCalendarSource
from .sources.ical import ICalSource
from .sources.json_api import DPCALENDAR_WINDOW_DAYS, JsonApiSource
from .sources.libcal import LibCalSource
from .sources.listing_page import ListingPageSource
from .sources.ludus import LudusSource
from .sources.mec import MECSource
from .sources.patch import PatchSource
from .sources.placewise import PlacewiseSource
from .sources.revize_calendar_app import RevizeCalendarAppSource
from .sources.rss import RSSSource
from .sources.runsignup import RunSignupSource
from .sources.scraper import ScraperSource
from .sources.sitemap import SitemapSource
from .sources.theatre import TheatreSiteSource
from .sources.thrillshare import ThrillshareSource
from .sources.tribe import TribeEventsSource
from .sources.yodel import YodelSource

logger = logging.getLogger(__name__)


def _build_sources(params: dict) -> list[Source]:
    sources: list[Source] = []
    for entry in params.get("ical_sources") or []:
        if not entry.get("url") or not entry.get("name"):
            continue
        sources.append(
            ICalSource(
                name=entry["name"],
                url=entry["url"],
                default_categories=list(entry.get("default_categories") or []),
                via_scraper=bool(entry.get("via_scraper", False)),
                prefer_residential=bool(entry.get("prefer_residential", False)),
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                upcoming_only=bool(entry.get("upcoming_only", False)),
            )
        )
    for entry in params.get("rss_sources") or []:
        if not entry.get("url") or not entry.get("name"):
            continue
        sources.append(
            RSSSource(
                name=entry["name"],
                url=entry["url"],
                default_categories=list(entry.get("default_categories") or []),
                treat_pubdate_as_start=bool(entry.get("treat_pubdate_as_start", False)),
                via_scraper=bool(entry.get("via_scraper", False)),
                prefer_residential=bool(entry.get("prefer_residential", False)),
            )
        )
    for entry in params.get("scraper_sources") or []:
        if not entry.get("url") or not entry.get("name"):
            continue
        sources.append(
            ScraperSource(
                name=entry["name"],
                url=entry["url"],
                default_categories=list(entry.get("default_categories") or []),
                selectors=entry.get("selectors") or {},
                render_wait_selector=entry.get("render_wait_selector"),
                render_extra_wait_ms=entry.get("render_extra_wait_ms"),
            )
        )
    for entry in params.get("evvnt_sources") or []:
        if not entry.get("name") or not entry.get("publisher_id") or not entry.get("search_terms") or not entry.get("bbox"):
            continue
        sources.append(
            EvvntSource(
                name=entry["name"],
                publisher_id=int(entry["publisher_id"]),
                search_terms=list(entry["search_terms"]),
                bbox=entry["bbox"],
                default_categories=list(entry.get("default_categories") or []),
                hits_per_page=int(entry.get("hits_per_page", 100)),
                max_pages_per_term=int(entry.get("max_pages_per_term", 20)),
                throttle_seconds=float(entry.get("throttle_seconds", 1.5)),
            )
        )
    for entry in params.get("json_sources") or []:
        if not entry.get("url") or not entry.get("name"):
            continue
        sources.append(
            JsonApiSource(
                name=entry["name"],
                url=entry["url"],
                base_url=entry.get("base_url"),
                data_path=entry.get("data_path", "data.events"),
                id_field=entry.get("id_field", "id"),
                title_field=entry.get("title_field", "title"),
                start_field=entry.get("start_field", "start"),
                end_field=entry.get("end_field", "end"),
                all_day_field=entry.get("all_day_field", "allDay"),
                url_field=entry.get("url_field", "url"),
                description_field=entry.get("description_field", "description"),
                image_field=entry.get("image_field"),
                location_field=entry.get("location_field"),
                parser=entry.get("parser"),
                upcoming_only=bool(entry.get("upcoming_only", False)),
                default_categories=list(entry.get("default_categories") or []),
                date_range_params=entry.get("date_range_params"),
                window_days=int(entry.get("window_days", DPCALENDAR_WINDOW_DAYS)),
                exclude_field_values=entry.get("exclude_field_values"),
            )
        )
    for entry in params.get("gcal_sources") or []:
        cal_ids = entry.get("calendar_ids") or []
        api_key = entry.get("api_key") or ""
        if not entry.get("name") or not cal_ids or not api_key:
            continue
        sources.append(
            GoogleCalendarSource(
                name=entry["name"],
                calendar_ids=list(cal_ids),
                api_key=api_key,
                default_categories=list(entry.get("default_categories") or []),
                months_ahead=int(entry.get("months_ahead", 6)),
                referer=entry.get("referer"),
            )
        )
    for entry in params.get("listing_page_sources") or []:
        if not entry.get("listing_url") or not entry.get("name") or not entry.get("url_pattern"):
            continue
        try:
            sources.append(
                ListingPageSource(
                    name=entry["name"],
                    listing_url=entry["listing_url"],
                    url_pattern=entry["url_pattern"],
                    link_selector=entry.get("link_selector", "a"),
                    default_categories=list(entry.get("default_categories") or []),
                    max_pages=int(entry.get("max_pages", 80)),
                    concurrency=int(entry.get("concurrency", 4)),
                    render_wait_selector=entry.get("render_wait_selector"),
                    render_extra_wait_ms=entry.get("render_extra_wait_ms"),
                    detail_render_wait_selector=entry.get("detail_render_wait_selector"),
                    detail_render_extra_wait_ms=entry.get("detail_render_extra_wait_ms"),
                    parser_name=entry.get("parser"),
                )
            )
        except ValueError as exc:
            logger.warning("listing_page_source_misconfigured", extra={"name": entry["name"], "error": str(exc)})
    for entry in params.get("sitemap_sources") or []:
        if not entry.get("sitemap_url") or not entry.get("name") or not entry.get("url_pattern") or not entry.get("parser"):
            continue
        try:
            sources.append(
                SitemapSource(
                    name=entry["name"],
                    sitemap_url=entry["sitemap_url"],
                    url_pattern=entry["url_pattern"],
                    parser_name=entry["parser"],
                    default_categories=list(entry.get("default_categories") or []),
                    max_pages=int(entry.get("max_pages", 80)),
                    concurrency=int(entry.get("concurrency", 4)),
                    render_wait_selector=entry.get("render_wait_selector"),
                    render_extra_wait_ms=entry.get("render_extra_wait_ms"),
                )
            )
        except ValueError as exc:
            logger.warning("sitemap_source_misconfigured", extra={"name": entry["name"], "error": str(exc)})
    for entry in params.get("deyra_schedule_sources") or []:
        if not entry.get("url") or not entry.get("name"):
            continue
        sources.append(
            DeyraScheduleSource(
                name=entry["name"],
                url=entry["url"],
                default_categories=list(entry.get("default_categories") or []),
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                days_ahead=int(entry.get("days_ahead", 14)),
            )
        )
    for entry in params.get("yodel_sources") or []:
        if not entry.get("widget_url") or not entry.get("name"):
            continue
        sources.append(
            YodelSource(
                name=entry["name"],
                widget_url=entry["widget_url"],
                fallback_url=entry.get("fallback_url"),
                default_categories=list(entry.get("default_categories") or []),
                max_pages=int(entry.get("max_pages", 10)),
            )
        )
    ccls_built = 0
    for entry in params.get("ccls_sources") or []:
        if not entry.get("name") or not entry.get("branch_name"):
            continue
        sources.append(
            CCLSSource(
                name=entry["name"],
                branch_name=entry["branch_name"],
                default_categories=list(entry.get("default_categories") or []),
                days_ahead=int(entry.get("days_ahead", 90)),
                max_pages=int(entry.get("max_pages", 20)),
                timeout=float(entry.get("timeout", 30)),
                # Branches hit one Drupal server back to back; space them out.
                pause_before=float(entry.get("pause_seconds", DEFAULT_CCLS_PAUSE)) if ccls_built else 0.0,
            )
        )
        ccls_built += 1
    for entry in params.get("tribe_sources") or []:
        if not entry.get("base_url") or not entry.get("name"):
            continue
        sources.append(
            TribeEventsSource(
                name=entry["name"],
                base_url=entry["base_url"],
                default_categories=list(entry.get("default_categories") or []),
                days_ahead=int(entry.get("days_ahead", 60)),
                max_miles=entry.get("max_miles"),
                center=entry.get("center"),
                nearby_zip_prefixes=entry.get("nearby_zip_prefixes"),
                max_pages=int(entry.get("max_pages", 40)),
                # true (the scrapers' browser) or "request" (their HTTP client).
                via_scraper=entry.get("via_scraper", False),
                prefer_residential=bool(entry.get("prefer_residential", False)),
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
            )
        )
    for entry in params.get("libcal_sources") or []:
        if not entry.get("base_url") or not entry.get("name"):
            continue
        sources.append(
            LibCalSource(
                name=entry["name"],
                base_url=entry["base_url"],
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                default_categories=list(entry.get("default_categories") or []),
                days_ahead=int(entry.get("days_ahead", 90)),
                max_pages=int(entry.get("max_pages", 20)),
            )
        )
    for entry in params.get("bibliocommons_sources") or []:
        if not entry.get("library") or not entry.get("name"):
            continue
        sources.append(
            BiblioCommonsSource(
                name=entry["name"],
                library=entry["library"],
                branches=list(entry.get("branches") or []),
                default_categories=list(entry.get("default_categories") or []),
                days_ahead=int(entry.get("days_ahead", 90)),
                max_pages=int(entry.get("max_pages", 20)),
            )
        )
    for entry in params.get("mec_sources") or []:
        if not entry.get("page_url") or not entry.get("name"):
            continue
        sources.append(
            MECSource(
                name=entry["name"],
                page_url=entry["page_url"],
                default_categories=list(entry.get("default_categories") or []),
                months_ahead=int(entry.get("months_ahead", 3)),
            )
        )
    for entry in params.get("drupal_fullcalendar_sources") or []:
        if not entry.get("url") or not entry.get("name"):
            continue
        sources.append(
            DrupalFullCalendarSource(
                name=entry["name"],
                url=entry["url"],
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                default_categories=list(entry.get("default_categories") or []),
                days_ahead=int(entry.get("days_ahead", 120)),
            )
        )
    for entry in params.get("dostuff_sources") or []:
        if not entry.get("base_url") or not entry.get("name"):
            continue
        sources.append(
            DoStuffSource(
                name=entry["name"],
                base_url=entry["base_url"],
                category_path=entry.get("category_path", "live-music-events-philadelphia"),
                days_ahead=int(entry.get("days_ahead", 14)),
                max_pages_per_day=int(entry.get("max_pages_per_day", 4)),
                default_categories=list(entry.get("default_categories") or []),
            )
        )
    for entry in params.get("theatre_sources") or []:
        if not entry.get("name") or not entry.get("urls"):
            continue
        sources.append(
            TheatreSiteSource(
                name=entry["name"],
                urls=list(entry["urls"]),
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                default_categories=list(entry.get("default_categories") or []) or None,
                school_slug=entry.get("school_slug"),
            )
        )
    for entry in params.get("event_page_sources") or []:
        if not entry.get("name") or not entry.get("urls"):
            continue
        sources.append(
            EventPageSource(
                name=entry["name"],
                urls=list(entry["urls"]),
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                default_categories=list(entry.get("default_categories") or []) or None,
                town=entry.get("location"),
            )
        )
    for entry in params.get("placewise_sources") or []:
        if not entry.get("name") or not entry.get("url"):
            continue
        sources.append(
            PlacewiseSource(
                name=entry["name"],
                url=entry["url"],
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                default_categories=list(entry.get("default_categories") or []),
            )
        )
    for entry in params.get("patch_sources") or []:
        if not entry.get("name") or not entry.get("regions"):
            continue
        sources.append(
            PatchSource(
                name=entry["name"],
                regions=list(entry["regions"]),
                fetch_via=entry.get("fetch_via", "direct"),
                center=entry.get("center"),
                max_miles=entry.get("max_miles"),
                default_categories=list(entry.get("default_categories") or []),
            )
        )
    for entry in params.get("runsignup_sources") or []:
        if not entry.get("name") or not entry.get("zipcode"):
            continue
        sources.append(
            RunSignupSource(
                name=entry["name"],
                zipcode=str(entry["zipcode"]),
                radius=int(entry.get("radius", 15)),
                days_ahead=int(entry.get("days_ahead", 120)),
                states=list(entry.get("states") or []),
                exclude_patterns=list(entry.get("exclude_patterns") or []),
                default_categories=list(entry.get("default_categories") or []),
            )
        )
    for entry in params.get("ludus_sources") or []:
        if not entry.get("name") or not entry.get("url"):
            continue
        sources.append(
            LudusSource(
                name=entry["name"],
                url=entry["url"],
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                default_categories=list(entry.get("default_categories") or []) or None,
                school_labels=entry.get("school_labels"),
            )
        )
    for entry in params.get("revize_calendar_app_sources") or []:
        if not entry.get("name") or not entry.get("base_url"):
            continue
        sources.append(
            RevizeCalendarAppSource(
                name=entry["name"],
                base_url=entry["base_url"],
                calendar_ids=list(entry.get("calendar_ids") or [1]),
                months_ahead=int(entry.get("months_ahead", 3)),
                default_categories=list(entry.get("default_categories") or []),
                venue_name=entry.get("venue_name"),
                venue_address=entry.get("venue_address"),
                news_feed=bool(entry.get("news_feed")),
                location=entry.get("location"),
            )
        )
    for entry in params.get("thrillshare_sources") or []:
        if not entry.get("name") or not entry.get("org_id"):
            continue
        sources.append(
            ThrillshareSource(
                name=entry["name"],
                org_id=str(entry["org_id"]),
                site_url=entry.get("site_url"),
                days_ahead=int(entry.get("days_ahead", 90)),
                default_categories=list(entry.get("default_categories") or []),
                live_feed=bool(entry.get("live_feed")),
                location=entry.get("location"),
            )
        )
    return sources


async def _drop_excluded_stored(db: AsyncSession, source_name: str, patterns) -> int:
    """Deletes this source's upcoming stored events that its filter now
    excludes. A filter turned on for a feed that already ran would otherwise
    leave every meeting it had stored until the date passed."""
    rows = (
        await db.execute(
            select(Event.id, Event.title).where(Event.source == source_name, Event.start_time >= datetime.now(UTC))
        )
    ).all()
    ids = [row.id for row in rows if is_excluded((row.title or "").strip(), patterns)]
    if ids:
        await db.execute(delete(Event).where(Event.id.in_(ids)))
    return len(ids)


# A complete list that leaves out more than half of a source's stored upcoming
# events in its window is held back: a site that suddenly lists far less has
# more likely changed (a broken filter, a new id scheme) than cancelled half
# its calendar. A handful is always believed, so a small source can lose one.
_VANISHED_SHARE = 0.5
_VANISHED_ALWAYS = 3


async def _remove_vanished(
    db: AsyncSession, listed: dict[str, tuple[datetime, set[str]]], touched: set[str]
) -> tuple[dict[str, int], dict[str, str]]:
    """Deletes each listed source's upcoming events, up to its `listed_until`,
    that its complete list (`Source.listed_until`) no longer has. A row any
    source matched this run stays: another feed's copy of the same event is
    merged into the first one stored, under that one's source. Returns
    (removed per source, held per source with why)."""
    now = datetime.now(UTC)
    removed: dict[str, int] = {}
    held: dict[str, str] = {}
    for name, (until, ids) in listed.items():
        rows = (
            await db.execute(
                select(Event.id, Event.source_event_id).where(
                    Event.source == name, Event.start_time >= now, Event.start_time < until
                )
            )
        ).all()
        gone = [row.id for row in rows if row.source_event_id not in ids and row.id not in touched]
        if not gone:
            continue
        if len(gone) > max(_VANISHED_ALWAYS, len(rows) * _VANISHED_SHARE):
            held[name] = f"{len(gone)} of {len(rows)} upcoming events no longer listed; none removed"
            logger.warning("event_vanished_held", extra={"source": name, "gone": len(gone), "stored": len(rows)})
            continue
        await db.execute(delete(Event).where(Event.id.in_(gone)))
        removed[name] = len(gone)
    return removed, held


def _tagged_schools(source) -> set[str]:
    """The school slugs a source can put on its events (RawEvent.school_slug):
    a Ludus page's label map, a theatre site's one school."""
    slugs = set((getattr(source, "school_labels", None) or {}).values())
    if getattr(source, "school_slug", None):
        slugs.add(source.school_slug)
    return slugs


async def run_pipeline(db: AsyncSession, params: dict) -> dict:
    sources = _build_sources(params)
    if not sources:
        return {"sources": 0, "fetched": 0, "inserted": 0, "updated": 0, "skipped": 0}

    fetched = 0
    inserted = 0
    updated = 0
    skipped = 0
    per_source: dict[str, int] = {}
    # Dropped by an entry's skip_meetings / exclude_title_patterns.
    excluded: dict[str, int] = {}
    filters = filters_by_source(params)
    partial_failures: dict[str, list[str]] = {}
    school_tagged_raws: list[RawEvent] = []
    # Schools a source that failed, wholly or in part, could have tagged.
    # Their school rows don't record which source wrote them, so none of
    # them is pruned this run: a show missing from a failed fetch hasn't
    # vanished.
    unsettled_schools: set[str] = set()
    # Why each -1 source failed. It used to live only in the logs, so the run
    # summary in Scans said "failed" with no way to tell a one-off timeout
    # from a site that changed.
    source_errors: dict[str, str] = {}
    # Sources whose fetch returned their whole list (Source.listed_until), with
    # the ids on it: the window end and what's still listed in it.
    listed: dict[str, tuple[datetime, set[str]]] = {}
    # Every stored row a source matched this run, by id.
    touched: set[str] = set()
    names = [source.name for source in sources]

    for source_index, source in enumerate(sources):
        try:
            raws: list[RawEvent] = await source.fetch()
        except Exception as exc:  # noqa: BLE001
            logger.warning("event_source_failed", extra={"source": source.name, "error": str(exc)})
            per_source[source.name] = -1
            source_errors[source.name] = f"{type(exc).__name__}: {exc}"[:300]
            unsettled_schools |= _tagged_schools(source)
            continue
        patterns = filters.get(source.name)
        raws, dropped = apply_filters(raws, patterns)
        if patterns:
            dropped += await _drop_excluded_stored(db, source.name, patterns)
        if dropped:
            excluded[source.name] = dropped
        fetched += len(raws)
        per_source[source.name] = len(raws)
        if getattr(source, "partial_failures", None):
            partial_failures[source.name] = list(source.partial_failures)
            unsettled_schools |= _tagged_schools(source)
        school_tagged_raws.extend(raw for raw in raws if raw.school_slug)
        until = getattr(source, "listed_until", None)
        # Not when part of it failed, when it came back empty (more often a
        # site change than a calendar with nothing on it), or when two entries
        # share the name (each would read the other's events as vanished).
        if until is not None and raws and not getattr(source, "partial_failures", None) and names.count(source.name) == 1:
            listed[source.name] = (until, {raw.source_event_id for raw in raws})

        for raw in raws:
            try:
                normalized = normalize(raw)
            except Exception as exc:  # noqa: BLE001
                logger.warning("event_normalize_failed", extra={"source": source.name, "error": str(exc)})
                skipped += 1
                continue

            # Same-source upsert path: exact (source, source_event_id) match.
            existing = (
                await db.execute(
                    select(Event).where(
                        Event.source == normalized["source"],
                        Event.source_event_id == normalized["source_event_id"],
                    )
                )
            ).scalar_one_or_none()

            if existing is not None:
                if normalized["latitude"] is None and (existing.venue_address, existing.venue_name) == (normalized["venue_address"], normalized["venue_name"]):
                    # The feed gives no coordinates and the venue hasn't
                    # changed: keep the position locate.py worked out, which
                    # this would otherwise blank on every refresh.
                    normalized = {**normalized, "latitude": existing.latitude, "longitude": existing.longitude}
                for k, v in normalized.items():
                    setattr(existing, k, v)
                touched.add(existing.id)
                updated += 1
                continue

            # Cross-source dedupe: fuzzy match.
            dup = await find_duplicate(db, normalized)
            if dup is not None:
                merge_into(dup, normalized)
                touched.add(dup.id)
                updated += 1
                continue

            db.add(Event(**normalized))
            inserted += 1

        # Commit per source so a later source's failure doesn't lose earlier work.
        await db.commit()
        # Checkpoint too - if the process dies before the next source (or
        # ever finishes), the reaper's generic "process exited mid-run"
        # message otherwise carries no indication of how far it got. See
        # scheduler/progress.py.
        await progress.checkpoint(
            {
                "sources_done": source_index + 1,
                "sources_total": len(sources),
                "fetched": fetched,
                "inserted": inserted,
                "updated": updated,
                "skipped": skipped,
                "per_source": per_source,
            }
        )

    # After every source, so a row another feed matched later in the run stays.
    vanished, vanished_held = await _remove_vanished(db, listed, touched)
    await db.commit()

    summary = {
        "sources": len(sources),
        "fetched": fetched,
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "per_source": per_source,
    }
    if excluded:
        summary["excluded"] = excluded
    if vanished:
        summary["vanished"] = vanished
    if vanished_held:
        summary["vanished_held"] = vanished_held
    if partial_failures:
        summary["partial_failures"] = partial_failures
    if source_errors:
        summary["errors"] = source_errors

    if school_tagged_raws:
        # Grouped across the whole run (not per-source), so one source's
        # shows aren't pruned as "vanished" from another's list.
        school_sync = await sync_school_content(db, group_by_school(school_tagged_raws), keep=unsettled_schools)
        await db.commit()
        summary["school_content"] = school_sync

    try:
        summary["locations"] = await locate_events(db)
    except Exception as exc:  # noqa: BLE001 - positions are a refinement; the events are already saved
        await db.rollback()
        logger.warning("local_events_locate_failed", extra={"error": str(exc)})
        summary["locations"] = {"error": f"{type(exc).__name__}: {exc}"[:300]}

    # Each mapping goes to the log as one JSON string. Loki makes every key of
    # a nested dict its own structured-metadata field and refuses a line with
    # more than 128: at ~100 sources, per_source and excluded alone passed
    # that, and this line was dropped on every run.
    logger.info("events_pipeline_complete", extra={k: json.dumps(v) if isinstance(v, dict) else v for k, v in summary.items()})
    return summary
