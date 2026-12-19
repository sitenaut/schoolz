import pytest

from services.district_calendar_pdf import build_items, compose_title, find_pdf_link
from services.school_today import classify_day


def test_finds_json_escaped_pdf_url_in_inline_script():
    html = '<script>{"src":"https:\\/\\/files.smartsites.parentsquare.com\\/13602\\/2026-27_etsd_district_calendar_82026.pdf"}</script>'
    assert find_pdf_link(html, "https://x.test/p") == "https://files.smartsites.parentsquare.com/13602/2026-27_etsd_district_calendar_82026.pdf"


def test_prefers_calendar_pdf_and_resolves_relative_href():
    html = '<a href="/f/handbook.pdf">h</a><a href="/f/district_calendar.pdf">c</a>'
    assert find_pdf_link(html, "https://x.test/p") == "https://x.test/f/district_calendar.pdf"
    assert find_pdf_link("<p>nothing</p>", "https://x.test/p") is None


def test_status_titles_classify_as_intended():
    # Printed "Student Two-Hour Delayed Opening/Teacher In-Service" must stay a delay, not a closure.
    assert classify_day([compose_title("delayed_opening", "Teacher In-Service")])[0] == "delayed"
    assert classify_day([compose_title("early_dismissal", "Parent/Teacher Conferences")])[0] == "early_dismissal"
    assert compose_title("early_dismissal", "Student Early Dismissal/Teacher In-Service (Primary Election Day)") == "Early Dismissal - Primary Election Day"
    assert compose_title("early_dismissal", "Student Early Dismissal") == "Early Dismissal"
    assert classify_day([compose_title("closed", "Yom Kippur")]) == ("closed", "Yom Kippur")
    assert classify_day([compose_title("other", "First Student Day")])[0] == "open"


def test_build_items_multi_day_end_is_exclusive_and_bad_dates_skipped():
    events = [
        {"start_date": "2026-11-26", "end_date": "2026-11-27", "kind": "closed", "subject": "Thanksgiving Recess", "printed": "Thu-Fri - Thanksgiving Recess (Schools Closed)"},
        {"start_date": "2026-09-02", "end_date": "2026-09-02", "kind": "other", "subject": "First Student Day", "printed": "Wed - First Student Day"},
        {"start_date": "garbage", "end_date": "garbage", "kind": "other", "subject": "x", "printed": "x"},
    ]
    wanted, skipped = build_items(events, "https://x/cal.pdf", "abc123")
    assert skipped == 1 and len(wanted) == 2
    thanks = next(f for f in wanted.values() if f["title"].startswith("Schools Closed"))
    assert thanks["start_date"].day == 26 and thanks["end_date"].day == 28
    assert all(uid.startswith("dcpdf:abc123:") for uid in wanted)


def test_drive_calendar_link_and_base_href():
    html = (
        '<base href="https://www.clemsd.org/"><a href="documents/Forms/Use-of-facilities.pdf">Use</a>'
        '2026-27 Calendar (Approved 2.12.26) - <a href="https://drive.google.com/file/d/1Pv9wzE63-EsCy9q4kHrpE3aKGecJxjoh/view?usp=sharing">English</a>'
    )
    assert find_pdf_link(html, "https://www.clemsd.org/District-Info/District-Calendar/index.html") == (
        "https://drive.google.com/uc?export=download&id=1Pv9wzE63-EsCy9q4kHrpE3aKGecJxjoh"
    )
    only_pdf = '<base href="https://www.clemsd.org/"><a href="documents/x.pdf">x</a>'
    assert find_pdf_link(only_pdf, "https://www.clemsd.org/a/b/index.html") == "https://www.clemsd.org/documents/x.pdf"


def test_finalsite_resource_manager_calendar_beats_a_direct_school_pdf():
    html = (
        '<a data-file-name="2026-2027CalendarUpdated9-15-26.pdf" data-resource-uuid="202275b0" '
        'href="/fs/resource-manager/view/202275b0-e22f" target="_blank">2026-2027 Pennsauken Public Schools Calendar</a>'
        '<a class="fsResourceLink" href="https://resources.finalsite.net/images/v1/pennsaukennet/x/CarsonCalendarforSept2026.pdf">Carson</a>'
    )
    assert find_pdf_link(html, "https://www.pennsauken.net/calendars") == "https://www.pennsauken.net/fs/resource-manager/view/202275b0-e22f"


def test_drive_calendar_label_must_sit_against_the_link():
    nav = '<a href="/cal">Calendar</a> <a href="https://drive.google.com/file/d/AAAAAAAAAAAAAAAAAAAA/view">Referral Services</a>'
    assert find_pdf_link(nav, "https://x.test/") is None


def test_find_pdf_link_prefers_the_school_year_calendar_over_a_monthly_one():
    html = (
        '<a href="/wp-content/uploads/2026-10-Calendar.pdf">Monthly Calendar</a>'
        '<a href="/wp-content/uploads/school-calendar-2026-2027-with-activities.pdf">2026.2027 Calendar</a>'
    )
    assert find_pdf_link(html, "https://x.test/") == "https://x.test/wp-content/uploads/school-calendar-2026-2027-with-activities.pdf"


@pytest.mark.anyio
async def test_a_cut_off_read_raises_instead_of_replacing_the_stored_rows(monkeypatch):
    from types import SimpleNamespace

    from services import district_calendar_pdf

    class _Messages:
        async def create(self, **kwargs):
            partial = {"events": [{"date": "2026-09-07", "kind": "closed", "subject": "Labor Day"}]}
            return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input=partial)], stop_reason="max_tokens", usage=None)

    class _Client:
        def __init__(self, **kwargs):
            self.messages = _Messages()

    monkeypatch.setattr(district_calendar_pdf, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(district_calendar_pdf, "AsyncAnthropic", _Client)
    with pytest.raises(RuntimeError):
        await district_calendar_pdf.extract_events(b"%PDF-1.4 not a real calendar")


def test_the_latest_school_year_wins_over_last_years_listed_first():
    # Beverly's calendar page links the 2025-26 calendar above 2026-27.
    html = (
        '<a href="/uploads/8/3/2/0/83203070/2025-2026_revised_school_calendar.pdf">2025-26</a>'
        '<a href="/uploads/8/3/2/0/83203070/2026-2027_school_calendar.pdf">2026-27</a>'
    )
    assert find_pdf_link(html, "https://x.test/calendar.html") == "https://x.test/uploads/8/3/2/0/83203070/2026-2027_school_calendar.pdf"
    monthly = '<a href="/f/2026-10-Calendar.pdf">Oct</a><a href="/f/school-calendar-2026-2027.pdf">Year</a>'
    assert find_pdf_link(monthly, "https://x.test/p") == "https://x.test/f/school-calendar-2026-2027.pdf"


def test_a_pdf_whose_link_text_says_calendar_wins_over_the_first_pdf():
    # Greenwich Township: opaque document ids, a permission slip listed first.
    html = (
        '<a href="https://content.schoolinsites.com/api/documents/fa2f64ae.pdf">Bike Permission Slip</a>'
        '<a href="https://content.myconnectsuite.com/api/documents/a1a415c3.pdf"><span>Printable District Calendar</span></a>'
    )
    assert find_pdf_link(html, "https://x.test/calendars") == "https://content.myconnectsuite.com/api/documents/a1a415c3.pdf"


def test_a_drive_file_labelled_by_its_own_link_text():
    # Chesterfield: <h2>Calendars</h2><p><strong><a href=drive...>2026-2027 School Calendar</a>
    html = (
        '<a href="/f/Newstudentregistrationimage.pdf">New Student Registration</a>'
        '<h2>Calendars</h2><p><strong><a href="https://drive.google.com/file/d/1SP4taZ_SGmAfS6fYK8qIIe-SY0cbxmBZ/view">'
        "2026-2027 School Calendar</a></strong></p>"
    )
    assert find_pdf_link(html, "https://x.test/") == "https://drive.google.com/uc?export=download&id=1SP4taZ_SGmAfS6fYK8qIIe-SY0cbxmBZ"


def test_find_pdf_link_reads_an_embedded_iframe():
    """Harrison's calendar page has no link to its year PDF, only an iframe
    whose relative src has spaces and a trailing newline."""
    html = '<iframe src="/UserFiles/Servers/Server_83643/Image/School Calendar 2026-2027b.pdf\n" width="100%"></iframe>'
    assert find_pdf_link(html, "https://www.harrisonschools.org/resources/district_calendar") == (
        "https://www.harrisonschools.org/UserFiles/Servers/Server_83643/Image/School%20Calendar%202026-2027b.pdf"
    )


@pytest.mark.anyio
async def test_an_unchanged_pdf_narrows_stored_rows_by_newer_rules(monkeypatch):
    # Monroe's "High School Only" rows were stored for every school, so the
    # elementaries showed its early dismissals; the next run of the same file
    # narrows them, no model call.
    import uuid
    from datetime import datetime

    import database
    from models import District, School, SchoolContentItem
    from scheduler.jobs import district_calendar_pdf_scan
    from services import district_calendar_pdf

    data = b"%PDF-1.4 same calendar"
    digest = district_calendar_pdf.content_hash(data)

    async def fake_fetch(url):
        return "https://x.example/cal.pdf", data

    async def no_model(_):
        raise AssertionError("an unchanged file must not be read again")

    monkeypatch.setattr(district_calendar_pdf, "fetch_pdf", fake_fetch)
    monkeypatch.setattr(district_calendar_pdf, "extract_events", no_model)
    async with database.SessionLocal() as db:
        district = District(name=f"Monroe {uuid.uuid4().hex[:6]}", calendar_pdf_url="https://x.example/cal")
        db.add(district)
        await db.flush()
        db.add_all([
            School(name="Williamstown High School", slug=f"ch-{uuid.uuid4().hex[:6]}", district_id=district.id, school_type="high"),
            School(name="Radix Elementary School", slug=f"col-{uuid.uuid4().hex[:6]}", district_id=district.id, school_type="elementary"),
        ])
        row = SchoolContentItem(
            scope="district", district_id=district.id, category="event", is_all_day=True, source=district_calendar_pdf.SOURCE,
            title="Early Dismissal - High School Only", start_date=datetime(2026, 10, 22, tzinfo=district_calendar_pdf.TZ),
            external_uid=f"{district_calendar_pdf.UID_PREFIX}:{digest}:2026-10-22:x",
        )
        db.add(row)
        await db.flush()
        out = await district_calendar_pdf_scan.run(db, {"district_id": district.id})
        assert "1 narrowed" in out
        assert row.applies_to_school_types == ["high"]


def test_a_title_naming_schools_by_their_shortened_initials_is_for_those_schools():
    """Audubon's feed, December 2026: the three named are the preschool and
    the two elementaries, and the high school showed an early dismissal."""
    from services.district_calendar import school_types_from_title

    audubon = [
        ("Audubon Jr/Sr High School", "Audubon HS", "high"),
        ("Audubon Preschool", "Audubon Preschool", "other"),
        ("Haviland Avenue Elementary School", "Haviland Avenue", "elementary"),
        ("Mansion Avenue Elementary School", "Mansion Avenue", "elementary"),
    ]
    assert school_types_from_title("Early Dismissal for APS, HAS, MAS ONLY", audubon) == ["elementary", "other"]
    assert school_types_from_title("HAS & MAS Early Dismissal", audubon) == ["elementary"]
    # One shortened set of capitals alone is an ordinary word.
    assert school_types_from_title("EVERY SCHOOL HAS AN EARLY DISMISSAL", audubon) is None
    assert school_types_from_title("No School/Elementary Conferences & AHS In-Service", audubon) is None
    assert school_types_from_title("Early Dismissal Staff & Students", audubon) is None


@pytest.mark.anyio
async def test_a_calendar_address_a_browser_downloads_behind_a_bot_check(monkeypatch):
    # Washington Township and Waterford, 2026-12-03: the tracked address is a
    # Finalsite file behind Cloudflare. A plain GET gets the challenge, and a
    # render fails "Download is starting" on every scraper.
    import httpx

    import scraper_client
    from services import district_calendar_pdf

    url = "https://www.wtps.org/fs/resource-manager/view/8c8a5595"
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        district_calendar_pdf.httpx, "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(lambda r: httpx.Response(403, text="Just a moment...")), **kw),
    )

    async def render(page_url, accept, timeout_ms=20_000):
        req = httpx.Request("POST", "http://scraper/fetch-html")
        raise httpx.HTTPStatusError("bad gateway", request=req, response=httpx.Response(
            502, request=req, text='{"detail":"Playwright fetch failed: Page.goto: Download is starting"}'))

    asked = []

    async def raw(file_url, timeout_ms=45_000, via="request"):
        asked.append((file_url, via))
        return b"%PDF-1.7 calendar"

    monkeypatch.setattr(scraper_client, "fetch_html_from_any", render)
    monkeypatch.setattr(scraper_client, "fetch_raw_bytes", raw)
    assert await district_calendar_pdf.fetch_pdf(url) == (url, b"%PDF-1.7 calendar")
    assert asked == [(url, "page")]

    async def not_a_pdf(file_url, timeout_ms=45_000, via="request"):
        return b"PK\x03\x04 a spreadsheet"

    monkeypatch.setattr(scraper_client, "fetch_raw_bytes", not_a_pdf)
    with pytest.raises(ValueError, match="isn't a PDF"):
        await district_calendar_pdf.fetch_pdf(url)


@pytest.mark.anyio
async def test_a_linked_calendar_file_the_bot_check_refuses_is_downloaded_by_a_browser(monkeypatch):
    # Pennsauken, Sayreville and Springfield Township, 2026-12-04: the tracked
    # page links a Finalsite file behind Cloudflare, and the scrapers' plain
    # download of it got 403 on every one.
    import httpx

    import scraper_client
    from services import district_calendar_pdf

    page = "https://www.pennsauken.net/calendars"
    file_url = "https://www.pennsauken.net/fs/resource-manager/view/202275b0"
    html = f'<a data-file-name="2026-2027 District Calendar.pdf" href="{file_url}">District Calendar</a>'
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        district_calendar_pdf.httpx, "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=html)), **kw),
    )

    async def refused(url, *, headers=None, timeout_s=30.0):
        raise scraper_client.ScraperRefused(f"no scraper returned the file for {url}: a: HTTP 403")

    asked = []

    async def raw(url, timeout_ms=45_000, via="request"):
        asked.append((url, via))
        return b"%PDF-1.7 calendar"

    monkeypatch.setattr(scraper_client, "get_bytes", refused)
    monkeypatch.setattr(scraper_client, "fetch_raw_bytes", raw)
    assert await district_calendar_pdf.fetch_pdf(page) == (file_url, b"%PDF-1.7 calendar")
    assert asked == [(file_url, "page")]

    # When the browser is refused too, the run is still recorded as blocked.
    async def browser_refused(url, timeout_ms=45_000, via="request"):
        raise scraper_client.ScraperRefused("no scraper returned the file")

    monkeypatch.setattr(scraper_client, "fetch_raw_bytes", browser_refused)
    with pytest.raises(scraper_client.ScraperRefused):
        await district_calendar_pdf.fetch_pdf(page)


@pytest.mark.anyio
async def test_an_unchanged_pdf_narrows_stored_rows_by_a_closing_parenthetical(monkeypatch):
    # Carteret's "(High School)" rows were stored before the parenthetical was
    # read as scoping; the next run of the same file narrows them, no model call.
    import uuid
    from datetime import datetime

    import database
    from models import District, School, SchoolContentItem
    from scheduler.jobs import district_calendar_pdf_scan
    from services import district_calendar_pdf

    data = b"%PDF-1.4 same calendar"
    digest = district_calendar_pdf.content_hash(data)

    async def fake_fetch(url):
        return "https://x.example/cal.pdf", data

    async def no_model(_):
        raise AssertionError("an unchanged file must not be read again")

    monkeypatch.setattr(district_calendar_pdf, "fetch_pdf", fake_fetch)
    monkeypatch.setattr(district_calendar_pdf, "extract_events", no_model)
    async with database.SessionLocal() as db:
        district = District(name=f"Carteret {uuid.uuid4().hex[:6]}", calendar_pdf_url="https://x.example/cal")
        db.add(district)
        await db.flush()
        db.add_all([
            School(name="Carteret High School", slug=f"ch-{uuid.uuid4().hex[:6]}", district_id=district.id, school_type="high"),
            School(name="Columbus Elementary School", slug=f"col-{uuid.uuid4().hex[:6]}", district_id=district.id, school_type="elementary"),
        ])
        row = SchoolContentItem(
            scope="district", district_id=district.id, category="event", is_all_day=True, source=district_calendar_pdf.SOURCE,
            title="Early Dismissal - Parent/Teacher Meetings (High School)", start_date=datetime(2026, 10, 22, tzinfo=district_calendar_pdf.TZ),
            external_uid=f"{district_calendar_pdf.UID_PREFIX}:{digest}:2026-10-22:x",
        )
        db.add(row)
        await db.flush()
        out = await district_calendar_pdf_scan.run(db, {"district_id": district.id})
        assert "1 narrowed" in out
        assert row.applies_to_school_types == ["high"]


@pytest.mark.anyio
async def test_an_unchanged_pdf_narrows_a_row_whose_printed_text_says_elem_only(monkeypatch):
    # Woodbridge, December 2026: the row's title is "Early Dismissal" and the
    # calendar's printed text "1-4 Early Dismissal - Elem ONLY", so its middle
    # and high schools showed a week of early dismissals.
    import uuid
    from datetime import datetime

    import database
    from models import District, School, SchoolContentItem
    from scheduler.jobs import district_calendar_pdf_scan
    from services import district_calendar_pdf

    data = b"%PDF-1.4 same calendar"
    digest = district_calendar_pdf.content_hash(data)

    async def fake_fetch(url):
        return "https://x.example/cal.pdf", data

    async def no_model(_):
        raise AssertionError("an unchanged file must not be read again")

    monkeypatch.setattr(district_calendar_pdf, "fetch_pdf", fake_fetch)
    monkeypatch.setattr(district_calendar_pdf, "extract_events", no_model)
    async with database.SessionLocal() as db:
        district = District(name=f"Woodbridge {uuid.uuid4().hex[:6]}", calendar_pdf_url="https://x.example/cal")
        db.add(district)
        await db.flush()
        db.add_all([
            School(name="Testville High School", slug=f"th-{uuid.uuid4().hex[:6]}", district_id=district.id, school_type="high"),
            School(name="Testville Middle School", slug=f"tm-{uuid.uuid4().hex[:6]}", district_id=district.id, school_type="middle"),
            School(name="Maple Street Elementary School", slug=f"te-{uuid.uuid4().hex[:6]}", district_id=district.id, school_type="elementary"),
        ])
        row = SchoolContentItem(
            scope="district", district_id=district.id, category="event", is_all_day=True, source=district_calendar_pdf.SOURCE,
            title="Early Dismissal", description="1-4 Early Dismissal - Elem ONLY",
            start_date=datetime(2026, 12, 1, tzinfo=district_calendar_pdf.TZ), end_date=datetime(2026, 12, 5, tzinfo=district_calendar_pdf.TZ),
            external_uid=f"{district_calendar_pdf.UID_PREFIX}:{digest}:2026-12-01:x",
        )
        db.add(row)
        await db.flush()
        out = await district_calendar_pdf_scan.run(db, {"district_id": district.id})
        assert "1 narrowed" in out
        assert row.applies_to_school_types == ["elementary"]


def test_elem_narrows_only_beside_an_only():
    from services.district_calendar import school_types_from_title

    schools = [
        ("Testville High School", None, "high"),
        ("Testville Middle School", None, "middle"),
        ("Maple Street Elementary School", None, "elementary"),
    ]
    assert school_types_from_title("Early Dismissal 1-4 Early Dismissal - Elem ONLY", schools) == ["elementary"]
    assert school_types_from_title("Elem. Only Early Dismissal", schools) == ["elementary"]
    # Without "only" it is just a word in a district-wide title.
    assert school_types_from_title("Early Dismissal - Elem Conferences", schools) is None
