"""Nintendo software codes for NS and NS2 games, from the US eShop pages IGDB links.

The owner (2026-12-05): find a game's Nintendo products by software code first,
in Japan and in Taiwan, and by name only when no code finds them; a game neither
finds keeps being looked for as IGDB adds or changes its eShop link.

IGDB links many Switch games to their US eShop page
(https://www.nintendo.com/us/store/products/<slug>/). The page's own product, in
its Next.js data, has a product code such as "BEEPAA2RA": the hardware (HAC
Switch, BEE Switch 2), P, and the five-character software code (AA2RA) that
Nintendo Japan's search (icode) and Nintendo Taiwan's site data (softCode) give
too. The first four characters name the software; the last can differ between
the versions for other regions or languages (Hela is AA2RA in the US, AA2RB in
Japan). A Switch 2 Edition keeps the Switch game's code (Xenoblade 3 is AZ3HA on
both), so a code is matched on either hardware.

Each link is read once and its codes are kept while IGDB links that page. IGDB
is read every day, so a link it adds or changes is read the same day. A page
that did not answer is read again the next day; one without a code (gone, or no
product code) after MISSING_RETRY_DAYS. At most MAX_REQUESTS pages a run and
MAX_SECONDS spent on them (pauses included: on 2026-12-10 the pages took up to 12
seconds each, and the first run with program IDs reads every page once more), with
a pause between them; what they do not reach is read the next run. A 429 stops the
run's reads.

The same product lists the languages it supports (supportedLanguages; the page
shows them as 「Supported languages」). The owner (2026-12-08, Hitman:
Absolution's Switch version, sold in neither Taiwan, Hong Kong nor Japan): when
Nintendo Taiwan, the Hong Kong eShop and the Japan eShop give a version no
languages, the US eShop's list is the last source (apply_languages). A page read
before its languages were kept is read once more; one whose product lists none
is read again after LANGUAGE_RETRY_DAYS. A page that is gone keeps its codes.

The owner (2026-12-08, Wish Upon A Llama, out on consoles the next day with
only IGDB's page as its shop): a version sold in neither Taiwan, Hong Kong nor
Japan, for a game IGDB links no Nintendo page to, is looked for on the US eShop
by name. Its page's address is the name's words and the hardware's
(<name>-switch, <name>-switch-2; a Switch 2 Edition
<name>-nintendo-switch-2-edition-switch-2), read like a linked page (guesses).
Its product must be the game: a full game (a P code) for that hardware, titled
with one of the game's names, out within a year of the version's day
(accept_guess). The page found is the version's shop after Hong Kong's and
Japan's (store_links), and its codes and languages count as a linked page's. It
is looked for until GUESS_AFTER_DAYS after the version's day: daily from
NEAR_WINDOW_DAYS before that day, every FAR_INTERVAL_DAYS before then.

The page's product also gives its program ID (applicationId; 2026-12-10,
ticket 任天堂港日eShop程式ID對應): one per software, shared by the Hong Kong and
Japan eShops' products of the same software (nintendo_apps). A Switch program
ID starts 0100, a Switch 2 one 0400; a Nintendo Switch 2 Edition's page gives
the Switch game's (version_applications leaves it out). A page with a code
read before program IDs were kept is read once more.

And its US eShop product ID (nsuid; 2026-12-22), to ask when the version went
on sale there (nintendo_launch). Read once more for it in the same way.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta
import json
import re
import time
import unicodedata
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

from . import nintendo_japan, nintendo_taiwan
from .languages import support_entry

FIELD = "nintendo_codes"
SOURCE = "https://www.nintendo.com/us/store/"
STORE_URL = "https://www.nintendo.com/us/store/products/{}/"
MAX_REQUESTS = 120
MAX_SECONDS = 240
PAUSE_SECONDS = 1.0
TIMEOUT_SECONDS = 20
MAX_BYTES = 3_000_000
MISSING_RETRY_DAYS = 7
LANGUAGE_RETRY_DAYS = 7
MAX_LINKS = 4
MAX_CODES = 4
MAX_LANGUAGES = 40
ANSWERS = {"ok", "missing"}
SOURCE_NAME = "任天堂 eShop 美國"
# The version a product is for, by its product code's hardware.
HARDWARE = {"HAC": "NS", "BEE": "NS2"}
# A version's US eShop page by name: the address's last words for its hardware;
# a Switch 2 Edition's, for a game on both (guesses).
GUESS_SUFFIXES = {"NS": ("switch",), "NS2": ("switch-2", "nintendo-switch-2-edition-switch-2")}
# Looked for until this many days after the version's day, that day included,
# like a Taiwan or Hong Kong product (nintendo_apps.SEARCH_DAYS); daily from NEAR_WINDOW_DAYS
# before it, every FAR_INTERVAL_DAYS before then or with no day.
GUESS_AFTER_DAYS = 30
NEAR_WINDOW_DAYS, FAR_INTERVAL_DAYS = nintendo_japan.NEAR_WINDOW_DAYS, nintendo_japan.FAR_INTERVAL_DAYS
# A product this far from the version's day (or, with none, this old) is another game.
GUESS_MAX_DAYS = nintendo_japan.MAX_DAYS_FROM_IGDB
NINTENDO_DOMAINS = ("nintendo.com", "nintendo.co.jp", "nintendo.com.hk")
# The US eShop's language names (lower case), as the site's language codes. A
# list with a name not here is partial: the site cannot name it.
LANGUAGE_CODES = {
    "english": "en", "american english": "en", "british english": "en", "english (us)": "en", "english (uk)": "en",
    "japanese": "ja", "korean": "ko", "german": "de", "italian": "it", "dutch": "nl", "russian": "ru",
    "french": "fr", "canadian french": "fr", "french (canada)": "fr",
    "spanish": "es", "latin american spanish": "es-419", "spanish (latin america)": "es-419",
    "portuguese": "pt", "brazilian portuguese": "pt-BR", "portuguese (brazil)": "pt-BR",
    "simplified chinese": "zh-Hans", "chinese (simplified)": "zh-Hans",
    "traditional chinese": "zh-Hant", "chinese (traditional)": "zh-Hant", "chinese": "zh",
    "polish": "pl", "czech": "cs", "ukrainian": "uk", "arabic": "ar", "thai": "th", "turkish": "tr",
    "hungarian": "hu", "swedish": "sv", "danish": "da", "finnish": "fi", "norwegian": "no", "romanian": "ro",
    "bulgarian": "bg", "greek": "el", "vietnamese": "vi", "indonesian": "id",
}
TAIPEI = ZoneInfo("Asia/Taipei")
_PATH = re.compile(r"/(?:us/|US/)?store/products/([a-z0-9][a-z0-9-]{0,150})/?|/games/detail/([a-z0-9][a-z0-9-]{0,150})/?")
_PRODUCT_CODE = re.compile(r"(?:HAC|BEE)P[A-Z0-9]{5}")
_APPLICATION = re.compile(r"0[14]00[0-9a-f]{12}")
_NSUID = re.compile(r"7001\d{10}")
# A version's own program IDs start so (a Switch 2 Edition's page gives a Switch one).
APPLICATION_PREFIXES = {"NS": "0100", "NS2": "0400"}
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S)
_RELEASE_DAY = re.compile(r"(\d{4}-\d{2}-\d{2})(?:T[0-9:.]+(?:Z|[+-]\d{2}:\d{2}))?")
_MARKS = str.maketrans("", "", "™®©℠")


def _stamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.utcoffset() is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _day(value):
    stamp = _stamp(value)
    return stamp.astimezone(TAIPEI).date() if stamp else None


def store_url(url):
    """The US eShop product page an IGDB link names, or None."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except (AttributeError, TypeError, ValueError):
        return None
    if (parts.scheme != "https" or parts.hostname not in {"www.nintendo.com", "nintendo.com"}
            or port is not None or parts.username or parts.password):
        return None
    match = _PATH.fullmatch(parts.path)
    return STORE_URL.format(match[1] or match[2]) if match else None


def links(game, guessed=()):
    """The US eShop pages IGDB links for the game, in IGDB's order, then the
    pages guessed from its name (guessed: their URLs)."""
    result = []
    for row in (game or {}).get("websites") or []:
        url = store_url(row.get("url")) if isinstance(row, dict) else None
        if url and url not in result:
            result.append(url)
    result = result[:MAX_LINKS]
    return result + [url for url in guessed if url not in result]


def slug(name):
    """A title's words as the US eShop's addresses give them:
    "Hela: of Mice & Magic" -> "hela-of-mice-and-magic" (& and, + plus;
    accents, apostrophes and trademark signs dropped)."""
    if not isinstance(name, str):
        return ""
    text = unicodedata.normalize("NFKD", name.translate(_MARKS)).encode("ascii", "ignore").decode().lower()
    text = text.replace("&", " and ").replace("+", " plus ").replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _nintendo_page(url):
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except (AttributeError, TypeError, ValueError):
        return False
    return any(host == domain or host.endswith("." + domain) for domain in NINTENDO_DOMAINS)


def guesses(game, platforms):
    """{url: platform}: the US eShop pages the game's NS/NS2 versions (of
    platforms) would have by IGDB's name; none when IGDB links any Nintendo
    page to the game. A Switch 2 version's page, or its Switch 2 Edition's when
    the game is on Switch too."""
    if not isinstance(game, dict) or any(isinstance(row, dict) and _nintendo_page(row.get("url"))
                                         for row in game.get("websites") or []):
        return {}
    words, result = slug(game.get("name")), {}
    for platform in ("NS", "NS2"):
        if not words or platform not in platforms:
            continue
        suffixes = GUESS_SUFFIXES[platform] if platform == "NS" or "NS" in platforms else GUESS_SUFFIXES[platform][:1]
        for suffix in suffixes:
            url = store_url(STORE_URL.format(words + "-" + suffix))
            if url and url not in result:
                result[url] = platform
    return result



def software_code(product_code):
    """"BEEPAA2RA" -> "AA2RA"."""
    return product_code[4:]


def _names(value):
    """A product's language names as its page lists them, or None."""
    if not isinstance(value, list) or not 0 < len(value) <= MAX_LANGUAGES:
        return None
    names = []
    for name in value:
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 60:
            return None
        if name.strip() not in names:
            names.append(name.strip())
    return names


def parse_codes(html, url):
    """The product codes of the page's own product ([] when it has none), or
    None when the page has no product data at all."""
    found = parse_product(html, url)
    return None if found is None else found["codes"]


def parse_product(html, url):
    """{"codes": the page's own product codes, "languages": {code: the language
    names its product lists}, "titles": {code: its name}, "days": {code: its
    release day}, "applications": {code: its program ID}, "nsuids": {code: its US
    eShop product ID}}, or None when the page has no product data at all."""
    found = _NEXT_DATA.search(html) if isinstance(html, str) else None
    if not found:
        return None
    try:
        data = json.loads(found[1])
    except ValueError:
        return None
    props = data.get("props") if isinstance(data, dict) else None
    page = props.get("pageProps") if isinstance(props, dict) else None
    state = page.get("initialApolloState") if isinstance(page, dict) else None
    if not isinstance(state, dict):
        return None
    key = url.rstrip("/").rsplit("/", 1)[-1]
    codes, languages, titles, days, applications, nsuids = [], {}, {}, {}, {}, {}
    for value in state.values():
        if isinstance(value, dict) and value.get("__typename") == "Product" and value.get("urlKey") == key:
            code = value.get("productCode")
            if isinstance(code, str) and _PRODUCT_CODE.fullmatch(code):
                if code not in codes:
                    codes.append(code)
                names = _names(value.get("supportedLanguages"))
                if names and code not in languages:
                    languages[code] = names
                title = value.get("name")
                if isinstance(title, str) and 0 < len(title.strip()) <= 240 and code not in titles:
                    titles[code] = " ".join(title.split())
                if code not in days and (day := _release_day(value.get("releaseDate"))):
                    days[code] = day
                application = value.get("applicationId")
                if code not in applications and isinstance(application, str) and _APPLICATION.fullmatch(application):
                    applications[code] = application
                nsuid = value.get("nsuid")
                if code not in nsuids and isinstance(nsuid, str) and _NSUID.fullmatch(nsuid):
                    nsuids[code] = nsuid
    if len(codes) > MAX_CODES:
        return None
    return {"codes": sorted(codes), "languages": {code: languages[code] for code in sorted(languages)},
            "titles": {code: titles[code] for code in sorted(titles)}, "days": {code: days[code] for code in sorted(days)},
            "applications": {code: applications[code] for code in sorted(applications)},
            "nsuids": {code: nsuids[code] for code in sorted(nsuids)}}


def _release_day(value):
    match = _RELEASE_DAY.fullmatch(value) if isinstance(value, str) else None
    try:
        return date.fromisoformat(match[1]).isoformat() if match else None
    except ValueError:
        return None


def _valid_entry(entry, now):
    # A read from before the languages were kept (2026-12-08) has none; one from
    # before the program IDs were (2026-12-10), none of those; nor US product IDs
    # before 2026-12-22.
    if not isinstance(entry, dict) or set(entry) - {"languages", "applications", "nsuids"} != {"codes", "checked_at", "attempted_at"}:
        return None
    codes, checked, attempted = entry["codes"], entry["checked_at"], _stamp(entry["attempted_at"])
    if (not isinstance(codes, list) or len(codes) > MAX_CODES or len(set(codes)) != len(codes)
            or any(not isinstance(code, str) or not _PRODUCT_CODE.fullmatch(code) for code in codes)
            or not attempted or attempted > now
            or (checked is not None and (not _stamp(checked) or _stamp(checked) > attempted))
            or (codes and checked is None)):
        return None
    result = {"codes": list(codes), "checked_at": checked, "attempted_at": entry["attempted_at"]}
    if "languages" in entry:
        languages = entry["languages"]
        if (checked is None or not isinstance(languages, dict) or set(languages) - set(codes)
                or any(_names(names) != names for names in languages.values())):
            return None
        result["languages"] = deepcopy(languages)
    if "applications" in entry:
        applications = entry["applications"]
        if (checked is None or not isinstance(applications, dict) or set(applications) - set(codes)
                or any(not isinstance(value, str) or not _APPLICATION.fullmatch(value) for value in applications.values())):
            return None
        result["applications"] = dict(applications)
    if "nsuids" in entry:
        nsuids = entry["nsuids"]
        if (checked is None or not isinstance(nsuids, dict) or set(nsuids) - set(codes)
                or any(not isinstance(value, str) or not _NSUID.fullmatch(value) for value in nsuids.values())):
            return None
        result["nsuids"] = dict(nsuids)
    return result


def validated_state(game, state, checked_at, guessed=None):
    """The stored reads for the links IGDB has today and the pages guessed
    from the game's name (guessed: {url: platform}; a guessed page's codes are
    that version's hardware), or None."""
    guessed = guessed or {}
    now = _stamp(checked_at)
    if (not now or not isinstance(state, dict) or not isinstance(game, dict) or type(game.get("id")) is not int
            or state.get("igdb_id") != game["id"] or not isinstance(state.get("links"), dict)):
        return None
    result = {}
    for url in links(game, guessed):
        entry = _valid_entry(state["links"].get(url), now)
        if entry and url in guessed and any(HARDWARE.get(code[:3]) != guessed[url] for code in entry["codes"]):
            entry = None
        if entry:
            result[url] = entry
    return {"igdb_id": game["id"], "links": result} if result else None


def due_links(game, state, today, guessed=None, days=None):
    """The game's links to read today: new ones, ones that did not answer
    (the next day), ones without a code (after MISSING_RETRY_DAYS); a page with
    a code once more when it was read before its languages, program IDs or US
    product ID were kept, and again after LANGUAGE_RETRY_DAYS while its product lists no languages.

    guessed: {url: platform}, the pages guessed for the versions with no
    other shop; days: {platform: the version's day, or None}. A guessed
    page is read until GUESS_AFTER_DAYS after its version's day; one without
    the game daily from NEAR_WINDOW_DAYS before that day, else every
    FAR_INTERVAL_DAYS."""
    guessed, days = guessed or {}, days or {}
    entries = (state or {}).get("links") or {}
    due = []
    for url in links(game, guessed):
        entry, day = entries.get(url), days.get(guessed.get(url))
        if url in guessed and day is not None and (today - day).days > GUESS_AFTER_DAYS:
            continue  # A month after the version's day: no longer looked for.
        if not entry:
            due.append(url)
            continue
        checked, attempted = _day(entry["checked_at"]), _day(entry["attempted_at"])
        unanswered = entry["checked_at"] is None or _stamp(entry["checked_at"]) < _stamp(entry["attempted_at"])
        if unanswered:
            if attempted < today:
                due.append(url)
        elif entry["codes"]:
            # A code stays while IGDB links the page; its languages are read until it lists
            # some, and its program IDs and US product ID once.
            if "languages" not in entry or "applications" not in entry or "nsuids" not in entry or (
                    not any(entry["languages"].values()) and (today - checked).days >= LANGUAGE_RETRY_DAYS):
                due.append(url)
        elif url in guessed:
            near = day is not None and (day - today).days <= NEAR_WINDOW_DAYS
            if (today - checked).days >= (1 if near else FAR_INTERVAL_DAYS):
                due.append(url)
        elif (today - checked).days >= MISSING_RETRY_DAYS:
            due.append(url)
    return due


def merge(state, game, reads, checked_at, guessed=()):
    """The game's next state from this run's reads ({url: read}), for the
    links IGDB has today and the pages guessed from its name (guessed)."""
    previous = (state or {}).get("links") or {}
    result = {}
    for url in links(game, guessed):
        entry, read = deepcopy(previous.get(url)), reads.get(url)
        if read and read["status"] == "missing" and entry and entry["codes"]:
            # Gone or moved since its code was read: the code stays while IGDB links
            # the page (or the game's name leads to it).
            entry = {**entry, "languages": entry.get("languages") or {},
                     "applications": entry.get("applications") or {}, "nsuids": entry.get("nsuids") or {},
                     "checked_at": checked_at, "attempted_at": checked_at}
        elif read and read["status"] in ANSWERS:
            entry = {"codes": list(read["codes"]), "languages": deepcopy(read.get("languages") or {}),
                     "applications": dict(read.get("applications") or {}),
                     "nsuids": dict(read.get("nsuids") or {}),
                     "checked_at": checked_at, "attempted_at": checked_at}
        elif read and read["status"] in {"unavailable", "rate_limited"}:
            entry = {"codes": [], "checked_at": None, **(entry or {}), "attempted_at": checked_at}
        if entry:
            result[url] = entry
    return {"igdb_id": game["id"], "links": result} if result else None


def codes(state):
    """The game's software codes (five characters) from its links."""
    return {software_code(code) for entry in ((state or {}).get("links") or {}).values() for code in entry["codes"]}


def version_codes(state):
    """{platform: the software codes of that version's products}, by each product
    code's hardware (HAC Switch, BEE Switch 2)."""
    result = {}
    for entry in ((state or {}).get("links") or {}).values():
        for code in entry["codes"]:
            if platform := HARDWARE.get(code[:3]):
                result.setdefault(platform, set()).add(software_code(code))
    return result


def version_applications(state):
    """{platform: the program IDs of that version's own products}: by each
    product code's hardware, a Switch one (0100…) for NS, a Switch 2 one
    (0400…) for NS2. A Nintendo Switch 2 Edition's page gives the Switch game's
    program ID for its Switch 2 product code: it is no Switch 2 version's own
    (it leads to the Switch product), so it is left out."""
    result = {}
    for entry in ((state or {}).get("links") or {}).values():
        for code, application in (entry.get("applications") or {}).items():
            platform = HARDWARE.get(code[:3])
            if platform and application.startswith(APPLICATION_PREFIXES[platform]):
                result.setdefault(platform, set()).add(application)
    return {platform: sorted(values) for platform, values in result.items()}


def version_nsuids(state):
    """{platform: the version's US eShop product ID}, by its product code's hardware;
    none for a version its pages give two for."""
    result = {}
    for entry in ((state or {}).get("links") or {}).values():
        for code, nsuid in (entry.get("nsuids") or {}).items():
            if platform := HARDWARE.get(code[:3]):
                result.setdefault(platform, set()).add(nsuid)
    return {platform: next(iter(values)) for platform, values in result.items() if len(values) == 1}


def accept_guess(read, game, platform, day, today):
    """A guessed page's read as it counts: its product is the game's version
    when each of its codes is a full game for the version's hardware, its name
    (when the page gives one) is one of the game's names (a Switch 2 version's
    also with 「Nintendo Switch 2 Edition」), and its day (when given) is within
    GUESS_MAX_DAYS of the version's day (day), or with none not over a year
    before today. Anything else is a page without the game: missing."""
    if read.get("status") != "ok":
        return read
    hardware = next(prefix for prefix, code in HARDWARE.items() if code == platform)
    names = nintendo_taiwan.game_keys(game, {})
    for code in read["codes"]:
        title, released = (read.get("titles") or {}).get(code), (read.get("days") or {}).get(code)
        released = date.fromisoformat(released) if released else None
        if (not code.startswith(hardware)
                or (title is not None and not nintendo_japan.product_keys({"title": title, "platform": platform}) & names)
                or (released and day is not None and abs((released - day).days) > GUESS_MAX_DAYS)
                or (released and day is None and released < today - timedelta(days=GUESS_MAX_DAYS))):
            return {"status": "missing", "codes": []}
    return read


def store_links(state):
    """{platform: the first of the game's US eShop pages (IGDB's, then the
    guessed ones) whose product is that version, by its code's hardware}."""
    result = {}
    for url, entry in ((state or {}).get("links") or {}).items():
        for code in entry["codes"]:
            if platform := HARDWARE.get(code[:3]):
                result.setdefault(platform, url)
    return result


def us_store_page(url):
    """Whether a link is a US eShop product page (www.nintendo.com/us/store/products/…)."""
    try:
        parts = urlsplit(url)
    except (AttributeError, TypeError, ValueError):
        return False
    return (parts.scheme == "https" and parts.hostname in {"www.nintendo.com", "nintendo.com"}
            and parts.path.startswith("/us/store/products/"))


def _language_codes(names):
    """(The site's codes for a product's language names, whether it names every one)."""
    known = [LANGUAGE_CODES.get(" ".join(name.lower().split())) for name in names]
    return list(dict.fromkeys(code for code in known if code)), all(known)


def apply_languages(languages, state):
    """NS/NS2 languages from the US eShop pages IGDB links, where nothing else gives them.

    After Nintendo Taiwan, the Hong Kong eShop and the Japan eShop (the owner,
    2026-12-08: 「最後的網是日本 eShop，再多補一個網加上美國 eShop」). A product
    goes with the version its product code names (HAC Switch, BEE Switch 2); its
    list is complete when the site can name every language on it, else partial.
    The pages IGDB links for one version must agree, or none is used. Returns
    the platforms filled.
    """
    found = {}
    for url, entry in ((state or {}).get("links") or {}).items():
        for code, names in sorted((entry.get("languages") or {}).items()):
            if (platform := HARDWARE.get(code[:3])) and (listed := _language_codes(names))[0]:
                found.setdefault(platform, []).append((listed, url, entry["checked_at"]))
    filled = []
    for platform in ("NS", "NS2"):
        existing, rows = languages.get(platform), found.get(platform)
        if existing is None or existing.get("status") != "unknown" or not rows:
            continue
        if any(listed != rows[0][0] for listed, _, _ in rows):
            continue  # The pages disagree.
        (codes_found, complete), url, checked = rows[0]
        languages[platform] = support_entry({
            "supported_languages": codes_found, "complete": complete, "region": "north_america",
            "source": SOURCE_NAME, "source_url": url, "checked_at": checked,
            "evidence_type": "official_product_languages"}, product=False)
        filled.append(platform)
    return filled


def summary(due_count, reads, states, request_count, guess_reads=()):
    """Today's reads (guess_reads: those of guessed pages, as they counted), the
    published games with a code, and those whose pages list languages."""
    outcomes, guess_outcomes = {}, {}
    for read in reads:
        outcomes[read["status"]] = outcomes.get(read["status"], 0) + 1
    for read in guess_reads:
        guess_outcomes[read["status"]] = guess_outcomes.get(read["status"], 0) + 1
    return {"source": SOURCE, "due_count": due_count, "request_count": request_count, "outcomes": outcomes,
            "guess_outcomes": guess_outcomes,
            "games_with_codes": sum(1 for state in states if codes(state)),
            "games_with_languages": sum(1 for state in states if any(
                any((entry.get("languages") or {}).values()) for entry in ((state or {}).get("links") or {}).values()))}


class NintendoCodeClient:
    """US eShop product pages: at most MAX_REQUESTS a run and MAX_SECONDS spent on
    them, a pause between them, no retries."""
    def __init__(self, session=None, *, max_requests=MAX_REQUESTS, max_seconds=MAX_SECONDS, pause=PAUSE_SECONDS,
                 sleep=time.sleep, clock=time.monotonic):
        self.session = session or requests.Session()
        self._owns_session = session is None
        if self._owns_session:
            self.session.trust_env = False
        self.max_requests, self.max_seconds, self.pause, self.sleep, self.clock = (
            max_requests, max_seconds, pause, sleep, clock)
        self.request_count, self.stopped, self.seconds = 0, None, 0.0

    def read(self, url):
        """{"status": ok|missing|unavailable|rate_limited|budget_exhausted, "codes": [...] or None}."""
        if self.stopped:
            return {"status": self.stopped, "codes": None}
        if self.request_count >= self.max_requests or self.seconds >= self.max_seconds:
            return {"status": "budget_exhausted", "codes": None}
        start = self.clock()
        try:
            return self._read(url)
        finally:
            self.seconds += self.clock() - start

    def _read(self, url):
        if self.request_count:
            self.sleep(self.pause)
        self.request_count += 1
        try:
            response = self.session.get(url, timeout=TIMEOUT_SECONDS)
        except requests.RequestException:
            return {"status": "unavailable", "codes": None}
        if response.status_code == 429:
            self.stopped = "rate_limited"
            return {"status": "rate_limited", "codes": None}
        if response.status_code in {404, 410}:
            return {"status": "missing", "codes": []}
        if response.status_code != 200 or len(response.content) > MAX_BYTES:
            return {"status": "unavailable", "codes": None}
        # A product page that moved elsewhere (the store's home, say) has no code.
        final = store_url(response.url)
        try:
            found = parse_product(response.text, final) if final else None
        except UnicodeError:
            return {"status": "unavailable", "codes": None}
        if not found or not found["codes"]:
            return {"status": "missing", "codes": []}
        return {"status": "ok", "codes": found["codes"], "languages": found["languages"],
                "titles": found["titles"], "days": found["days"], "applications": found["applications"],
                "nsuids": found["nsuids"]}

    def close(self):
        if self._owns_session:
            self.session.close()
