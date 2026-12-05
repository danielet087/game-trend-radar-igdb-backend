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

FIELD = "nintendo_codes"
SOURCE = "https://www.nintendo.com/us/store/"
STORE_URL = "https://www.nintendo.com/us/store/products/{}/"
MAX_REQUESTS = 120
PAUSE_SECONDS = 1.0
TIMEOUT_SECONDS = 20
MAX_BYTES = 3_000_000
MISSING_RETRY_DAYS = 7
MAX_LINKS = 4
MAX_CODES = 4
ANSWERS = {"ok", "missing"}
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


def parse_codes(html, url):
    """The product codes of the page's own product ([] when it has none), or
    None when the page has no product data at all."""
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
    codes = []
    for value in state.values():
        if isinstance(value, dict) and value.get("__typename") == "Product" and value.get("urlKey") == slug:
            code = value.get("productCode")
            if isinstance(code, str) and _PRODUCT_CODE.fullmatch(code) and code not in codes:
                codes.append(code)
    return sorted(codes) if len(codes) <= MAX_CODES else None


def _valid_entry(entry, now):
    if not isinstance(entry, dict) or set(entry) != {"codes", "checked_at", "attempted_at"}:
        return None
    codes, checked, attempted = entry["codes"], entry["checked_at"], _stamp(entry["attempted_at"])
    if (not isinstance(codes, list) or len(codes) > MAX_CODES or len(set(codes)) != len(codes)
            or any(not isinstance(code, str) or not _PRODUCT_CODE.fullmatch(code) for code in codes)
            or not attempted or attempted > now
            or (checked is not None and (not _stamp(checked) or _stamp(checked) > attempted))
            or (codes and checked is None)):
        return None
    return {"codes": list(codes), "checked_at": checked, "attempted_at": entry["attempted_at"]}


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
    (the next day), ones without a code (after MISSING_RETRY_DAYS)."""
    entries = (state or {}).get("links") or {}
    due = []
    for url in links(game):
        entry = entries.get(url)
        if not entry:
            due.append(url)
            continue
        if entry["codes"]:
            continue  # A code stays while IGDB links the page.
        checked, attempted = _day(entry["checked_at"]), _day(entry["attempted_at"])
        unanswered = entry["checked_at"] is None or _stamp(entry["checked_at"]) < _stamp(entry["attempted_at"])
        if (attempted < today) if unanswered else ((today - checked).days >= MISSING_RETRY_DAYS):
            due.append(url)
    return due


def merge(state, game, reads, checked_at):
    """The game's next state from this run's reads ({url: read}), for the links IGDB has today."""
    previous = (state or {}).get("links") or {}
    result = {}
    for url in links(game):
        entry, read = deepcopy(previous.get(url)), reads.get(url)
        if read and read["status"] in ANSWERS:
            entry = {"codes": list(read["codes"]), "checked_at": checked_at, "attempted_at": checked_at}
        elif read and read["status"] in {"unavailable", "rate_limited"}:
            entry = {"codes": [], "checked_at": None, **(entry or {}), "attempted_at": checked_at}
        if entry:
            result[url] = entry
    return {"igdb_id": game["id"], "links": result} if result else None


def codes(state):
    """The game's software codes (five characters) from its links."""
    return {software_code(code) for entry in ((state or {}).get("links") or {}).values() for code in entry["codes"]}


def summary(due_count, reads, states, request_count):
    """Today's reads and the published games with a code."""
    outcomes = {}
    for read in reads:
        outcomes[read["status"]] = outcomes.get(read["status"], 0) + 1
    return {"source": SOURCE, "due_count": due_count, "request_count": request_count, "outcomes": outcomes,
            "games_with_codes": sum(1 for state in states if codes(state))}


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
            found = parse_codes(response.text, final) if final else []
        except UnicodeError:
            return {"status": "unavailable", "codes": None}
        return {"status": "ok", "codes": found} if found else {"status": "missing", "codes": []}

    def close(self):
        if self._owns_session:
            self.session.close()
