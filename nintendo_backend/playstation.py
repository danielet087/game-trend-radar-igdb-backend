"""Bounded investigations of exact PlayStation Store products.

Only official Taiwan/Hong Kong metadata for the same English game identity and
native PS5 version is usable. A store listing does not establish exclusivity.
The client never writes trusted registries; Taiwan evidence is adopted by
official_store, which keeps it current. Hong Kong evidence stays review material.

Since 2026-12-06 the Taiwan store page is the PS5 version's date (the owner:
「目前PS有商店頁 則以PS商店頁為主 PS商店頁 沒寫日期 那就是日期未定」): a full day the
store lists is the release instant, also a concept's own when its product has
none, while the time the page shows in UTC agrees (day/month/year on the
English page, year/month/day on the Chinese one); a store that says coming
soon, or only a year or a month, makes the version undated (release_status
"undated"). A concept counts as the game's PS5 version unless the page shows it
is another platform's; one that also lists a PS4 version gives no day (it may
be the PS4 version's), though it can still say the game has none.

Since 2026-12-05 (the owner: 進擊的巨人３'s store page has a DEMO and a Digital
Deluxe Edition that plays 72 hours early), a confirmed Taiwan product also
brings the game's free PS5 demo and an edition that plays early, when the
page's own data lists them for the same concept: a DEMO product, and a premium
edition whose features say it plays early (3-Day Early Access, 搶先暢享). Each
one's own Taiwan product page (zh-hant-tw, one request each, in the same page
budget) gives its time: when the demo went up, and when the edition opens (only
an edition opening before the game's own release time plays early).
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import re
import time
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import requests

PRODUCT_ID = r"[A-Z]{2}[0-9]{4}-[A-Z0-9]{9}_[A-Z0-9]{2}-[A-Z0-9]{16}"
_STORE_PATH = re.compile(r"/([a-z-]+)/(?:(product)/(" + PRODUCT_ID + r")|(concept)/([0-9]{1,12}))/?")
_LOCALES = {"taiwan": {"zh-hant-tw", "en-tw"}, "hong_kong": {"zh-hant-hk", "en-hk"}}
# Only games due for a check are requested (official_store.is_due), about 25 a
# day: every 3 days until release, daily in the last 14 days, once after it.
MAX_PAGES = 40
MAX_HTML_BYTES = 2_000_000
TIMEOUT_SECONDS = 5
DEADLINE_SECONDS = 120
# The storefront does not have this item: a conclusive answer, unlike an error.
_MISSING = {301, 302, 303, 307, 308, 404, 410}


def official_url(value, *, region=None):
    """Allow regional product/game URLs, with no credentials or query payload."""
    if not isinstance(value, str) or not 0 < len(value) <= 2000:
        return None
    if region is not None and region not in _LOCALES:
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.username or parsed.password
                or parsed.port is not None or parsed.query or parsed.fragment):
            return None
        if parsed.hostname == "store.playstation.com":
            match = _STORE_PATH.fullmatch(parsed.path)
            locales = _LOCALES.get(region, set().union(*_LOCALES.values()))
            if not match or match[1] not in locales:
                return None
        elif parsed.hostname == "www.playstation.com":
            locales = _LOCALES.get(region, set().union(*_LOCALES.values()))
            if not any(re.fullmatch(r"/" + locale + r"/games/[a-z0-9-]+/?", parsed.path) for locale in locales):
                return None
        else:
            return None
        return urlunsplit(("https", parsed.hostname, parsed.path.rstrip("/"), "", ""))
    except ValueError:
        return None


def product_id(value):
    """Return the legacy store identity (a product or concept ID)."""
    url = official_url(value)
    if not url or urlsplit(url).hostname != "store.playstation.com":
        return None
    match = _STORE_PATH.fullmatch(urlsplit(url).path)
    return match[3] or match[5]


def concept_id(value):
    """Return a concept identity only for an explicit regional concept route."""
    url = official_url(value)
    if not url or urlsplit(url).hostname != "store.playstation.com":
        return None
    return _STORE_PATH.fullmatch(urlsplit(url).path)[5]


_PLAYERS = re.compile(r"\s*(\d{1,2})(?:\s*[-–~～]\s*(\d{1,2}))?\s*")


def _players(documents, product_id):
    """How many play the product, from the store's notices: {"local", "online"} (most players), or None.

    Sony lists them per product (PS5 and Common notices): NO_OF_PLAYERS for one
    console, NO_OF_NETWORK_PLAYERS (also with PS Plus) online. Pages that list
    different ones, or none, give none."""
    found = None
    for document in documents:
        row = document["cache"].get("Product:" + product_id)
        notices = row.get("compatibilityNoticesByPlatform") if isinstance(row, dict) else None
        if not isinstance(notices, dict):
            continue
        listed = [notice for key in ("PS5", "Common") for notice in notices.get(key) or []
                  if isinstance(notice, dict) and (notice.get("targetPlatforms") in (None, [])
                                                   or "PS5" in (notice.get("targetPlatforms") or []))]
        if not listed:
            continue
        counts = {"local": None, "online": None}
        for notice in listed:
            field = {"NO_OF_PLAYERS": "local", "NO_OF_NETWORK_PLAYERS": "online",
                     "NO_OF_NETWORK_PLAYERS_PS_PLUS": "online"}.get(notice.get("type"))
            match = _PLAYERS.fullmatch(notice["value"]) if field and isinstance(notice.get("value"), str) else None
            if field and not match:
                return None
            if match:
                most = int(match[2] or match[1])
                if not 1 <= most <= 99:
                    return None
                counts[field] = max(counts[field] or 0, most)
        if counts == {"local": None, "online": None}:
            continue
        if found is not None and found != counts:
            return None
        found = counts
    return found


def _trial_only(row, ctas):
    """A free pass to play with a friend is listed as a full game but only
    downloads as a trial (It Takes Two's Friend's Pass)."""
    kinds = [ctas.get(ref["__ref"], {}).get("type") if isinstance(ctas.get(ref["__ref"]), dict) else None
             for ref in row.get("webctas") or [] if isinstance(ref, dict) and isinstance(ref.get("__ref"), str)]
    return bool(kinds) and all(kind == "DOWNLOAD_TRIAL" for kind in kinds)


def _base_games(products, concept_ref, ctas):
    """The products that are the game itself on PS5, by what the store says each one is.

    A full game in its standard edition: not a demo, an add-on, a premium
    edition or a trial pass. A bundle in its standard edition counts only when
    the concept sells no full game for PS5 (It Takes Two is sold as PS4 & PS5,
    GTA VI and Rayman Legends Retold as PS5 bundles). Several left (an Asian and
    a Japanese edition, a PS5 and a PS4 & PS5 one, GTA VI's Standard and
    Ultimate): the one with a release time and a price here, then the one the
    store calls standard, then the PS5-only one.
    """
    def standard(row):
        edition = row.get("edition") if isinstance(row.get("edition"), dict) else {}
        return (isinstance(row.get("platforms"), list) and "PS5" in row["platforms"]
                and row.get("topCategory") in {None, "GAME"} and row.get("type") in {None, "GAME"}
                and edition.get("type") in {None, "STANDARD"}
                and (concept_ref is None or row.get("concept_ref") == concept_ref)
                and not _trial_only(row, ctas))
    found = [row for row in products.values() if standard(row) and row.get("storeDisplayClassification") == "FULL_GAME"]
    if not found:
        found = [row for row in products.values() if standard(row) and row.get("storeDisplayClassification") == "GAME_BUNDLE"]
    for preferred in (lambda row: isinstance(row.get("releaseDate"), str) and _price(row, ctas) is not None,
                      lambda row: (row.get("edition") or {}).get("type") == "STANDARD",
                      lambda row: row.get("platforms") == ["PS5"]):
        if len(found) > 1:
            found = [row for row in found if preferred(row)] or found
    return found


class _StoreHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts = []
        self._read = False
        self._parts = []
        self.subtitles = []
        self._subtitles = False
        self._subtitle_parts = []
        self.release_times = []
        self.native_headers = []
        self._proof_tag = None
        self._proof_depth = 0
        self._proof_kind = None
        self._proof_parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._proof_tag == tag:
            self._proof_depth += 1
        if self._proof_tag is None:
            qa = attrs.get("data-qa") or ""
            kind = ("release_times" if qa == "mfe-game-title#release-date" else
                    "native_headers" if re.fullmatch(r"mfe-compatibility-notices#notices#notice[0-9]+#compatTextHeader", qa) else None)
            if kind:
                self._proof_tag, self._proof_depth, self._proof_kind = tag, 1, kind
                self._proof_parts = []
        if tag == "script" and attrs.get("type", "").lower() == "application/json":
            self._read = True
            self._parts = []
        if tag == "dd" and attrs.get("data-qa") == "gameInfo#releaseInformation#subtitles-value":
            self._subtitles = True
            self._subtitle_parts = []

    def handle_data(self, value):
        if self._read:
            self._parts.append(value)
        if self._subtitles:
            self._subtitle_parts.append(value)
        if self._proof_tag:
            self._proof_parts.append(value)

    def handle_endtag(self, tag):
        if tag == self._proof_tag:
            self._proof_depth -= 1
            if self._proof_depth == 0:
                getattr(self, self._proof_kind).append("".join(self._proof_parts).strip())
                self._proof_tag = self._proof_kind = None
                self._proof_parts = []
        if tag == "script" and self._read:
            self.scripts.append("".join(self._parts))
            self._read = False
        if tag == "dd" and self._subtitles:
            self.subtitles.append("".join(self._subtitle_parts).strip())
            self._subtitles = False


_LANGUAGES = {
    "Chinese (Traditional)": "zh-Hant", "Traditional Chinese": "zh-Hant",
    "Chinese (Simplified)": "zh-Hans", "Simplified Chinese": "zh-Hans",
    "Chinese": "zh", "English": "en", "Japanese": "ja", "Korean": "ko",
    "French (France)": "fr", "French": "fr", "German": "de", "Italian": "it",
    "Spanish": "es", "Spanish (Spain)": "es", "Spanish (Mexico)": "es-419",
    "Portuguese": "pt", "Portuguese (Brazil)": "pt-BR", "Russian": "ru",
    "Dutch": "nl", "Polish": "pl", "Czech": "cs", "Ukrainian": "uk",
    "Arabic": "ar", "Thai": "th", "Turkish": "tr", "Hungarian": "hu",
    "Swedish": "sv", "Danish": "da", "Finnish": "fi", "Norwegian": "no",
    "Portuguese (Portugal)": "pt", "French (Belgium)": "fr", "French (Canada)": "fr", "Romanian": "ro",
    "Bulgarian": "bg", "Greek": "el", "Indonesian": "id", "Vietnamese": "vi",
}


# The languages a product name lists at its end: 「(English, Korean, Japanese)」,
# 「(English/Chinese/Korean/Japanese Ver.)」 (slashes or commas; a closing
# 「Ver.」 or 「Version」 dropped).
_VERSION_WORD = re.compile(r"\s*\b(?:Ver\.?|Version)\s*$", re.I)
# A game's PS5 editions in its concept (not a demo, an add-on or another platform's).
_EDITIONS = {"FULL_GAME", "PREMIUM_EDITION", "GAME_BUNDLE"}
_CHINESE_CODES = {"zh", "zh-Hant", "zh-Hans"}


def _name_languages(name):
    """The codes of the languages a product name lists at its end, or [] when any label is unknown."""
    suffix = re.search(r"\(([^()]*)\)\s*$", name) if isinstance(name, str) else None
    if not suffix:
        return []
    labels = [label.strip() for label in re.split(r"[/,]", _VERSION_WORD.sub("", suffix[1].strip()))]
    if not labels or not all(label in _LANGUAGES for label in labels):
        return []
    return list(dict.fromkeys(_LANGUAGES[label] for label in labels))


def _edition_names(documents, product):
    """The product's name, then its concept's other PS5 editions' names."""
    names = [product["name"]]
    if product.get("concept_ref"):
        names += [row["name"] for row in _siblings(documents, product["concept_ref"], product["id"])
                  if isinstance(row.get("name"), str) and row.get("storeDisplayClassification") in _EDITIONS
                  and "PS5" in (row.get("platforms") or [])]
    return names


def _names_languages(names):
    """The languages the game's edition names list (the owner, 2026-12-06: 「直接修」).

    A list proves the languages it names, not that others are missing, so it
    stays partial, with or without Chinese (「(English)」 is English). Any
    edition naming Chinese means the game has it (Tropico 7's standard edition
    lists English, Korean and Japanese; its deluxe edition Chinese too), and a
    name only saying 「Chinese」 leaves the script open.
    """
    codes = list(dict.fromkeys(code for name in names for code in _name_languages(name)))
    if not set(codes) & _CHINESE_CODES and any(re.search(r"\([^)]*\bChinese\b[^)]*\)", name, re.I) for name in names):
        codes.append("zh")
    if set(codes) & {"zh-Hant", "zh-Hans"}:
        codes = [code for code in codes if code != "zh"]
    if not codes:
        return None
    return {"supported_languages": codes,
            "evidence_type": "official_chinese_unspecified" if codes == ["zh"] else "official_product_languages"}


# A day the store lists, and the release types that list none: coming soon, or
# only a year, a quarter or a month (the owner, 2026-12-06: 「PS商店頁 沒寫日期 那就是日期未定」).
DAY_TYPE = "DAY_MONTH_YEAR"
UNDATED_TYPES = {"COMING_SOON", "YEAR", "QUARTER_YEAR", "MONTH_YEAR"}
_PS5_HEADERS = {"PS5版本", "PS5 Version", "PS5 version"}


def _concept(documents, identity):
    """The concept's own row, merged across the page's documents, or None when they disagree."""
    concept = {}
    for document in documents:
        if document.get("args", {}).get("conceptId") != identity:
            continue
        row = document["cache"].get("Concept:" + identity)
        if row is None:
            continue
        if (not isinstance(row, dict) or row.get("id") != identity
                or row.get("__typename") != "Concept"):
            return None
        for key in ("name", "invariantName", "defaultProduct", "isAnnounce", "products",
                    "platforms", "compatibilityNoticesByPlatform", "releaseDate"):
            if key not in row:
                continue
            value = row[key]
            if key == "releaseDate":
                if not isinstance(value, dict):
                    return None
                previous = concept.setdefault(key, {})
                for field in ("type", "value"):
                    if field not in value:
                        continue
                    if field in previous and previous[field] != value[field]:
                        return None
                    previous[field] = deepcopy(value[field])
            elif key in concept and concept[key] != value:
                return None
            else:
                concept[key] = deepcopy(value)
    return concept if isinstance(concept.get("name"), str) else None


_PS4_HEADERS = {"PS4版本", "PS4 Version", "PS4 version"}


def _ps5_concept(concept, parser, *, dated):
    """Whether the concept can be the game's PS5 version: nothing on the page says
    it is another platform's. IGDB links it as the game's store page. For a day
    (dated), the page must not list a PS4 version too (2026-12-06: a cross-generation
    page's day may be the PS4 version's)."""
    platforms = concept.get("platforms")
    if isinstance(platforms, list) and platforms and "PS5" not in platforms:
        return False
    notices = concept.get("compatibilityNoticesByPlatform")
    if notices is not None:
        if not isinstance(notices, dict):
            return False
        if not notices.get("PS5") and any(value for code, value in notices.items()
                                          if code not in {"__typename", "PS5", "Common"}):
            return False
        native = notices.get("PS5") or []
        if (not isinstance(native, list)
                or not all(isinstance(row, dict) and "PS5" in (row.get("targetPlatforms") or ["PS5"]) for row in native)):
            return False
        if dated and notices.get("PS4"):
            return False
    if dated and set(parser.native_headers) & _PS4_HEADERS:
        return False
    return not parser.native_headers or bool(set(parser.native_headers) & _PS5_HEADERS)


def _shown_utc(text):
    """A release time the page shows in UTC, day/month/year or year/month/day, or None."""
    value = re.sub(r"\s+", " ", text) if isinstance(text, str) else ""
    for shape in ("%d/%m/%Y %I:%M %p UTC", "%Y/%m/%d %I:%M %p UTC"):
        try:
            return datetime.strptime(value, shape).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _store_release(concept, parser):
    """The concept's release as the store lists it: {"release_time_utc", "date"}
    for a day, {"release_status": "undated", "store_release_type"} for none, or None."""
    release = concept.get("releaseDate")
    if not isinstance(release, dict):
        return None
    kind = release.get("type")
    if kind in UNDATED_TYPES:
        return {"release_status": "undated", "store_release_type": kind}
    if kind != DAY_TYPE or not isinstance(release.get("value"), str):
        return None
    try:
        stamp = datetime.fromisoformat(release["value"].replace("Z", "+00:00"))
        if stamp.utcoffset() is None:
            return None
        utc = stamp.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None
    # The page shows the same instant in UTC: 「9/3/2027 05:00 PM UTC」 on the English
    # page, 「2027/3/9 05:00 PM UTC」 on the Chinese one.
    shown = [_shown_utc(text) for text in parser.release_times]
    if not any(shown) or any(value and value != utc for value in shown):
        return None
    return {"release_time_utc": utc.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "date": utc.astimezone(ZoneInfo("Asia/Taipei")).date().isoformat()}


def _concept_release(parser, documents, match, region, *, announced=True):
    """A concept's own release: a day, or none (undated), for the game's PS5 version.

    An announced concept (no products yet) stands for the game. So does one whose
    products include no game the store sells for any platform (announced=False:
    Baptiste lists only its demo). The day comes from the store's own data; a
    page time shown in UTC must agree.
    """
    identity = match[5]
    if not identity:
        return None
    concept = _concept(documents, identity)
    if concept is None:
        return None
    if announced and (concept.get("isAnnounce") is not True or concept.get("defaultProduct") is not None
                      or concept.get("products") != []):
        return None
    release = _store_release(concept, parser)
    if release is None or not _ps5_concept(concept, parser, dated="date" in release):
        return None
    result = {"product_id": None, "concept_id": identity, "official_title": concept["name"],
              "region": region, "source_url": "https://store.playstation.com/" +
              ("zh-hant-tw" if region == "taiwan" else "zh-hant-hk") + "/concept/" + identity,
              "supported_languages": [], "complete": False, "evidence_type": None, **release}
    if "date" in release:
        result["evidence_type"] = "official_concept_release_time"
    return result


_PRICE_CTAS = {"ADD_TO_CART", "PREORDER", "PURCHASE"}
# An edition feature saying it plays before the release: 3-Day Early Access, 搶先暢享(發售前72小時).
# It only puts the edition first among the game's premium editions; their own pages' times decide.
_EARLY_FEATURE = re.compile(r"\bearly\b|搶先|提前|先行", re.I)
MAX_EXTRAS = 3


def _ps5(row):
    return isinstance(row.get("platforms"), list) and "PS5" in row["platforms"]


def _is_demo(row):
    return row.get("storeDisplayClassification") == "DEMO" and row.get("topCategory") in (None, "DEMO") and _ps5(row)


def _premium_edition(row):
    """A premium edition of the PS5 game, which may play early whatever its features say:
    its own page's time decides (resolve_extras). The owner, 2026-12-06 19:37: 古墓奇兵：
    亞特蘭提斯遺跡's 豪華版 lists 「基本遊戲」「巴黎逃犯服（率先解鎖）」 and says its 48 hours
    only on its own page, so a features test never read it."""
    edition = row.get("edition") or {}
    return ((row.get("storeDisplayClassification") == "PREMIUM_EDITION" or edition.get("type") == "PREMIUM")
            and row.get("topCategory") in (None, "GAME") and _ps5(row))


def _says_early(row):
    features = (row.get("edition") or {}).get("features")
    return isinstance(features, list) and any(isinstance(feature, str) and _EARLY_FEATURE.search(feature)
                                              for feature in features)


def _siblings(documents, concept_ref, product_id):
    """The other products of the game's concept in the page's own data (a concept
    page lists them, a product page's editions and demo too), merged by ID."""
    rows = {}
    for document in documents:
        for key, row in document["cache"].items():
            if (not key.startswith("Product:") or not isinstance(row, dict) or row.get("id") == product_id
                    or not isinstance(row.get("id"), str) or not re.fullmatch(PRODUCT_ID, row["id"])
                    or key != "Product:" + row["id"]):
                continue
            merged = rows.setdefault(row["id"], {"id": row["id"]})
            concept = row.get("concept")
            if isinstance(concept, dict) and isinstance(concept.get("__ref"), str):
                merged["concept_ref"] = concept["__ref"]
            for field in ("storeDisplayClassification", "topCategory", "platforms", "name"):
                if field in row:
                    merged[field] = deepcopy(row[field])
            if isinstance(row.get("edition"), dict):
                edition = merged.setdefault("edition", {})
                edition.update({field: deepcopy(value) for field, value in row["edition"].items()
                                if field in {"name", "type", "features"} and value is not None})
    return [row for row in rows.values() if row.get("concept_ref") == concept_ref]


def product_page_url(product):
    """A product's Taiwan page, the one the site links."""
    return "https://store.playstation.com/zh-hant-tw/product/" + product


def parse_product_release(html, product):
    """A product's own Taiwan page: {"name", "edition", "classification",
    "release_time_utc", "price"} for exactly that product, or None.

    The price is the product's own, from its purchase buttons (_price), or None:
    an edition's page lists the game's and the demo's prices too (2026-12-06,
    進擊的巨人３'s 數位豪華版 page: NT$2,670, the game NT$1,991, the demo free)."""
    parser = _StoreHTML()
    parser.feed(html)
    found, documents, refs = {}, [], []
    for script in parser.scripts:
        try:
            document = json.loads(script)
        except (TypeError, ValueError, RecursionError):
            continue
        if (not isinstance(document, dict) or not isinstance(document.get("cache"), dict)
                or not isinstance(document.get("args"), dict) or document["args"].get("productId") != product
                or (document.get("overrides") or {}).get("locale") != "zh-hant-tw"):
            continue
        documents.append(document)
        row = document["cache"].get("Product:" + product)
        if not isinstance(row, dict) or row.get("id") != product:
            continue
        # The purchase buttons are listed in several documents; keep each once.
        refs.extend(item for item in row.get("webctas") or []
                    if isinstance(item, dict) and "__ref" in item and item not in refs)
        values = {"name": row.get("name"), "classification": row.get("storeDisplayClassification"),
                  "release": row.get("releaseDate"),
                  "edition": (row.get("edition") or {}).get("name") if isinstance(row.get("edition"), dict) else None}
        for field, value in values.items():
            if value is None:
                continue
            if field in found and found[field] != value:
                return None
            found[field] = value
    if not isinstance(found.get("name"), str) or not 0 < len(found["name"].strip()) <= 500:
        return None
    try:
        stamp = datetime.fromisoformat(found["release"].replace("Z", "+00:00"))
    except (AttributeError, KeyError, ValueError):
        return None
    if stamp.utcoffset() is None:
        return None
    edition = found.get("edition")
    return {"name": found["name"].strip(), "classification": found.get("classification"),
            "edition": edition.strip() if isinstance(edition, str) and 0 < len(edition.strip()) <= 120 else None,
            "release_time_utc": stamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "price": _price({"webctas": refs}, _cta_rows(documents))}


def _cta_rows(documents):
    """Every GameCTA cache row's type, price and pre-order mark, merged by key
    across the page's documents; a key whose values disagree maps to None."""
    rows = {}
    for document in documents:
        for key, row in document["cache"].items():
            if not key.startswith("GameCTA:") or not isinstance(row, dict):
                continue
            merged = rows.setdefault(key, {})
            if merged is None:
                continue
            meta = row.get("meta")
            values = {"type": row.get("type"), "price": row.get("price"),
                      "preorder": meta.get("preOrder") if isinstance(meta, dict) else None}
            for field, value in values.items():
                if value is None:
                    continue
                if field in merged and merged[field] != value:
                    rows[key] = None
                    break
                merged[field] = deepcopy(value)
    return rows


def _price(product, ctas):
    """The product's own Taiwan price from its purchase buttons, in cents, or None.

    Only buttons the product itself lists count; a member-only (PS Plus) price
    is not the price, and two different prices are no price.
    """
    found = set()
    for ref in product.get("webctas") or []:
        key = ref.get("__ref") if isinstance(ref, dict) else None
        row = ctas.get(key) if isinstance(key, str) else None
        if row is None or row.get("type") not in _PRICE_CTAS:
            continue
        price = row.get("price")
        if (not isinstance(price, dict) or price.get("currencyCode") != "TWD" or price.get("isTiedToSubscription")
                or price.get("serviceBranding") not in (None, [], ["NONE"])):
            continue
        base, final = price.get("basePriceValue"), price.get("discountedValue")
        if price.get("isFree") is True:
            base = final = 0
        if type(base) is not int or type(final) is not int or not 0 <= final <= base:
            continue
        ends = price.get("endTime") if final < base else None
        if ends is not None:
            try:
                stamp = datetime.fromtimestamp(int(ends) / 1000, timezone.utc) if str(ends).isdigit() else \
                    datetime.fromisoformat(str(ends).replace("Z", "+00:00"))
                if stamp.utcoffset() is None:
                    continue
                ends = stamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
            except (ValueError, OverflowError, OSError):
                continue
        preorder = row.get("type") == "PREORDER" or row.get("preorder") is True
        found.add(("preorder" if preorder else "onsale", base, final, ends))
    if len(found) != 1:
        return None
    status, base, final, ends = found.pop()
    return {"currency": "TWD", "status": status, "regular_cents": base, "final_cents": final, "discount_ends_at": ends}


def parse_store_metadata(html, url):
    """Read only the page's exact product caches; reject conflicts and editions.

    The store number IGDB links (a concept or a product) is the game: names are
    not compared (the owner, 2026-12-05: 「就不用名稱對應 只用商品編號」). Within a
    concept, the base PS5 game is the one the store classifies as the game itself
    (_base_games)."""
    safe = official_url(url)
    if not safe or urlsplit(safe).hostname != "store.playstation.com":
        return None
    match = _STORE_PATH.fullmatch(urlsplit(safe).path)
    region = next(key for key, locales in _LOCALES.items() if match[1] in locales)
    parser = _StoreHTML()
    parser.feed(html)
    products = {}
    documents = []
    exact_id = match[3]
    for script in parser.scripts:
        try:
            document = json.loads(script)
        except (TypeError, ValueError, RecursionError):
            continue
        if not isinstance(document, dict) or not isinstance(document.get("cache"), dict):
            continue
        overrides = document.get("overrides")
        if not isinstance(overrides, dict) or overrides.get("locale") != match[1]:
            continue
        args = document.get("args", {})
        if not isinstance(args, dict):
            continue
        documents.append(document)
        selected = args.get("productId") if isinstance(args, dict) else None
        if exact_id:
            if selected != exact_id:
                continue
            rows = [("Product:" + exact_id, document["cache"].get("Product:" + exact_id))]
        elif args.get("conceptId") == match[5]:
            rows = [(key, row) for key, row in document["cache"].items() if key.startswith("Product:")]
        elif isinstance(selected, str) and re.fullmatch(PRODUCT_ID, selected):
            rows = [("Product:" + selected, document["cache"].get("Product:" + selected))]
        else:
            continue
        for cache_key, row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                    or not re.fullmatch(PRODUCT_ID, row["id"]) or row.get("__typename") != "Product"
                    or cache_key != "Product:" + row["id"]):
                continue
            product = products.setdefault(row["id"], {})
            concept = row.get("concept")
            if isinstance(concept, dict) and "__ref" in concept:
                if "concept_ref" in product and product["concept_ref"] != concept["__ref"]:
                    return None
                product["concept_ref"] = concept["__ref"]
            for key, value in row.items():
                if key == "webctas" and isinstance(value, list):
                    # The purchase buttons are listed in several documents; keep each once.
                    refs = product.setdefault("webctas", [])
                    refs.extend(item for item in value if isinstance(item, dict) and "__ref" in item and item not in refs)
                    continue
                if key not in {"id", "name", "invariantName", "releaseDate", "platforms", "edition", "screenLanguagesByPlatform", "topCategory", "storeDisplayClassification", "type"}:
                    continue
                if key == "edition":
                    if not isinstance(value, dict):
                        return None
                    previous = product.setdefault("edition", {})
                    for field in ("name", "type"):
                        if field not in value:
                            continue
                        if field in previous and previous[field] != value[field]:
                            return None
                        previous[field] = deepcopy(value[field])
                    continue
                if key in product and product[key] != value:
                    return None
                product[key] = deepcopy(value)
    # Concepts can contain premium editions, demos and DLC: one base game, or nothing.
    if not products:
        return _concept_release(parser, documents, match, region)
    candidates = _base_games(products, "Concept:" + match[5] if match[5] else None, _cta_rows(documents))
    if not candidates and match[5] and not any(
            row.get("storeDisplayClassification") in _EDITIONS for row in products.values()):
        # No game for sale in the concept yet (Baptiste lists only its demo): its own day, or none.
        return _concept_release(parser, documents, match, region, announced=False)
    if len(candidates) != 1 or not isinstance(candidates[0].get("name"), str):
        return None
    product = candidates[0]
    players = _players(documents, product["id"]) if isinstance(product.get("id"), str) else None
    public_url = "https://store.playstation.com/" + ("zh-hant-tw" if region == "taiwan" else "zh-hant-hk") + "/product/" + product["id"]
    result = {"product_id": product["id"], "official_title": product["name"],
              "region": region, "source_url": public_url, "supported_languages": [], "complete": False}
    if region == "taiwan" and product.get("concept_ref"):
        # The game's free demo and an edition that plays early; their times come
        # from their own pages (PlayStationStoreClient.investigate).
        others = _siblings(documents, product["concept_ref"], product["id"])
        demos = [row["id"] for row in others if _is_demo(row)]
        if len(demos) == 1:
            result["demo"] = {"product_id": demos[0]}
        # Every premium edition, those whose features say early first, up to MAX_EXTRAS pages.
        early = sorted((row for row in others if _premium_edition(row)), key=lambda row: (not _says_early(row), row["id"]))
        if early:
            result["early_access"] = [{"product_id": row["id"]} for row in early[:MAX_EXTRAS]]
    if region == "taiwan" and (price := _price(product, _cta_rows(documents))):
        result["price"] = price
    release = product.get("releaseDate")
    if isinstance(release, str):
        try:
            stamp = datetime.fromisoformat(release.replace("Z", "+00:00"))
            if stamp.utcoffset() is not None:
                result["release_time_utc"] = stamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
                result["date"] = stamp.astimezone(ZoneInfo("Asia/Taipei")).date().isoformat()
        except ValueError:
            pass
    elif match[5] and all("PS5" in row["platforms"] for row in products.values() if isinstance(row.get("platforms"), list)):
        # The concept page leaves its product's day out (Metro 2039): the concept's
        # own day, or none, when every product it lists is a PS5 one.
        concept = _concept(documents, match[5])
        own = _store_release(concept, parser) if concept is not None else None
        if own is not None:
            result.update(own)
    versions = product.get("screenLanguagesByPlatform")
    if isinstance(versions, list):
        native = [row.get("screenLanguages") for row in versions if isinstance(row, dict) and row.get("platform") == "PS5"]
        if len(native) == 1 and isinstance(native[0], list) and native[0]:
            values = [row.get("value") if isinstance(row, dict) else row for row in native[0]]
            if all(isinstance(value, str) and value in _LANGUAGES for value in values):
                result["supported_languages"] = list(dict.fromkeys(_LANGUAGES[value] for value in values))
                result["complete"] = True
                result["evidence_type"] = "official_product_languages"
            elif product["platforms"] == ["PS5"] and len(parser.subtitles) == 1:
                # Sony's scalar codes (including ambiguous `ch`/`zh`) are not
                # IGDB/ISO language codes. Use its displayed regional language
                # names only when this product is solely a native PS5 version.
                labels = [value.strip() for value in parser.subtitles[0].split(",")]
                if labels and all(label in _LANGUAGES for label in labels):
                    result["supported_languages"] = list(dict.fromkeys(_LANGUAGES[label] for label in labels))
                    result["complete"] = True
                    result["evidence_type"] = "official_product_languages"
    if not result["supported_languages"] and (named := _names_languages(_edition_names(documents, product))):
        # The names prove the languages they list, never a complete list; a
        # generic Chinese label cannot prove either script.
        result.update(named)
    if players:
        result["players"] = players
    return result


def _discovery_store_url(value, region):
    """Reuse an exact IGDB-linked store ID with another regional storefront."""
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.hostname != "store.playstation.com"
                or parsed.username or parsed.password or parsed.port is not None or parsed.query or parsed.fragment):
            return None
        match = _STORE_PATH.fullmatch(parsed.path)
        if not match:
            return None
        path = "/" + ("en-tw" if region == "taiwan" else "en-hk") + "/" + (match[2] or match[4]) + "/" + (match[3] or match[5])
        return "https://store.playstation.com" + path
    except ValueError:
        return None


def us_store_url(game):
    """The first US PlayStation Store item (an en-us product or concept page)
    IGDB links to the game, or None. The owner (2026-12-08): a PS5 version the
    Taiwan store does not have links there, as 「PlayStation 商店（美國）」."""
    for website in game.get("websites") if isinstance(game, dict) and isinstance(game.get("websites"), list) else []:
        value = website.get("url") if isinstance(website, dict) else None
        if not isinstance(value, str) or len(value) > 2000:
            continue
        try:
            parsed = urlsplit(value)
            if (parsed.scheme != "https" or parsed.hostname != "store.playstation.com" or parsed.username
                    or parsed.password or parsed.port is not None or parsed.query or parsed.fragment):
                continue
        except ValueError:
            continue
        match = _STORE_PATH.fullmatch(parsed.path)
        if match and match[1] == "en-us":
            return "https://store.playstation.com/en-us/" + (match[2] or match[4]) + "/" + (match[3] or match[5])
    return None


def taiwan_store_urls(game):
    """The Taiwan storefront pages of the store items IGDB links to this game."""
    urls = []
    for website in game.get("websites") if isinstance(game, dict) and isinstance(game.get("websites"), list) else []:
        url = _discovery_store_url(website.get("url") if isinstance(website, dict) else None, "taiwan")
        if url and url not in urls:
            urls.append(url)
    return urls


def _instant(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp if stamp.utcoffset() is not None else None
    except (AttributeError, ValueError):
        return None


def resolve_extras(found, read):
    """The confirmed product's demo and early-play edition with their times, from
    their own pages (read(url) -> the page or None). A page not read today leaves
    {"product_id", "unread": True} for the stored one to stand in (official_store)."""
    result = dict(found)
    demo = found.get("demo")
    if isinstance(demo, dict):
        url = product_page_url(demo["product_id"])
        page = read(url)
        info = parse_product_release(page, demo["product_id"]) if page is not None else None
        result["demo"] = ({"product_id": demo["product_id"], "unread": True} if page is None
                          else {"product_id": demo["product_id"], "title": info["name"], "source_url": url,
                                "released_at": info["release_time_utc"]}
                          if info and info["classification"] == "DEMO" else None)
    early = found.get("early_access")
    if isinstance(early, list):
        release, options, unread = _instant(found.get("release_time_utc")), [], []
        for item in early:
            url = product_page_url(item["product_id"])
            page = read(url)
            if page is None:
                unread.append(item["product_id"])
                continue
            info = parse_product_release(page, item["product_id"])
            # It plays early only when it opens before the game's own release time.
            if (info and info["classification"] not in {None, "DEMO"} and release
                    and _instant(info["release_time_utc"]) < release):
                options.append({"product_id": item["product_id"], "edition": info["edition"], "title": info["name"],
                                "source_url": url, "starts_at": info["release_time_utc"],
                                **({"price": info["price"]} if info["price"] else {})})
        result["early_access"] = (min(options, key=lambda row: (row["starts_at"], row["product_id"])) if options
                                  else {"product_id": unread[0], "unread": True} if unread else None)
    return result


class PlayStationStoreClient:
    """Investigate linked products without unauthenticated search or retries."""
    def __init__(self, session=None):
        self.session = session or requests.Session()
        self._owns_session = session is None
        if self._owns_session:
            self.session.trust_env = False

    def investigate(self, games):
        started = time.monotonic()
        pages, cache, result, rate_limited = 0, {}, {}, False

        def extra_page(url):
            """A demo's or an edition's own page, in the same budget: its text, or None."""
            nonlocal pages, rate_limited
            if url not in cache:
                remaining = DEADLINE_SECONDS - (time.monotonic() - started)
                if rate_limited or remaining <= 0 or pages >= MAX_PAGES:
                    return None
                pages += 1
                try:
                    response = self.session.get(url, timeout=min(TIMEOUT_SECONDS, remaining), allow_redirects=False)
                    if response.status_code == 429:
                        rate_limited = True
                        cache[url] = ("error", None)
                    elif (response.status_code != 200 or len(response.content) > MAX_HTML_BYTES
                          or official_url(response.url) != url):
                        cache[url] = ("missing" if response.status_code in _MISSING else "error", None)
                    else:
                        cache[url] = ("page", response.text)
                except (requests.RequestException, ValueError, UnicodeError):
                    cache[url] = ("error", None)
            kind, page = cache[url]
            # A product page that is gone is read: no demo or edition there.
            return "" if kind == "missing" else page
        try:
            for game in games:
                if (not isinstance(game, dict) or type(game.get("id")) is not int or not isinstance(game.get("name"), str)
                        or not any(isinstance(row, dict) and row.get("id") == 167 for row in game.get("platforms", []))):
                    continue
                found, attempted, last_status = None, [], "rate_limited" if rate_limited else "no_exact_store_url"
                websites = game.get("websites") if isinstance(game.get("websites"), list) else []
                # What the Taiwan storefront said: an answer (confirmed, or every
                # Taiwan item fetched without a match), or why there was none.
                taiwan_urls = taiwan_store_urls(game)
                taiwan_results, taiwan_stop, taiwan_url = [], None, None
                for region in ("taiwan", "hong_kong"):
                    for website in websites:
                        if rate_limited:
                            if region == "taiwan":
                                taiwan_stop = taiwan_stop or "rate_limited"
                            break
                        url = _discovery_store_url(website.get("url") if isinstance(website, dict) else None, region)
                        if not url or url in attempted:
                            continue
                        remaining = DEADLINE_SECONDS - (time.monotonic() - started)
                        if remaining <= 0 or pages >= MAX_PAGES:
                            last_status = "budget_exhausted"
                            if region == "taiwan":
                                taiwan_stop = "budget_exhausted"
                            break
                        attempted.append(url)
                        if url not in cache:
                            pages += 1
                            try:
                                response = self.session.get(url, timeout=min(TIMEOUT_SECONDS, remaining), allow_redirects=False)
                                if response.status_code == 429:
                                    cache[url] = ("error", None)
                                    rate_limited, last_status = True, "rate_limited"
                                    if region == "taiwan":
                                        taiwan_stop = "rate_limited"
                                    break
                                if response.status_code in _MISSING:
                                    cache[url] = ("missing", None)
                                elif response.status_code != 200 or len(response.content) > MAX_HTML_BYTES or official_url(response.url) != url:
                                    cache[url] = ("error", None)
                                else:
                                    cache[url] = ("page", response.text)
                            except (requests.RequestException, ValueError, UnicodeError):
                                cache[url] = ("error", None)
                        kind, page = cache[url]
                        if page is None:
                            last_status = "unavailable"
                            if region == "taiwan":
                                taiwan_results.append("unconfirmed" if kind == "missing" else "unavailable")
                            continue
                        try:
                            found = parse_store_metadata(page, url)
                        except (ValueError, TypeError, AttributeError, RecursionError):
                            found = None
                        if found:
                            if region == "taiwan":
                                taiwan_results.append("confirmed")
                                taiwan_url = url
                            break
                        last_status = "identity_or_metadata_unconfirmed"
                        if region == "taiwan":
                            taiwan_results.append("unconfirmed")
                    if found or rate_limited:
                        break
                if found and found.get("region") == "taiwan" and (found.get("demo") or found.get("early_access")):
                    found = resolve_extras(found, extra_page)
                outcome = ("confirmed" if "confirmed" in taiwan_results else taiwan_stop if taiwan_stop
                           else "no_url" if not taiwan_urls else "unavailable" if "unavailable" in taiwan_results
                           else "unconfirmed")
                # Whether the Taiwan store has any of the items, matched or not (us_store_url).
                listed = any(cache.get(url, ("error", None))[0] == "page" for url in attempted if url in taiwan_urls)
                result["igdb:" + str(game["id"])] = {"igdb_id": game["id"], "name_en": game["name"],
                    "status": ("confirmed_concept" if found.get("concept_id") else "confirmed_product") if found else last_status,
                    "attempted_urls": attempted,
                    "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                    "evidence": found,
                    "taiwan": {"outcome": outcome, "urls": taiwan_urls, "url": taiwan_url, "listed": listed,
                               "evidence": deepcopy(found) if outcome == "confirmed" else None}}
        finally:
            if self._owns_session:
                self.session.close()
        return {"schema_version": 1, "provider": "PlayStation Store", "request_count": pages, "games": result}
