"""Evidence-based calendar eligibility and per-platform release dates."""
from __future__ import annotations

import calendar
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import re
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from .chinese_names import names, previous_lookup
from .game_modes import game_modes, multiplayer_modes
from .descriptions import PRIVATE_FIELDS as DESCRIPTION_PRIVATE_FIELDS, apply_store_link, describe
from .profile import game_profile, stored_raw
from .official_descriptions import candidates as description_candidates
from .igdb import CollectionError
from . import popularity
from .popularity import REQUESTED_GAMES, listed_on_request
from .languages import platform_editions, platform_language_support
from .taiwan_releases import official_releases
from . import bonus_editions, nintendo_apps, nintendo_codes, nintendo_eshop, nintendo_japan, nintendo_launch, nintendo_official, nintendo_taiwan_search, official_store

PLATFORMS = {130: {"id": 130, "name": "Nintendo Switch", "code": "NS"},
             167: {"id": 167, "name": "PlayStation 5", "code": "PS5"},
             508: {"id": 508, "name": "Nintendo Switch 2", "code": "NS2"}}
FORMATS = {0: "YYYYMMMMDD", 1: "YYYYMMMM", 2: "YYYY", 3: "YYYYQ1",
           4: "YYYYQ2", 5: "YYYYQ3", 6: "YYYYQ4", 7: "TBD"}
REGIONS = {1: "europe", 2: "north_america", 3: "australia", 4: "new_zealand",
           5: "japan", 6: "china", 7: "asia", 8: "worldwide", 9: "korea", 10: "brazil"}
EXACT_FORMATS = {"YYYYMMMMDD", "YYYYMMDD"}
# IGDB's PC (Microsoft Windows): its day stands in for a game's Steam day (official_store.price_until).
PC_PLATFORM_ID = 6
ALLOWED_TYPES = {"main_game", "standalone_expansion", "remake", "remaster", "expanded_game", "port"}
CATEGORIES = {0: "main_game", 4: "standalone_expansion", 8: "remake", 9: "remaster", 10: "expanded_game", 11: "port"}
EXPLICIT = re.compile(r"\b(?:hentai|pornograph(?:y|ic)|sex game|adult game|sexually explicit|"
                      r"explicit sexual|uncensored sexual|sex scenes|sexual acts|lots of sex)\b", re.I)
STRONG_CONTENT = {"strong sexual content", "explicit sexual content", "explicit sex", "sexo explicito"}
TAIPEI = ZoneInfo("Asia/Taipei")
# The first day of the first published console calendar. Console releases from
# then on stay public after release, as Steam games do; the upcoming window only
# decides which future dates are added.
PUBLIC_HISTORY_START = date(2026, 10, 4)
# The publisher's rebuild reads the Taiwan store state each master row keeps.
_FROM_PREVIOUS = object()
RELEASE_FIELDS = ("date", "platform", "precision", "region", "source", "date_basis",
                  "source_date", "source_timestamp", "source_region", "time_zone",
                  "timestamp_taipei_date", "timezone_status", "taiwan_release_confirmed",
                  "official_source_url", "official_source_name", "official_verified_at",
                  "official_product_id", "official_concept_id", "official_release_time_utc")


# Nintendo publishes no unlock times; each region's eShop opens at 00:00 of its
# own day, and Japan's (00:00 JST, 23:00 Taiwan the day before) is the steadiest
# (the owner, 2026-12-08 17:16). A Taiwan or Hong Kong official day keeps its
# row and carries Nintendo Japan's day (`japan_date`) when Japan lists the same
# day or the next one; the site counts down to Japan's 00:00 in Taiwan time.
# Further apart (a later Chinese release, a later Japan one) the official day
# stands alone.
JAPAN_TIME_MAX_LATER_DAYS = 1


def calendar_region_rank(record):
    if record["region"] == "hong_kong" and record["source"] == "official_registry":
        return -1
    return {"taiwan": -2, "asia": 0, "worldwide": 1, "japan": 2, "china": 3, "korea": 4}.get(record["region"], 5)


# IGDB release-date statuses that are a version's launch (the owner, 2026-12-22:
# 「3. 對」): a full release, or a record without a status; early access only
# when a version has neither. Any other status (alpha, beta, advanced access,
# offline, compatibility, optimization patch, cancelled, a new one) never counts.
LAUNCH_STATUSES = ("", "full release")
EARLY_ACCESS_STATUS = "early access"


def launch_records(records, status):
    """The records of one version that give its launch, by status(record)."""
    named = [(str(status(record) or "").strip().lower(), record) for record in records]
    return ([record for name, record in named if name in LAUNCH_STATUSES]
            or [record for name, record in named if name == EARLY_ACCESS_STATUS])


def _version_launch(records, code):
    return launch_records([record for record in records if record.get("platform") == code], lambda record: record.get("status"))


def igdb_record(records, code):
    """IGDB's record of a version's day as the calendar picks it: among its exact
    launch days (launch_records), the most relevant region's
    (calendar_region_rank), when that region gives a single day; else None
    (no exact day, or equally relevant records that conflict and need review).
    Region priority, including a more relevant known date outside the window,
    prevents incorrectly replacing an earlier Asia date with a later US date."""
    exact = [record for record in _version_launch(records, code) if record.get("precision") == "day" and record.get("date")]
    if not exact:
        return None
    best_rank = min(calendar_region_rank(record) for record in exact)
    best = [record for record in exact if calendar_region_rank(record) == best_rank]
    if len({record["date"] for record in best}) != 1:
        return None
    return sorted(best, key=lambda record: (record["region"], record.get("id") or 0))[0]


def released_before(records, code, first_day):
    """Whether IGDB says a version came out before first_day: every day or
    launch period it gives for the version (launch_records) ends before it."""
    ends = [record["range_end"] for record in _version_launch(records, code) if record.get("range_end")]
    return bool(ends) and max(date.fromisoformat(day) for day in ends) < first_day


def reference(value, field="name"):
    if type(value) is int and value > 0:
        return {"id": value}
    if not isinstance(value, dict) or type(value.get("id")) is not int or value["id"] <= 0:
        raise CollectionError("invalid_reference")
    result = {"id": value["id"]}
    if isinstance(value.get(field), str):
        result[field] = value[field]
    return result


def safe_url(value, allowed_domains=None):
    if not isinstance(value, str) or len(value) > 2000:
        return None
    if value.startswith("//"):
        value = "https:" + value
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    if allowed_domains and not any(parsed.hostname == host or parsed.hostname.endswith("." + host) for host in allowed_domains):
        return None
    return value


def date_format(row):
    format_ref = row.get("date_format")
    fmt = format_ref.get("format") if isinstance(format_ref, dict) else None
    if not fmt:
        fmt = FORMATS.get(row.get("category")) if type(row.get("category")) is int else None
    return str(fmt).upper().replace(" ", "") if fmt else "UNKNOWN"


def pc_days(game):
    """IGDB's exact PC (Windows) days for a game, in Taiwan time: the stand-in for
    its Steam day. A row that is unclear or not a launch (launch_records) is left out."""
    days = set()
    rows = [row for row in (game.get("release_dates") if isinstance(game, dict) else None) or []
            if isinstance(row, dict) and isinstance(row.get("platform"), dict) and row["platform"].get("id") == PC_PLATFORM_ID]
    for row in launch_records(rows, lambda row: row["status"].get("name") if isinstance(row.get("status"), dict) else None):
        stamp = row.get("date")
        if (date_format(row) not in EXACT_FORMATS
                or type(stamp) is not int or not 0 <= stamp < 253402300800):
            continue
        days.add(datetime.fromtimestamp(stamp, timezone.utc).astimezone(TAIPEI).date())
    return sorted(days)


def release_record(row):
    if not isinstance(row, dict):
        raise CollectionError("invalid_release_metadata")
    platform_ref = reference(row.get("platform"))
    platform_id = platform_ref["id"]
    if platform_id not in PLATFORMS:
        return None
    fmt = date_format(row)
    exact = fmt in EXACT_FORMATS
    timestamp = row.get("date")
    utc_day = taipei_day = None
    if timestamp is not None:
        if type(timestamp) is not int or timestamp < 0:
            raise CollectionError("invalid_release_timestamp")
        try:
            utc_value = datetime.fromtimestamp(timestamp, timezone.utc)
            utc_day = utc_value.date()
            taipei_day = utc_value.astimezone(TAIPEI).date()
        except (ValueError, OverflowError, OSError):
            raise CollectionError("invalid_release_timestamp") from None
    year, month, day = row.get("y"), row.get("m"), row.get("d")
    if any(value is not None and type(value) is not int for value in (year, month, day)):
        raise CollectionError("invalid_release_parts")
    start = end = None
    precision = "unknown"
    if exact:
        if all(value is not None for value in (year, month, day)):
            try:
                nominal = date(year, month, day)
            except ValueError:
                raise CollectionError("invalid_release_parts") from None
            if utc_day is not None and nominal != utc_day:
                raise CollectionError("release_date_conflict")
            start = end = nominal
        else:
            start = end = utc_day
        precision = "day" if start else "unknown"
    elif year is not None:
        try:
            if fmt in {"YYYYMMMM", "YYYYMM"} and month is not None:
                start, end = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
                precision = "month"
            elif fmt in {"YYYYQ1", "YYYYQ2", "YYYYQ3", "YYYYQ4"}:
                quarter_month = (int(fmt[-1]) - 1) * 3 + 1
                end_month = quarter_month + 2
                start, end = date(year, quarter_month, 1), date(year, end_month, calendar.monthrange(year, end_month)[1])
                precision = "quarter"
            elif fmt == "YYYY":
                start, end, precision = date(year, 1, 1), date(year, 12, 31), "year"
        except ValueError:
            raise CollectionError("invalid_release_parts") from None
    region_ref = row.get("release_region")
    region = region_ref.get("region") if isinstance(region_ref, dict) else None
    if not isinstance(region, str) or not region:
        region = REGIONS.get(row.get("region"), "unknown") if type(row.get("region")) is int else "unknown"
    region = region.lower().replace(" ", "_")
    status = row.get("status") or {}
    status_name = status.get("name") if isinstance(status, dict) else None
    # The calendar consistently displays IGDB timestamps in Asia/Taipei.
    # IGDB's day precision does not establish an actual unlock time: publish
    # only the converted calendar date, retaining the original day for audit.
    # Without a timestamp, preserve the supplied day instead of inventing one.
    source_day = start.isoformat() if exact and start else None
    converted_day = taipei_day.isoformat() if taipei_day is not None else None
    timezone_status = ("imprecise_date" if precision != "day" else "date_only" if timestamp is None
                       else "converted_to_taipei")
    display_day = converted_day if precision == "day" and timestamp is not None else source_day
    date_basis = "igdb_timestamp_taipei" if precision == "day" and timestamp is not None else "igdb_calendar_day"
    return {"id": row.get("id"), "platform": PLATFORMS[platform_id]["code"],
            "platform_id": platform_id, "date": display_day,
            "range_start": display_day or (start.isoformat() if start else None),
            "range_end": display_day or (end.isoformat() if end else None),
            "precision": precision, "region": region, "status": status_name,
            "human": row.get("human") if isinstance(row.get("human"), str) else None,
            "source": "IGDB", "date_basis": date_basis,
            "source_date": source_day, "source_timestamp": timestamp, "source_region": region,
            "time_zone": "Asia/Taipei", "timestamp_taipei_date": converted_day,
            "timezone_status": timezone_status, "taiwan_release_confirmed": False,
            "official_source_url": None, "official_source_name": None, "official_verified_at": None,
            "official_product_id": None, "official_concept_id": None, "official_release_time_utc": None}


def content_policy(game):
    """A mature rating or a lone sexuality tag is not an adult-game verdict."""
    themes = [ref.get("name", "") for ref in game.get("themes", []) if isinstance(ref, dict)]
    ratings = deepcopy(game.get("age_ratings") or [])
    if not isinstance(ratings, list) or any(not isinstance(row, dict) for row in ratings):
        raise CollectionError("invalid_age_rating_metadata")
    descriptions = []
    for rating in ratings:
        for field in ("rating_content_descriptions", "content_descriptions"):
            for item in rating.get(field) or []:
                if isinstance(item, dict):
                    descriptions.extend(text for text in (item.get("description"), (item.get("description_type") or {}).get("name")) if isinstance(text, str))
        if isinstance(rating.get("synopsis"), str):
            descriptions.append(rating["synopsis"])
    summary = game.get("summary") if isinstance(game.get("summary"), str) else ""
    normalized = {re.sub(r"[_-]", " ", text).lower().strip() for text in descriptions}
    strong = any(text in STRONG_CONTENT or EXPLICIT.search(text) for text in normalized)
    erotic = any(name.lower().strip() in {"erotic", "erotica"} for name in themes)
    explicit_primary = bool(EXPLICIT.search(summary))
    # Rating descriptors describe scenes, not the game's primary subject.
    # Require an erotic theme plus corroborating evidence before excluding it.
    if erotic and (strong or explicit_primary):
        status, reason = "excluded", "explicit_sexual_evidence"
    elif erotic or explicit_primary:
        status, reason = "review", "ambiguous_sexual_evidence"
    elif strong and not summary.strip():
        status, reason = "review", "insufficient_content_evidence"
    elif summary.strip() or descriptions:
        status, reason = "screened", "no_explicit_sexual_evidence"
    else:
        status, reason = "review", "insufficient_content_evidence"
    return {"policy_version": "nintendo-2026-11-08-v2", "status": status, "reason": reason,
            "source": "IGDB", "themes": themes, "age_ratings": ratings, "summary_present": bool(summary.strip())}


def _taiwan_or_hong_kong_nintendo(url):
    """A Nintendo page for Taiwan or Hong Kong (nintendo.com/tw/…, nintendo.com.hk, the HK eShop)."""
    parts = urlparse(url)
    host, path = (parts.hostname or "").lower(), parts.path.lower()
    return (host.endswith("nintendo.com.hk") or (host == "www.nintendo.com" and path.startswith(("/tw/", "/hk/")))
            or (host == "ec.nintendo.com" and path.startswith("/hk/")))


def normalize_game(game, start: date, end: date, checked_at: str, *, previous=None, name_registry=None,
                   release_registry=None, language_registry=None, store_state=_FROM_PREVIOUS,
                   japan_state=_FROM_PREVIOUS, code_state=_FROM_PREVIOUS, app_state=_FROM_PREVIOUS,
                   launch_state=_FROM_PREVIOUS):
    if not isinstance(game, dict) or type(game.get("id")) is not int or game["id"] <= 0:
        raise CollectionError("invalid_game_identity")
    hypes = game.get("hypes")
    if hypes is not None and (type(hypes) is not int or hypes < 0):
        raise CollectionError("invalid_hypes")
    raw_platforms = game.get("platforms")
    platform_complete = isinstance(raw_platforms, list) and bool(raw_platforms)
    if raw_platforms is not None and not isinstance(raw_platforms, list):
        raise CollectionError("invalid_platform_metadata")
    known = [reference(row) for row in raw_platforms or []]
    known_ids = {row["id"] for row in known}
    release_rows = game.get("release_dates") or []
    if not isinstance(release_rows, list):
        raise CollectionError("invalid_release_metadata")
    releases = [record for row in release_rows if (record := release_record(row)) is not None]
    for row in releases:
        if row["platform_id"] not in known_ids:
            known.append(deepcopy(PLATFORMS[row["platform_id"]]))
            known_ids.add(row["platform_id"])
            platform_complete = False
    known = sorted({row["id"]: row for row in known}.values(), key=lambda row: row["id"])
    for row in known:
        if row["id"] in PLATFORMS:
            row.update(PLATFORMS[row["id"]])
    tracked = [deepcopy(PLATFORMS[id_]) for id_ in sorted(known_ids & PLATFORMS.keys())]
    # Release dates come from IGDB, except a Taiwan day the Taiwan PlayStation
    # Store or Nintendo Taiwan currently confirms (official_store) and, before
    # IGDB's, a Switch/Switch 2 day Nintendo Japan currently lists
    # (nintendo_japan). Reviewed store registries only identify product links
    # below: their dates are snapshots that can go stale.
    outside = known_ids - PLATFORMS.keys()
    exclusive_status = "multi_platform" if outside or (platform_complete and len(known_ids) > 1) else "listed_only" if platform_complete else "unknown"
    exclusive_platform = tracked[0]["code"] if len(tracked) == 1 and not outside and platform_complete else None
    game_type_ref = game.get("game_type") or {}
    game_type = game_type_ref.get("type") if isinstance(game_type_ref, dict) else None
    if isinstance(game_type, str):
        game_type = game_type.lower().replace(" ", "_")
    else:
        game_type = CATEGORIES.get(game.get("category")) if type(game.get("category")) is int else None
    game_status_ref = game.get("game_status") or {}
    game_status = game_status_ref.get("status") if isinstance(game_status_ref, dict) else None
    cancelled = str(game_status or "").lower() in {"cancelled", "canceled", "rumored", "rumoured"} or game.get("status") in {6, 7}
    screening = content_policy(game)
    popularity = "qualified" if hypes is not None and hypes >= 30 else "observe" if hypes is not None and hypes >= 20 else "unknown" if hypes is None else "below_threshold"
    possible = [r for r in releases if (not r["range_start"] or not r["range_end"] or
                (date.fromisoformat(r["range_start"]) < end and date.fromisoformat(r["range_end"]) >= start))]
    calendar_releases, selected_records = [], {}
    # A game the owner asked for is listed whatever its day (REQUESTED_GAMES,
    # once popularity.REQUESTED_LISTED): a day after the window goes on the
    # calendar too. A day before the calendar's first one is an earlier
    # release (below), for every game.
    requested = listed_on_request(game["id"])

    def on_calendar(day):
        day = date.fromisoformat(day)
        return min(start, PUBLIC_HISTORY_START) <= day and (day < end or requested)
    # Each platform's day as the calendar would show it, inside the window or
    # not: one from before it is published as an earlier release (below).
    chosen = {}
    for code in ("NS", "NS2", "PS5"):
        selected = igdb_record(releases, code)
        if selected is None:
            continue
        selected_records[code] = selected
        chosen[code] = {key: selected[key] for key in RELEASE_FIELDS}
        if on_calendar(selected["date"]):
            calendar_releases.append(chosen[code])
    # Nintendo Japan's day comes before IGDB's while Taiwan's is unknown (nintendo_japan).
    tracked_codes = tuple(row["code"] for row in tracked)
    japan = nintendo_japan.validated_state(
        game, (previous or {}).get(nintendo_japan.FIELD) if japan_state is _FROM_PREVIOUS else japan_state, checked_at,
        tracked=tracked_codes)
    japan_rows = {}
    for code in nintendo_japan.PLATFORMS:
        product, confirmed = nintendo_japan.current(japan, code, checked_at)
        if code in tracked_codes and product:
            japan_row = nintendo_japan.japan_release(product, confirmed, selected_records.get(code), code)
            chosen[code] = japan_rows[code] = japan_row
            calendar_releases = [release for release in calendar_releases if release["platform"] != code]
            if on_calendar(japan_row["date"]):
                calendar_releases.append(japan_row)
    store = official_store.validated_state(
        game, (previous or {}).get(official_store.FIELD) if store_state is _FROM_PREVIOUS else store_state, checked_at,
        tracked=tracked_codes)
    store_evidence, confirmed_at = official_store.current_evidence(store, checked_at)
    switch_evidence, switch_confirmed_at = official_store.current_evidence(store, checked_at, "NS")
    switch2_evidence, switch2_confirmed_at = official_store.current_evidence(store, checked_at, "NS2")
    for code, evidence, confirmed in (("NS", switch_evidence, switch_confirmed_at),
                                      ("NS2", switch2_evidence, switch2_confirmed_at),
                                      ("PS5", store_evidence, confirmed_at)):
        taiwan = official_store.taiwan_release(evidence, confirmed, selected_records.get(code), code)
        if taiwan and code in japan_rows and 0 <= (date.fromisoformat(japan_rows[code]["date"])
                                                    - date.fromisoformat(taiwan["date"])).days <= JAPAN_TIME_MAX_LATER_DAYS:
            taiwan["japan_date"] = japan_rows[code]["date"]
        if taiwan:
            # The Taiwan store's day comes first, inside or outside the window.
            chosen[code] = taiwan
            calendar_releases = [row for row in calendar_releases if row["platform"] != code]
            if on_calendar(taiwan["date"]):
                calendar_releases.append(taiwan)
    # A version its Taiwan store page lists without a day has none, not IGDB's:
    # PS5 on the Taiwan PlayStation Store (2026-12-06, the owner: 「PS商店頁 沒寫
    # 日期 那就是日期未定」); NS/NS2 under Nintendo Taiwan's 發售日未定 or marked
    # undecided by its search, unless Nintendo Japan gives the day (2026-12-07:
    # 「如果有主機頁 但主機頁沒有 公布日期 就表示日期未定」).
    undated_releases = []
    for code, evidence, confirmed in (("NS", switch_evidence, switch_confirmed_at),
                                      ("NS2", switch2_evidence, switch2_confirmed_at),
                                      ("PS5", store_evidence, confirmed_at)):
        mark = official_store.undated_release(evidence, confirmed, code) if code in tracked_codes else None
        if not mark or (code in nintendo_japan.PLATFORMS and nintendo_japan.current(japan, code, checked_at)[0]):
            continue
        chosen.pop(code, None)
        calendar_releases = [row for row in calendar_releases if row["platform"] != code]
        undated_releases.append(mark)
    calendar_releases.sort(key=lambda row: ("NS", "NS2", "PS5").index(row["platform"]))
    # A version out before the calendar's first day: the game page says when it
    # came out, not 「日期未收錄」 (the owner, 2026-12-05, Coral Island's PS5 version,
    # 2023-11-14 on the Taiwan store). It never goes on the calendar.
    earlier_releases = [deepcopy(chosen[code]) for code in ("NS", "NS2", "PS5") if code in chosen and code in tracked_codes
                        and date.fromisoformat(chosen[code]["date"]) < min(start, PUBLIC_HISTORY_START)]
    reasons = []
    if not tracked:
        reasons.append("no_tracked_native_platform")
    if game_type not in ALLOWED_TYPES and not requested:
        # A game the owner asked for is listed whatever IGDB calls it (The Witcher 3:
        # Wild Hunt Remastered: 「平台版本表有 Steam、PS5、NS2 三列」).
        reasons.append("not_standalone_game")
    if cancelled:
        reasons.append("cancelled_or_rumored")
    if screening["status"] != "screened":
        reasons.append("content_" + screening["status"])
    if popularity != "qualified" and not requested:
        reasons.append("hypes_" + popularity)
    if not calendar_releases and not (requested and earlier_releases):
        reasons.append("no_exact_release_in_window")
    url = safe_url(game.get("url"), ["igdb.com"])
    cover = game.get("cover") or {}
    cover_url = safe_url(cover.get("url") if isinstance(cover, dict) else None, ["images.igdb.com"])
    if cover_url:
        cover_url = cover_url.replace("/t_thumb/", "/t_cover_big/")
    websites = []
    for website in game.get("websites") or []:
        if isinstance(website, dict) and (website_url := safe_url(website.get("url"))):
            websites.append({"url": website_url})
    nintendo_urls = [row["url"] for row in websites if safe_url(row["url"], ["nintendo.com", "nintendo.co.jp", "nintendo.com.hk"])]
    from .playstation import official_url as playstation_official_url
    playstation_urls = [row["url"] for row in websites if playstation_official_url(row["url"])]
    # Reviewed platform evidence can identify a regional store product even
    # when IGDB has not linked it yet. Never copy a Nintendo URL to PS5.
    for evidence in list(platform_language_support(game, tracked, language_registry).values()) + list(platform_editions(game, tracked, language_registry).values()):
        if (link := playstation_official_url(evidence.get("source_url"))) and link not in playstation_urls:
            playstation_urls.insert(0, link)
    for registry_row in official_releases(game, release_registry):
        if registry_row["platform"] == "PS5" and (link := playstation_official_url(registry_row["url"])) and link not in playstation_urls:
            playstation_urls.insert(0, link)
    # The Taiwan store item the PS5 day or languages came from is a shop link too.
    if store_evidence and store_evidence["source_url"] not in playstation_urls:
        playstation_urls.append(store_evidence["source_url"])
    # The software codes of the US eShop pages IGDB links today, and of those the
    # game's name leads to (nintendo_codes).
    code_reads = nintendo_codes.validated_state(
        game, (previous or {}).get(nintendo_codes.FIELD) if code_state is _FROM_PREVIOUS else code_state, checked_at,
        nintendo_codes.guesses(game, tracked_codes))
    languages = platform_language_support(game, tracked, language_registry)
    official_store.apply_languages(languages, store_evidence, confirmed_at)
    official_store.apply_switch_languages(languages, store, checked_at)
    nintendo_japan.apply_languages(languages, japan, checked_at)
    # The last source: the US eShop pages' lists (the owner, 2026-12-08).
    nintendo_codes.apply_languages(languages, code_reads)
    # Nintendo's own listings matched an eShop product: its Hong Kong eShop page
    # is the shop, and its official title a Chinese name the game may lack.
    products = official_store.nintendo_products(store)
    # The program IDs' answers and the bound products' Hong Kong page checks (nintendo_apps).
    apps = nintendo_apps.validated_state(
        game, (previous or {}).get(nintendo_apps.FIELD) if app_state is _FROM_PREVIOUS else app_state, checked_at,
        nintendo_codes.version_applications(code_reads), {product["nsuid"] for _, product in products})
    # When the versions really went on sale, where an eShop's launch discount says (nintendo_launch).
    launch_days = {row["platform"]: date.fromisoformat(row["date"]) for row in earlier_releases + calendar_releases}
    launches = nintendo_launch.validated_state(
        game, (previous or {}).get(nintendo_launch.FIELD) if launch_state is _FROM_PREVIOUS else launch_state,
        checked_at, launch_days)
    platform_urls = {"PS5": playstation_urls[0]} if playstation_urls else {}
    unsold = set()
    for code, product in products:
        if nintendo_apps.sold(apps, product["nsuid"]) is False:
            # Hong Kong's eShop does not sell it (its page is gone): Nintendo Taiwan's site
            # search, where its Taiwan day is, without Hong Kong's price (the owner,
            # 2026-12-07 13:31); Taiwan's, when its eShop sells it, shows (2026-12-22).
            evidence = (store.get(code) or {}).get("evidence") or {}
            platform_urls[code] = nintendo_taiwan_search.page_url(
                evidence.get("title") or product.get("tw_title") or product["titles"][0])
            unsold.add(code)
        else:
            platform_urls[code] = nintendo_eshop.title_url(product["nsuid"])
    # Not sold in Taiwan or Hong Kong: Nintendo Japan's eShop page is the shop
    # (the owner, 2026-12-05: 「任天堂 eShop（日本）」, Coral Island's NS2 version),
    # unless IGDB links a Taiwan or Hong Kong Nintendo page.
    local_page = any(_taiwan_or_hong_kong_nintendo(url) for url in nintendo_urls)
    prices = official_store.platform_prices(store, checked_at, unsold)
    for code in ("NS", "NS2"):
        product, _ = nintendo_japan.current(japan, code, checked_at)
        if code in tracked_codes and code not in platform_urls and not local_page and product and product.get("nsuid"):
            platform_urls[code] = nintendo_japan.STORE_URL.format(product["nsuid"])
            # Its price there, in yen (the owner, 2026-12-06: 「用日圓」).
            if code not in prices and (row := nintendo_japan.price(japan, code, checked_at)):
                prices[code] = row
    # Not sold in Japan either: the version's US eShop page, one IGDB links or the
    # one its name leads to (the owner, 2026-12-08: 「任天堂 eShop（美國）」, Wish Upon
    # A Llama), unless IGDB links a Taiwan or Hong Kong Nintendo page.
    for code, link in nintendo_codes.store_links(code_reads).items():
        if code in tracked_codes and code not in platform_urls and not local_page:
            platform_urls[code] = link
    # A PS5 version the Taiwan PlayStation Store does not have, or has not been
    # checked for: the US store item IGDB links (the owner, 2026-12-08: 「PlayStation
    # 商店（美國）」). Not when the Taiwan store has the item and it did not match:
    # the link likely names another product.
    if "PS5" in tracked_codes and "PS5" not in platform_urls and (link := official_store.us_store_link(game, store)):
        platform_urls["PS5"] = link
    naming = names(game, registry=name_registry, previous=previous)
    naming = nintendo_official.official_name(game, products, naming) or naming
    result = {"id": "igdb:" + str(game["id"]), "igdb_id": game["id"],
              **naming,
              "hypes": hypes, "hypes_status": "missing" if hypes is None else "available",
              "popularity_status": popularity,
              # Listed at the owner's request (REQUESTED_GAMES): the site then reads its
              # game type, a day after the window or only an earlier day as the owner's call.
              **({"listed_on_request": True} if requested else {}),
              "platforms": tracked, "known_platforms": known,
              "platform_language_support": languages,
              "platform_editions": platform_editions(game, tracked, language_registry),
              "game_modes": game_modes(game), "multiplayer_modes": multiplayer_modes(game),
              "platform_data_complete": platform_complete,
              "exclusivity": {"status": exclusive_status, "platform": exclusive_platform, "source": "IGDB", "url": url},
              "releases": calendar_releases, "earlier_releases": earlier_releases,
              "undated_releases": undated_releases,
              "release_records": releases, "cover_image": cover_url, "url": url,
              "websites": websites, "nintendo_url": nintendo_urls[0] if nintendo_urls else None,
              "playstation_url": playstation_urls[0] if playstation_urls else None,
              "platform_urls": dict(sorted(platform_urls.items(), key=lambda item: ("NS", "NS2", "PS5").index(item[0]))),
              "platform_prices": dict(sorted(prices.items(), key=lambda item: ("NS", "NS2", "PS5").index(item[0]))),
              "platform_on_sale": nintendo_launch.public(launches, launch_days),
              "platform_demos": official_store.platform_demos(store, checked_at),
              "platform_play_modes": dict(sorted({**official_store.platform_play_modes(store, checked_at),
                                                  **nintendo_japan.play_modes(japan, checked_at, tracked_codes)}.items(),
                                                 key=lambda item: ("NS", "NS2", "PS5").index(item[0]))),
              "platform_early_access": official_store.platform_early_access(store, checked_at),
              "game_type": game_type, "content_screening": screening,
              "sexual_content_screened": screening["status"] == "screened", "calendar_eligible": not reasons,
              "eligibility_reasons": reasons, "possible_in_window": bool(possible), "checked_at": checked_at,
              "first_observed_at": (previous or {}).get("first_observed_at", checked_at),
              **game_profile(game), "raw": deepcopy(stored_raw(game))}
    if store:
        result[official_store.FIELD] = store
    if japan:
        result[nintendo_japan.FIELD] = japan
    if code_reads:
        result[nintendo_codes.FIELD] = code_reads
    if apps:
        result[nintendo_apps.FIELD] = apps
    if launches:
        result[nintendo_launch.FIELD] = launches
    result.update(describe(game, previous=previous, official_candidates=description_candidates(
        game, language_registry=language_registry, release_registry=release_registry, name_registry=name_registry,
        nintendo=nintendo_official.description_candidates(game, products))))
    # A store item already matched for the Chinese description is the PS5 shop without another link.
    apply_store_link(result)
    history = deepcopy((previous or {}).get("platform_history") or [])
    if not isinstance(history, list):
        raise CollectionError("invalid_previous_history")
    snapshot = {"known_platforms": deepcopy(known), "release_records": deepcopy(releases)}
    latest = history[-1] if history else None
    if latest is None or any(latest.get(key) != value for key, value in snapshot.items()):
        history.append({"checked_at": checked_at, **snapshot})
    result["platform_history"] = history[-100:]
    if lookup := previous_lookup(game, previous):
        result["steam_name_lookup"] = lookup
    return result


# The receipt's 「30 天內上市」: a version without a shop page out within this many days.
STORE_PAGE_SOON_DAYS = 30


def store_page_summary(rows, today):
    """Each published console version's shop on its game page, for the receipt
    (the owner, 2026-12-08): per platform, the versions, those with no shop page
    (the page links IGDB's instead), those of them out within
    STORE_PAGE_SOON_DAYS, and those whose shop is a US store page."""
    from .playstation import us_store_url as playstation_us_url
    platforms = {code: {"version_count": 0, "without_store_count": 0, "without_store_soon_count": 0,
                        "us_store_count": 0} for code in ("NS", "NS2", "PS5")}
    for row in rows:
        for code, counts in platforms.items():
            if not any(platform.get("code") == code for platform in row.get("platforms", [])):
                continue
            counts["version_count"] += 1
            link = (row.get("platform_urls") or {}).get(code) or row.get("playstation_url" if code == "PS5" else "nintendo_url")
            if not link:
                counts["without_store_count"] += 1
                day = next((release.get("date") for release in (row.get("releases") or []) + (row.get("earlier_releases") or [])
                            if release.get("platform") == code), None)
                if day and 0 <= (date.fromisoformat(day) - today).days <= STORE_PAGE_SOON_DAYS:
                    counts["without_store_soon_count"] += 1
            elif (playstation_us_url({"websites": [{"url": link}]}) if code == "PS5"
                  else nintendo_codes.us_store_page(link)):
                counts["us_store_count"] += 1
    return {"schema_version": 1, "platforms": platforms}


# The reasons a game off the list can still be listed by its console pages'
# days: no exact IGDB day in the window and, for an NS/NS2 game whose PopScore
# is at the bar (popscore_at_bar), the interest reasons.
STORE_PAGE_REASONS = {"no_exact_release_in_window", "hypes_observe", "hypes_below_threshold", "hypes_unknown"}


def popscore_at_bar(row, cuts):
    """Whether an NS/NS2 game's PopScore reaches the bar of the games IGDB dates
    (popularity.admit's cuts), or PopScore admitted it before."""
    own = row.get("popscore") if isinstance(row.get("popscore"), dict) else {}
    cuts = cuts if isinstance(cuts, dict) else {}
    return bool(row.get("popscore_admitted_at")) or any(
        isinstance(own.get(name), (int, float)) and own[name] > 0 and isinstance(cuts.get(name), (int, float))
        and own[name] >= cuts[name] for name in popularity.TYPES.values())


def release_time_summary(rows):
    """The 08:30 receipt's NS/NS2 release times: versions shown at Nintendo
    Japan's 00:00 (a Japan day, or a Taiwan or Hong Kong day with Japan's a day
    later) and those shown at 00:00 Taiwan time (an official day alone or the
    same as Japan's, since 2026-12-22, or IGDB's)."""
    counts = {code: {"japan_time": 0, "kept": 0} for code in nintendo_japan.PLATFORMS}
    for row in rows:
        for release in row.get("releases", []):
            if release.get("platform") in counts:
                japan = (release.get("japan_date") or "") > release["date"] or (
                    release.get("region") == "japan" and release.get("source") == "official_registry")
                counts[release["platform"]]["japan_time" if japan else "kept"] += 1
    return counts


def igdb_status_summary(rows, public_ids):
    """The 08:30 receipt's IGDB release-date statuses of the published games'
    NS/NS2/PS5 records, by platform: a patch, compatibility or other status that
    is not a launch (launch_records) shows here the day IGDB first uses it."""
    counts = {code: {} for code in ("NS", "NS2", "PS5")}
    for key in public_ids:
        for record in (rows.get(key) or {}).get("release_records") or []:
            if record.get("platform") in counts:
                name = str(record.get("status") or "none")
                counts[record["platform"]][name] = counts[record["platform"]].get(name, 0) + 1
    return {code: dict(sorted(found.items())) for code, found in counts.items()}


def store_page_versions(row, start, cuts):
    """The versions of a game off the list whose console pages are looked for
    (the owner, 2026-12-07: 「主機清單收不收這款 應該要看主機頁 如果沒有再參考
    IGDB」), as platform codes, or (): a game that meets every condition but the
    day (a standalone game, not cancelled, screened; hypes, or for NS/NS2 a
    PopScore at the bar) and has no exact IGDB day in the window; not a version
    IGDB says came out before the window. Every version of a game the owner
    asked for (REQUESTED_GAMES), whatever its day or reasons (tracked before
    they are listed on request, popularity.REQUESTED_LISTED)."""
    reasons = set(row.get("eligibility_reasons") or [])
    codes = tuple(platform["code"] for platform in row.get("platforms") or [] if platform.get("code") in ("NS", "NS2", "PS5"))
    if row.get("calendar_eligible") or not codes:
        return ()
    if row.get("igdb_id") in REQUESTED_GAMES:
        return codes
    if reasons - STORE_PAGE_REASONS or "no_exact_release_in_window" not in reasons:
        return ()
    if any(reason.startswith("hypes_") for reason in reasons) and not (
            any(code in ("NS", "NS2") for code in codes) and popscore_at_bar(row, cuts)):
        return ()
    first = min(start, PUBLIC_HISTORY_START)
    return tuple(code for code in codes if not released_before(row.get("release_records") or [], code, first))


def store_candidate_summary(rows, previous_rows, candidate_count, checked, start, end):
    """The console pages looked for off the list, for the receipt (the owner,
    2026-12-07): the games looked for (candidate_count) and this run's lookups
    for them (checked); the listed games IGDB alone would not list, whose console
    pages give their days (new: not listed before this run), with how each
    NS/NS2 product of Nintendo Taiwan's day was matched; of those, the ones
    matched by name, not by software code (listed_by_name, for the coming talk
    on the 60-day rule); the games with a version whose console page gives no
    day (日期未定) and where they show (shown: list, steam_page, none); and the
    games the owner asked for (REQUESTED_GAMES) with their reasons."""
    first = min(start, PUBLIC_HISTORY_START)

    def shown(row):
        return "list" if row.get("calendar_eligible") else "steam_page" if undated_with_steam(row) else "none"

    listed, by_name, undated, requested = [], [], [], []
    for key, row in sorted(rows.items(), key=lambda item: item[1].get("igdb_id") or 0):
        name = row.get("display_name") or row.get("name_en")
        codes = [platform.get("code") for platform in row.get("platforms") or []]
        records = row.get("release_records") or []
        if (row.get("calendar_eligible") and not listed_on_request(row.get("igdb_id"))
                and not any((record := igdb_record(records, code)) and first <= date.fromisoformat(record["date"]) < end
                            for code in codes)):
            versions = {}
            for release in row.get("releases") or []:
                entry = {"date": release["date"], "source": release.get("region")}
                product = (((row.get(official_store.FIELD) or {}).get(release["platform"]) or {}).get("product") or {})
                if release["platform"] in ("NS", "NS2") and release.get("region") == "taiwan" and product.get("matched_by"):
                    entry["matched_by"] = product["matched_by"]
                versions[release["platform"]] = entry
            listed.append({"id": key, "name": name, "new": ((previous_rows or {}).get(key) or {}).get("calendar_eligible") is not True,
                           "platforms": versions})
            if any(entry.get("matched_by") == "name" for entry in versions.values()):
                by_name.append(key)
        if row.get("undated_releases"):
            undated.append({"id": key, "name": name, "platforms": [mark["platform"] for mark in row["undated_releases"]],
                            "shown": shown(row)})
        if row.get("igdb_id") in REQUESTED_GAMES:
            requested.append({"id": key, "name": name, "shown": shown(row),
                              "reasons": list(row.get("eligibility_reasons") or [])})
    return {"schema_version": 1, "candidate_count": candidate_count, "checked": dict(sorted(checked.items())),
            "listed": listed, "listed_by_name": by_name, "undated": undated, "requested": requested}


_STEAM_APP = re.compile(r"^https://store\.steampowered\.com/app/([1-9][0-9]*)(?:/[^/?#]*)?/?$")


def undated_with_steam(row):
    """A game every tracked console version of which its store lists without a
    day (undated_releases), qualified otherwise, that IGDB links to one Steam app.

    It is published apart (undated_games), so the site can show those versions on
    the Steam game's page only and never on the calendar (2026-12-06, the owner:
    「PS5版月曆不出現 只出現在遊戲頁那邊」; Warhammer 40,000: Dark Heresy).
    """
    apps = {match.group(1) for website in row.get("websites") or []
            if isinstance(website, dict) and isinstance(website.get("url"), str)
            and (match := _STEAM_APP.match(website["url"]))}
    return (row.get("eligibility_reasons") == ["no_exact_release_in_window"] and bool(row.get("undated_releases"))
            and not row.get("releases") and not row.get("earlier_releases") and len(apps) == 1)


def validate_retained_candidate(row, id_, checked_at):
    """Validate an existing nonpublic ledger row without reinterpreting its raw data.

    This is deliberately a persistence check, not a fresh normalization or a new
    observation. The publisher also checks equality against its current baseline.
    """
    def invalid():
        raise CollectionError("invalid_retained_candidate")

    def stamp(value):
        if not isinstance(value, str):
            invalid()
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.utcoffset() is None:
                invalid()
            return parsed
        except (ValueError, TypeError):
            invalid()

    if (type(id_) is not int or id_ <= 0 or not isinstance(row, dict)
            or row.get("id") != "igdb:" + str(id_)
            or type(row.get("igdb_id")) is not int or row["igdb_id"] != id_
            or row.get("calendar_eligible") is not False):
        invalid()
    raw = row.get("raw")
    if (not isinstance(raw, dict) or type(raw.get("id")) is not int or raw["id"] != id_
            or not isinstance(raw.get("name"), str) or not raw["name"].strip()
            or row.get("name_en") != raw["name"].strip()):
        invalid()
    for field in ("display_name", "name_en", "name_source", "hypes_status", "popularity_status"):
        if not isinstance(row.get(field), str) or not row[field].strip():
            invalid()
    for field in ("name_zh_tw", "name_url", "cover_image", "url", "nintendo_url", "playstation_url", "game_type"):
        if field not in row or (row[field] is not None and not isinstance(row[field], str)):
            invalid()
    for field in ("platforms", "known_platforms", "game_modes", "multiplayer_modes", "releases",
                  "release_records", "websites", "platform_history"):
        if not isinstance(row.get(field), list) or any(not isinstance(item, dict) for item in row[field]):
            invalid()
    # Rows kept from before 2026-12-05 have no earlier releases or play modes yet.
    if "earlier_releases" in row and (not isinstance(row["earlier_releases"], list)
                                      or any(not isinstance(item, dict) for item in row["earlier_releases"])):
        invalid()
    if "undated_releases" in row and (not isinstance(row["undated_releases"], list)
                                      or any(not isinstance(item, dict) for item in row["undated_releases"])):
        invalid()
    if "platform_play_modes" in row and not isinstance(row["platform_play_modes"], dict):
        invalid()
    for field in ("platform_language_support", "platform_editions", "platform_urls", "exclusivity"):
        if not isinstance(row.get(field), dict):
            invalid()
    for field in ("platform_data_complete", "sexual_content_screened", "possible_in_window"):
        if type(row.get(field)) is not bool:
            invalid()
    hypes = row.get("hypes")
    if "hypes" not in row or (hypes is not None and (type(hypes) is not int or hypes < 0)):
        invalid()
    popularity = ("qualified" if hypes is not None and hypes >= 30 else "observe" if hypes is not None
                  and hypes >= 20 else "unknown" if hypes is None else "below_threshold")
    if (row["hypes_status"] != ("missing" if hypes is None else "available")
            or row["popularity_status"] != popularity or raw.get("hypes") != hypes):
        invalid()
    screening = row.get("content_screening")
    if (not isinstance(screening, dict) or screening.get("status") not in {"screened", "review", "excluded"}
            or not isinstance(screening.get("policy_version"), str)
            or not isinstance(screening.get("reason"), str)
            or row["sexual_content_screened"] is not (screening["status"] == "screened")):
        invalid()
    reasons = row.get("eligibility_reasons")
    if not isinstance(reasons, list) or not reasons or any(not isinstance(reason, str) or not reason for reason in reasons):
        invalid()
    observed, first, current = stamp(row.get("checked_at")), stamp(row.get("first_observed_at")), stamp(checked_at)
    if not first <= observed <= current or not row["platform_history"]:
        invalid()
    for history in row["platform_history"]:
        if (not first <= stamp(history.get("checked_at")) <= observed
                or not isinstance(history.get("known_platforms"), list)
                or not isinstance(history.get("release_records"), list)):
            invalid()
    return row


def build_documents(raw_games, *, start: date, checked_at: str, previous=None, source=None, name_registry=None,
                    release_registry=None, language_registry=None, retained_unavailable_ids=(), popscore=None,
                    store_states=None, japan_states=None, code_states=None, app_states=None, launch_states=None):
    """store_states: this run's Taiwan store checks by game, japan_states its Nintendo Japan
    lookups, code_states its US eShop code reads, app_states its program ID asks and Hong
    Kong page checks, launch_states its launch times; other games keep their stored state."""
    end = start + timedelta(days=365)
    prior_games = (previous or {}).get("games") or {}
    games = {}
    for raw in raw_games:
        key = "igdb:" + str(raw.get("id")) if isinstance(raw, dict) else "invalid"
        if key in games:
            raise CollectionError("duplicate_game_identity")
        games[key] = normalize_game(raw, start, end, checked_at, previous=prior_games.get(key),
                                    name_registry=name_registry, release_registry=release_registry,
                                    language_registry=language_registry,
                                    store_state=(store_states[key] if store_states and key in store_states
                                                 else _FROM_PREVIOUS),
                                    japan_state=(japan_states[key] if japan_states and key in japan_states
                                                 else _FROM_PREVIOUS),
                                    code_state=(code_states[key] if code_states and key in code_states
                                                else _FROM_PREVIOUS),
                                    app_state=(app_states[key] if app_states and key in app_states
                                               else _FROM_PREVIOUS),
                                    launch_state=(launch_states[key] if launch_states and key in launch_states
                                                  else _FROM_PREVIOUS))
    retained_ids = list(retained_unavailable_ids)
    if (any(type(id_) is not int or id_ <= 0 for id_ in retained_ids)
            or len(set(retained_ids)) != len(retained_ids)):
        raise CollectionError("invalid_retained_candidate")
    for id_ in sorted(retained_ids):
        key = "igdb:" + str(id_)
        if key in games:
            raise CollectionError("invalid_retained_candidate")
        games[key] = deepcopy(validate_retained_candidate(prior_games.get(key), id_, checked_at))
    missing_prior = set(prior_games) - set(games)
    if missing_prior:
        raise CollectionError("previous_game_lookup_incomplete")
    # NS/NS2 games may also qualify by IGDB PopScore; without fresh values the
    # stored ones are used, so the publisher's rebuild reaches the same result.
    popscore_summary = popularity.admit(games, popscore, start=start, end=end, checked_at=checked_at,
                                        previous_rows=prior_games, skip={"igdb:" + str(id_) for id_ in retained_ids})
    window = {"start": start.isoformat(), "end": end.isoformat(), "end_inclusive": False, "time_zone": "Asia/Taipei"}
    complete = not retained_ids
    provenance = {"provider": "IGDB", "hypes_threshold": 30, **(source or {}), "popscore": popscore_summary,
                  "release_date_policy": official_store.RELEASE_DATE_POLICY, "complete": complete,
                  "ledger_complete": True, "lookup_complete": complete, "public_complete": True}
    master = {"schema_version": 1, "generated_at": checked_at, "window": window, "source": provenance, "games": games}
    public, undated_public = [], []
    for row in games.values():
        if row["igdb_id"] in bonus_editions.NOT_LISTED:
            continue
        if row["calendar_eligible"] or undated_with_steam(row):
            (public if row["calendar_eligible"] else undated_public).append(
                {key: deepcopy(value) for key, value in row.items()
                 if key not in {"raw", "content_screening", "eligibility_reasons", "release_records", "possible_in_window", "platform_history", "steam_name_lookup", "popscore_admitted_at", official_store.FIELD, nintendo_japan.FIELD, nintendo_codes.FIELD, nintendo_apps.FIELD, nintendo_launch.FIELD, *DESCRIPTION_PRIVATE_FIELDS}})
    public = bonus_editions.merge(public)
    # A requested game may have only a day from before the calendar (REQUESTED_GAMES).
    public.sort(key=lambda row: (min(r["date"] for r in row["releases"] or row["earlier_releases"]), row["id"]))
    undated_public.sort(key=lambda row: row["id"])
    counts = {status: sum(row["popularity_status"] == status for row in games.values())
              for status in ("qualified", "observe", "below_threshold", "unknown")}
    catalog = {"schema_version": 1, "generated_at": checked_at, "window": window, "source": provenance, "games": public,
               "undated_games": undated_public}
    refresh = {"schema_version": 1, "generated_at": checked_at, "complete": complete,
               "ledger_complete": True, "lookup_complete": complete, "public_complete": True,
               "status": "complete" if complete else "partial",
               "candidate_count": len(games), "public_count": len(public), "undated_count": len(undated_public),
               "popularity_counts": counts,
               "content_review_count": sum(row["content_screening"]["status"] == "review" for row in games.values()),
               "content_excluded_count": sum(row["content_screening"]["status"] == "excluded" for row in games.values()),
               "pending_count": len(retained_ids), "unavailable_count": len(retained_ids),
               "popscore_admitted_count": popscore_summary["admitted_count"], "source": provenance}
    return master, catalog, refresh
