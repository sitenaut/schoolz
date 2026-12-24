"""sites.page_url and what's built from it: where a page's public address is
before and after Localz and Campz move to their own."""

import dataclasses

import pytest

import database
import sites
from models import ResourceService
from resources.categories import CATEGORIES
from routers import csp_report, seo
from services import prerender


@pytest.fixture(autouse=True)
def _prod(monkeypatch):
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("PUBLIC_WEB_URL", "https://schoolz.sitenaut.com")
    monkeypatch.delenv("FRONTEND_INTERNAL_URL", raising=False)


# Before any test here switches a site on or off.
AS_SHIPPED = dict(sites.SITES)


def _set_live(monkeypatch, live: bool, site: str = "localz") -> None:
    monkeypatch.setitem(sites.SITES, site, dataclasses.replace(sites.SITES[site], live=live))


@pytest.fixture(autouse=True)
def _campz_not_moved(monkeypatch):
    _set_live(monkeypatch, False, "campz")


@pytest.mark.parametrize(
    ("path", "before", "after"),
    [
        ("/localz", "https://schoolz.sitenaut.com/localz", "https://localz.sitenaut.com/"),
        ("/localz/food", "https://schoolz.sitenaut.com/localz/food", "https://localz.sitenaut.com/food"),
        ("/localz/r/abc", "https://schoolz.sitenaut.com/localz/r/abc", "https://localz.sitenaut.com/r/abc"),
        ("/es/localz", "https://schoolz.sitenaut.com/es/localz", "https://localz.sitenaut.com/es"),
        ("/es/localz/food", "https://schoolz.sitenaut.com/es/localz/food", "https://localz.sitenaut.com/es/food"),
        ("/schools/x", "https://schoolz.sitenaut.com/schools/x", "https://schoolz.sitenaut.com/schools/x"),
        ("/local", "https://schoolz.sitenaut.com/local", "https://schoolz.sitenaut.com/local"),
        ("/localzfoo", "https://schoolz.sitenaut.com/localzfoo", "https://schoolz.sitenaut.com/localzfoo"),
    ],
)
def test_page_url_before_and_after_the_move(monkeypatch, path, before, after):
    _set_live(monkeypatch, False)
    assert sites.page_url(path) == before
    _set_live(monkeypatch, True)
    assert sites.page_url(path) == after


@pytest.mark.parametrize(
    ("path", "before", "after"),
    [
        ("/localz/camps", "https://localz.sitenaut.com/camps", "https://campz.sitenaut.com/"),
        ("/es/localz/camps", "https://localz.sitenaut.com/es/camps", "https://campz.sitenaut.com/es"),
        ("/localz/camps/r/abc", "https://localz.sitenaut.com/camps/r/abc", "https://campz.sitenaut.com/r/abc"),
        ("/localz/campsite", "https://localz.sitenaut.com/campsite", "https://localz.sitenaut.com/campsite"),
        ("/localz/r/abc", "https://localz.sitenaut.com/r/abc", "https://localz.sitenaut.com/r/abc"),
    ],
)
def test_campz_takes_only_the_camp_pages(monkeypatch, path, before, after):
    _set_live(monkeypatch, True)
    assert sites.page_url(path) == before
    _set_live(monkeypatch, True, "campz")
    assert sites.page_url(path) == after


def test_a_camp_has_a_page_of_its_own_once_campz_moves(monkeypatch):
    _set_live(monkeypatch, True)
    assert sites.listing_path("abc", is_camp=True) == sites.listing_path("abc", is_camp=False) == "/localz/r/abc"
    assert sites.camps_site_name() == "Localz"
    _set_live(monkeypatch, True, "campz")
    assert sites.page_url(sites.listing_path("abc", is_camp=True)) == "https://campz.sitenaut.com/r/abc"
    assert sites.page_url(sites.listing_path("abc", is_camp=False)) == "https://localz.sitenaut.com/r/abc"
    assert sites.camps_site_name() == "Campz"


@pytest.mark.anyio
async def test_the_camps_page_moves_from_localzs_sitemap_to_campzs(monkeypatch):
    _set_live(monkeypatch, True)
    async with database.SessionLocal() as db:
        assert "<loc>" not in (await seo._sitemap_xml(db, "campz")).decode()
        _set_live(monkeypatch, True, "campz")
        own = (await seo._sitemap_xml(db, "campz")).decode()
        localz = (await seo._sitemap_xml(db, "localz")).decode()
    assert own.count("<loc>") == 1 and "<loc>https://campz.sitenaut.com/<" in own
    assert "camps" not in localz and "https://localz.sitenaut.com/food<" in localz


@pytest.mark.anyio
async def test_a_crawler_can_be_shown_a_camps_page_on_campz():
    """nginx asks for campz.sitenaut.com/r/<id> as /localz/camps/r/<id>."""
    async with database.SessionLocal() as db:
        camp = ResourceService(source="camps", source_record_id="t-prerender", name="0000 Camp", taxonomy_codes=[],
                               categories=[], missing_core=[], required_documents=[], languages=[])
        db.add(camp)
        await db.commit()
        camp_id = camp.id
    assert await prerender._names_something(f"/localz/camps/r/{camp_id}")
    assert await prerender._names_something(f"/es/localz/camps/r/{camp_id}")
    for path in ("/localz/camps/r/nope", f"/localz/camps/{camp_id}", f"/localz/camps/camps/r/{camp_id}", "/localz/camps/r"):
        assert not await prerender._names_something(path)


def test_the_local_stack_keeps_localz_under_schoolz(monkeypatch):
    _set_live(monkeypatch, True)
    monkeypatch.delenv("APP_ENV")
    monkeypatch.setenv("PUBLIC_WEB_URL", "http://localhost:5173")
    assert sites.page_url("/localz/food") == "http://localhost:5173/localz/food"


@pytest.mark.anyio
async def test_each_site_lists_only_its_own_pages_in_its_sitemap(monkeypatch):
    localz = {"/", "/providers", "/camps", *(f"/{key}" for key in CATEGORIES)}
    async with database.SessionLocal() as db:
        _set_live(monkeypatch, False)
        before = (await seo._sitemap_xml(db)).decode()
        empty = (await seo._sitemap_xml(db, "localz")).decode()
        _set_live(monkeypatch, True)
        schoolz = (await seo._sitemap_xml(db)).decode()
        own = (await seo._sitemap_xml(db, "localz")).decode()
        rendered = await seo.sitemap_paths(db)
    assert "https://schoolz.sitenaut.com/localz/food<" in before
    assert "<loc>" not in empty
    assert "localz" not in schoolz and "https://schoolz.sitenaut.com/local<" in schoolz
    assert {f"https://localz.sitenaut.com{p}" for p in localz} == {part.split("</loc>")[0] for part in own.split("<loc>")[1:]}
    # The nightly job still renders every page, under the names it stores them by.
    assert "/localz/food" in rendered


@pytest.mark.anyio
@pytest.mark.parametrize(("live", "address"), [(False, "https://schoolz.sitenaut.com/localz/food"), (True, "https://localz.sitenaut.com/food")])
async def test_a_localz_page_is_rendered_on_the_site_that_owns_it(monkeypatch, live, address):
    _set_live(monkeypatch, live)
    asked = []

    async def fetch_html(**kwargs):
        asked.append(kwargs["url"])
        return {"html": "<html></html>"}

    async def nothing(*_args):
        return None

    monkeypatch.setattr(prerender.scraper_client, "fetch_html", fetch_html)
    monkeypatch.setattr(prerender, "_store", nothing)
    monkeypatch.setattr(prerender, "_CACHE", {})
    await prerender._render("/localz/food")
    assert asked == [f"{address}?internal=1&prerender=1"]
    assert list(prerender._CACHE) == ["/localz/food"]


def test_a_violation_report_never_says_which_listing_was_open():
    assert csp_report._path("https://localz.sitenaut.com/r/abc-123?x=1") == "/r/:id"
    assert csp_report._path("https://schoolz.sitenaut.com/es/localz/r/abc-123") == "/es/localz/r/:id"
    assert csp_report._path("https://schoolz.sitenaut.com/schools/x") == "/schools/x"


def test_whichever_live_site_shows_the_camp_pages_can_keep_reminders():
    """Moving Campz back means giving Localz's sign-in the reminders again."""
    shows_camps = AS_SHIPPED["campz"] if AS_SHIPPED["campz"].live else AS_SHIPPED["localz"]
    assert sites._CAMP_REMINDERS <= shows_camps.routes
