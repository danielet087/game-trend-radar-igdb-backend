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
product code) after MISSING_RETRY_DAYS. At most MAX_REQUESTS pages a run, with a
pause between them; a 429 stops the run's reads.

The same product lists the languages it supports (supportedLanguages; the page
shows them as 「Supported languages」). The owner (2026-12-08, Hitman:
Absolution's Switch version, sold in neither Taiwan, Hong Kong nor Japan): when
Nintendo Taiwan, the Hong Kong eShop and the Japan eShop give a version no
languages, the US eShop's list is the last source (apply_languages). A page read
before its languages were kept is read once more; one whose product lists none
is read again after LANGUAGE_RETRY_DAYS. A page that is gone keeps its codes.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
import re
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

from .languages import support_entry

FIELD = "nintendo_codes"
SOURCE = "https://www.nintendo.com/us/store/"
STORE_URL = "https://www.nintendo.com/us/store/products/{}/"
MAX_REQUESTS = 120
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
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S)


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


def links(game):
    """The US eShop pages IGDB links for the game, in IGDB's order."""
    result = []
    for row in (game or {}).get("websites") or []:
        url = store_url(row.get("url")) if isinstance(row, dict) else None
        if url and url not in result:
            result.append(url)
    return result[:MAX_LINKS]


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
    names its product lists}}, or None when the page has no product data at all."""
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
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    codes, languages = [], {}
    for value in state.values():
        if isinstance(value, dict) and value.get("__typename") == "Product" and value.get("urlKey") == slug:
            code = value.get("productCode")
            if isinstance(code, str) and _PRODUCT_CODE.fullmatch(code):
                if code not in codes:
                    codes.append(code)
                names = _names(value.get("supportedLanguages"))
                if names and code not in languages:
                    languages[code] = names
    if len(codes) > MAX_CODES:
        return None
    return {"codes": sorted(codes), "languages": {code: languages[code] for code in sorted(languages)}}


def _valid_entry(entry, now):
    # A read from before the languages were kept (2026-12-08) has none.
    if not isinstance(entry, dict) or set(entry) - {"languages"} != {"codes", "checked_at", "attempted_at"}:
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
    return result


def validated_state(game, state, checked_at):
    """The stored reads for the links IGDB has today, or None."""
    now = _stamp(checked_at)
    if (not now or not isinstance(state, dict) or not isinstance(game, dict) or type(game.get("id")) is not int
            or state.get("igdb_id") != game["id"] or not isinstance(state.get("links"), dict)):
        return None
    result = {}
    for url in links(game):
        entry = _valid_entry(state["links"].get(url), now)
        if entry:
            result[url] = entry
    return {"igdb_id": game["id"], "links": result} if result else None


def due_links(game, state, today):
    """The game's links to read today: new ones, ones that did not answer
    (the next day), ones without a code (after MISSING_RETRY_DAYS); a page with
    a code once more when it was read before its languages were kept, and
    again after LANGUAGE_RETRY_DAYS while its product lists none."""
    entries = (state or {}).get("links") or {}
    due = []
    for url in links(game):
        entry = entries.get(url)
        if not entry:
            due.append(url)
            continue
        checked, attempted = _day(entry["checked_at"]), _day(entry["attempted_at"])
        unanswered = entry["checked_at"] is None or _stamp(entry["checked_at"]) < _stamp(entry["attempted_at"])
        if unanswered:
            if attempted < today:
                due.append(url)
        elif entry["codes"]:
            # A code stays while IGDB links the page; its languages are read until it lists some.
            if "languages" not in entry or (not any(entry["languages"].values())
                                            and (today - checked).days >= LANGUAGE_RETRY_DAYS):
                due.append(url)
        elif (today - checked).days >= MISSING_RETRY_DAYS:
            due.append(url)
    return due


def merge(state, game, reads, checked_at):
    """The game's next state from this run's reads ({url: read}), for the links IGDB has today."""
    previous = (state or {}).get("links") or {}
    result = {}
    for url in links(game):
        entry, read = deepcopy(previous.get(url)), reads.get(url)
        if read and read["status"] == "missing" and entry and entry["codes"]:
            # Gone or moved since its code was read: the code stays while IGDB links the page.
            entry = {**entry, "languages": entry.get("languages") or {}, "checked_at": checked_at,
                     "attempted_at": checked_at}
        elif read and read["status"] in ANSWERS:
            entry = {"codes": list(read["codes"]), "languages": deepcopy(read.get("languages") or {}),
                     "checked_at": checked_at, "attempted_at": checked_at}
        elif read and read["status"] in {"unavailable", "rate_limited"}:
            entry = {"codes": [], "checked_at": None, **(entry or {}), "attempted_at": checked_at}
        if entry:
            result[url] = entry
    return {"igdb_id": game["id"], "links": result} if result else None


def codes(state):
    """The game's software codes (five characters) from its links."""
    return {software_code(code) for entry in ((state or {}).get("links") or {}).values() for code in entry["codes"]}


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


def summary(due_count, reads, states, request_count):
    """Today's reads, the published games with a code, and those whose pages list languages."""
    outcomes = {}
    for read in reads:
        outcomes[read["status"]] = outcomes.get(read["status"], 0) + 1
    return {"source": SOURCE, "due_count": due_count, "request_count": request_count, "outcomes": outcomes,
            "games_with_codes": sum(1 for state in states if codes(state)),
            "games_with_languages": sum(1 for state in states if any(
                any((entry.get("languages") or {}).values()) for entry in ((state or {}).get("links") or {}).values()))}


class NintendoCodeClient:
    """US eShop product pages: at most MAX_REQUESTS a run, a pause between them, no retries."""
    def __init__(self, session=None, *, max_requests=MAX_REQUESTS, pause=PAUSE_SECONDS, sleep=time.sleep):
        self.session = session or requests.Session()
        self._owns_session = session is None
        if self._owns_session:
            self.session.trust_env = False
        self.max_requests, self.pause, self.sleep = max_requests, pause, sleep
        self.request_count, self.stopped = 0, None

    def read(self, url):
        """{"status": ok|missing|unavailable|rate_limited|budget_exhausted, "codes": [...] or None}."""
        if self.stopped:
            return {"status": self.stopped, "codes": None}
        if self.request_count >= self.max_requests:
            return {"status": "budget_exhausted", "codes": None}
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
        return {"status": "ok", "codes": found["codes"], "languages": found["languages"]}

    def close(self):
        if self._owns_session:
            self.session.close()
