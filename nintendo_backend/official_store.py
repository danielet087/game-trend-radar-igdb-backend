"""Taiwan store data, adopted ahead of IGDB and kept current.

PS5: the Taiwan PlayStation Store, checked per game on a cadence; its page is the
version's date (2026-12-06, the owner: 「目前PS有商店頁 則以PS商店頁為主 PS商店頁 沒寫日期
那就是日期未定 如果沒有PS商店頁 則一樣用 IGDB」): a day it lists replaces IGDB's, and a
page that lists none leaves the version undated (undated_release) instead of
showing IGDB's day. NS and NS2:
Nintendo's Taiwan and Hong Kong listings (nintendo_official), read once a day
for every game; the Taiwan pages give the Taiwan day, Nintendo Taiwan's site
search (nintendo_taiwan_search) also the product's languages, the matched
eShop title ID the Hong Kong eShop link and price (nintendo_eshop), and,
without Taiwan's list, that eShop page, read on a cadence (languages_due), the
product's languages.

The store items IGDB itself links to a PS5 game are read on the Taiwan
storefront (playstation.PlayStationStoreClient); the store number is the game,
whatever the names say, and within a concept the base game is the product the
store sells as the game on PS5 in its standard edition
(playstation.parse_store_metadata). Its release instant then replaces IGDB's
worldwide PS5 day, its PS5 languages fill the version and its page becomes the
PS5 shop link.

The verified result is kept per game in the full master, so the publisher's
rebuild reaches the same rows. Once a store page is found it is followed (the
owner, 2026-12-07: 「如果有主機頁 ... 之後就持續追蹤主機頁 IGDB 就不會去看了」): its
result stands until the store answers otherwise, however long a check goes
unanswered (an error, the request budget, a rate limit); only a store that
answers without the item takes it away. Games keep being checked on a cadence
(is_due) whether or not the store has them yet. Reviewed repository registries
stay link and language sources only: a snapshot of a date can go stale, a store
that is checked again cannot.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo

from .languages import LANGUAGE_NAMES, support_entry
from . import nintendo_eshop, nintendo_schedule, nintendo_taiwan, nintendo_taiwan_search
from .playstation import (PRODUCT_ID, UNDATED_TYPES, concept_id as sony_concept_id, official_url as playstation_url,
                          product_id as sony_product_id, product_page_url, taiwan_store_urls, us_store_url)

TAIPEI = ZoneInfo("Asia/Taipei")
FIELD = "official_store"
# A Taiwan store's own release day, then (Switch, Switch 2) Nintendo Japan's day
# (2026-12-05), then IGDB's platform day in Taiwan time.
RELEASE_DATE_POLICY = "taiwan_store_then_nintendo_japan_then_igdb_taipei_v2"
SOURCE_NAME = "PlayStation Store 台灣"
FAR_INTERVAL_DAYS, NEAR_WINDOW_DAYS = 3, 14
# A game's prices are read for all its versions together (the owner, 2026-12-06:
# 「以最新平台一個月後 就刪掉遊戲價格」, 「從NS2平台被抓到要準備上市的時候 之前舊平台價格就要開始追蹤」):
# while one version has an upcoming day, until this long after its latest
# version's day; an old version's price is read again while another is coming.
# A released PS5 version's Taiwan product page is read every three days for it
# (longer while it has a demo, without a price: is_due); its Taiwan day stays final.
PRICE_DAYS_AFTER_RELEASE = 30
# Steam's day is not known here: IGDB's PC day stands in for it, counted this
# many days later in case Steam's is later.
PC_DAY_MARGIN_DAYS = 7
# A released PS5 version the Taiwan store has not confirmed is checked daily
# for this many days from its release day: the store often lists it late.
RECHECK_DAYS_AFTER_RELEASE = 7
# Before this day a version was checked once after its release, whatever it
# found; those released within PRICE_DAYS_AFTER_RELEASE are checked once more.
RECHECK_SINCE = date(2026, 12, 5)
# Checks from before the store's demo and early editions were read and Sony's
# name could be an IGDB alias (igdb #32, #34): an upcoming version, or one
# without a PS5 day, is checked once more at once (the owner, 2026-12-05:
# 「能提前更新的就先更新」), not at its next turn up to 3 days on.
EXTRAS_SINCE = datetime(2026, 12, 5, 8, 41, 49, tzinfo=timezone.utc)
# From this time IGDB's store number alone identifies the game (the owner,
# 2026-12-05: 「就不用名稱對應 只用商品編號」): a version the store had not
# confirmed under the name checks is checked once more, released or not.
NUMBERS_SINCE = datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc)
# From this time a product's player counts are read (the owner, 2026-12-05:
# Coral Island's PS5 version shows 「多人」): a confirmed version checked before
# it is checked once more.
PLAYERS_SINCE = datetime(2026, 12, 5, 15, 10, tzinfo=timezone.utc)
# From this time a product name's language list counts without Chinese, its
# 「… Ver.」 form is read, and the game's other PS5 editions' names count too
# (the owner, 2026-12-06: 「直接修」): a confirmed version whose languages
# named no Chinese is checked once more.
NAME_LANGUAGES_SINCE = datetime(2026, 12, 6, 2, 0, tzinfo=timezone.utc)
# Checks before the store page became the PS5 version's date (2026-12-06): a game
# not yet out is read once more, for a concept's own day or none (is_due); so is a
# version past IGDB's day that the store never dated (歸零巡禮, 2026-12-06 16:02).
STORE_DATES_SINCE = datetime(2026, 12, 6, 7, 30, tzinfo=timezone.utc)
# From this time an early edition's own price is read (the owner, 2026-12-06:
# 「豪華版價錢也附上」): an upcoming version whose edition has none is checked
# once more at once, not at its next turn (進擊的巨人３'s opens 12/07 00:00).
EDITION_PRICES_SINCE = datetime(2026, 12, 6, 9, 30, tzinfo=timezone.utc)
# From this time every PS5 premium edition's own page is read, whatever its
# features say (the owner, 2026-12-06 19:37: 古墓奇兵：亞特蘭提斯遺跡's 豪華版 plays
# 48 hours early and says so only on its own page): an upcoming version the
# store confirmed is checked once more at once, not at its next turn.
PREMIUM_EDITIONS_SINCE = datetime(2026, 12, 6, 12, 15, tzinfo=timezone.utc)
# From this time a check records whether the Taiwan store has any of the IGDB-
# linked items at all (listed; the owner, 2026-12-08: a PS5 version it does not
# have links to the US store item IGDB links): an earlier check that found no
# match is repeated once for a game IGDB links a US store item to.
LISTED_SINCE = datetime(2026, 12, 8, 10, 30, tzinfo=timezone.utc)
# A price is shown only while its last check is this recent.
PRICE_MAX_AGE = timedelta(days=7)
# A check that answered (the item is confirmed, or the store does not have it)
# versus one that did not (an error, the request budget or a rate limit).
ANSWERS = {"confirmed", "unconfirmed", "no_url"}
OUTCOMES = ANSWERS | {"unavailable", "rate_limited", "budget_exhausted"}
EVIDENCE_TYPES = {"official_product_languages", "official_chinese_unspecified", "official_concept_release_time"}
NINTENDO_PLATFORMS = ("NS", "NS2")
# How a product was matched: by program ID (nintendo_apps), software code or name.
MATCH_BASES = ("app", "code", "name")
NINTENDO_OUTCOMES = {"confirmed", "unconfirmed", "unavailable", "rate_limited"}
# A matched product's Hong Kong eShop page is read for its languages every 3
# days until the platform's release day, weekly after it; the list is shown
# while its last read is this recent.
LANGUAGE_UPCOMING_DAYS, LANGUAGE_RELEASED_DAYS = 3, 7
# Reads before this day kept a JSON-LD's two "zh" as Chinese without a script;
# each such read is due once more (parse_languages now names both scripts).
TWO_SCRIPTS_SINCE = date(2026, 11, 27)
LANGUAGE_MAX_AGE = timedelta(days=30)
LANGUAGE_FIELDS = ("nsuid", "checked_at", "supported_languages", "complete", "evidence_type", "official_title")
# Nintendo Taiwan's own language list for a product, from its site search.
TAIWAN_LANGUAGE_FIELDS = ("nsuid", "checked_at", "title", "supported_languages")
_CHINESE = {"zh", "zh-Hant", "zh-Hans"}
# The Taiwan pages that give a Switch or Switch 2 game's Taiwan day.
SWITCH_SOURCES = {nintendo_taiwan.LIST_URL: {"on_sale", "upcoming"}, nintendo_schedule.TW_URL: {"schedule"},
                  nintendo_taiwan_search.SEARCH_URL: {nintendo_taiwan_search.SECTION}}
# The Taiwan pages that say a Switch or Switch 2 game has no day yet: the
# schedule's 發售日未定 and the site search's releaseDateUndecided (the owner,
# 2026-12-07: 「如果有主機頁 但主機頁沒有 公布日期 就表示日期未定」).
SWITCH_UNDATED_SOURCES = (nintendo_schedule.TW_URL, nintendo_taiwan_search.SEARCH_URL)


def _stamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.utcoffset() is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _day(value):
    stamp = _stamp(value)
    return stamp.astimezone(TAIPEI).date() if stamp else None


def _identity(state, game):
    return (isinstance(state, dict) and isinstance(game, dict) and type(game.get("id")) is int
            and state.get("igdb_id") == game["id"] and isinstance(game.get("name"), str)
            and state.get("name_en") == game["name"].strip())


def valid_price(value, currency):
    """A stored store price, normalized; None when anything is off.

    Amounts are in cents; only a sale price below the regular one has an end time.
    """
    if not isinstance(value, dict) or value.get("currency") != currency or value.get("status") not in nintendo_eshop.PRICED:
        return None
    regular, final, ends = value.get("regular_cents"), value.get("final_cents"), value.get("discount_ends_at")
    if (type(regular) is not int or type(final) is not int or not 0 <= final <= regular <= 100_000_000
            or (final == regular and ends is not None) or (ends is not None and _stamp(ends) is None)):
        return None
    return {"currency": currency, "status": value["status"], "regular_cents": regular, "final_cents": final,
            "discount_ends_at": ends}


def public_price(price, checked_at, now, source, source_url):
    """The site's price row: only while checked within PRICE_MAX_AGE; a sale past its end shows the regular price."""
    checked, current = _stamp(checked_at), _stamp(now)
    if not price or not checked or not current or not source_url or not timedelta(0) <= current - checked <= PRICE_MAX_AGE:
        return None
    final, ends = price["final_cents"], price["discount_ends_at"]
    if ends is not None and _stamp(ends) <= current:
        final, ends = price["regular_cents"], None
    result = {"currency": price["currency"], "free": final == 0, "final_cents": final, "status": price["status"],
              "source": source, "source_url": source_url, "checked_at": checked_at}
    if final < price["regular_cents"]:
        result.update(original_cents=price["regular_cents"],
                      discount_pct=max(1, min(99, round(100 - final * 100 / price["regular_cents"]))),
                      discount_ends_at=ends)
    return result


def _valid_title(value, limit=500):
    return isinstance(value, str) and 0 < len(value.strip()) <= limit


def valid_demo(value):
    """The game's free PS5 demo on the Taiwan store, normalized; None when anything is off."""
    if (not isinstance(value, dict) or set(value) != {"product_id", "title", "source_url", "released_at"}
            or not isinstance(value["product_id"], str) or not re.fullmatch(PRODUCT_ID, value["product_id"])
            or value["source_url"] != product_page_url(value["product_id"]) or not _valid_title(value["title"])
            or _stamp(value["released_at"]) is None):
        return None
    return dict(value)


def valid_early_access(value, release_time_utc):
    """An edition that opens before the game's own release time, normalized; None when anything is off.

    Its own price on its page comes along when it holds up (2026-12-06, the owner:
    「豪華版價錢也附上」)."""
    release = _stamp(release_time_utc)
    keys = {"product_id", "edition", "title", "source_url", "starts_at"}
    if (not isinstance(value, dict) or not keys <= set(value) <= keys | {"price"}
            or not isinstance(value["product_id"], str) or not re.fullmatch(PRODUCT_ID, value["product_id"])
            or value["source_url"] != product_page_url(value["product_id"]) or not _valid_title(value["title"])
            or (value["edition"] is not None and not _valid_title(value["edition"], 120))
            or _stamp(value["starts_at"]) is None or release is None or not _stamp(value["starts_at"]) < release):
        return None
    result = {key: value[key] for key in keys}
    if value.get("price") is not None and (price := valid_price(value["price"], "TWD")):
        result["price"] = price
    return result


def valid_evidence(value):
    """A Taiwan store item's verified data, normalized; None when anything is off.

    A product's demo and early-play edition (2026-12-05) come along when they
    hold up; one that does not is left out."""
    if not isinstance(value, dict) or value.get("region") != "taiwan":
        return None
    url = playstation_url(value.get("source_url"), region="taiwan")
    if not url or url != value.get("source_url") or "/zh-hant-tw/" not in url or "store.playstation.com" not in url:
        return None
    concept = sony_concept_id(url)
    product = None if concept else sony_product_id(url)
    title = value.get("official_title")
    if ((concept and (value.get("concept_id") != concept or value.get("product_id") is not None))
            or (product and (value.get("product_id") != product or value.get("concept_id") is not None))
            or not isinstance(title, str) or not 0 < len(title.strip()) <= 500):
        return None
    result = {"region": "taiwan", "source_url": url, "product_id": product, "concept_id": concept,
              "official_title": title, "date": None, "release_time_utc": None,
              "supported_languages": [], "complete": False, "evidence_type": None}
    instant = value.get("release_time_utc")
    if value.get("release_status") not in (None, "undated"):
        return None
    if value.get("release_status") == "undated":
        # The store lists the version without a day: coming soon, or a year or a month.
        if instant is not None or value.get("date") is not None or value.get("store_release_type") not in UNDATED_TYPES:
            return None
        result.update(release_status="undated", store_release_type=value["store_release_type"])
    elif instant is not None or value.get("date") is not None:
        stamp = _stamp(instant)
        if not stamp or value.get("date") != stamp.astimezone(TAIPEI).date().isoformat():
            return None
        result.update(date=value["date"], release_time_utc=instant)
    elif concept:
        return None  # A concept proves its identity only together with its release: a day, or none.
    codes, complete, kind = value.get("supported_languages"), value.get("complete"), value.get("evidence_type")
    if (not isinstance(codes, list) or len(codes) != len(set(codes)) or any(code not in LANGUAGE_NAMES for code in codes)
            or type(complete) is not bool or (kind is not None and kind not in EVIDENCE_TYPES)
            or (complete and (kind != "official_product_languages" or not codes))
            or (kind == "official_chinese_unspecified" and (complete or codes != ["zh"]))
            or (kind == "official_product_languages" and not codes)
            or (codes and kind not in {"official_product_languages", "official_chinese_unspecified"})):
        return None
    result.update(supported_languages=list(codes), complete=complete, evidence_type=kind)
    # Only a product page carries a price; a concept has none yet.
    price = value.get("price")
    if price is not None and (concept or not (price := valid_price(price, "TWD"))):
        return None
    result["price"] = price
    if product and value.get("demo") is not None and (demo := valid_demo(value["demo"])):
        result["demo"] = demo
    if (product and value.get("early_access") is not None
            and (early := valid_early_access(value["early_access"], result["release_time_utc"]))):
        result["early_access"] = early
    if product and (players := valid_players(value.get("players"))):
        result["players"] = players
    return result


def valid_players(value):
    """The most players the store lists, {"local", "online"} (1–99 or None, not both None), or None."""
    if (not isinstance(value, dict) or set(value) != {"local", "online"}
            or any(count is not None and (type(count) is not int or not 1 <= count <= 99) for count in value.values())
            or value == {"local": None, "online": None}):
        return None
    return dict(value)


def _resolved_extras(evidence, previous):
    """A demo or edition whose own page was not read today: the one stored for
    that product stands in; without it, there is none."""
    if not isinstance(evidence, dict):
        return evidence
    result = dict(evidence)
    for field in ("demo", "early_access"):
        item = result.get(field)
        if isinstance(item, dict) and item.get("unread"):
            stored = (previous or {}).get(field)
            if isinstance(stored, dict) and stored.get("product_id") == item.get("product_id"):
                result[field] = deepcopy(stored)
            else:
                result.pop(field)
    return result


def validated_state(game, state, checked_at, tracked=("PS5", "NS", "NS2")):
    """The stored check state for this exact game and its tracked platforms, or None.

    PS5 evidence stays bound to the store item IGDB links today: when IGDB no
    longer links it, the evidence is dropped while the check history is kept.
    Nintendo's pages are matched again every day, so their evidence needs no link.
    """
    now = _stamp(checked_at)
    if not now or not _identity(state, game):
        return None
    result = {"igdb_id": game["id"], "name_en": game["name"].strip()}
    if "PS5" in tracked and (entry := _validated_ps5(state.get("PS5"), game, now)):
        result["PS5"] = entry
    for platform in NINTENDO_PLATFORMS:
        if platform in tracked and (entry := _validated_switch(state.get(platform), now, platform)):
            result[platform] = entry
    return result if len(result) > 2 else None


def _times(entry, now):
    checked, attempted = entry.get("checked_at"), entry.get("attempted_at")
    return ((checked is None or (_stamp(checked) and _stamp(checked) <= now))
            and _stamp(attempted) is not None and _stamp(attempted) <= now
            and (checked is None or _stamp(checked) <= _stamp(attempted)))


def _validated_ps5(entry, game, now):
    if not isinstance(entry, dict):
        return None
    urls = entry.get("urls")
    if (entry.get("outcome") not in OUTCOMES or not isinstance(urls, list)
            or any(not isinstance(url, str) for url in urls) or len(urls) > 20 or not _times(entry, now)):
        return None
    result = {"outcome": entry["outcome"], "urls": list(urls), "checked_at": entry.get("checked_at"),
              "attempted_at": entry["attempted_at"], "request_url": None, "evidence": None, "confirmed_at": None}
    if type(entry.get("listed")) is bool and entry.get("checked_at") is not None:
        result["listed"] = entry["listed"]
    evidence, confirmed = valid_evidence(entry.get("evidence")), _stamp(entry.get("confirmed_at"))
    if (evidence and confirmed and confirmed <= now and entry.get("request_url") in taiwan_store_urls(game)):
        result.update(request_url=entry["request_url"], evidence=evidence, confirmed_at=entry["confirmed_at"])
    return result


def _nsuid(value):
    return isinstance(value, str) and len(value) == 14 and value.isdigit() and value.startswith("7001")


def valid_switch_evidence(value):
    """A Taiwan page entry's Taiwan day (the software list, the schedule or the
    site search), normalized; None when anything is off. An entry the schedule
    or the search lists without a day (SWITCH_UNDATED_SOURCES) has no date and
    release_status "undated"."""
    if (not isinstance(value, dict) or value.get("region") != "taiwan"
            or value.get("source_url") not in SWITCH_SOURCES
            or not isinstance(value.get("title"), str) or not 0 < len(value["title"].strip()) <= 240
            or value.get("section") not in SWITCH_SOURCES[value["source_url"]] or type(value.get("chinese")) is not bool
            or (value["chinese"] and value["source_url"] != nintendo_taiwan.LIST_URL)
            or (value.get("nsuid") is not None and not _nsuid(value["nsuid"]))):
        return None
    fields = ("region", "source_url", "title", "date", "nsuid", "chinese", "section")
    if value.get("release_status") == "undated":
        if value.get("date") is not None or value["source_url"] not in SWITCH_UNDATED_SOURCES:
            return None
        return {**{key: value[key] for key in fields}, "release_status": "undated"}
    if value.get("release_status") is not None:
        return None
    try:
        if date.fromisoformat(value.get("date")).isoformat() != value["date"]:
            return None
    except (TypeError, ValueError):
        return None
    return {key: value[key] for key in fields}


def valid_product(value):
    """The eShop product matched to a Nintendo platform, normalized; None when anything is off."""
    if not isinstance(value, dict) or not _nsuid(value.get("nsuid")) or _stamp(value.get("matched_at")) is None:
        return None
    titles = value.get("titles")
    if (not isinstance(titles, list) or not 0 < len(titles) <= 10 or len(set(titles)) != len(titles)
            or any(not isinstance(title, str) or not 0 < len(title.strip()) <= 240 for title in titles)):
        return None
    for field in ("tw_title", "hk_title"):
        if value.get(field) is not None and value[field] not in titles:
            return None
    result = {"nsuid": value["nsuid"], "titles": list(titles), "tw_title": value.get("tw_title"),
              "hk_title": value.get("hk_title"), "matched_at": value["matched_at"]}
    # How it was matched (by program ID, software code or name); products matched
    # before 2026-12-08 do not say.
    if value.get("matched_by") in MATCH_BASES:
        result["matched_by"] = value["matched_by"]
    return result


def valid_switch_languages(value):
    """A product page's language read (official_descriptions.parse_languages),
    normalized; None when anything is off. Without an evidence type the page
    was read and gave no usable list."""
    if not isinstance(value, dict) or not _nsuid(value.get("nsuid")) or _stamp(value.get("checked_at")) is None:
        return None
    codes, complete, kind, title = (value.get(key) for key in ("supported_languages", "complete", "evidence_type", "official_title"))
    if (not isinstance(codes, list) or len(codes) > 40 or any(not isinstance(code, str) or code not in LANGUAGE_NAMES for code in codes)
            or len(codes) != len(set(codes)) or type(complete) is not bool):
        return None
    if kind is None:
        valid = not codes and not complete and title is None
    else:
        chinese = set(codes) & _CHINESE
        valid = (isinstance(title, str) and 0 < len(title.strip()) <= 240 and bool(codes)
                 and (kind == "official_chinese_unspecified" and not complete and codes == ["zh"]
                      or kind == "official_product_languages" and "zh" not in codes and (complete or bool(chinese))))
    return {key: deepcopy(value[key]) for key in LANGUAGE_FIELDS} if valid else None


def valid_taiwan_languages(value):
    """Nintendo Taiwan's language list for a product (nintendo_taiwan_search),
    normalized; None when anything is off. The site names each Chinese script."""
    if not isinstance(value, dict) or not _nsuid(value.get("nsuid")) or _stamp(value.get("checked_at")) is None:
        return None
    codes, title = value.get("supported_languages"), value.get("title")
    if (not isinstance(title, str) or not 0 < len(title.strip()) <= 240 or not isinstance(codes, list)
            or not 0 < len(codes) <= 40 or len(codes) != len(set(codes))
            or any(not isinstance(code, str) or code not in LANGUAGE_NAMES or code == "zh" for code in codes)):
        return None
    return {key: deepcopy(value[key]) for key in TAIWAN_LANGUAGE_FIELDS}


# A version's stored eShop prices: Hong Kong's and Taiwan's, each with its own check.
ESHOP_PRICES = {"price": nintendo_eshop.CURRENCY, "taiwan_price": nintendo_eshop.TAIWAN_CURRENCY}


def _validated_switch(entry, now, platform="NS"):
    if not isinstance(entry, dict) or entry.get("outcome") not in NINTENDO_OUTCOMES or not _times(entry, now):
        return None
    result = {"outcome": entry["outcome"], "checked_at": entry.get("checked_at"),
              "attempted_at": entry["attempted_at"], "evidence": None, "confirmed_at": None,
              "product": None, "price": None, "price_checked_at": None, "taiwan_price": None,
              "taiwan_price_checked_at": None, "languages": None, "taiwan_languages": None}
    evidence, confirmed = valid_switch_evidence(entry.get("evidence")), _stamp(entry.get("confirmed_at"))
    # The Taiwan software list covers only Switch games.
    if (evidence and confirmed and confirmed <= now
            and (platform == "NS" or evidence["source_url"] != nintendo_taiwan.LIST_URL)):
        result.update(evidence=evidence, confirmed_at=entry["confirmed_at"])
    product = valid_product(entry.get("product"))
    if product and _stamp(product["matched_at"]) <= now:
        result["product"] = product
        for field, currency in ESHOP_PRICES.items():
            price, priced = valid_price(entry.get(field), currency), _stamp(entry.get(field + "_checked_at"))
            if price and priced and priced <= now:
                result.update({field: price, field + "_checked_at": entry[field + "_checked_at"]})
        # A language read belongs to the product it read.
        languages = valid_switch_languages(entry.get("languages"))
        if languages and languages["nsuid"] == product["nsuid"] and _stamp(languages["checked_at"]) <= now:
            result["languages"] = languages
        listed = valid_taiwan_languages(entry.get("taiwan_languages"))
        if listed and listed["nsuid"] == product["nsuid"] and _stamp(listed["checked_at"]) <= now:
            result["taiwan_languages"] = listed
    return result


def current_evidence(state, checked_at, platform="PS5"):
    """The version's store page evidence, which comes before IGDB, with its
    confirmation time. It stands until the store answers without the item
    (merge, merge_nintendo), however old (the owner, 2026-12-07: 「有主機頁之後
    一直追主機頁」); before 2026-12-08 it lapsed after 14 days."""
    entry = (state or {}).get(platform) or {}
    evidence, confirmed, now = entry.get("evidence"), _stamp(entry.get("confirmed_at")), _stamp(checked_at)
    if not evidence or not confirmed or not now or confirmed > now:
        return None, None
    return evidence, entry["confirmed_at"]


def taiwan_release(evidence, confirmed_at, igdb_record=None, platform="PS5"):
    """The calendar row for a Taiwan store day (PS5: with its release instant).

    IGDB's own day and timestamp stay in the source fields, so the site can say
    which date the Taiwan one corrected.
    """
    if not evidence or not evidence.get("date"):
        return None
    base = igdb_record or {}
    timestamp = base.get("source_timestamp")
    sony = platform == "PS5"
    url = evidence["source_url"]
    if not sony and url == nintendo_taiwan_search.SEARCH_URL:
        # The site's search for the product's title shows its day.
        url = nintendo_taiwan_search.page_url(evidence["title"])
    return {"date": evidence["date"], "platform": platform, "precision": "day", "region": "taiwan",
            "source": "official_registry", "date_basis": "taiwan_official_calendar_day",
            "source_date": base.get("source_date") if igdb_record else evidence["date"],
            "source_timestamp": timestamp if igdb_record else None,
            "source_region": base.get("source_region") if igdb_record else "taiwan",
            "time_zone": "Asia/Taipei",
            "timestamp_taipei_date": base.get("timestamp_taipei_date") if igdb_record else None,
            "timezone_status": "taiwan_official_date", "taiwan_release_confirmed": True,
            "official_source_url": url,
            "official_source_name": SOURCE_NAME if sony else nintendo_taiwan.SOURCE_NAME,
            "official_verified_at": confirmed_at, "official_product_id": evidence["product_id"] if sony else None,
            "official_concept_id": evidence["concept_id"] if sony else None,
            "official_release_time_utc": evidence["release_time_utc"] if sony else None}


# Nintendo Taiwan's word for a game without a day (store_release_type).
SWITCH_UNDATED_TYPE = "UNDECIDED"


def undated_release(evidence, confirmed_at, platform="PS5"):
    """The public mark for a version its Taiwan store page lists without a day
    (the site shows 日期未定, never IGDB's day), or None: a PS5 version on the
    Taiwan PlayStation Store (2026-12-06), an NS/NS2 one under Nintendo Taiwan's
    發售日未定 or marked undecided by its site search (2026-12-07)."""
    if not evidence or evidence.get("release_status") != "undated":
        return None
    if platform == "PS5":
        return {"platform": platform, "precision": "undated", "region": "taiwan", "source": "official_registry",
                "date_basis": "taiwan_store_undated", "store_release_type": evidence["store_release_type"],
                "official_source_url": evidence["source_url"], "official_source_name": SOURCE_NAME,
                "official_verified_at": confirmed_at, "official_product_id": evidence["product_id"],
                "official_concept_id": evidence["concept_id"]}
    url = evidence["source_url"]
    if url == nintendo_taiwan_search.SEARCH_URL:
        # The site's search for the product's title shows it.
        url = nintendo_taiwan_search.page_url(evidence["title"])
    return {"platform": platform, "precision": "undated", "region": "taiwan", "source": "official_registry",
            "date_basis": "taiwan_official_undated", "store_release_type": SWITCH_UNDATED_TYPE,
            "official_source_url": url, "official_source_name": nintendo_taiwan.SOURCE_NAME,
            "official_verified_at": confirmed_at, "official_product_id": None, "official_concept_id": None}


def current_languages(state, platform, checked_at):
    """A platform's product page language list while its read is at most
    LANGUAGE_MAX_AGE old; None otherwise (also for a read without a list)."""
    entry = (state or {}).get(platform) or {}
    read, product, now = entry.get("languages"), entry.get("product"), _stamp(checked_at)
    if not read or not read.get("evidence_type") or not product or read.get("nsuid") != product["nsuid"] or not now:
        return None
    checked = _stamp(read["checked_at"])
    return read if checked and timedelta(0) <= now - checked <= LANGUAGE_MAX_AGE else None


def _page_entry(read):
    return support_entry({"supported_languages": read["supported_languages"], "complete": read["complete"],
        "region": "hong_kong", "source": nintendo_eshop.SOURCE_NAME, "source_url": nintendo_eshop.title_url(read["nsuid"]),
        "checked_at": read["checked_at"], "evidence_type": read["evidence_type"]}, product=False)


def current_taiwan_languages(state, platform, checked_at):
    """A platform's product language list from Nintendo Taiwan's site search
    while it is at most LANGUAGE_MAX_AGE old; None otherwise."""
    entry = (state or {}).get(platform) or {}
    listed, product, now = entry.get("taiwan_languages"), entry.get("product"), _stamp(checked_at)
    if not listed or not product or listed.get("nsuid") != product["nsuid"] or not now:
        return None
    checked = _stamp(listed["checked_at"])
    return listed if checked and timedelta(0) <= now - checked <= LANGUAGE_MAX_AGE else None


def full_taiwan_list(listed):
    """Whether Nintendo Taiwan's list is the product's complete one. Its lists
    name only the Chinese scripts for some games (寶可夢傳說 Z-A: 繁體中文 alone,
    while its Hong Kong eShop page lists nine languages); a list that names
    English and Japanese too has matched the eShop's complete list (2026-12-05)."""
    return bool(listed) and {"en", "ja"} <= set(listed["supported_languages"])


def _listed_entry(listed):
    return support_entry({"supported_languages": listed["supported_languages"], "complete": full_taiwan_list(listed),
        "region": "taiwan", "source": nintendo_taiwan.SOURCE_NAME,
        "source_url": nintendo_taiwan_search.page_url(listed["title"]), "checked_at": listed["checked_at"],
        "evidence_type": "official_product_languages"}, product=False)


def apply_switch_languages(languages, state, checked_at):
    """NS/NS2 languages from Nintendo's own pages, else the reviewed lists.

    Nintendo Taiwan's site search lists each product's languages
    (current_taiwan_languages), naming each Chinese script; complete when it
    names English and Japanese too (full_taiwan_list), otherwise only what it
    names. The matched product's Hong Kong eShop page lists its languages
    (current_languages): complete, with each Chinese script, from its 「對應語言」
    row; from its JSON-LD alone a partial list, with both scripts for two "zh"
    and otherwise only "Chinese". Nintendo Taiwan's 對應中文 mark proves Chinese
    for a Switch game, not which script.

    Taiwan's complete list comes first, then the page's complete list: read
    again and again, they follow the store. A reviewed list, typed in once,
    gives way only to those. Then Taiwan's partial list, then the page's
    partial list, then the mark.
    A Taiwan list without Chinese gives way where another official source says
    Chinese (the mark, the page or a reviewed list). Where the mark says
    Chinese and the page lists none, only the mark's Chinese stands; where both
    prove only Chinese, Taiwan's comes first. Returns the platforms changed.
    """
    taiwan, confirmed_at = current_evidence(state, checked_at, "NS")
    changed = []
    for code in NINTENDO_PLATFORMS:
        existing = languages.get(code)
        if existing is None:
            continue
        listed = current_taiwan_languages(state, code, checked_at)
        page = current_languages(state, code, checked_at)
        codes = set(page["supported_languages"]) if page else set()
        marked = code == "NS" and bool(taiwan) and taiwan["chinese"]
        elsewhere = marked or bool(codes & _CHINESE) or (existing.get("languages") or {}).get("chinese") is True
        usable = bool(listed) and (bool(set(listed["supported_languages"]) & _CHINESE) or not elsewhere)
        if usable and full_taiwan_list(listed):
            entry = _listed_entry(listed)
        elif page and page["complete"] and (codes & _CHINESE or not marked):
            entry = _page_entry(page)
        elif existing.get("status") != "unknown":
            continue
        elif usable:
            entry = _listed_entry(listed)
        elif page and (codes & {"zh-Hant", "zh-Hans"} or not marked):
            entry = _page_entry(page)
        elif marked:
            entry = support_entry({"supported_languages": ["zh"], "complete": False, "region": "taiwan",
                "source": nintendo_taiwan.SOURCE_NAME, "source_url": nintendo_taiwan.LIST_URL, "checked_at": confirmed_at,
                "evidence_type": "official_chinese_unspecified"}, product=False)
        else:
            continue
        languages[code] = entry
        changed.append(code)
    return changed


def languages_due(entry, release_day, today):
    """Whether a platform's matched product page is due for its languages:
    at once for a product not read yet (or a Chinese-only read from before
    TWO_SCRIPTS_SINCE), every LANGUAGE_UPCOMING_DAYS until the platform's
    release day (or while it has none), every LANGUAGE_RELEASED_DAYS from it.
    entry: the platform's state; release_day: the day the calendar shows."""
    product = (entry or {}).get("product")
    if not product:
        return False
    read = entry.get("languages") or {}
    last = _day(read.get("checked_at"))
    if read.get("nsuid") != product["nsuid"] or last is None or last > today:
        return True
    if read.get("evidence_type") == "official_chinese_unspecified" and last < TWO_SCRIPTS_SINCE:
        return True
    released = release_day is not None and release_day <= today
    return (today - last).days >= (LANGUAGE_RELEASED_DAYS if released else LANGUAGE_UPCOMING_DAYS)


def merge_languages(state, platform, page, checked_at):
    """A platform's languages from today's read of its product page
    (OfficialDescriptionClient.read_languages): replaced when the page answered,
    also by no list; kept when it did not."""
    entry = (state or {}).get(platform)
    product = (entry or {}).get("product")
    if not product or not isinstance(page, dict) or page.get("status") != "ok":
        return state
    read = {"nsuid": product["nsuid"], "checked_at": checked_at, "supported_languages": [], "complete": False,
            "evidence_type": None, "official_title": None}
    found = page.get("languages")
    if isinstance(found, dict):
        read = valid_switch_languages({**read, **{key: found.get(key) for key in LANGUAGE_FIELDS[2:]}}) or read
    return {**state, platform: {**entry, "languages": read}}


def apply_languages(languages, evidence, confirmed_at):
    """The Taiwan store's PS5 languages, unless a reviewed complete list says more."""
    if "PS5" not in languages or not evidence or not evidence["supported_languages"] or not evidence["product_id"]:
        return False
    existing = languages["PS5"]
    if existing.get("complete") and not evidence["complete"]:
        return False
    languages["PS5"] = support_entry({"supported_languages": evidence["supported_languages"],
        "complete": evidence["complete"], "region": "taiwan", "source": SOURCE_NAME,
        "source_url": evidence["source_url"], "checked_at": confirmed_at,
        "evidence_type": evidence["evidence_type"], "product_id": evidence["product_id"]})
    return True


def price_until(console_days, pc_days=()):
    """The last day a game's prices are read: PRICE_DAYS_AFTER_RELEASE after its
    latest exact day (a PC day counts PC_DAY_MARGIN_DAYS later), or None."""
    days = [*console_days, *(day + timedelta(days=PC_DAY_MARGIN_DAYS) for day in pc_days)]
    return max(days) + timedelta(days=PRICE_DAYS_AFTER_RELEASE) if days else None


def _store_day(entry):
    """Whether the Taiwan store gave this version its day (the evidence has one)."""
    evidence = entry.get("evidence")
    return isinstance(evidence, dict) and bool(evidence.get("date"))


def is_due(state, game, release_day, today, until=None):
    """Every 3 days until release, daily in the last 14 days, and after it.

    release_day is the PS5 day the game page shows (the Taiwan one when current).
    A changed set of IGDB-linked items is checked at once; a check without an
    answer (an error, the budget or a rate limit) is repeated the next day.
    After release, a confirmed Taiwan product is read every 3 days for its price
    while the game's prices are read (until: price_until(); by default
    PRICE_DAYS_AFTER_RELEASE after the PS5 day), and as long as it has a demo:
    stores take demos down after the launch (the owner, 2026-12-24). One the
    store has not confirmed is checked daily for RECHECK_DAYS_AFTER_RELEASE days
    (2026-12-05).
    """
    entry = (state or {}).get("PS5") or {}
    last = _day(entry.get("checked_at"))
    if last is None or entry.get("urls") != taiwan_store_urls(game) or last > today:
        return True
    if (today >= EXTRAS_SINCE.date() and _stamp(entry["checked_at"]) < EXTRAS_SINCE
            and (release_day is None or release_day >= today)):
        return True  # Once more now, with the demo, early editions and aliases (EXTRAS_SINCE).
    if (today >= NUMBERS_SINCE.date() and _stamp(entry["checked_at"]) < NUMBERS_SINCE
            and not isinstance(entry.get("evidence"), dict)):
        return True  # Once more, by the store number alone (NUMBERS_SINCE).
    if (today >= PLAYERS_SINCE.date() and _stamp(entry["checked_at"]) < PLAYERS_SINCE
            and isinstance(entry.get("evidence"), dict) and entry["evidence"].get("product_id")
            and "players" not in entry["evidence"]):
        return True  # Once more, for the product's player counts (PLAYERS_SINCE).
    if (today >= STORE_DATES_SINCE.date() and _stamp(entry["checked_at"]) < STORE_DATES_SINCE
            and (release_day is None or release_day >= today or not _store_day(entry))):
        # Once more, for the store page's own day or none (STORE_DATES_SINCE); also a
        # version past IGDB's day that the store never dated (2026-12-06, 歸零巡禮：
        # its page says only 2026, and the site kept IGDB's 11/03).
        return True
    if (today >= NAME_LANGUAGES_SINCE.date() and _stamp(entry["checked_at"]) < NAME_LANGUAGES_SINCE
            and isinstance(entry.get("evidence"), dict) and entry["evidence"].get("product_id")
            and not entry["evidence"].get("complete")
            and not set(entry["evidence"].get("supported_languages") or []) & _CHINESE):
        return True  # Once more, for the languages its names list (NAME_LANGUAGES_SINCE).
    if (today >= EDITION_PRICES_SINCE.date() and _stamp(entry["checked_at"]) < EDITION_PRICES_SINCE
            and (release_day is None or release_day >= today) and isinstance(entry.get("evidence"), dict)
            and isinstance(entry["evidence"].get("early_access"), dict) and "price" not in entry["evidence"]["early_access"]):
        return True  # Once more, for the early edition's own price (EDITION_PRICES_SINCE).
    if (today >= PREMIUM_EDITIONS_SINCE.date() and _stamp(entry["checked_at"]) < PREMIUM_EDITIONS_SINCE
            and (release_day is None or release_day >= today) and isinstance(entry.get("evidence"), dict)
            and entry["evidence"].get("product_id")):
        return True  # Once more, reading every premium edition's own page (PREMIUM_EDITIONS_SINCE).
    if (today >= LISTED_SINCE.date() and _stamp(entry["checked_at"]) < LISTED_SINCE and "listed" not in entry
            and not entry.get("evidence") and us_store_url(game)):
        return True  # Once more, for whether the Taiwan store has the item at all (LISTED_SINCE).
    if release_day is None:
        return (today - last).days >= FAR_INTERVAL_DAYS
    if last >= release_day:
        since = (today - release_day).days
        if not isinstance(entry.get("evidence"), dict):
            # Not on the Taiwan store yet: daily for a week; once more for an
            # earlier miss from before the daily checks.
            return last < today and (since <= RECHECK_DAYS_AFTER_RELEASE
                                     or last < RECHECK_SINCE and since <= PRICE_DAYS_AFTER_RELEASE)
        product = entry["evidence"].get("product_id")
        until = until or release_day + timedelta(days=PRICE_DAYS_AFTER_RELEASE)
        wanted = today <= until or bool(entry["evidence"].get("demo"))
        return bool(product) and wanted and (today - last).days >= FAR_INTERVAL_DAYS
    if today >= release_day:
        return True
    interval = 1 if (release_day - today).days <= NEAR_WINDOW_DAYS else FAR_INTERVAL_DAYS
    return (today - last).days >= interval


def merge(state, game, report, checked_at, priced=True):
    """The game's next state from this run's Taiwan result (or None: not checked).

    priced: whether the game's prices are still read (price_until); a read after
    that is for the demo alone and keeps no price."""
    taiwan = report.get("taiwan") if isinstance(report, dict) else None
    previous = (state or {}).get("PS5") or {}
    if not isinstance(taiwan, dict) or taiwan.get("outcome") not in OUTCOMES:
        return deepcopy(state) if state else None
    base = deepcopy(state) if state else {}
    entry = {"outcome": taiwan["outcome"], "urls": taiwan_store_urls(game),
             "checked_at": checked_at if taiwan["outcome"] in ANSWERS else previous.get("checked_at"),
             "attempted_at": checked_at, "request_url": previous.get("request_url"),
             "evidence": deepcopy(previous.get("evidence")), "confirmed_at": previous.get("confirmed_at")}
    if taiwan["outcome"] in ANSWERS:
        entry["listed"] = taiwan.get("listed") is True or taiwan["outcome"] == "confirmed"
    elif type(previous.get("listed")) is bool:
        entry["listed"] = previous["listed"]
    if taiwan["outcome"] == "confirmed":
        evidence = valid_evidence(_resolved_extras(taiwan.get("evidence"), previous.get("evidence")))
        entry.update(request_url=taiwan.get("url") if evidence else None, evidence=evidence,
                     confirmed_at=checked_at if evidence else None)
        if evidence and not priced:
            evidence["price"] = None
            (evidence.get("early_access") or {}).pop("price", None)
    elif taiwan["outcome"] in ANSWERS:
        if _final(previous.get("evidence"), previous.get("confirmed_at")):
            # A day confirmed on or after release stays; its price and demo go.
            entry["evidence"] = {**deepcopy(previous["evidence"]), "price": None}
            entry["evidence"].pop("demo", None)
        else:
            # The store answered without this item: its earlier data no longer stands.
            entry.update(request_url=None, evidence=None, confirmed_at=None)
    return {**base, "igdb_id": game["id"], "name_en": game["name"].strip(), "PS5": entry}


def taiwan_listed(state):
    """Whether the Taiwan PlayStation Store has the game's PS5 item: confirmed,
    or one of the IGDB-linked items it has without a match (listed). Not when
    it was never checked, never answered, or does not have the items. An answer
    from before that was recorded counts as listed until it is checked once
    more (LISTED_SINCE)."""
    entry = (state or {}).get("PS5")
    if not entry or entry.get("checked_at") is None:
        return False
    if entry["outcome"] == "confirmed" or entry.get("evidence"):
        return True
    return entry.get("listed", True)


def us_store_link(game, state):
    """The PS5 version's shop when the Taiwan PlayStation Store does not have
    it (taiwan_listed) and nothing else gives one: the US store item IGDB links
    (the owner, 2026-12-08: 「PlayStation 商店（美國）」), or None."""
    return None if taiwan_listed(state) else us_store_url(game)


def _final(evidence, confirmed_at):
    stamp = _stamp(confirmed_at)
    return bool(evidence and evidence.get("date") and stamp
                and stamp.astimezone(TAIPEI).date() >= date.fromisoformat(evidence["date"]))


def merge_nintendo(state, game, platform, read, product, checked_at):
    """The game's next state for one Nintendo platform from today's pages (or None: nothing to keep).

    read: {"taiwan": the Taiwan pages read today, "status": "ok" when any page
    was read, else why not}. product: today's product for the version
    (nintendo_official.products row, the one already bound to it when a page
    lists it: nintendo_official.follow), with how it was matched (matched_by),
    or None.

    A Taiwan day on the product confirms it; so does a Taiwan page that lists it
    without a day (the schedule's 發售日未定, the search's undecided mark), as a
    day not set yet. A Taiwan page that was read and no longer lists the game
    drops the earlier day, unless that was confirmed on or after the release
    day (the pages later leave games out); a page that could not be read keeps
    it. A product passed replaces the stored one; without one the stored
    product stays, as the schedules drop past months. Nintendo Taiwan's language
    list for the product is replaced when the site search was read today and the
    product matched (by nothing when the search does not list it); otherwise it
    stays with its product.
    """
    previous = (state or {}).get(platform) or {}
    if read.get("status") != "ok":
        if not previous:
            return deepcopy(state) if state else None
        status = read.get("status")
        result = {**deepcopy(previous), "outcome": status if status in NINTENDO_OUTCOMES else "unavailable",
                  "attempted_at": checked_at}
    else:
        taiwan = (product or {}).get("taiwan")
        evidence = valid_switch_evidence({"region": "taiwan", **taiwan, "nsuid": product.get("nsuid")}) if taiwan else None
        adopted = bool(evidence) and (platform == "NS" or evidence["source_url"] != nintendo_taiwan.LIST_URL)
        if adopted:
            kept, confirmed = evidence, checked_at
        else:
            old = previous.get("evidence")
            keep = bool(old) and (_final(old, previous.get("confirmed_at")) or old.get("source_url") not in read["taiwan"])
            kept, confirmed = (deepcopy(old), previous.get("confirmed_at")) if keep else (None, None)
        bound = deepcopy(previous.get("product"))
        if product and product.get("nsuid"):
            same_product = bool(bound) and bound.get("nsuid") == product["nsuid"]
            # Titles from a page not read today stay with the same product.
            titles = list(dict.fromkeys(product["titles"] + (bound["titles"] if same_product else [])))[:10]
            tw_title = product.get("tw_title") or (bound.get("tw_title") if same_product else None)
            hk_title = product.get("hk_title") or (bound.get("hk_title") if same_product else None)
            basis = (product["matched_by"] if product.get("matched_by") in MATCH_BASES
                     else bound.get("matched_by") if same_product else None)
            bound = {"nsuid": product["nsuid"], "titles": titles,
                     "tw_title": tw_title if tw_title in titles else None,
                     "hk_title": hk_title if hk_title in titles else None,
                     "matched_at": bound["matched_at"] if same_product else checked_at,
                     **({"matched_by": basis} if basis else {})}
        if not previous and not kept and not bound:
            return deepcopy(state) if state else None
        same = bound and previous.get("product") and previous["product"].get("nsuid") == bound["nsuid"]
        listed = deepcopy(previous.get("taiwan_languages")) if same else None
        if product and product.get("nsuid") and nintendo_taiwan_search.SEARCH_URL in read["taiwan"]:
            found = product.get("languages")
            listed = valid_taiwan_languages({"nsuid": product["nsuid"], "checked_at": checked_at,
                                             **found}) if isinstance(found, dict) else None
        result = {"outcome": "confirmed" if adopted else "unconfirmed",
                  "checked_at": checked_at if read["taiwan"] else previous.get("checked_at"),
                  "attempted_at": checked_at, "evidence": kept, "confirmed_at": confirmed, "product": bound,
                  **{name: deepcopy(previous.get(name)) if same else None
                     for field in ESHOP_PRICES for name in (field, field + "_checked_at")},
                  "languages": deepcopy(previous.get("languages")) if same else None,
                  "taiwan_languages": listed}
    return {**(deepcopy(state) if state else {}), "igdb_id": game["id"], "name_en": game["name"].strip(), platform: result}


def merge_price(state, platform, fetched, checked_at, field="price"):
    """A platform's eShop price (field: ESHOP_PRICES, Hong Kong's or Taiwan's) from
    today's price read: replaced when the reply covers the product (None: not for
    sale), kept when it did not."""
    entry = (state or {}).get(platform)
    product = (entry or {}).get("product")
    prices = fetched.get("prices") if isinstance(fetched, dict) else None
    if not product or not isinstance(prices, dict) or product["nsuid"] not in prices:
        return state
    found = prices[product["nsuid"]]
    currency = ESHOP_PRICES[field]
    price = valid_price({"currency": currency, **found}, currency) if found else None
    return {**state, platform: {**entry, field: price, field + "_checked_at": checked_at}}


def nintendo_products(state):
    """[(platform, product)] for the eShop products matched to a game's Nintendo platforms."""
    return [(platform, state[platform]["product"]) for platform in NINTENDO_PLATFORMS
            if isinstance((state or {}).get(platform), dict) and state[platform].get("product")]


def platform_prices(state, checked_at, unsold=()):
    """The site's current prices by platform: PS5 from its Taiwan product page;
    NS/NS2 from the Taiwan eShop, else the Hong Kong one (the owner, 2026-12-22),
    not for a version Hong Kong does not sell (unsold). source_url is Hong Kong's
    page for both: Taiwan's does not open."""
    result = {}
    ps5 = (state or {}).get("PS5") or {}
    evidence = ps5.get("evidence")
    if evidence and evidence.get("price") and evidence.get("product_id"):
        row = public_price(evidence["price"], ps5.get("confirmed_at"), checked_at, SOURCE_NAME, evidence["source_url"])
        if row:
            result["PS5"] = row
    for platform, product in nintendo_products(state):
        entry = state[platform]
        url = nintendo_eshop.title_url(product["nsuid"])
        row = public_price(entry.get("taiwan_price"), entry.get("taiwan_price_checked_at"), checked_at,
                           nintendo_eshop.TAIWAN_SOURCE_NAME, url)
        if not row and platform not in unsold:
            row = public_price(entry.get("price"), entry.get("price_checked_at"), checked_at, nintendo_eshop.SOURCE_NAME, url)
        if row:
            result[platform] = row
    return result


def platform_demos(state, checked_at):
    """The game's free PS5 demo while its Taiwan product is current: {"PS5": row} or {}."""
    evidence, confirmed = current_evidence(state, checked_at)
    demo = (evidence or {}).get("demo")
    if not demo:
        return {}
    return {"PS5": {"title": demo["title"], "url": demo["source_url"], "released_at": demo["released_at"],
                    "source": SOURCE_NAME, "checked_at": confirmed}}


def platform_play_modes(state, checked_at):
    """Whether the PS5 version plays alone or together, by its Taiwan product's notices.

    {"PS5": {status, local_players, online_players, source, source_url,
    checked_at}} while the product is current, or {}. More than one player on
    the console or online is multiplayer; one player and none online is single.
    The owner, 2026-12-05: Coral Island's PS5 version shows 「多人」 (IGDB lists
    single player only).
    """
    evidence, confirmed = current_evidence(state, checked_at)
    players = (evidence or {}).get("players")
    if not players:
        return {}
    local, online = players["local"], players["online"]
    if (local or 0) > 1 or (online or 0) > 1:
        status = "multiplayer"
    elif local == 1 and (online or 0) <= 1:
        status = "single"
    else:
        return {}
    return {"PS5": {"status": status, "local_players": local, "online_players": online, "source": SOURCE_NAME,
                    "source_url": evidence["source_url"], "checked_at": confirmed}}


def platform_early_access(state, checked_at):
    """The PS5 edition that plays early while its Taiwan product is current: {"PS5": row} or {}.

    With the edition's own price as platform_prices has them, when its page gave one."""
    evidence, confirmed = current_evidence(state, checked_at)
    early = (evidence or {}).get("early_access")
    if not early:
        return {}
    price = public_price(early.get("price"), confirmed, checked_at, SOURCE_NAME, early["source_url"])
    return {"PS5": {"edition": early["edition"], "title": early["title"], "url": early["source_url"],
                    "starts_at": early["starts_at"], "release_time_utc": evidence["release_time_utc"],
                    "source": SOURCE_NAME, "checked_at": confirmed, **({"price": price} if price else {})}}


def summary(states, report, catalog_rows, due_count, checked_at):
    """Counts for the refresh receipt; the per-game state lives in the master."""
    adopted = {"dates": 0, "languages": 0, "prices": 0}
    for row in catalog_rows:
        if any(release.get("platform") == "PS5" and release.get("source") == "official_registry"
               for release in row.get("releases", [])):
            adopted["dates"] += 1
        if (row.get("platform_language_support") or {}).get("PS5", {}).get("source") == SOURCE_NAME:
            adopted["languages"] += 1
        if (row.get("platform_prices") or {}).get("PS5"):
            adopted["prices"] += 1
    outcomes = {}
    for row in (report.get("games") or {}).values():
        outcome = (row.get("taiwan") or {}).get("outcome")
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    return {"schema_version": 1, "provider": "PlayStation Store", "region": "taiwan", "checked_at": checked_at,
            "due_count": due_count, "request_count": report.get("request_count", 0),
            "checked_count": len(report.get("games") or {}), "outcomes": dict(sorted(outcomes.items())),
            "tracked_count": len(states), "adopted_date_count": adopted["dates"],
            "adopted_language_count": adopted["languages"], "adopted_price_count": adopted["prices"],
            "games": deepcopy(report.get("games") or {})}


def nintendo_summary(reads, games, matched, price_read, catalog_rows, checked_at, language_read=None,
                     taiwan_price_read=None):
    """Nintendo's pages, the Hong Kong eShop prices and product pages, for the refresh receipt.

    reads: {page URL: read}; games: {key: {platform: IGDB day}} of the
    published NS/NS2 games; matched: {key: {platform: product}};
    language_read: this run's product page reads for languages.
    """
    platforms = {code: {"game_count": 0, "matched_count": 0, "taiwan_date_count": 0, "eshop_link_count": 0,
                        "price_count": 0, "taiwan_price_count": 0, "eshop_language_count": 0, "taiwan_language_count": 0}
                 for code in NINTENDO_PLATFORMS}
    for days in games.values():
        for code in days:
            platforms[code]["game_count"] += 1
    for found in matched.values():
        for code in found:
            platforms[code]["matched_count"] += 1
    names = 0
    for row in catalog_rows:
        names += (row.get("name_evidence") or {}).get("provider") == "nintendo_official"
        for code in NINTENDO_PLATFORMS:
            if not any(platform.get("code") == code for platform in row.get("platforms", [])):
                continue
            if any(release.get("platform") == code and release.get("official_source_name") == nintendo_taiwan.SOURCE_NAME
                   for release in row.get("releases", [])):
                platforms[code]["taiwan_date_count"] += 1
            if str((row.get("platform_urls") or {}).get(code) or "").startswith("https://ec.nintendo.com/HK/"):
                platforms[code]["eshop_link_count"] += 1
            if price := (row.get("platform_prices") or {}).get(code):
                platforms[code]["price_count"] += 1
                platforms[code]["taiwan_price_count"] += price["currency"] == nintendo_eshop.TAIWAN_CURRENCY
            support = (row.get("platform_language_support") or {}).get(code) or {}
            if support.get("source") == nintendo_eshop.SOURCE_NAME:
                platforms[code]["eshop_language_count"] += 1
            if (support.get("source") == nintendo_taiwan.SOURCE_NAME
                    and support.get("evidence_type") == "official_product_languages"):
                platforms[code]["taiwan_language_count"] += 1
    return {"schema_version": 1, "provider": "Nintendo", "checked_at": checked_at,
            "pages": {url: {"status": read.get("status"), "entry_count": len(read.get("entries") or [])}
                      for url, read in reads.items()},
            "price": {"url": nintendo_eshop.PRICE_URL, "status": (price_read or {}).get("status"),
                      "request_count": (price_read or {}).get("request_count", 0),
                      "product_count": len((price_read or {}).get("prices") or {})},
            "taiwan_price": {"status": (taiwan_price_read or {}).get("status"),
                             "request_count": (taiwan_price_read or {}).get("request_count", 0),
                             "product_count": len((taiwan_price_read or {}).get("prices") or {}),
                             "priced_count": sum(1 for value in ((taiwan_price_read or {}).get("prices") or {}).values() if value)},
            "languages": {"due_count": (language_read or {}).get("due_count", 0),
                          "request_count": (language_read or {}).get("request_count", 0),
                          "outcomes": dict(sorted(((language_read or {}).get("outcomes") or {}).items()))},
            "platforms": platforms, "official_name_count": names}


def switch_language_summary(catalog_rows):
    """Where the published NS/NS2 versions' languages come from, for the receipt:
    per platform, the versions, those without a list (the game page's 「語言待確認」)
    and those each region's list gives (taiwan, hong_kong, japan, north_america,
    or a reviewed list's region). The owner, 2026-12-08: how many versions still
    wait, and a source that stops answering shows as a jump in the waiting ones."""
    platforms = {code: {"version_count": 0, "unknown_count": 0, "regions": {}} for code in NINTENDO_PLATFORMS}
    for row in catalog_rows:
        for code in NINTENDO_PLATFORMS:
            if not any(platform.get("code") == code for platform in row.get("platforms", [])):
                continue
            counts = platforms[code]
            counts["version_count"] += 1
            support = (row.get("platform_language_support") or {}).get(code) or {}
            if support.get("status") in {"confirmed", "partial"}:
                region = support.get("region") or "unknown"
                counts["regions"][region] = counts["regions"].get(region, 0) + 1
            else:
                counts["unknown_count"] += 1
    return {"schema_version": 1, "platforms": {code: {**counts, "regions": dict(sorted(counts["regions"].items()))}
                                               for code, counts in platforms.items()}}


def switch_summary(fetched, game_count, matched_count, catalog_rows, checked_at):
    """The Taiwan list's read for the refresh receipt."""
    entries = fetched.get("entries") or []
    adopted = {"dates": 0, "languages": 0}
    for row in catalog_rows:
        if any(release.get("platform") == "NS" and release.get("source") == "official_registry"
               and release.get("official_source_name") == nintendo_taiwan.SOURCE_NAME for release in row.get("releases", [])):
            adopted["dates"] += 1
        if (row.get("platform_language_support") or {}).get("NS", {}).get("source") == nintendo_taiwan.SOURCE_NAME:
            adopted["languages"] += 1
    return {"schema_version": 1, "provider": "Nintendo Taiwan", "url": nintendo_taiwan.LIST_URL,
            "checked_at": checked_at, "status": fetched.get("status"), "entry_count": len(entries),
            "switch_game_count": game_count, "matched_count": matched_count,
            "adopted_date_count": adopted["dates"], "adopted_language_count": adopted["languages"]}
