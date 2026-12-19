"""Machine translation of school-authored content (SchoolContentItem).

Same rule as extraction: translate once, share with everyone. A request in
a language serves whatever translations are stored and queues the missing
ones; a background worker translates those after the response has gone out
and stores them in `content_translations`, where every later visitor reads
them. English never comes here.

Requests never wait on the model. They used to, and a page with new items
took 4-21s while Haiku ran (75 slow school pages a day, calendars at 11-21s),
holding a pooled connection and the API's one CPU for every other visitor.
The visitor who finds an item untranslated now sees it in English.

Nothing in this module raises into a request. A missing API key, a model
error, a timeout, a malformed reply or an item the model skipped all mean
the same thing: that item is served in English, and the next request queues
it again. The English text is always kept and returned alongside
(`title_original`), so a translated row can show what the school wrote.

Deterministic titles (the "Day 3" rotation markers) never reach the model -
services/i18n_strings.py handles them.
"""

import asyncio
import hashlib
import json
import logging
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

from anthropic import AsyncAnthropic
from anthropic.types import ToolParam
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

import database
import observability
from models import ContentTranslation, School, SchoolContentItem
from services import haiku, i18n_strings

logger = logging.getLogger(__name__)

MODEL = haiku.MODEL
# Small enough that a chunk finishes well inside _TIMEOUT_S. At 40 items a
# zh/ko/hi chunk regularly ran past it, and a timed-out call is still billed
# but never metered (record_llm_call needs the response) - then the next page
# load sent the same chunk and timed out again. That was about half the bill.
CHUNK_SIZE = 10
# ...and small enough that the reply fits in max_tokens. Ten items with long
# descriptions ran past 8,192 output tokens (about 1 call in 7, Dec 2026),
# above all in Hindi, Korean and Chinese, which take several tokens for what
# English says in one. A chunk is cut when its estimated reply passes this.
_MAX_TOKENS = 8192
_CHUNK_TOKEN_BUDGET = 4000
# Output tokens per English token (about 4 characters), by language: rough
# and on the high side, since an overestimate only makes one more small call.
_TOKENS_PER_ENGLISH_TOKEN = {"es": 1.5, "zh": 2.5, "ko": 3.0, "hi": 4.5}
# The JSON around each item in the reply (n, keys, quotes).
_TOKENS_PER_ITEM = 25
# At most this many chunk calls in flight per translate_items(), so a backfill
# (limit=None, hundreds of items) doesn't fire them all at once.
_CONCURRENCY = 4
# One request never queues more than this many missing items (a cold
# /calendar can hold hundreds), the same cap as when requests translated
# them in place, so the bill doesn't change. The rest are queued by the next
# request - or translated by translate_school_content() in one go.
MAX_ITEMS_PER_REQUEST = 80
# Items waiting for the worker, all languages together. Past this a request
# queues nothing, and a later request queues its items again.
_MAX_PENDING = 2000
_TIMEOUT_S = 40.0
# After a failed call, stop calling for a while so an API outage doesn't add
# a doomed round trip to every page load.
_COOLDOWN_S = 60.0

# Items that ended more than this long ago are not translated: nobody reads a
# past event in another language, and a district feed can hold years of
# history (one carries events back to 2017) that would be paid for in every
# language. They are served in English if one is ever asked for.
_MAX_AGE = timedelta(days=45)

LANGUAGE_NAMES = {
    "es": "US Spanish",
    "zh": "Simplified Chinese (as written in mainland China)",
    "ko": "Korean",
    "hi": "Hindi (Devanagari script)",
}

# The formal register in each language.
_REGISTER = {
    "es": 'Address families formally: "usted", never "tú" or "vosotros" (e.g. "Únase", not "Únete").',
    "zh": 'Address families respectfully with "您", never "你". Use Simplified characters and full-width Chinese punctuation.',
    "ko": 'Use the polite formal register of a school notice (합니다/하세요체, 존댓말), never 반말. Write grade numbers like "5th" as "5학년".',
    "hi": 'Address families respectfully with "आप", never "तुम" or "तू". Write in Devanagari; keep Western digits. Write grade numbers like "5th" as "5वीं कक्षा".',
}

_SYSTEM = """You translate short school-community notices from English into {language} for parents of school-age children.

Rules:
- Natural, warm, plain {language}, the way a school in the US would write to families. Same meaning and level of formality as the English. {register} Do not add, explain or omit anything.
- Do NOT translate proper nouns or names: people, schools, districts, programs, clubs, teams, businesses, product/app names, room names.
- Leave unchanged: room numbers, URLs, email addresses, phone numbers, dates and times (write "9:00 AM" as is), dollar amounts, grade numbers like "5th" (in Chinese write "5年级"), and codes such as "Day 3".
- Keep the line breaks, bullets and punctuation structure of the description.
- Translate every item you are given, keyed by its `n`. A description that is absent stays absent."""

_TOOL = {
    "name": "record_translations",
    # Haiku 5.5 translated only the titles until the tool said a description
    # is required whenever the input has one (102 of 112 dropped, then 2).
    "description": "Record the translation of every input item: its title, and its description whenever the input item has one.",
    "input_schema": {
        "type": "object",
        # `items` first: a long reply that hits max_tokens keeps every item
        # written so far (see CLAUDE.md, "items is declared FIRST").
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "n": {"type": "integer", "description": "The item's number from the input."},
                        "title": {"type": "string"},
                        "description": {
                            "type": "string",
                            "description": "The translated description, in full. Required whenever the input item has a description; omit it only when the input has none.",
                        },
                    },
                    "required": ["n", "title"],
                },
            }
        },
        "required": ["items"],
    },
}


@dataclass(frozen=True)
class Localized:
    title: str
    description: str | None
    translated: bool  # machine-translated (False for English or a deterministic rendering)


@dataclass(frozen=True)
class _Queued:
    """What the worker needs of an item, copied out of the request's session:
    that session's objects aren't usable once the request has ended."""

    id: str
    title: str
    description: str | None
    start_date: datetime | None
    end_date: datetime | None


# What translating needs of an item: the row itself in a request, or the
# worker's copy of it (_Queued) after the request has ended.
_Item = SchoolContentItem | _Queued


_INFLIGHT: dict[tuple[str, str], "asyncio.Future[None]"] = {}
_cooldown_until = 0.0
# lang -> {item_id: _Queued}, waiting for the worker.
_PENDING: dict[str, dict[str, _Queued]] = {}
_worker: "asyncio.Task[None] | None" = None


def source_hash(title: str, description: str | None) -> str:
    return hashlib.sha256(f"{title}\n{description or ''}".encode()).hexdigest()


def _complete(row: ContentTranslation | None, item: _Item) -> bool:
    """A stored translation of the item's current English, with everything the
    English has. The model sometimes returns an item without its description
    (the tool's "required" isn't enforced); stored as done, every visitor in
    that language saw the title alone until the school edited the text. Now
    that item stays English and is translated again."""
    return (
        row is not None
        and row.source_hash == source_hash(item.title, item.description)
        and (row.description is not None or not item.description)
    )


def _too_old(item: _Item) -> bool:
    when = item.end_date or item.start_date
    if when is None:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when < datetime.now(UTC) - _MAX_AGE


def _needs_model(item: _Item, lang: str) -> bool:
    if i18n_strings.rotation_title(item.title, lang) is not None:
        return False
    if _too_old(item):
        return False
    if _reply_tokens(item.title, item.description, lang) > _MAX_TOKENS - _TOKENS_PER_ITEM * 4:
        # Too long to come back whole in one reply: it would be cut off and
        # dropped on every try, and billed each time. Served in English.
        return False
    return any(c.isalpha() for c in item.title)


async def _call_model(payload: list[dict], lang: str, guidance: str = "") -> dict[int, tuple[str, str | None]]:
    """One Haiku call. {n: (title, description)} for whatever came back."""
    key = os.getenv("ANTHROPIC_API_KEY", "")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured")
    # No SDK retry: a retried timeout is a second billed call for the same
    # chunk, and the next request (or backfill pass) retries anyway.
    client = AsyncAnthropic(api_key=key, timeout=_TIMEOUT_S, max_retries=0)
    started = time.perf_counter()
    response = await client.messages.create(
        model=MODEL,
        max_tokens=_MAX_TOKENS,
        **haiku.CALL_KWARGS,
        system=_SYSTEM.format(language=LANGUAGE_NAMES[lang], register=_REGISTER[lang]) + (f"\n- {guidance}" if guidance else ""),
        tools=[cast(ToolParam, _TOOL)],
        tool_choice={"type": "tool", "name": "record_translations"},
        messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
    )
    observability.record_llm_call("content_translation", MODEL, response, time.perf_counter() - started)
    tool_use = next((b for b in response.content if b.type == "tool_use"), None)
    rows = list((tool_use.input.get("items") if tool_use else None) or [])
    if response.stop_reason == "max_tokens":
        # The reply stopped mid-item: the last one written may end mid-
        # sentence, and stored it would read as complete and never be asked
        # for again. Drop it; it stays English and is queued next time.
        logger.warning("content_translation_truncated", extra={"lang": lang, "items": len(payload), "kept": max(len(rows) - 1, 0)})
        rows = rows[:-1]
    out: dict[int, tuple[str, str | None]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        n, title = row.get("n"), (row.get("title") or "").strip()
        if isinstance(n, int) and title:
            description = (row.get("description") or "").strip() or None
            out[n] = (title, description)
    return out


def _reply_tokens(title: str, description: str | None, lang: str) -> int:
    """A rough upper estimate of one item's share of the reply."""
    english_tokens = (len(title) + len(description or "")) / 4
    return int(english_tokens * _TOKENS_PER_ENGLISH_TOKEN.get(lang, 4.5)) + _TOKENS_PER_ITEM


def chunked(rows: list[tuple[str, str, str | None]], lang: str) -> list[list[tuple[str, str, str | None]]]:
    """[(item_id, title, description)] in order, cut into calls of at most
    CHUNK_SIZE items whose estimated reply stays within _CHUNK_TOKEN_BUDGET.
    An item too long for the budget on its own still gets a call of its own."""
    chunks: list[list[tuple[str, str, str | None]]] = []
    current: list[tuple[str, str, str | None]] = []
    used = 0
    for row in rows:
        cost = _reply_tokens(row[1], row[2], lang)
        if current and (len(current) >= CHUNK_SIZE or used + cost > _CHUNK_TOKEN_BUDGET):
            chunks.append(current)
            current, used = [], 0
        current.append(row)
        used += cost
    if current:
        chunks.append(current)
    return chunks


async def _translate_chunk(chunk: list[tuple[str, str, str | None]], lang: str) -> dict[str, tuple[str, str | None]]:
    """chunk: [(item_id, title, description)] -> {item_id: (title, description)}."""
    payload = []
    for n, (_, title, description) in enumerate(chunk):
        row: dict = {"n": n, "title": title}
        if description:
            row["description"] = description
        payload.append(row)
    got = await _call_model(payload, lang)
    out = {}
    for n, (item_id, _, description) in enumerate(chunk):
        if n not in got:
            continue
        title, translated_description = got[n]
        if description and not translated_description:
            continue  # half a translation: left English, asked for again (_complete)
        # An item with no English description never gains one.
        out[item_id] = (title, translated_description if description else None)
    return out


async def _stored(db: AsyncSession, ids: list[str], lang: str) -> dict[str, ContentTranslation]:
    if not ids:
        return {}
    rows = (await db.execute(select(ContentTranslation).where(ContentTranslation.lang == lang, ContentTranslation.item_id.in_(ids)).execution_options(populate_existing=True))).scalars().all()
    return {r.item_id: r for r in rows}


async def _save(db: AsyncSession, rows: list[dict]) -> None:
    stmt = pg_insert(ContentTranslation).values(rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_content_translations_item_lang",
        set_={c: stmt.excluded[c] for c in ("title", "description", "source_hash", "model", "created_at")},
    )
    await db.execute(stmt)
    await db.commit()


async def _reuse_by_hash(db: AsyncSession, todo: Sequence[_Item], lang: str) -> set[str]:
    """Stores a copy of an existing translation for every todo item whose exact
    English text (title + description) was already translated for another
    item. Returns the ids it filled."""
    hashes = {i.id: source_hash(i.title, i.description) for i in todo}
    rows = (
        await db.execute(
            select(ContentTranslation.source_hash, ContentTranslation.title, ContentTranslation.description, ContentTranslation.model)
            .where(ContentTranslation.lang == lang, ContentTranslation.source_hash.in_(set(hashes.values())))
        )
    ).all()
    # A copy without the description it should have is no translation (_complete).
    described = {hashes[i.id] for i in todo if i.description}
    by_hash = {r.source_hash: r for r in rows if r.description is not None or r.source_hash not in described}
    if not by_hash:
        return set()
    now = datetime.now(UTC)
    new_rows = [
        {"item_id": item_id, "lang": lang, "title": by_hash[h].title, "description": by_hash[h].description, "source_hash": h, "model": by_hash[h].model, "created_at": now}
        for item_id, h in hashes.items()
        if h in by_hash
    ]
    if not new_rows:
        return set()
    await _save(db, new_rows)
    return {r["item_id"] for r in new_rows}


async def translate_items(db: AsyncSession, items: Sequence[_Item], lang: str, limit: int | None = MAX_ITEMS_PER_REQUEST) -> int:
    """Makes sure every item that needs one has a fresh stored translation,
    calling the model for the missing/stale ones. Returns how many it newly
    stored. Never raises. `limit=None` translates everything (backfill)."""
    global _cooldown_until
    if lang not in LANGUAGE_NAMES:
        return 0
    try:
        wanted = [i for i in items if _needs_model(i, lang)]
        stored = await _stored(db, [i.id for i in wanted], lang)
        todo = [i for i in wanted if not _complete(stored.get(i.id), i)]
        if not todo or time.monotonic() < _cooldown_until:
            return 0

        # The same notice is often several items (a district event repeated in
        # every school's feed, a recurring item re-created): reuse a
        # translation already made for identical text instead of paying again.
        reused = await _reuse_by_hash(db, todo, lang)
        stale = sum(1 for i in todo if i.id in stored and i.id not in reused)
        observability.record_translation_items(lang, missing=len(todo) - len(reused) - stale, stale=stale, reused=len(reused))
        todo = [i for i in todo if i.id not in reused]
        if not todo:
            return len(reused)

        # Another request is already translating some of these: wait for it
        # rather than paying for the same call twice.
        mine = [i for i in todo if (i.id, lang) not in _INFLIGHT]
        theirs = [_INFLIGHT[(i.id, lang)] for i in todo if (i.id, lang) in _INFLIGHT]
        if limit is not None:
            mine = mine[:limit]
        loop = asyncio.get_running_loop()
        futures = {i.id: loop.create_future() for i in mine}
        for item_id, fut in futures.items():
            _INFLIGHT[(item_id, lang)] = fut

        saved = 0
        try:
            chunks = chunked([(i.id, i.title, i.description) for i in mine], lang)
            hashes = {i.id: source_hash(i.title, i.description) for i in mine}
            sem = asyncio.Semaphore(_CONCURRENCY)

            async def bounded(chunk):
                async with sem:
                    return await _translate_chunk(chunk, lang)

            # Hand the pooled connection back for the seconds the model takes;
            # the pool is six connections for the whole API.
            await db.commit()
            results = await asyncio.gather(*[bounded(c) for c in chunks], return_exceptions=True)
            rows = []
            for chunk, result in zip(chunks, results, strict=True):
                if isinstance(result, BaseException):
                    _cooldown_until = time.monotonic() + _COOLDOWN_S
                    logger.warning("content_translation_failed", extra={"lang": lang, "items": len(chunk), "error": str(result)})
                    continue
                for item_id, (title, description) in result.items():
                    rows.append(
                        {
                            "item_id": item_id,
                            "lang": lang,
                            "title": title[:600],
                            "description": description,
                            "source_hash": hashes[item_id],
                            "model": MODEL,
                            "created_at": datetime.now(UTC),
                        }
                    )
            if rows:
                await _save(db, rows)
                saved = len(rows)
        finally:
            for item_id, fut in futures.items():
                _INFLIGHT.pop((item_id, lang), None)
                if not fut.done():
                    fut.set_result(None)
        if theirs:
            await asyncio.wait(theirs, timeout=_TIMEOUT_S)
        return saved + len(reused)
    except Exception as exc:  # never into the request path
        logger.warning("content_translation_error", extra={"lang": lang, "error": str(exc)})
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001 - the request goes on either way
            logger.warning("content_translation_rollback_failed", exc_info=True)
        return 0


def _queue(items: list[SchoolContentItem], lang: str) -> None:
    """Queues up to MAX_ITEMS_PER_REQUEST of `items` for the worker and makes
    sure it's running. Never waits."""
    pending = _PENDING.setdefault(lang, {})
    room = _MAX_PENDING - sum(len(p) for p in _PENDING.values())
    for i in items[:MAX_ITEMS_PER_REQUEST]:
        if room <= 0:
            break
        if i.id not in pending and (i.id, lang) not in _INFLIGHT:
            pending[i.id] = _Queued(i.id, i.title, i.description, i.start_date, i.end_date)
            room -= 1
    if not pending:
        del _PENDING[lang]
        return
    _start_worker()


def _start_worker() -> None:
    global _worker
    if _worker is None or _worker.done():
        _worker = asyncio.get_running_loop().create_task(drain())


async def drain() -> None:
    """Translates everything queued, up to MAX_ITEMS_PER_REQUEST items of one
    language per pass, taking languages in turn, until nothing is left. The
    worker task runs this; tests call it directly. During a cooldown a pass
    translates nothing, so the queue empties and later requests refill it."""
    while _PENDING:
        lang = next(iter(_PENDING))
        pending = _PENDING.pop(lang)
        keys = list(pending)
        batch = [pending[k] for k in keys[:MAX_ITEMS_PER_REQUEST]]
        rest = {k: pending[k] for k in keys[MAX_ITEMS_PER_REQUEST:]}
        if rest:
            # Behind any other language, so one doesn't starve the rest.
            _PENDING.setdefault(lang, {}).update(rest)
        try:
            async with database.SessionLocal() as db:
                await translate_items(db, batch, lang, limit=None)
        except Exception as exc:
            logger.warning("content_translation_error", extra={"lang": lang, "error": str(exc)})


async def translate_texts(texts: list[tuple[str, str | None]], lang: str, guidance: str = "") -> dict[int, tuple[str, str | None]]:
    """Translates short (title, description) pairs that aren't school content
    items - a seasonal guide's title and note. {index: (title, description)}
    for whatever came back; the caller stores it. `guidance` is added to the
    rules (what these texts are). Never raises: an error or the cooldown
    returns {} and the caller serves English."""
    global _cooldown_until
    if lang not in LANGUAGE_NAMES or not texts or time.monotonic() < _cooldown_until:
        return {}
    try:
        got = await _call_model([{"n": n, "title": t, **({"description": d} if d else {})} for n, (t, d) in enumerate(texts)], lang, guidance)
    except Exception as exc:
        _cooldown_until = time.monotonic() + _COOLDOWN_S
        logger.warning("content_translation_failed", extra={"lang": lang, "items": len(texts), "error": str(exc)})
        return {}
    # A text with no English description never gains one, and one that lost
    # its description isn't returned (the caller serves English).
    return {
        n: (title, d if texts[n][1] else None)
        for n, (title, d) in got.items()
        if 0 <= n < len(texts) and (d or not texts[n][1])
    }


async def apply_translations(db: AsyncSession, items: list[SchoolContentItem], lang: str, translate_missing: bool = True) -> dict[str, Localized]:
    """{item_id: Localized} for every item, in `lang` where a fresh
    translation is stored and in the original English otherwise. Items with
    none are queued for the background worker unless `translate_missing` is
    False."""
    if lang not in LANGUAGE_NAMES:
        return {i.id: Localized(i.title, i.description, False) for i in items}
    try:
        stored = await _stored(db, [i.id for i in items if _needs_model(i, lang)], lang)
    except Exception as exc:
        logger.warning("content_translation_read_failed", extra={"lang": lang, "error": str(exc)})
        stored = {}
    out: dict[str, Localized] = {}
    missing: list[SchoolContentItem] = []
    for i in items:
        fixed = i18n_strings.rotation_title(i.title, lang)
        row = stored.get(i.id)
        if fixed is not None:
            out[i.id] = Localized(fixed, i.description, False)
        elif row is not None and _complete(row, i):
            out[i.id] = Localized(row.title, row.description, True)
        else:
            out[i.id] = Localized(i.title, i.description, False)
            if _needs_model(i, lang):
                missing.append(i)
    if translate_missing and missing:
        _queue(missing, lang)
    return out


def localize_out(out, item: SchoolContentItem, loc: Localized):
    """A SchoolContentItemOut in the item's translated text. The English is
    kept in title_original/description_original only when it was machine
    translated, so a caller can offer "show original"."""
    if not loc.translated and loc.title == item.title:
        return out
    update = {"title": loc.title, "description": loc.description}
    if loc.translated:
        update.update(translated=True, title_original=item.title, description_original=item.description)
    return out.model_copy(update=update)


async def localize_outs(db: AsyncSession, items: list[SchoolContentItem], outs: list, lang: str) -> list:
    """`outs[k]` is the SchoolContentItemOut of `items[k]`."""
    if lang not in LANGUAGE_NAMES or not items:
        return outs
    translations = await apply_translations(db, items, lang)
    return [localize_out(o, i, translations[i.id]) for i, o in zip(items, outs, strict=False)]


async def translate_school_content(db: AsyncSession, school_id: str, lang: str) -> int:
    """Backfill: translate every current item a school's pages show (its own
    plus its district's), in as many calls as it takes. For a script or a
    one-off shell; returns how many translations were stored."""
    school = (await db.execute(select(School).where(School.id == school_id))).scalar_one_or_none()
    if not school:
        return 0
    scope = SchoolContentItem.school_id == school_id
    if school.district_id:
        scope = or_(scope, SchoolContentItem.district_id == school.district_id)
    items = (await db.execute(select(SchoolContentItem).where(scope, SchoolContentItem.is_current.is_(True)).order_by(SchoolContentItem.start_date))).scalars().all()
    return await translate_items(db, list(items), lang, limit=None)
