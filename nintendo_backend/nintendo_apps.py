"""NS/NS2 versions' Hong Kong and Japan eShop products, by program ID.

The owner (2026-12-07, ticket 任天堂港日eShop程式ID對應): a version's Taiwan and
Hong Kong product, and its Japan eShop product, are found by its program ID
first, then by software code, then by name and day. Every Switch and Switch 2
software has one program ID (applicationId), shared by the regions that sell
the same software; the US eShop pages IGDB links give it
(nintendo_codes.version_applications; a Nintendo Switch 2 Edition's page gives
the Switch game's, so its Switch 2 version has none: 「1. OK」 12-07 13:31).

Nintendo's redirect APPS_URL (https://ec.nintendo.com/apps/<program ID>/HK, /JP)
answers with the region's eShop product page for that software
(/HK/zh/titles/<title ID>, /JP/ja/titles/<title ID>), or, when the region does
not sell it, with Nintendo Hong Kong's software list (HK) or 404 (JP); it is
read without being followed (checked 2026-12-10). Nintendo Taiwan lists the Hong
Kong eShop's title IDs, so Hong Kong's is the version's Taiwan and Hong Kong
product (nintendo_official.match); Japan's is its Japan eShop product
(nintendo_japan.lookup picks it by its title ID, not by name).

A title ID found is kept, and the region is not asked again for that program
ID: the product is followed from then on. A program ID never answered is asked
whatever the version's day (the first run asks every version once, also one out
for over a month). One a region did not find is asked again while the version
has no product there and is still looked for (searching): every
FAR_INTERVAL_DAYS, daily from NEAR_WINDOW_DAYS before the version's day, until
SEARCH_DAYS after it (the owner, 2026-12-07 13:57: 「直到上市後一個月停止」); a
version without a day until it has one. The same deadline ends the search by
software code and name (collect). An Asian version (Hong Kong's product has a
program ID of its own: 7 of 72 checked 2026-12-07) is not found by the
redirect; its software code or name still finds it.

Hong Kong's eShop does not sell everything Nintendo Taiwan lists (The Séance of
Blake Manor, 深巖銀河：倖存者): the product's Hong Kong page answers 404, a sold
one 200 (both show 「找不到指定的頁面」 in their markup, so the status decides).
Each product bound to a version of a game the site shows has its page checked
every PAGE_DAYS (pages); one Hong Kong does not sell links to Nintendo Taiwan's
site search, without a price (catalog; the owner, 12-07 13:31 「2. 改」). A
product the redirect finds that no Nintendo Taiwan page lists today has its page
read for its name (the page's JSON-LD game on that hardware), and is used only
once the price service says Hong Kong still sells it (not sales_termination,
nintendo_eshop.NintendoPriceClient.sales; collect): a Switch 2 Call of Duty
page's program ID leads to the free 「決勝時刻® (Call of Duty)」 app, no longer
sold (2026-12-10).

At most MAX_REQUESTS requests a run and MAX_SECONDS spent on them (pauses
included), so the collection keeps its time when Nintendo answers slowly; what
they do not reach is due the next run. No retries; a 429 stops the run's requests.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
import re
import time
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import requests

from . import nintendo_japan
from .nintendo_eshop import title_url
from .official_descriptions import product_title

FIELD = "nintendo_apps"
APPS_URL = "https://ec.nintendo.com/apps/{}/{}"
REGIONS = ("HK", "JP")
PLATFORMS = ("NS", "NS2")
MAX_REQUESTS = 240
MAX_SECONDS = 300
PAUSE_SECONDS = 0.5
TIMEOUT_SECONDS = 10
MAX_BYTES = 2_000_000
# A version without a product is looked for until this many days after its day
# on the game page, that day included (the owner, 2026-12-07 13:57).
SEARCH_DAYS = 30
NEAR_WINDOW_DAYS, FAR_INTERVAL_DAYS = nintendo_japan.NEAR_WINDOW_DAYS, nintendo_japan.FAR_INTERVAL_DAYS
# A bound product's Hong Kong page is checked again after this many days.
PAGE_DAYS = 7
# The first day the program IDs were asked: that day every version is looked
# for, also one out for over a month (the ticket: 「上線那次所有版本先全部找一次」).
SINCE = date(2026, 12, 11)
OUTCOMES = ("found", "not_sold", "unavailable", "rate_limited")
TAIPEI = ZoneInfo("Asia/Taipei")
_APPLICATION = re.compile(r"0[14]00[0-9a-f]{12}")
_NSUID = re.compile(r"7001\d{10}")
_TITLE_PATH = re.compile(r"/(HK|JP)/[a-z]{2}/titles/(7001\d{10})")
_REDIRECTS = {301, 302, 303, 307, 308}


def _stamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.utcoffset() is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _day(value):
    stamp = _stamp(value)
    return stamp.astimezone(TAIPEI).date() if stamp else None


def searching(day, today):
    """Whether a version without a product is still looked for: until SEARCH_DAYS
    after its day on the game page; without a day, until it has one; on or before
    SINCE's day, every version."""
    return day is None or today <= SINCE or (today - day).days <= SEARCH_DAYS


def _valid_answer(entry, now):
    """A region's answer for a program ID: its title ID there (None: not sold, or
    not answered yet), when it answered and when it was last asked."""
    if not isinstance(entry, dict) or set(entry) != {"nsuid", "checked_at", "attempted_at"}:
        return None
    nsuid, checked, attempted = entry["nsuid"], entry["checked_at"], _stamp(entry["attempted_at"])
    if (not attempted or attempted > now
            or (nsuid is not None and not (isinstance(nsuid, str) and _NSUID.fullmatch(nsuid)))
            or (checked is not None and (not _stamp(checked) or _stamp(checked) > attempted))
            or (nsuid is not None and checked is None)):
        return None
    return dict(entry)


def _valid_page(entry, now):
    """A product's Hong Kong page check: sold (None until it answered), the
    page's name when it was read for it, when it answered, when last asked."""
    if not isinstance(entry, dict) or set(entry) != {"sold", "title", "checked_at", "attempted_at"}:
        return None
    sold, title, checked, attempted = entry["sold"], entry["title"], entry["checked_at"], _stamp(entry["attempted_at"])
    if (not attempted or attempted > now or sold not in (True, False, None) or (sold is None) != (checked is None)
            or (checked is not None and (not _stamp(checked) or _stamp(checked) > attempted))
            or (title is not None and (sold is not True or not isinstance(title, str)
                                       or not 0 < len(title.strip()) <= 240 or "\n" in title))):
        return None
    return dict(entry)


def validated_state(game, state, checked_at, applications=None, nsuids=()):
    """The stored answers for the program IDs the game's US eShop pages give today
    (applications: {platform: [program IDs]}) and the page checks of the products
    in nsuids (its bound ones; those the program IDs found are kept too), or None."""
    now = _stamp(checked_at)
    if (not now or not isinstance(state, dict) or not isinstance(game, dict) or type(game.get("id")) is not int
            or state.get("igdb_id") != game["id"] or not isinstance(state.get("apps"), dict)
            or not isinstance(state.get("pages"), dict)):
        return None
    wanted = {application for values in (applications or {}).values() for application in values}
    apps = {}
    for application, regions in sorted(state["apps"].items()):
        if application not in wanted or not isinstance(regions, dict) or set(regions) - set(REGIONS):
            continue
        answers = {region: answer for region in REGIONS
                   if (answer := _valid_answer(regions.get(region), now)) is not None}
        if answers:
            apps[application] = answers
    kept = set(nsuids) | {answers["HK"]["nsuid"] for answers in apps.values() if (answers.get("HK") or {}).get("nsuid")}
    pages = {nsuid: page for nsuid, entry in sorted(state["pages"].items())
             if nsuid in kept and (page := _valid_page(entry, now)) is not None}
    return {"igdb_id": game["id"], "apps": apps, "pages": pages} if apps or pages else None


def answer(state, application, region):
    """The region's stored answer for the program ID, or None."""
    return (((state or {}).get("apps") or {}).get(application) or {}).get(region)


def found(state, applications, region):
    """{platform: the title ID the version's program ID found in the region}
    (applications: {platform: [program IDs]}; the first one found)."""
    result = {}
    for platform, values in (applications or {}).items():
        for application in values:
            if nsuid := (answer(state, application, region) or {}).get("nsuid"):
                result.setdefault(platform, nsuid)
    return result


def found_at(state, applications, region):
    """{platform: when the region's title ID was found} for found()."""
    result = {}
    for platform, values in (applications or {}).items():
        for application in values:
            current = answer(state, application, region) or {}
            if current.get("nsuid"):
                result.setdefault(platform, current["checked_at"])
    return result


def is_due(state, application, region, day, today, has_product):
    """Whether to ask the region for the program ID today.

    Never answered: whatever the version's day (the next day after an ask that
    got no answer). Found: never again. Otherwise only while the version has no
    product of that region (has_product) and is looked for (searching): daily
    from NEAR_WINDOW_DAYS before its day, else every FAR_INTERVAL_DAYS; an
    unanswered ask the next day.
    """
    current = answer(state, application, region)
    if current is None:
        return True
    attempted = _day(current["attempted_at"])
    if current["checked_at"] is None:
        return attempted < today
    if current["nsuid"] or has_product or not searching(day, today):
        return False
    if _stamp(current["checked_at"]) < _stamp(current["attempted_at"]):
        return attempted < today
    near = day is not None and (day - today).days <= NEAR_WINDOW_DAYS
    return (today - _day(current["checked_at"])).days >= (1 if near else FAR_INTERVAL_DAYS)


def page(state, nsuid):
    return ((state or {}).get("pages") or {}).get(nsuid)


def sold(state, nsuid):
    """Whether Hong Kong's eShop sells the product: True, False, or None (not answered)."""
    return (page(state, nsuid) or {}).get("sold")


def page_due(state, nsuid, today):
    """A bound product's page: never checked, an unanswered check the next day,
    an answered one after PAGE_DAYS."""
    current = page(state, nsuid)
    if current is None:
        return True
    if current["checked_at"] is None or _stamp(current["checked_at"]) < _stamp(current["attempted_at"]):
        return _day(current["attempted_at"]) < today
    return (today - _day(current["checked_at"])).days >= PAGE_DAYS


def title_due(state, nsuid, today):
    """A product the redirect found that no Nintendo Taiwan page lists today: its
    page is read for its name until it gives one, once a day; a page Hong Kong
    does not sell has none to give until its next check."""
    current = page(state, nsuid)
    if current is None:
        return True
    if current["title"] is not None or current["sold"] is False and not page_due(state, nsuid, today):
        return False
    return _day(current["attempted_at"]) < today


def app_row(platform, nsuid, title):
    """A product the redirect found, as a nintendo_official.products row, for a
    product no Nintendo Taiwan page lists today: no Taiwan day, no code; its
    name only, which no other game's name claims (keys)."""
    return {"platform": platform, "nsuid": nsuid, "titles": [title], "codes": [], "keys": set(), "taiwan": None,
            "languages": None, "days": [], "tw_title": None, "hk_title": None, "sources": []}


def _base(state, game):
    return {"igdb_id": game["id"], "apps": deepcopy((state or {}).get("apps") or {}),
            "pages": deepcopy((state or {}).get("pages") or {})}


def merge_answer(state, game, application, region, read, checked_at):
    """The state after asking the region for the program ID (NintendoAppClient.locate).
    An answer replaces the region's; no answer keeps it for the next day; an ask
    the budget did not reach changes nothing."""
    if read["status"] == "budget_exhausted":
        return state
    result = _base(state, game)
    previous = result["apps"].get(application, {}).get(region)
    if read["status"] == "ok":
        current = {"nsuid": read["nsuid"], "checked_at": checked_at, "attempted_at": checked_at}
    else:
        current = {"nsuid": None, "checked_at": None, **(previous or {}), "attempted_at": checked_at}
    result["apps"].setdefault(application, {})[region] = current
    return result


def merge_page(state, game, nsuid, read, checked_at):
    """The state after a product's Hong Kong page check (NintendoAppClient.page).
    A sold page keeps the name read before when this check did not read one."""
    if read["status"] == "budget_exhausted":
        return state
    result = _base(state, game)
    previous = result["pages"].get(nsuid)
    if read["status"] == "ok":
        title = read.get("title") if read["sold"] else None
        if read["sold"] and title is None and previous and previous.get("sold"):
            title = previous.get("title")
        current = {"sold": read["sold"], "title": title, "checked_at": checked_at, "attempted_at": checked_at}
    else:
        current = {"sold": None, "title": None, "checked_at": None, **(previous or {}), "attempted_at": checked_at}
    result["pages"][nsuid] = current
    return result


def summary(due_count, reads, page_reads, request_count, versions, sale_check=None):
    """The receipt: today's asks (outcomes; HK/JP found and not sold), page checks,
    whether the Hong Kong eShop still sells the products found that no page lists
    (sale_check: the price service asked about them before they are first bound;
    ended: no longer sold, not used), and the published versions by how their
    Taiwan and Hong Kong product was matched (matched_by; unknown: matched before
    bindings kept it) and whether one is found, still looked for or no longer
    (asia; versions: [(platform, the bound product or None, searching)])."""
    outcomes = {region: {} for region in REGIONS}
    for region, read in reads:
        key = ("found" if read["nsuid"] else "not_sold") if read["status"] == "ok" else read["status"]
        outcomes[region][key] = outcomes[region].get(key, 0) + 1
    pages = {}
    for read in page_reads:
        key = ("sold" if read["sold"] else "not_sold") if read["status"] == "ok" else read["status"]
        pages[key] = pages.get(key, 0) + 1
    matched = {platform: {"app": 0, "code": 0, "name": 0, "unknown": 0} for platform in PLATFORMS}
    asia = {platform: {"found": 0, "searching": 0, "stopped": 0} for platform in PLATFORMS}
    for platform, product, looking in versions:
        if product is not None:
            basis = product.get("matched_by")
            matched[platform][basis if basis in {"app", "code", "name"} else "unknown"] += 1
        asia[platform]["found" if product is not None else "searching" if looking else "stopped"] += 1
    return {"source": APPS_URL.format("<program ID>", "<HK|JP>"), "due_count": due_count,
            "request_count": request_count,
            "outcomes": {region: dict(sorted(values.items())) for region, values in outcomes.items()},
            "pages": dict(sorted(pages.items())),
            "sale_check": sale_check or {"status": "ok", "asked": 0, "ended": 0},
            "matched_by": matched, "asia": asia}


class NintendoAppClient:
    """Nintendo's program ID redirects and Hong Kong eShop product pages: at most
    MAX_REQUESTS a run and MAX_SECONDS spent on them, a pause between them,
    redirects not followed, no retries."""
    def __init__(self, session=None, *, max_requests=MAX_REQUESTS, max_seconds=MAX_SECONDS, pause=PAUSE_SECONDS,
                 sleep=time.sleep, clock=time.monotonic):
        self.session = session or requests.Session()
        self._owns_session = session is None
        if self._owns_session:
            self.session.trust_env = False
        self.max_requests, self.max_seconds, self.pause, self.sleep, self.clock = (
            max_requests, max_seconds, pause, sleep, clock)
        self.request_count, self.stopped, self.seconds = 0, None, 0.0

    def _get(self, url, **options):
        """The response, or why there is none: budget_exhausted, rate_limited or unavailable."""
        if self.stopped:
            return self.stopped
        if self.request_count >= self.max_requests or self.seconds >= self.max_seconds:
            return "budget_exhausted"
        start = self.clock()
        try:
            if self.request_count:
                self.sleep(self.pause)
            self.request_count += 1
            response = self.session.get(url, timeout=TIMEOUT_SECONDS, allow_redirects=False, **options)
        except requests.RequestException:
            return "unavailable"
        finally:
            self.seconds += self.clock() - start
        if response.status_code == 429:
            response.close()
            self.stopped = "rate_limited"
            return "rate_limited"
        return response

    def locate(self, application, region):
        """{"status": ok|unavailable|rate_limited|budget_exhausted, "nsuid": the
        region's title ID for the program ID, or None (not sold there)}."""
        if not isinstance(application, str) or not _APPLICATION.fullmatch(application) or region not in REGIONS:
            return {"status": "unavailable", "nsuid": None}
        url = APPS_URL.format(application, region)
        response = self._get(url)
        if isinstance(response, str):
            return {"status": response, "nsuid": None}
        try:
            status, location = response.status_code, response.headers.get("Location")
        finally:
            response.close()
        if status in _REDIRECTS and isinstance(location, str):
            target = urlsplit(urljoin(url, location))
            match = _TITLE_PATH.fullmatch(target.path)
            if target.scheme == "https" and target.hostname == "ec.nintendo.com" and match and match[1] == region:
                return {"status": "ok", "nsuid": match[2]}
            return {"status": "ok", "nsuid": None}  # Elsewhere (Hong Kong's software list): not sold there.
        if status == 404:
            return {"status": "ok", "nsuid": None}  # Japan: not sold there.
        return {"status": "unavailable", "nsuid": None}

    def page(self, nsuid, platform, title=False):
        """A product's Hong Kong eShop page: {"status": ok|unavailable|rate_limited|
        budget_exhausted, "sold": True (200) or False (404), "title": its game's
        name when asked for (title) and the page gives one, else None}."""
        url = title_url(nsuid)
        if url is None or platform not in PLATFORMS:
            return {"status": "unavailable", "sold": None, "title": None}
        response = self._get(url, stream=True)
        if isinstance(response, str):
            return {"status": response, "sold": None, "title": None}
        start = self.clock()  # reading the body counts toward MAX_SECONDS too
        try:
            if response.status_code == 404:
                return {"status": "ok", "sold": False, "title": None}
            if response.status_code != 200:
                return {"status": "unavailable", "sold": None, "title": None}
            if not title:
                return {"status": "ok", "sold": True, "title": None}
            chunks, size = [], 0
            for chunk in response.iter_content(chunk_size=16384):
                size += len(chunk)
                if size > MAX_BYTES:
                    return {"status": "unavailable", "sold": None, "title": None}
                chunks.append(chunk)
            charset = re.search(r"charset\s*=\s*[\"']?([a-zA-Z0-9_-]+)", response.headers.get("Content-Type", ""), re.I)
            html = b"".join(chunks).decode(charset[1] if charset else "utf-8")
        except (requests.RequestException, UnicodeError, LookupError):
            return {"status": "unavailable", "sold": None, "title": None}
        finally:
            response.close()
            self.seconds += self.clock() - start
        return {"status": "ok", "sold": True, "title": product_title(html, platform=platform)}

    def close(self):
        if self._owns_session:
            self.session.close()
