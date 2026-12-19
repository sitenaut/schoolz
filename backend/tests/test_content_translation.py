import asyncio
import os
import uuid

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("AUTH_MODE", "local")

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import database
from main import app
from models import ContentTranslation, District, School, SchoolContentItem
from services import content_translation as ct
from services import i18n_strings, weather
from services.school_today import LOCAL_TZ, build_today

ES = {"X-Schoolz-Lang": "es"}
FUTURE = datetime.now(UTC) + timedelta(days=3)


def _a_wednesday_ahead() -> date:
    """Next week's Wednesday. Translation skips items that ended over 45 days
    ago by the real clock (content_translation._MAX_AGE), so these tests'
    fixed October dates stopped being translated on 2026-11-29."""
    today = datetime.now(LOCAL_TZ).date()
    return today + timedelta(days=7 + (2 - today.weekday()) % 7)
# conftest stops the worker starting under pytest; one test starts it for real.
_REAL_START_WORKER = ct._start_worker


@pytest.fixture(autouse=True)
def _reset_translation_state():
    ct._cooldown_until = 0.0
    ct._INFLIGHT.clear()
    yield
    ct._cooldown_until = 0.0
    ct._INFLIGHT.clear()


def _fake_model(calls: list):
    async def fake(payload, lang):
        calls.append([row["title"] for row in payload])
        return {row["n"]: ("ES: " + row["title"], ("ES: " + row["description"]) if row.get("description") else None) for row in payload}

    return fake


async def _school_with_item(title="Picture Day", description="Bring the form.", **item_kw):
    run = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        school = School(name=f"Trans School {run}", slug=f"trans-{run}", school_type="elementary")
        db.add(school)
        await db.flush()
        item = SchoolContentItem(
            scope="school", school_id=school.id, category="event", title=title, description=description,
            start_date=FUTURE, is_all_day=True, is_current=True, **item_kw,
        )
        db.add(item)
        await db.commit()
        return school.slug, school.id, item.id


async def _content(client, slug, headers=None):
    res = await client.get(f"/schools/{slug}/content", headers=headers or {})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.anyio
async def test_english_is_untouched_and_never_calls_the_model(monkeypatch):
    async def boom(payload, lang):
        raise AssertionError("English must not reach the model")

    monkeypatch.setattr(ct, "_call_model", boom)
    slug, _, _ = await _school_with_item()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        [row] = await _content(client, slug)
        assert (row["title"], row["translated"], row["title_original"]) == ("Picture Day", False, None)
        [row] = await _content(client, slug, {"X-Schoolz-Lang": "en"})
        assert row["title"] == "Picture Day"


@pytest.mark.anyio
async def test_spanish_translates_once_stores_it_and_serves_it_to_the_next_visitor(monkeypatch):
    calls: list = []
    monkeypatch.setattr(ct, "_call_model", _fake_model(calls))
    slug, _, item_id = await _school_with_item()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        [row] = await _content(client, slug, ES)
        assert (row["title"], row["translated"]) == ("Picture Day", False)  # never waits on the model
        assert calls == []
        await ct.drain()

        [row] = await _content(client, slug, ES)
        assert row["title"] == "ES: Picture Day"
        assert row["description"] == "ES: Bring the form."
        assert row["translated"] is True
        assert (row["title_original"], row["description_original"]) == ("Picture Day", "Bring the form.")
        assert row["category"] == "event" and row["start_date"]  # dates/categories untouched

        [row] = await _content(client, slug, ES)
        assert row["title"] == "ES: Picture Day"
        assert len(calls) == 1  # second visitor read the stored row

        # English is still English on the same item.
        [row] = await _content(client, slug)
        assert row["title"] == "Picture Day" and row["translated"] is False

    async with database.SessionLocal() as db:
        [stored] = (await db.execute(select(ContentTranslation).where(ContentTranslation.item_id == item_id))).scalars().all()
        assert (stored.lang, stored.title, stored.source_hash) == ("es", "ES: Picture Day", ct.source_hash("Picture Day", "Bring the form."))


@pytest.mark.anyio
async def test_stored_translation_is_served_without_a_model_call(monkeypatch):
    async def boom(payload, lang):
        raise AssertionError("fresh stored translation must not be re-made")

    monkeypatch.setattr(ct, "_call_model", boom)
    slug, _, item_id = await _school_with_item()
    async with database.SessionLocal() as db:
        db.add(ContentTranslation(item_id=item_id, lang="es", title="Día de fotos", description="Traiga el formulario.", source_hash=ct.source_hash("Picture Day", "Bring the form."), model="test"))
        await db.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        [row] = await _content(client, slug, ES)
        assert (row["title"], row["description"], row["translated"]) == ("Día de fotos", "Traiga el formulario.", True)


@pytest.mark.anyio
async def test_edited_item_has_a_stale_hash_and_is_retranslated(monkeypatch):
    calls: list = []
    monkeypatch.setattr(ct, "_call_model", _fake_model(calls))
    slug, _, item_id = await _school_with_item()
    async with database.SessionLocal() as db:
        db.add(ContentTranslation(item_id=item_id, lang="es", title="Día de fotos", description="Traiga el formulario.", source_hash=ct.source_hash("Picture Day", "OLD description"), model="test"))
        await db.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        [row] = await _content(client, slug, ES)
        assert (row["title"], row["translated"]) == ("Picture Day", False)  # the stale text is never shown
        await ct.drain()
        [row] = await _content(client, slug, ES)
        assert row["title"] == "ES: Picture Day"
        assert calls == [["Picture Day"]]
    async with database.SessionLocal() as db:
        [stored] = (await db.execute(select(ContentTranslation).where(ContentTranslation.item_id == item_id))).scalars().all()
        assert stored.source_hash == ct.source_hash("Picture Day", "Bring the form.")  # updated in place, still one row


@pytest.mark.anyio
async def test_model_failure_serves_english_and_backs_off(monkeypatch):
    attempts = []

    async def failing(payload, lang):
        attempts.append(1)
        raise RuntimeError("anthropic is down")

    monkeypatch.setattr(ct, "_call_model", failing)
    slug, _, _ = await _school_with_item()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        [row] = await _content(client, slug, ES)
        await ct.drain()
        [row] = await _content(client, slug, ES)
        assert (row["title"], row["description"], row["translated"], row["title_original"]) == ("Picture Day", "Bring the form.", False, None)
        await ct.drain()
        assert len(attempts) == 1  # cooldown: an outage isn't retried on every page load


@pytest.mark.anyio
async def test_backfill_sends_small_chunks_a_few_at_a_time(monkeypatch):
    # 40-item chunks ran past the timeout and were billed without being kept.
    sizes, in_flight, peak = [], [0], [0]

    async def fake(payload, lang):
        sizes.append(len(payload))
        in_flight[0] += 1
        peak[0] = max(peak[0], in_flight[0])
        await asyncio.sleep(0.01)
        in_flight[0] -= 1
        return {row["n"]: ("ES: " + row["title"], None) for row in payload}

    monkeypatch.setattr(ct, "_call_model", fake)
    run = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        school = School(name=f"Chunks {run}", slug=f"chunks-{run}", school_type="elementary")
        db.add(school)
        await db.flush()
        for n in range(57):
            db.add(SchoolContentItem(scope="school", school_id=school.id, category="event", title=f"Event {n}", start_date=FUTURE + timedelta(hours=n), is_all_day=False, is_current=True))
        await db.commit()
        assert await ct.translate_school_content(db, school.id, "es") == 57
    assert max(sizes) <= ct.CHUNK_SIZE and sum(sizes) == 57
    assert peak[0] <= ct._CONCURRENCY


@pytest.mark.anyio
async def test_missing_api_key_degrades_to_english(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    slug, _, _ = await _school_with_item()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await _content(client, slug, ES)
        await ct.drain()
        [row] = await _content(client, slug, ES)
        assert (row["title"], row["translated"]) == ("Picture Day", False)


@pytest.mark.anyio
async def test_model_that_skips_an_item_leaves_only_that_one_in_english(monkeypatch):
    async def partial(payload, lang):
        return {row["n"]: ("ES: " + row["title"], None) for row in payload if row["title"] != "Skipped"}

    monkeypatch.setattr(ct, "_call_model", partial)
    run = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        school = School(name=f"Partial {run}", slug=f"partial-{run}", school_type="elementary")
        db.add(school)
        await db.flush()
        for n, title in enumerate(["Kept", "Skipped"]):
            db.add(SchoolContentItem(scope="school", school_id=school.id, category="event", title=title, start_date=FUTURE + timedelta(hours=n), is_all_day=False, is_current=True))
        await db.commit()
        slug = school.slug
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await _content(client, slug, ES)
        await ct.drain()
        rows = {r["title_original"] or r["title"]: r for r in await _content(client, slug, ES)}
        assert rows["Kept"]["title"] == "ES: Kept" and rows["Kept"]["translated"] is True
        assert rows["Skipped"]["title"] == "Skipped" and rows["Skipped"]["translated"] is False


@pytest.mark.anyio
async def test_calendar_search_matches_the_stored_translation_only_in_spanish(monkeypatch):
    async def fake(payload, lang):
        return {row["n"]: ("Feria del Libro", None) for row in payload}

    monkeypatch.setattr(ct, "_call_model", fake)
    slug, school_id, _item_id = await _school_with_item(title="Book Fair", description=None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/calendar", params={"school_id": school_id}, headers=ES)).status_code == 200  # queues it
        await ct.drain()
        es = await client.get("/calendar", params={"school_id": school_id, "q": "feria"}, headers=ES)
        assert [r["title_original"] for r in es.json()] == ["Book Fair"]
        en = await client.get("/calendar", params={"school_id": school_id, "q": "feria"})
        assert en.json() == []


@pytest.mark.anyio
async def test_calendar_translates_and_rotation_titles_are_deterministic(monkeypatch):
    calls: list = []
    monkeypatch.setattr(ct, "_call_model", _fake_model(calls))
    run = uuid.uuid4().hex[:8]
    async with database.SessionLocal() as db:
        district = District(name=f"Cal District {run}")
        db.add(district)
        await db.flush()
        school = School(name=f"Cal School {run}", slug=f"cal-{run}", school_type="elementary", district_id=district.id)
        db.add(school)
        await db.flush()
        db.add(SchoolContentItem(scope="school", school_id=school.id, category="event", title="Book Fair", start_date=FUTURE, is_all_day=True, is_current=True))
        db.add(SchoolContentItem(scope="district", district_id=district.id, category="event", title="Day 3 ( 3, 4, 1, LL)", start_date=FUTURE, is_all_day=True, is_current=True, source="ics_feed"))
        await db.commit()
        school_id = school.id
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/calendar", params={"school_id": school_id}, headers=ES)).status_code == 200
        await ct.drain()
        res = await client.get("/calendar", params={"school_id": school_id}, headers=ES)
        assert res.status_code == 200
        by_orig = {(r["title_original"] or r["title"]): r for r in res.json()}
        assert by_orig["Book Fair"]["title"] == "ES: Book Fair" and by_orig["Book Fair"]["translated"] is True
        rotation = by_orig["Día 3 ( 3, 4, 1, LL)"]  # deterministic: no title_original
        assert rotation["translated"] is False and rotation["title_original"] is None
        assert calls == [["Book Fair"]]  # the rotation marker never reached the model


@pytest.mark.anyio
async def test_today_in_spanish_uses_translated_closure_reason_and_spanish_labels(monkeypatch):
    calls: list = []

    async def fake(payload, lang):
        calls.append(payload)
        table = {"SCHOOLS CLOSED - Fall Recess": "ESCUELAS CERRADAS - Receso de otoño", "Back to School Night": "Noche de regreso a clases"}
        return {row["n"]: (table[row["title"]], None) for row in payload}

    monkeypatch.setattr(ct, "_call_model", fake)
    run = uuid.uuid4().hex[:8]
    today = _a_wednesday_ahead()
    async with database.SessionLocal() as db:
        school = School(name=f"Today ES {run}", slug=f"today-es-{run}", school_type="elementary")
        db.add(school)
        await db.flush()
        def at(d):
            return datetime.combine(d, datetime.min.time(), LOCAL_TZ)

        db.add(SchoolContentItem(scope="school", school_id=school.id, category="event", title="SCHOOLS CLOSED - Fall Recess", start_date=at(today + timedelta(days=1)), is_all_day=True, is_current=True))
        db.add(SchoolContentItem(scope="school", school_id=school.id, category="event", title="Back to School Night", start_date=at(today + timedelta(days=2)), is_all_day=True, is_current=True))
        db.add(SchoolContentItem(scope="school", school_id=school.id, category="event", title="Day 4", start_date=at(today), is_all_day=True, is_current=True))
        await db.commit()

        await build_today(db, school, today, lang="es")
        await ct.drain()
        es = await build_today(db, school, today, lang="es")
        en = await build_today(db, school, today)

    assert [d.weekday for d in es.week] == ["Lun", "Mar", "Mié", "Jue", "Vie"]
    assert [d.weekday for d in en.week] == ["Mon", "Tue", "Wed", "Thu", "Fri"]
    thu = es.week[3]
    assert (thu.status, thu.status_label) == ("closed", "Receso de otoño")
    assert en.week[3].status_label == "Fall Recess"
    assert es.rotation_day == "Día 4" and en.rotation_day == "Day 4"
    assert [a.title for a in es.alerts] == ["ESCUELAS CERRADAS - Receso de otoño"]
    night = next(i for i in es.upcoming if i.title_original == "Back to School Night")
    assert night.title == "Noche de regreso a clases" and night.translated
    en_night = next(i for i in en.upcoming if i.title == "Back to School Night")
    assert not en_night.translated
    assert es.date == en.date == today.isoformat()  # shape and dates identical
    assert len(calls) == 1  # one model call covers the closure, alert and upcoming items


@pytest.mark.anyio
async def test_a_translated_delay_label_never_comes_from_another_grade_spans_title(monkeypatch):
    # A high school's feed carrying the K-8 schools' delay beside its own:
    # English labelled the day with its own, Spanish with the K-8 one's.
    monkeypatch.setattr(ct, "_call_model", _fake_model([]))
    run = uuid.uuid4().hex[:8]
    day = _a_wednesday_ahead() + timedelta(days=1)  # a Thursday, week[3]
    async with database.SessionLocal() as db:
        school = School(name=f"Delay HS {run}", slug=f"delay-hs-{run}", school_type="high")
        db.add(school)
        await db.flush()
        start = datetime.combine(day, datetime.min.time(), LOCAL_TZ)
        db.add(SchoolContentItem(scope="school", school_id=school.id, category="event", title=f"K-8 Delayed Opening - Ice {run}",
                                 start_date=start, is_all_day=True, is_current=True))
        db.add(SchoolContentItem(scope="school", school_id=school.id, category="event", title=f"Delayed Opening - Fog {run}",
                                 start_date=start + timedelta(minutes=1), is_all_day=True, is_current=True))
        await db.commit()

        await build_today(db, school, day, lang="es")
        await ct.drain()
        es = await build_today(db, school, day, lang="es")
        en = await build_today(db, school, day)

    assert (en.week[3].status, en.week[3].status_label) == ("delayed", f"Delayed Opening - Fog {run}")
    assert (es.week[3].status, es.week[3].status_label) == ("delayed", f"ES: Delayed Opening - Fog {run}")


@pytest.mark.anyio
async def test_today_hours_and_early_dismissal_labels_in_spanish():
    async with database.SessionLocal():
        school = School(name="x", slug="x", school_type="elementary", early_dismissal_time="12:30 PM")
        from services.school_today import _hours

        assert _hours(school, "early_dismissal", "es") == "Salida 12:30 PM"
        assert _hours(school, "early_dismissal") == "Out 12:30 PM"
    assert i18n_strings.early_dismissal_label("es") == "Salida temprana"


@pytest.mark.anyio
async def test_weather_condition_is_spanish_but_labels_stay_english_for_the_frontend(monkeypatch):
    day = date(2026, 10, 14)
    periods = [
        {"start": datetime(2026, 10, 14, h, tzinfo=weather.LOCAL_TZ), "temp": 50, "pop": 60, "forecast": "Chance Rain Showers"}
        for h in range(6, 17)
    ]

    async def fake_forecast(grid):
        return periods

    monkeypatch.setattr(weather, "hourly_forecast", fake_forecast)
    school = SimpleNamespace(id="s", nws_grid="PHI/1,1", address=None, latitude=None, longitude=None, start_time="7:30 AM", end_time="2:30 PM", early_dismissal_time=None, delayed_opening_time=None)
    en = await weather.today_weather(school, "open", day)
    es = await weather.today_weather(school, "open", day, "es")
    assert en["condition"] == "Chance Rain Showers"
    assert es["condition"] == "Probabilidad de chubascos"
    for key in ("dropoff_label", "pickup_label", "items", "low", "high", "rain_chance", "rain_from"):
        assert es[key] == en[key]

    known_off = weather.summarize(periods, None, weather.school_window(school, "open", day), known_hours=(False, False))
    assert i18n_strings.localize_weather(known_off, "es")["dropoff_label"] == "Morning"


def test_condition_phrases_translate_or_fall_back_to_english_whole():
    es = i18n_strings.condition_es
    assert es("Mostly Sunny") == "Mayormente soleado"
    assert es("Partly Cloudy") == "Parcialmente nublado"
    assert es("Slight Chance Rain Showers") == "Leve probabilidad de chubascos"
    assert es("Rain Likely") == "Lluvia probable"
    assert es("Showers Likely") == "Chubascos probables"
    assert es("Rain Likely then Sunny Skies") == "Rain Likely then Sunny Skies"
    assert es("Scattered Showers") == "Chubascos dispersos"
    assert es("Chance Snow then Mostly Cloudy") == "Probabilidad de nieve luego Mayormente nublado"
    assert es("Frogs") == "Frogs"
    assert es("Mostly Sunny then Frogs") == "Mostly Sunny then Frogs"  # never half-translated


def test_closed_prefix_stripping_in_spanish():
    strip = i18n_strings.strip_closed_prefix
    assert strip("ESCUELAS CERRADAS - Receso de otoño") == "Receso de otoño"
    assert strip("Las escuelas cerradas: Día del Trabajo") == "Día del Trabajo"
    assert strip("No hay clases - Yom Kipur") == "Yom Kipur"
    assert strip("Escuelas cerradas") is None
    assert strip("Receso de otoño") == "Receso de otoño"


def test_fold_strips_accents_and_case():
    from services.i18n import fold

    assert fold("Reunión de Padres") == "reunion de padres"
    assert fold("ESPAÑOL") == "espanol"
    assert fold("Güero, José") == "guero, jose"


@pytest.mark.anyio
async def test_search_ignores_accents_in_both_directions():
    from datetime import datetime

    import database
    from models import LocalEvent

    slug, school_id, _ = await _school_with_item(title="Reunión de Padres", description="Salón de música")
    src = f"fold_{uuid.uuid4().hex[:8]}"
    async with database.SessionLocal() as db:
        db.add(LocalEvent(source=src, source_event_id="1", title="Festival del Niño", start_time=datetime(2031, 6, 7, 14, tzinfo=UTC)))
        await db.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for q in ("reunion", "REUNIÓN", "musica", "salon de"):
            res = await client.get("/calendar", params={"school_id": school_id, "q": q})
            assert [r["title"] for r in res.json()] == ["Reunión de Padres"], q
            res = await client.get(f"/schools/{slug}/content", params={"q": q})
            assert [r["title"] for r in res.json()] == ["Reunión de Padres"], q
        # An unaccented title is found by an accented query too.
        slug2, school_id2, _ = await _school_with_item(title="Science Night", description=None)
        res = await client.get("/calendar", params={"school_id": school_id2, "q": "scíence"})
        assert [r["title"] for r in res.json()] == ["Science Night"]
        assert (await client.get("/calendar", params={"school_id": school_id, "q": "xyz"})).json() == []

        from tests.test_kids_api import _auth, _register

        token = await _register(client, f"fold_{uuid.uuid4().hex[:8]}@example.com")
        res = await client.get("/local-events", params={"q": "nino", "source": src}, headers=_auth(token))
        assert [e["title"] for e in res.json()["items"]] == ["Festival del Niño"]


def test_condition_phrases_translate_to_chinese_or_fall_back_whole():
    zh = i18n_strings.condition_zh
    assert zh("Partly Sunny") == "晴间多云"
    assert zh("Slight Chance Rain Showers") == "小概率有阵雨"
    assert zh("Rain Likely") == "很可能有雨"
    assert zh("Scattered Showers") == "零星阵雨"
    assert zh("Chance Snow then Mostly Cloudy") == "可能有雪，随后大部分多云"
    assert zh("Frogs") == "Frogs"
    assert zh("Mostly Sunny then Frogs") == "Mostly Sunny then Frogs"


def test_chinese_labels_and_rotation():
    assert i18n_strings.rotation_title("Day 3 (3, 4, 1)", "zh") == "第3天 (3, 4, 1)"
    assert i18n_strings.rotation_label("2", "zh") == "第2天"
    assert i18n_strings.day_label("Tomorrow", 0, "zh") == "明天"
    assert i18n_strings.day_label("Mon", 0, "zh") == "周一"
    assert i18n_strings.contact_label("Nurse", "zh") == "校医"
    assert i18n_strings.hours_phrase("out", "12:30", "zh") == "12:30 放学"
    assert i18n_strings.localize_weather({"condition": "Rain Likely"}, "zh")["condition"] == "很可能有雨"


def test_closed_prefix_stripping_in_chinese():
    strip = i18n_strings.strip_closed_prefix
    assert strip("学校关闭 - 劳动节", "zh") == "劳动节"
    assert strip("学区停课：秋季休假", "zh") == "秋季休假"
    assert strip("学校关闭", "zh") is None
    assert strip("秋季休假", "zh") == "秋季休假"


def test_korean_and_hindi_weather_and_labels():
    def ko(s):
        return i18n_strings.condition_table(s, "ko")

    def hi(s):
        return i18n_strings.condition_table(s, "hi")

    assert ko("Partly Sunny") == "구름 조금"
    assert ko("Slight Chance Rain Showers") == "소나기 가능성 낮음"
    assert ko("Rain Likely") == "비 가능성 높음"
    assert ko("Chance Snow then Mostly Cloudy") == "눈 가능성, 이후 구름 많음"
    assert ko("Frogs") == "Frogs"
    assert hi("Rain Likely") == "बारिश की प्रबल संभावना"
    assert hi("Scattered Showers") == "छिटपुट बौछारें"
    assert hi("Mostly Sunny then Frogs") == "Mostly Sunny then Frogs"
    assert i18n_strings.localize_weather({"condition": "Rain Likely"}, "ko")["condition"] == "비 가능성 높음"
    assert i18n_strings.rotation_title("Day 3 (3, 4, 1)", "ko") == "3일차 (3, 4, 1)"
    assert i18n_strings.rotation_label("2", "hi") == "दिन 2"
    assert i18n_strings.day_label("Tomorrow", 0, "ko") == "내일"
    assert i18n_strings.day_label("Mon", 0, "hi") == "सोम"
    assert i18n_strings.contact_label("Nurse", "ko") == "보건실"
    assert i18n_strings.hours_phrase("out", "12:30", "ko") == "12:30 하교"
    assert i18n_strings.hours_phrase("opens", "10:00", "hi") == "10:00 पर खुलेगा"


def test_closed_prefix_stripping_in_korean_and_hindi():
    strip = i18n_strings.strip_closed_prefix
    assert strip("학교 휴교 - 노동절", "ko") == "노동절"
    assert strip("전 학교 휴교: 가을 방학", "ko") == "가을 방학"
    assert strip("학교 휴교", "ko") is None
    assert strip("स्कूल बंद - श्रम दिवस", "hi") == "श्रम दिवस"
    assert strip("सभी स्कूल बंद: शरद अवकाश", "hi") == "शरद अवकाश"
    assert strip("शरद अवकाश", "hi") == "शरद अवकाश"


@pytest.mark.anyio
async def test_identical_text_is_reused_not_retranslated(monkeypatch):
    calls: list = []
    monkeypatch.setattr(ct, "_call_model", _fake_model(calls))
    _, _, first_id = await _school_with_item(title="Reuse Day", description="Same text everywhere.")
    _, _, second_id = await _school_with_item(title="Reuse Day", description="Same text everywhere.")
    async with database.SessionLocal() as db:
        items = (await db.execute(select(SchoolContentItem).where(SchoolContentItem.id.in_([first_id, second_id])).order_by(SchoolContentItem.id))).scalars().all()
        a, b = [i for i in items if i.id == first_id][0], [i for i in items if i.id == second_id][0]
        assert await ct.translate_items(db, [a], "es") == 1
        assert len(calls) == 1
        assert await ct.translate_items(db, [b], "es") == 1  # copied, no model call
        assert len(calls) == 1
        rows = (await db.execute(select(ContentTranslation).where(ContentTranslation.item_id.in_([first_id, second_id])))).scalars().all()
        assert {r.title for r in rows} == {"ES: Reuse Day"} and len(rows) == 2


@pytest.mark.anyio
async def test_long_past_items_are_not_translated(monkeypatch):
    calls: list = []
    monkeypatch.setattr(ct, "_call_model", _fake_model(calls))
    async with database.SessionLocal() as db:
        school = School(name="Old School", slug=f"old-{uuid.uuid4().hex[:8]}", school_type="elementary")
        db.add(school)
        await db.flush()
        old = datetime.now(UTC) - timedelta(days=400)
        item = SchoolContentItem(scope="school", school_id=school.id, category="event", title="Ancient Concert", start_date=old, end_date=old, is_current=True)
        db.add(item)
        await db.commit()
        assert await ct.translate_items(db, [item], "es") == 0
        assert calls == []


@pytest.mark.anyio
async def test_the_worker_translates_what_a_request_queued(monkeypatch):
    calls: list = []
    monkeypatch.setattr(ct, "_call_model", _fake_model(calls))
    slug, _, item_id = await _school_with_item()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        [row] = await _content(client, slug, ES)
        assert row["translated"] is False and calls == []
        assert list(ct._PENDING["es"]) == [item_id]
        [row] = await _content(client, slug, ES)
        assert list(ct._PENDING["es"]) == [item_id]  # queued once, however many visitors

        # The real worker task, started once no request is using the connection.
        monkeypatch.setattr(ct, "_start_worker", _REAL_START_WORKER)
        ct._start_worker()
        await ct._worker
        assert calls == [["Picture Day"]] and not ct._PENDING
        [row] = await _content(client, slug, ES)
        assert (row["title"], row["translated"]) == ("ES: Picture Day", True)


@pytest.mark.anyio
async def test_one_request_queues_at_most_its_share_and_languages_take_turns(monkeypatch):
    order: list = []

    async def fake(payload, lang):
        order.append((lang, len(payload)))
        return {}

    monkeypatch.setattr(ct, "_call_model", fake)

    def items(prefix, n):
        return [SimpleNamespace(id=f"{prefix}-{k}", title=f"Event {k}", description=None, start_date=FUTURE, end_date=None) for k in range(n)]

    ct._queue(items("a", 200), "zh")
    assert len(ct._PENDING["zh"]) == ct.MAX_ITEMS_PER_REQUEST
    ct._queue(items("b", 200), "zh")
    ct._queue(items("c", 5), "ko")
    assert len(ct._PENDING["zh"]) == 2 * ct.MAX_ITEMS_PER_REQUEST

    await ct.drain()
    assert not ct._PENDING
    langs = [lang for lang, _ in order]
    # zh's first pass, then ko, then zh's second: ko never waits behind all of zh.
    assert langs.index("ko") < len(langs) - 1 and langs[-1] == "zh"
    assert sum(n for lang, n in order if lang == "zh") == 2 * ct.MAX_ITEMS_PER_REQUEST


@pytest.mark.anyio
async def test_a_reply_cut_off_at_max_tokens_drops_its_last_item(monkeypatch):
    """The last item of a truncated reply may end mid-sentence; stored, it
    would read as complete and never be asked for again."""
    rows = [
        {"n": 0, "title": "Día de fotos", "description": "Traiga el formulario."},
        {"n": 1, "title": "Feria del libro", "description": "Abierta toda la semana."},
        {"n": 2, "title": "Concierto", "description": "El coro canta en el gimn"},
    ]

    class FakeMessages:
        async def create(self, **kwargs):
            assert kwargs["max_tokens"] == ct._MAX_TOKENS
            return SimpleNamespace(
                stop_reason="max_tokens", usage=None,
                content=[SimpleNamespace(type="tool_use", input={"items": rows})],
            )

    class FakeClient:
        def __init__(self, **kwargs):
            self.messages = FakeMessages()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(ct, "AsyncAnthropic", FakeClient)
    payload = [{"n": n, "title": f"Item {n}", "description": "x"} for n in range(3)]
    got = await ct._call_model(payload, "es")
    assert sorted(got) == [0, 1]

    rows[-1]["description"] = "El coro canta en el gimnasio."

    class Finished(FakeMessages):
        async def create(self, **kwargs):
            reply = await super().create(**kwargs)
            reply.stop_reason = "tool_use"
            return reply

    monkeypatch.setattr(FakeClient, "__init__", lambda self, **kw: setattr(self, "messages", Finished()))
    assert sorted(await ct._call_model(payload, "es")) == [0, 1, 2]


def test_chunks_are_cut_by_reply_length_as_well_as_count():
    short = [(f"s{n}", f"Event {n}", None) for n in range(25)]
    assert [len(c) for c in ct.chunked(short, "hi")] == [10, 10, 5]

    # Ten long descriptions in Hindi would run past max_tokens in one reply.
    long_desc = "Families are invited to the spring concert in the gym. " * 20
    long_rows = [(f"l{n}", f"Concert {n}", long_desc) for n in range(10)]
    hindi = ct.chunked(long_rows, "hi")
    assert len(hindi) > 1 and sum(len(c) for c in hindi) == 10
    for c in hindi:
        estimate = sum(ct._reply_tokens(t, d, "hi") for _, t, d in c)
        assert len(c) == 1 or estimate <= ct._CHUNK_TOKEN_BUDGET
    # Spanish takes fewer tokens, so the same items need fewer calls.
    assert len(ct.chunked(long_rows, "es")) < len(hindi)
    # Order is kept, and an item too long for the budget still gets its own call.
    assert [r[0] for c in hindi for r in c] == [r[0] for r in long_rows]
    huge = [("h", "Handbook", "word " * 20000)]
    assert ct.chunked(huge, "hi") == [huge]



def test_an_item_too_long_for_one_reply_is_left_in_english():
    """It would be cut off and dropped on every try, billed each time."""
    def item(description):
        return ct._Queued("i", "Family handbook", description, FUTURE, None)

    assert ct._needs_model(item("Please read the attached handbook."), "hi")
    assert not ct._needs_model(item("Every family should read this. " * 1500), "hi")
    # Spanish is cheaper, so the same text still fits there.
    assert ct._needs_model(item("Every family should read this. " * 600), "es")
