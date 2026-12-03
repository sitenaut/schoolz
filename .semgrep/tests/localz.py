from sqlalchemy import update

from models import ResourceService
from resources import ownership


async def adapter_writes(db, row, org, fields, values, county, now):
    # ok: localz-listing-field-set-directly
    await ownership.apply_source_fields(db, row, fields, "nj211")
    # ok: localz-listing-field-set-directly
    row.last_seen_at = now
    # ok: localz-listing-field-set-directly
    row.listed_in_counties = [*(row.listed_in_counties or []), county]
    # ruleid: localz-listing-field-set-directly
    row.phone = fields["phone"]
    # ruleid: localz-listing-field-set-directly
    row.address = row.city = None
    # ruleid: localz-listing-field-set-directly
    row.last_assured_on = now.date()
    for attr, value in fields.items():
        # ruleid: localz-listing-field-set-directly
        setattr(row, attr, value)
    for attr in fields:
        # ruleid: localz-listing-field-set-directly
        setattr(row, attr, fields[attr])
    for attr in ("alternate_name", "description", "url"):
        if values.get(attr):
            # ok: localz-listing-field-set-directly
            setattr(org, attr, values[attr])


def status_writes(row):
    if row.status not in ("active", ownership.HIDDEN):
        # ok: localz-refresh-revives-hidden-listing
        row.status = "active"
    if row.status != ownership.HIDDEN:  # a reviewer took it down
        # ok: localz-refresh-revives-hidden-listing
        row.status = "active"
    # ruleid: localz-refresh-revives-hidden-listing
    row.status = "active"
    if row.missed_crawls > 2:
        # ruleid: localz-refresh-revives-hidden-listing
        row.status = "inactive"
    if row.status == "hidden":
        # ruleid: localz-refresh-revives-hidden-listing
        row.status = "active"
    if row.status != "active":
        # ruleid: localz-refresh-revives-hidden-listing
        row.status = "active"


def status_after_skip(rows):
    for row in rows:
        if row.status == ownership.HIDDEN:
            continue
        # ok: localz-refresh-revives-hidden-listing
        row.status = "active"


def bulk_status(source):
    # ok: localz-refresh-revives-hidden-listing
    update(ResourceService).where(ResourceService.source == source, ResourceService.status == "active").values(status="inactive")
    # ok: localz-refresh-revives-hidden-listing
    update(ResourceService).where(ResourceService.source == source).values(missed_crawls=0)
    # ruleid: localz-refresh-revives-hidden-listing
    update(ResourceService).where(ResourceService.source == source).values(status="inactive")
    # ruleid: localz-refresh-revives-hidden-listing
    update(ResourceService).where(ResourceService.status != "active").values(status="inactive")
    # ok: localz-refresh-revives-hidden-listing
    update(ResourceService).where(ResourceService.status != ownership.HIDDEN).values(status="active")


# ok: localz-nj211-delay-floor
MIN_DELAY_SECONDS = 10.0
# ruleid: localz-nj211-delay-floor
MIN_DELAY_SECONDS = 5


def build(mcp, logger, span):
    @mcp.tool()
    async def search_resources(query: str | None = None, category: str | None = None, county: str | None = None):
        phrase = (query or "").strip().lower()[:100]
        words = phrase.split()
        # ok: localz-search-text-logged
        logger.info("resources_search", extra={"category": category, "county": county, "words": len(words)})
        # ruleid: localz-search-text-logged
        logger.info("resources_search", extra={"query": phrase})
        # ruleid: localz-search-text-logged
        print(words)
        # ruleid: localz-search-text-logged
        span.set_attribute("search.terms", " ".join(words))
        return phrase


async def search_route(body, db, logger):
    query = (body.query or "").strip()
    # ok: localz-search-text-logged
    logger.info("resource_search", extra={"category": body.category, "has_query": bool(body.query)})
    # ruleid: localz-search-text-logged
    logger.warning("slow_search", extra={"query": query})
    # ruleid: localz-search-text-logged
    logger.info("search %s", body.query)
    return query


async def search_counts(body, db, logger):
    filters = [body.query]
    rows = (await db.execute(filters)).scalars().all()
    # ok: localz-search-text-logged
    logger.info("resource_search", extra={"found": len(rows), "returned": rows[:3]})
    # ruleid: localz-search-text-logged
    logger.info("resource_search", extra={"query": body.query[:20]})
