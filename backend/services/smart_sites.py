"""ParentSquare Smart Sites (formerly SharpSchool) - the school-website
platform Evesham Township runs on. Everything schoolz needs is reachable with
plain HTTP; there is no bot wall, so no Playwright and no residential proxy.

Confirmed structure (all ten Evesham sites):

- Every page carries assets from `smartsites.parentsquare.com`, which is how a
  site is recognised (`is_smart_sites`) - school_info and staff_roster sniff a
  school's homepage with one cheap GET before choosing between this parser and
  the Finalsite one.
- The footer has address and phone as `school-footer-seven-*` links whose
  `aria-label` reads "Address 60 Caldwell Avenue, Marlton, NJ 08053" and
  "Phone 856-988-0619".
- The homepage nav links a "Staff Directory" page. When it uses the directory
  widget, the page ships an empty shell and a script call
  `getOnDemandDirectoryContent('<item id>', ...)`, which the browser answers by
  POSTing `/includes/ajax/load_stack_staff_directory.php` (JSON with the cards'
  HTML). That POST works for anyone. Emails are base64 in each card's
  `data-staff-email` (the site hides them from scrapers, not from us).
- Some schools instead hand-type the directory into the page body ("Principal -
  Jane Doe", no emails; parsed by `handtyped_directory`) or embed a document
  viewer, which is reported as empty rather than guessed at.
- A district may run one site with each school as a page on it
  (`edgewaterparksd.org/mildred-magowan-elementary-school`). The AJAX endpoint
  then lives only at the host root (under the page it 404s), and the footer is
  the district office's, not the school's (`is_subpage`)."""

import base64
import re
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from services import handtyped_directory, role_pages
from services.html_attr import attr

_HEADERS = {"User-Agent": "Mozilla/5.0 (schoolz directory sync)"}
_MARKER = "smartsites.parentsquare.com"
_DIRECTORY_AJAX = "/includes/ajax/load_stack_staff_directory.php"
_ITEM_ID_RE = re.compile(r"getOnDemandDirectoryContent\(\s*'(\d+)'")
_DIRECTORY_LINK_RE = re.compile(
    r"^\s*(?:(?:staff|teacher|faculty)?\s*directory|faculty\s*(?:&|and)\s*staff|[\w .'-]{1,40}\s(?:staff|faculty)\s+directory)\s*$",
    re.I,
)
_MAX_DIRECTORY_PAGES = 3
_LEGACY_CARD = "ss-directory-ppl-list__card"
_LEGACY_PAGE_RE = re.compile(r"[?&]offset=\d+&ppl=\d+")
_MAX_LEGACY_PAGES = 20
_MIN_HANDTYPED = 5


def is_smart_sites(html: str) -> bool:
    return _MARKER in html


def is_subpage(url: str) -> bool:
    """True when the school's site is a page on a shared host, not a site of its own."""
    return urlsplit(url).path.strip("/") != ""


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


async def fetch_home(base_url: str) -> str | None:
    """The homepage HTML if this is a Smart Sites site, else None (including
    when the fetch fails - the caller then falls back to its own parser)."""
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers=_HEADERS) as client:
            resp = await client.get(base_url.rstrip("/") + "/")
            resp.raise_for_status()
    except httpx.HTTPError:
        return None
    return resp.text if is_smart_sites(resp.text) else None


def parse_footer(html: str) -> dict:
    """{"address": str|None, "main_phone": str|None} from the standard footer."""
    soup = BeautifulSoup(html, "lxml")
    address = phone = None
    link = soup.select_one(".school-footer-seven-address-info a")
    if link:
        label = (attr(link, "aria-label") or link.get_text(" ", strip=True)).strip()
        address = re.sub(r"^Address:?\s*", "", label, flags=re.I).strip() or None
    tel = soup.select_one("footer a[href^='tel:']")
    if tel:
        phone = tel.get_text(strip=True) or re.sub(r"^Phone:?\s*", "", attr(tel, "aria-label"), flags=re.I).strip() or None
    if phone:  # Cinnaminson's footers print the country code: "+1 856-829-7770"
        phone = re.sub(r"^\+1[\s-]*", "", phone)
    return {"address": address, "main_phone": phone}


def find_directory_links(home_html: str, base_url: str) -> list[str]:
    """Nav links titled "Staff Directory" / "Teacher Directory" / "Directory"
    (the page slug varies: /staff-directory, /435223_2), plus the common slug
    as a last resort."""
    soup = BeautifulSoup(home_html, "lxml")
    urls: list[str] = []
    for a in soup.find_all("a", href=True):
        if _DIRECTORY_LINK_RE.match(a.get_text(" ", strip=True)):
            url = urljoin(base_url.rstrip("/") + "/", attr(a, "href"))
            if url not in urls:
                urls.append(url)
    fallback = base_url.rstrip("/") + "/staff-directory"
    if fallback not in urls:
        urls.append(fallback)
    return urls[:_MAX_DIRECTORY_PAGES]


def directory_item_ids(page_html: str) -> list[str]:
    return list(dict.fromkeys(_ITEM_ID_RE.findall(page_html)))


def _decode_email(value: str | None) -> str | None:
    if not value:
        return None
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8").strip()
    except ValueError:
        return None
    return decoded if "@" in decoded else None


def _constituent_id(name: str, email: str | None) -> str:
    key = (email or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")).lower()
    return f"ss:{key}"[:64]


def parse_directory(fragment: str) -> list[dict]:
    """Staff cards from the widget's HTML, in the shape staff_roster returns."""
    soup = BeautifulSoup(fragment, "lxml")
    out = []
    # Table layout (Monroe): one row per person, `data-staff-name`, a Name
    # column and sometimes a Title one. Dunellen's district-wide table adds a
    # Location column naming each person's school, which the roster scan
    # splits on (`locations`), and a message button carrying the email.
    for row in soup.select("tr[data-staff-name]"):
        name = " ".join(attr(row, "data-staff-name").split())
        if not name:
            continue
        cells = [c.get_text(" ", strip=True) for c in row.find_all("td")]
        table = row.find_parent("table")
        heads = [th.get_text(" ", strip=True).lower() for th in table.select("thead th")] if table else []
        col = {h: i for i, h in enumerate(heads)}
        title_i = col.get("title", 1)
        title = cells[title_i] if len(cells) > title_i and cells[title_i] else None
        btn = row.select_one("[data-staff-email]")
        email = _decode_email(attr(btn, "data-staff-email") if btn else None)
        entry = {
            # Name only, as before emails were read: rows already stored keep their id.
            "constituent_id": _constituent_id(name, None),
            "full_name": name,
            "title": title,
            "department": None,
            "email": email,
            "phone": None,
        }
        loc_i = col.get("location")
        if loc_i is not None and len(cells) > loc_i and cells[loc_i]:
            entry["locations"] = [cells[loc_i]]
        out.append(entry)
    # Legacy directory page (Tabernacle): server-rendered cards, first and
    # last name split by a <br>, the full name on the message button.
    for card in soup.select("li.ss-directory-ppl-list__card"):
        btn = card.select_one("[data-staff-name]")
        name = " ".join(attr(btn, "data-staff-name").split()) if btn else ""
        if not name:
            name_el = card.select_one(".dir_name")
            name = " ".join(name_el.get_text(" ", strip=True).split()) if name_el else ""
        if not name:
            continue
        title_el = card.select_one(".dir_title")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        email = _decode_email(attr(btn, "data-staff-email") if btn else None)
        out.append(
            {
                "constituent_id": _constituent_id(name, email),
                "full_name": name,
                "title": title or None,
                "department": None,
                "email": email,
                "phone": None,
            }
        )
    for card in soup.select(".staff-item"):
        name_el = card.select_one(".stack-directory-name")
        name = " ".join(name_el.get_text(" ", strip=True).split()) if name_el else ""
        if not name:
            continue
        # Four title slots per card, mostly blank; the school's own name fills
        # one of them, so it is dropped rather than shown as a job title.
        slots = [t.get_text(" ", strip=True) for t in card.select(".stack-directory-title")]
        titles = [t for t in slots if t]
        btn = card.select_one("[data-staff-email]")
        email = _decode_email(attr(btn, "data-staff-email") if btn else None)
        out.append(
            {
                "constituent_id": _constituent_id(name, email),
                "full_name": name,
                "title": titles[0] if titles else None,
                "department": None,
                "email": email,
                "phone": None,
            }
        )
    return out


async def _legacy_directory(client: httpx.AsyncClient, first_html: str, page_url: str) -> list[dict]:
    """Every page of a legacy directory: plain GETs of the `?offset=N&ppl=K`
    links, which are server-side (each returns the next 24 cards)."""
    entries = parse_directory(first_html)
    pages = []
    for a in BeautifulSoup(first_html, "lxml").find_all("a", href=_LEGACY_PAGE_RE):
        url = urljoin(page_url, attr(a, "href"))
        if url not in pages:
            pages.append(url)
    for url in pages[:_MAX_LEGACY_PAGES]:
        resp = await client.get(url)
        if resp.status_code == 200:
            entries.extend(parse_directory(resp.text))
    return entries


async def fetch_roster(base_url: str, home_html: str) -> list[dict]:
    base = base_url.rstrip("/")
    by_id: dict[str, dict] = {}
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers=_HEADERS) as client:
        for page_url in find_directory_links(home_html, base):
            resp = await client.get(page_url)
            if resp.status_code != 200:
                continue
            item_ids = directory_item_ids(resp.text)
            if not item_ids and _LEGACY_CARD in resp.text:
                for entry in await _legacy_directory(client, resp.text, str(resp.url)):
                    by_id[entry["constituent_id"]] = entry
            elif not item_ids:
                typed = handtyped_directory.parse(resp.text)
                if len(typed) >= _MIN_HANDTYPED:  # fewer is a stray phrase, not a directory
                    for p in typed:
                        cid = _constituent_id(p["full_name"], None)
                        by_id[cid] = {"constituent_id": cid, **p, "department": None, "email": None, "phone": None}
            for item_id in item_ids:
                r = await client.post(
                    _origin(base) + _DIRECTORY_AJAX,
                    data={"item_id": item_id, "search_term": "", "use_mongo": "false", "revision_time": ""},
                    headers={"X-Requested-With": "XMLHttpRequest", "Referer": page_url},
                )
                r.raise_for_status()
                payload = r.json()
                if payload.get("status") != "success":
                    continue
                for entry in parse_directory(payload["data"]["html"]):
                    by_id[entry["constituent_id"]] = entry
            if by_id:
                break
        if not by_id:
            # No directory anywhere (Jaggard, Van Zant): one page per role in the nav.
            for entry in await role_pages.fetch_role_staff(client, home_html, base):
                by_id[entry["constituent_id"]] = entry
    return list(by_id.values())
