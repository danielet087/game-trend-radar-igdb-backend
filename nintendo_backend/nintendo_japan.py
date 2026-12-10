"""Nintendo Japan's own release days for NS and NS2 games, before IGDB's.

When no Taiwan official day is known for a Switch or Switch 2 version, the
calendar shows Nintendo Japan's day instead of IGDB's (owner, 2026-12-05). In
a check that day of the 53 versions with both a confirmed Taiwan day and a
Japan day, Japan's was Taiwan's for 44 and IGDB's for 37; IGDB was never right
where Japan was wrong. Japan's calendar day is used as it is: Nintendo Japan
opens a game at midnight in Japan, and the Taiwan day matched that calendar
day 44 times but the same moment in Taiwan time (the evening before) only 5.

Nintendo Japan's site finds its software through SEARCH_URL. A due game is
looked up by its Japanese title (IGDB's ja-JP localization), then by its IGDB
name: one or two requests, on a cadence (is_due). A result is a version of the
game only as its full game (download, package or both; never DLC or a set), on
that hardware, with a single day (the one nearest IGDB's when IGDB has a day
for that version; when a package alone lists another day, the eShop's own: its
download's): by software code first (2026-12-05, the owner; the codes of the US
eShop pages IGDB links, nintendo_codes: an exact code, else the same software,
the first four characters), else by an exact title (nintendo_taiwan.game_keys,
"中文 (English)" pairs, and a Switch 2 "Nintendo Switch 2 Edition" suffix).
Among a code's products of that day, the one with the game's name, else the
shortest title, is the game (not its Deluxe Edition). The product's own code is
kept: Nintendo Taiwan's products are matched by it too (nintendo_official). No
redirects or retries; a rate limit stops the run's requests.

A version its names do not find is then looked for by its own software codes
(2026-12-09, ticket 日本eShop沒對到: Japanese titles IGDB does not know, such as
ペルソナ４ リバイバル for Persona 4 Revival): the codes of that version's US
eShop page and of its Nintendo Taiwan product (Nintendo Taiwan's site data
gives every product's code; Taiwan's ACRDA is Japan's ACRDA, Taiwan's ACPEB
Japan's ACPEA). The search filters by code (`fq=icode_s:ACPE*`, the same
software); a product found so must be a full game on that version's hardware
with one of the version's codes (an exact code first, else the same software),
never only a similar name.

Before names and codes, a version's program ID (2026-12-10, ticket
任天堂港日eShop程式ID對應; nintendo_apps): the Japan eShop title ID Nintendo's
redirect finds for it is searched (`fq=nsuid_s:`), and the full game with that
ID on the version's hardware is its product, with no name to agree; a version
with such an ID is looked for by nothing else. A lookup from before the ID was
found is repeated once (is_due).

A product found stands until a lookup answers without it (merge), however
long lookups go unanswered (the owner, 2026-12-07: 「有主機頁之後一直追主機頁」;
before 2026-12-08 a day lapsed after 14 days). Taiwan's official day still
comes first (catalog).

A version sold in neither Taiwan nor Hong Kong has Nintendo Japan's eShop as its
shop (catalog); its price there, in yen, is kept with the product (merge_price,
price; the owner, 2026-12-06: 「用日圓」) and read while the game's prices are.

The product's languages (its `lang`) fill a version whose languages nothing
else gives (apply_languages; the owner, 2026-12-05). Its player counts (on one
console, by local wireless and online) say whether the version plays alone or
together (play_modes; the owner, 2026-12-05, like the PS5 version's).
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import re
import time
from zoneinfo import ZoneInfo

import requests

from . import nintendo_eshop, nintendo_official, nintendo_taiwan, official_store
from .languages import support_entry

SEARCH_URL = "https://search.nintendo.jp/nintendo_soft/search.json"
SCHEDULE_URL = "https://www.nintendo.com/jp/schedule/"
STORE_URL = "https://store-jp.nintendo.com/item/software/D{}"
SOURCE_NAMES = {"eshop": "Nintendo 日本 eShop", "schedule": "任天堂日本"}
FIELD = "nintendo_japan"
PLATFORMS = ("NS", "NS2")
HARDWARE = {"1_HAC": "NS", "05_BEE": "NS2"}
# Full games: download only, package and download, package only.
FULL_GAME_FORMS = {"HAC_DL", "HAC_DOWNLOADABLE", "HAC_CARD", "BEE_DL", "BEE_DOWNLOADABLE", "BEE_CARD"}
# The full games the eShop sells: download only, package and download.
DOWNLOAD_FORMS = {"HAC_DL", "HAC_DOWNLOADABLE", "BEE_DL", "BEE_DOWNLOADABLE"}
GAME_CATEGORIES = {None, "dl_soft"}
NS2_EDITION = nintendo_taiwan.normalize("Nintendo Switch 2 Edition")
RESULT_LIMIT = 50
MAX_REQUESTS = 150
TIMEOUT_SECONDS = 10
MAX_BYTES = 2_000_000
PAUSE_SECONDS = 0.5
FAR_INTERVAL_DAYS, NEAR_WINDOW_DAYS = 3, 14
# Among a version's Japan products with different days, only those this close
# to IGDB's day count; and none from more than a year before the check.
MAX_DAYS_FROM_IGDB = 366
OLDEST_DAYS = 365
ANSWERS = {"confirmed", "unconfirmed"}
# Lookups before products kept their codes (2026-12-05): a game checked after its
# day is looked up once more where codes can add something (is_due).
CODES_SINCE = datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc)
# Lookups before products kept their languages (2026-12-05): a game with a
# product found without them is looked up once more (is_due).
LANGUAGES_SINCE = datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc)
# Lookups before products kept their player counts (2026-12-05): a game with a
# product found without them is looked up once more (is_due).
PLAYERS_SINCE = datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc)
# Lookups before a version was looked for by its software codes (2026-12-09): a
# game with a version still not found that has codes is looked up once more (is_due).
CODE_SEARCH_SINCE = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)
# A lookup's code searches: one for each software (four characters) its missing versions have.
MAX_CODE_SEARCHES = 4
# A product's player counts: on one console (`player`), by local wireless
# between consoles (`lplayer`) and online (`nplayer`), each "N" or "N~M".
PLAYER_FIELDS = {"local": "player", "wireless": "lplayer", "online": "nplayer"}
# Nintendo Japan's language codes (a product's `lang`) as the site's codes.
LANGUAGE_CODES = {"ja": "ja", "en": "en", "en_US": "en", "en_GB": "en", "zh_TW": "zh-Hant", "zh_CN": "zh-Hans",
                  "ko": "ko", "fr": "fr", "fr_US": "fr", "de": "de", "es": "es", "es_US": "es-419", "it": "it",
                  "nl": "nl", "ru": "ru", "pl": "pl", "pt": "pt", "pt_US": "pt-BR", "th": "th"}
OUTCOMES = ANSWERS | {"unavailable", "rate_limited", "budget_exhausted"}
TAIPEI = ZoneInfo("Asia/Taipei")
_NSUID = re.compile(r"7001\d{10}")
_CODE = re.compile(r"[A-Z0-9]{5}")
_SOFTWARE = re.compile(r"[A-Z0-9]{4}")
_SDATE = re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,2})")
_LANG = re.compile(r"[a-z]{2}(?:_[A-Z]{2})?")
_PLAYERS = re.compile(r"(\d{1,2})(?:[~～](\d{1,2}))?")


def _stamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.utcoffset() is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _day(value):
    stamp = _stamp(value)
    return stamp.astimezone(TAIPEI).date() if stamp else None


def _valid_day(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def source(product):
    """(URL, name): the product's Japan eShop page, else Nintendo Japan's schedule."""
    if product.get("nsuid"):
        return STORE_URL.format(product["nsuid"]), SOURCE_NAMES["eshop"]
    return SCHEDULE_URL, SOURCE_NAMES["schedule"]


def _most_players(value):
    """The most players a count lists ("1", "2~8"); None when it lists none, False when it is off."""
    if value is None or value == []:
        return None
    if not isinstance(value, list) or len(value) > 10:
        return False
    most = 0
    for text in value:
        match = _PLAYERS.fullmatch(text.strip()) if isinstance(text, str) else None
        low, high = (int(match[1]), int(match[2] or match[1])) if match else (0, 0)
        if not 1 <= low <= high <= 99:
            return False
        most = max(most, high)
    return most


def parse_players(item):
    """{"local", "wireless", "online"}: the most players each way (None where the
    product lists none), or None when it lists no count at all or one is off."""
    counts = {key: _most_players(item.get(field)) for key, field in PLAYER_FIELDS.items()}
    if any(count is False for count in counts.values()) or all(count is None for count in counts.values()):
        return None
    return counts


def valid_players(value):
    return (isinstance(value, dict) and set(value) == set(PLAYER_FIELDS)
            and all(count is None or (type(count) is int and 1 <= count <= 99) for count in value.values())
            and any(count is not None for count in value.values()))


def parse_item(item):
    """A search result as a full game {platform, title, date, nsuid, code, lang, players, download, ended}, or None.

    lang: the languages Nintendo Japan lists for the product, as its own codes
    (empty when it lists none); players: parse_players; download: whether the
    eShop sells it (not a package alone); ended: its sale has ended
    (sales_termination)."""
    if not isinstance(item, dict):
        return None
    platform = HARDWARE.get(item.get("hard"))
    if (platform is None or item.get("sform") not in FULL_GAME_FORMS
            or item.get("sctg") not in GAME_CATEGORIES):
        return None
    title, sdate, dsdate = item.get("title"), item.get("sdate"), item.get("dsdate")
    if not isinstance(title, str) or not 0 < len(title.strip()) <= 240 or "\n" in title:
        return None
    match = _SDATE.fullmatch(sdate) if isinstance(sdate, str) else None
    if not match or not isinstance(dsdate, str):
        return None
    try:
        day = date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None
    # The display day and the sortable day agree; an approximate day ("2027年春") has no day.
    if dsdate[:10] != day.isoformat():
        return None
    nsuid, code, lang = item.get("nsuid"), item.get("icode"), item.get("lang")
    code = code.upper() if isinstance(code, str) else None
    return {"platform": platform, "title": " ".join(title.split()), "date": day.isoformat(),
            "nsuid": nsuid if isinstance(nsuid, str) and _NSUID.fullmatch(nsuid) else None,
            "code": code if code and _CODE.fullmatch(code) else None,
            "lang": list(dict.fromkeys(lang)) if isinstance(lang, list) and len(lang) <= 40
            and all(isinstance(value, str) and _LANG.fullmatch(value) for value in lang) else [],
            "players": parse_players(item), "download": item.get("sform") in DOWNLOAD_FORMS,
            "ended": item.get("ssitu") == "sales_termination"}


def parse_results(document):
    """The full games in a search reply, or None when the reply is off."""
    if not isinstance(document, dict) or document.get("status") != 0 or not isinstance(document.get("result"), dict):
        return None
    result = document["result"]
    items = result.get("items")
    if items is None and result.get("total") == 0:
        return []
    if not isinstance(items, list):
        return None
    return [product for product in map(parse_item, items) if product]


_KANA = re.compile(r"[ぁ-ゖァ-ヺ]")


def queries(game):
    """The names to search for: a Japanese title (IGDB's ja-JP localization, or an
    alias in kana), then IGDB's name."""
    japanese = [row.get("name") for row in game.get("game_localizations") or []
                if isinstance(row, dict) and isinstance(row.get("region"), dict)
                and row["region"].get("identifier") == "ja-JP"]
    japanese += [row.get("name") for row in game.get("alternative_names") or []
                 if isinstance(row, dict) and isinstance(row.get("name"), str) and _KANA.search(row["name"])]
    result = []
    for name in [*[name for name in japanese if isinstance(name, str) and name.strip()][:1], game.get("name")]:
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if name and name not in result:
            result.append(name)
    return result


def product_keys(product):
    keys = set(nintendo_official.title_keys(product["title"]))
    if product["platform"] == "NS2":
        keys |= {key[:-len(NS2_EDITION)] for key in keys if key.endswith(NS2_EDITION) and len(key) > len(NS2_EDITION)}
    return keys - {""}


def _one_day(candidates, anchor):
    """The candidates' single day (the one near IGDB's when there are more), or None.

    When a package alone lists another day, the eShop's day is the one: its
    download's (Armatus, 2026-12-09: the download 2027-01-08, the package
    2027-01-07, one product)."""
    days = {product["date"] for product in candidates}
    if len(days) > 1 and anchor is not None:
        days = {day for day in days if abs((date.fromisoformat(day) - anchor).days) <= MAX_DAYS_FROM_IGDB}
    if len(days) > 1:
        sold = {product["date"] for product in candidates if product.get("download") and product["date"] in days}
        if len(sold) == 1:
            days = sold
    return days.pop() if len(days) == 1 else None


def _by_code(candidates, codes):
    """The products with one of the codes: an exact code first, else the same software."""
    for part in (lambda code: code, lambda code: code[:4]):
        wanted = {part(code) for code in codes}
        found = [product for product in candidates if product.get("code") and part(product["code"]) in wanted]
        if found:
            return found
    return []


def _product(chosen):
    """A search result as a version's stored product."""
    result = {key: chosen[key] for key in ("title", "date", "nsuid")}
    if chosen.get("code"):
        result["code"] = chosen["code"]
    result["lang"] = list(chosen.get("lang") or [])
    result["players"] = deepcopy(chosen.get("players"))
    return result


def match(game, row, products, igdb_days, today, codes=()):
    """{platform: product} for each version with exactly one Japan day.

    igdb_days: {platform: IGDB's day or None} for the versions looked for;
    codes: the game's software codes (nintendo_codes).
    """
    names = nintendo_taiwan.game_keys(game, row)
    oldest = today - timedelta(days=OLDEST_DAYS)
    found = {}
    for platform, anchor in igdb_days.items():
        recent = [product for product in products if product["platform"] == platform
                  and date.fromisoformat(product["date"]) >= oldest]
        coded = _by_code(recent, set(codes)) if codes else []
        day = _one_day(coded, anchor) if coded else None
        if day is not None:
            # The game, not an edition of it with the same code.
            chosen = sorted((product for product in coded if product["date"] == day),
                            key=lambda product: (not product_keys(product) & names,
                                                 len(nintendo_taiwan.normalize(product["title"])),
                                                 product["nsuid"] is None, product["nsuid"] or "", product["title"]))[0]
        else:
            candidates = [product for product in recent if product_keys(product) & names]
            day = _one_day(candidates, anchor)
            if day is None:
                continue  # Not found, or more than one day: nothing to choose.
            chosen = sorted((product for product in candidates if product["date"] == day),
                            key=lambda product: (product["nsuid"] is None, product["nsuid"] or "", product["title"]))[0]
        found[platform] = _product(chosen)
    return found


def by_nsuid(products, platform, nsuid, anchor, today):
    """The version's product among a title ID search's results: the full game with
    that ID on the version's hardware, still on sale (a program ID can also name
    a launcher no longer sold on its own, as a code can), with one day (as match)
    not over a year old; None otherwise."""
    oldest = today - timedelta(days=OLDEST_DAYS)
    candidates = [product for product in products or () if product["platform"] == platform
                  and product["nsuid"] == nsuid and not product.get("ended")
                  and date.fromisoformat(product["date"]) >= oldest]
    day = _one_day(candidates, anchor) if candidates else None
    if day is None:
        return None
    return _product(sorted((product for product in candidates if product["date"] == day),
                           key=lambda product: product["title"])[0])


def lookup(client, game, row, igdb_days, today, codes=(), version_codes=None, nsuids=None):
    """Search the title IDs the versions' program IDs found, then the game's
    names until each other version has its day, then the codes of the versions
    still missing: {"status", "found", "by_code", "by_app"}.

    nsuids: {platform: the Japan eShop title ID the version's program ID found
    (nintendo_apps)}; by_app: the versions found so. version_codes: {platform:
    that version's own software codes (its US eShop page's, its Nintendo Taiwan
    product's)}; by_code: the versions only their codes found. A search that
    stops early (an error, a rate limit, the budget) reports its status with
    the versions it did find.
    """
    found, status, by_app = {}, "ok", []
    nsuids = {platform: nsuid for platform, nsuid in (nsuids or {}).items() if platform in igdb_days}
    for platform, nsuid in sorted(nsuids.items()):
        read = client.search_nsuid(nsuid)
        if read["status"] != "ok":
            status = read["status"]
            break
        if product := by_nsuid(read["products"], platform, nsuid, igdb_days[platform], today):
            found[platform] = product
            by_app.append(platform)
    # The versions no program ID found a Japan product for, by name.
    named = {platform: day for platform, day in igdb_days.items() if platform not in nsuids}
    for name in queries(game) if status == "ok" and named else ():
        read = client.search(name)
        if read["status"] != "ok":
            status = read["status"]
            break
        for platform, product in match(game, row, read["products"], named, today, codes).items():
            found.setdefault(platform, product)
        if all(platform in found for platform in named):
            break
    wanted = {platform: {code for code in (version_codes or {}).get(platform) or () if _CODE.fullmatch(code)}
              for platform in named if platform not in found}
    software = sorted({code[:4] for values in wanted.values() for code in values})[:MAX_CODE_SEARCHES]
    by_code, coded = [], []
    for prefix in software if status == "ok" else ():
        read = client.search_code(prefix)
        if read["status"] != "ok":
            status = read["status"]
            break
        coded += read["products"]
    for platform, values in wanted.items():
        # Only a product on the version's hardware with one of its own codes (no names),
        # still on sale: a code can also name a launcher that is no longer sold on
        # its own, the game inside it sold as bundles (Call of Duty: Modern Warfare 4,
        # 2026-12-09: 「Call of Duty®」, free, sales_termination; MW4 ¥9,800 as a bundle).
        chosen = match(game, row, [product for product in coded if product.get("code") and not product.get("ended")
                                   and product["code"][:4] in {code[:4] for code in values}],
                       {platform: igdb_days[platform]}, today, values) if values and coded else {}
        if platform in chosen and chosen[platform].get("code"):
            found[platform] = chosen[platform]
            by_code.append(platform)
    return {"status": status, "found": found, "by_code": by_code, "by_app": by_app}


def is_due(state, release_day, today, codes=(), coded=(), apps=None):
    """Every 3 days until the version's day, daily in its last 14 days, once after it.

    release_day is the soonest upcoming NS/NS2 day the calendar shows for the
    game (or its latest past one). A check without an answer is repeated the
    next day. A check after the day from before CODES_SINCE is repeated once
    where codes can add something: a product found without its code (for
    Nintendo Taiwan's match), or nothing found while the game has codes (the
    US eShop pages', nintendo_codes) to look for. A check from before
    LANGUAGES_SINCE that found a product is repeated once, for its languages,
    and one from before PLAYERS_SINCE once, for its player counts. One from
    before CODE_SEARCH_SINCE is repeated once where a version without a
    product has codes of its own (coded: those versions) to look for, unless
    the game's day is over a year behind (no older product counts). apps:
    {platform: (the Japan eShop title ID the version's program ID found, when
    it was found)} (nintendo_apps): a check from before then is repeated once
    when the version's product is not that one.
    """
    state = state or {}
    attempted, last = _day(state.get("attempted_at")), _day(state.get("checked_at"))
    if state.get("outcome") == "budget_exhausted":
        return True  # The budget stopped the search before it finished: still due.
    if state.get("outcome") not in ANSWERS:
        return attempted is None or attempted < today
    if last is None or last > today:
        return True
    for platform, (nsuid, since) in (apps or {}).items():
        entry = state.get(platform)
        product = entry.get("product") if isinstance(entry, dict) else None
        if (product or {}).get("nsuid") != nsuid and _stamp(state["checked_at"]) < _stamp(since):
            return True  # Once more, for the product the program ID found.
    products = [state[platform]["product"] for platform in PLATFORMS if isinstance(state.get(platform), dict)]
    if (today >= LANGUAGES_SINCE.date() and _stamp(state["checked_at"]) < LANGUAGES_SINCE
            and any("lang" not in product for product in products)):
        return True  # Once more, for the products' languages (LANGUAGES_SINCE).
    if (today >= PLAYERS_SINCE.date() and _stamp(state["checked_at"]) < PLAYERS_SINCE
            and any("players" not in product for product in products)):
        return True  # Once more, for the products' player counts (PLAYERS_SINCE).
    if (today >= CODE_SEARCH_SINCE.date() and _stamp(state["checked_at"]) < CODE_SEARCH_SINCE
            and any(not isinstance(state.get(platform), dict) for platform in coded)
            and (release_day is None or release_day >= today - timedelta(days=OLDEST_DAYS))):
        return True  # Once more, for the versions their codes can find (CODE_SEARCH_SINCE).
    if release_day is None:
        return (today - last).days >= FAR_INTERVAL_DAYS
    if last >= release_day:
        # Checked on or after the day: final.
        products = [state[platform]["product"] for platform in PLATFORMS if isinstance(state.get(platform), dict)]
        return _stamp(state["checked_at"]) < CODES_SINCE and (
            any("code" not in product for product in products) or (bool(codes) and not products))
    if today >= release_day:
        return True
    interval = 1 if (release_day - today).days <= NEAR_WINDOW_DAYS else FAR_INTERVAL_DAYS
    return (today - last).days >= interval


def _valid_product(value):
    if (not isinstance(value, dict) or set(value) - {"code", "lang", "players"} != {"title", "date", "nsuid"}
            or not isinstance(value["title"], str) or not 0 < len(value["title"].strip()) <= 240
            or not _valid_day(value["date"])
            or (value["nsuid"] is not None and not (isinstance(value["nsuid"], str) and _NSUID.fullmatch(value["nsuid"])))
            or ("code" in value and not (isinstance(value["code"], str) and _CODE.fullmatch(value["code"])))
            or ("lang" in value and not (isinstance(value["lang"], list) and len(value["lang"]) <= 40
                                         and len(set(value["lang"])) == len(value["lang"])
                                         and all(isinstance(code, str) and _LANG.fullmatch(code) for code in value["lang"])))
            or ("players" in value and value["players"] is not None and not valid_players(value["players"]))):
        return None
    return deepcopy(value)


def codes(state):
    """The software codes of the game's Nintendo Japan products."""
    return {entry["product"]["code"] for platform in PLATFORMS
            if isinstance(entry := (state or {}).get(platform), dict) and entry.get("product", {}).get("code")}


def validated_state(game, state, checked_at, tracked=PLATFORMS):
    """The stored check state for this exact game and its tracked platforms, or None."""
    now = _stamp(checked_at)
    if (not now or not isinstance(state, dict) or not isinstance(game, dict) or type(game.get("id")) is not int
            or state.get("igdb_id") != game["id"] or not isinstance(game.get("name"), str)
            or state.get("name_en") != game["name"].strip() or state.get("outcome") not in OUTCOMES):
        return None
    attempted, checked = _stamp(state.get("attempted_at")), state.get("checked_at")
    if (not attempted or attempted > now or (checked is not None and (not _stamp(checked)
            or _stamp(checked) > attempted)) or (state["outcome"] in ANSWERS and checked is None)):
        return None
    result = {"igdb_id": game["id"], "name_en": game["name"].strip(), "outcome": state["outcome"],
              "checked_at": checked, "attempted_at": state["attempted_at"]}
    for platform in PLATFORMS:
        entry = state.get(platform)
        if platform not in tracked or not isinstance(entry, dict):
            continue
        product, confirmed = _valid_product(entry.get("product")), _stamp(entry.get("confirmed_at"))
        if product and confirmed and confirmed <= now:
            result[platform] = {"product": product, "confirmed_at": entry["confirmed_at"]}
            # Its Japan eShop price, read for this product (None: not for sale).
            priced, price = _stamp(entry.get("price_checked_at")), entry.get("price")
            valid = price is None or official_store.valid_price(price, nintendo_eshop.JAPAN_CURRENCY)
            if (product["nsuid"] and entry.get("price_nsuid") == product["nsuid"] and priced and priced <= now
                    and "price" in entry and valid):
                result[platform].update(price=None if price is None else valid,
                                        price_checked_at=entry["price_checked_at"], price_nsuid=product["nsuid"])
    return result


def _entry(previous, product, checked_at):
    """A version's entry for a product found now; the price read for the same product stays."""
    entry = {"product": deepcopy(product), "confirmed_at": checked_at}
    if (isinstance(previous, dict) and product.get("nsuid") and previous.get("price_nsuid") == product["nsuid"]
            and "price" in previous):
        entry.update({field: deepcopy(previous[field]) for field in ("price", "price_checked_at", "price_nsuid")})
    return entry


def _final(entry):
    confirmed = _stamp((entry or {}).get("confirmed_at"))
    product = (entry or {}).get("product")
    return bool(product and confirmed and confirmed.astimezone(TAIPEI).date() >= date.fromisoformat(product["date"]))


def merge(state, game, read, checked_at, tracked=PLATFORMS):
    """The game's next state from this run's lookup.

    An answered lookup replaces each version's day (a day confirmed on or after
    itself stays); one without an answer keeps everything for the next day. A
    game the run's request budget did not reach is left as it was (still due).
    """
    previous = state or {}
    if read["status"] == "budget_exhausted" and not read["found"]:
        # Not searched at all this run: nothing changes, and the game stays due.
        return deepcopy(state) if state else None
    base = {"igdb_id": game["id"], "name_en": game["name"].strip(), "attempted_at": checked_at}
    if read["status"] != "ok":
        # Unanswered: everything stays, what this run did find counts, and the
        # game is looked up again the next day.
        result = {**deepcopy(previous), **base,
                  "outcome": read["status"] if read["status"] in OUTCOMES else "unavailable",
                  "checked_at": previous.get("checked_at")}
        for platform in tracked:
            if platform in read["found"]:
                result[platform] = _entry(previous.get(platform), read["found"][platform], checked_at)
        return result
    result = {**base, "outcome": "confirmed" if read["found"] else "unconfirmed", "checked_at": checked_at}
    for platform in tracked:
        if platform in read["found"]:
            result[platform] = _entry(previous.get(platform), read["found"][platform], checked_at)
        elif _final(previous.get(platform)):
            result[platform] = deepcopy(previous[platform])
    return result


def current(state, platform, checked_at):
    """(product, confirmation time) for the version's product, else (None, None)."""
    entry, now = (state or {}).get(platform) or {}, _stamp(checked_at)
    confirmed = _stamp(entry.get("confirmed_at"))
    if not entry.get("product") or not confirmed or not now or confirmed > now:
        return None, None
    return entry["product"], entry["confirmed_at"]


def shop_nsuid(url):
    """The product a Japan eShop page link is for, or None."""
    match = re.fullmatch(re.escape(STORE_URL.format("")) + r"(7001\d{10})", url) if isinstance(url, str) else None
    return match[1] if match else None


def merge_price(state, platform, fetched, checked_at):
    """A version's Japan eShop price from today's read: replaced when the reply
    covers its product (None: not for sale), kept when it did not."""
    entry = (state or {}).get(platform)
    nsuid = ((entry or {}).get("product") or {}).get("nsuid")
    prices = fetched.get("prices") if isinstance(fetched, dict) else None
    if not nsuid or not isinstance(prices, dict) or nsuid not in prices:
        return state
    found = prices[nsuid]
    price = (official_store.valid_price({"currency": nintendo_eshop.JAPAN_CURRENCY, **found}, nintendo_eshop.JAPAN_CURRENCY)
             if found else None)
    return {**state, platform: {**entry, "price": price, "price_checked_at": checked_at, "price_nsuid": nsuid}}


def price(state, platform, checked_at):
    """The site's yen price row for a version's current Japan product, or None."""
    entry = (state or {}).get(platform) or {}
    product, _ = current(state, platform, checked_at)
    if not product or not product.get("nsuid") or entry.get("price_nsuid") != product["nsuid"]:
        return None
    return official_store.public_price(entry.get("price"), entry.get("price_checked_at"), checked_at,
                                       nintendo_eshop.JAPAN_SOURCE_NAME, STORE_URL.format(product["nsuid"]))


def apply_languages(languages, state, checked_at):
    """NS/NS2 languages from Nintendo Japan's list where nothing else is known.

    The owner, 2026-12-05: when neither Nintendo Taiwan nor Hong Kong (nor a
    reviewed list) gives a version's languages, the languages Nintendo Japan
    lists for its product stand in, as Japan's (its Japan eShop page). The list
    is complete when the site can name every language on it, else partial.
    Returns the platforms filled.
    """
    filled = []
    for code in PLATFORMS:
        existing = languages.get(code)
        if existing is None or existing.get("status") != "unknown":
            continue
        product, confirmed = current(state, code, checked_at)
        listed = (product or {}).get("lang") or []
        found = list(dict.fromkeys(LANGUAGE_CODES[value] for value in listed if value in LANGUAGE_CODES))
        if not found or not product.get("nsuid"):
            continue
        languages[code] = support_entry({
            "supported_languages": found, "complete": all(value in LANGUAGE_CODES for value in listed),
            "region": "japan", "source": SOURCE_NAMES["eshop"], "source_url": STORE_URL.format(product["nsuid"]),
            "checked_at": confirmed, "evidence_type": "official_product_languages"}, product=False)
        filled.append(code)
    return filled


def play_modes(state, checked_at, tracked=PLATFORMS):
    """Whether each NS/NS2 version plays alone or together, by its Japan eShop product.

    {platform: {status, local_players, wireless_players, online_players, source,
    source_url, checked_at}} for the tracked versions whose current product
    lists player counts. More than one player any way is multiplayer; one on
    the console and no more any other way is single. The owner, 2026-12-05:
    like the PS5 version's (official_store.platform_play_modes); Coral Island's
    NS2 version lists one player and one to four online, so 「多人」.
    """
    result = {}
    for code in PLATFORMS:
        product, confirmed = current(state, code, checked_at)
        counts = (product or {}).get("players")
        if code not in tracked or not counts or not product.get("nsuid"):
            continue
        if any((count or 0) > 1 for count in counts.values()):
            status = "multiplayer"
        elif counts["local"] == 1:
            status = "single"
        else:
            continue
        result[code] = {"status": status, "local_players": counts["local"], "wireless_players": counts["wireless"],
                        "online_players": counts["online"], "source": SOURCE_NAMES["eshop"],
                        "source_url": STORE_URL.format(product["nsuid"]), "checked_at": confirmed}
    return result


def japan_release(product, confirmed_at, igdb_record, platform):
    """The calendar row for Nintendo Japan's day; IGDB's own day stays in the source fields."""
    base = igdb_record or {}
    url, name = source(product)
    return {"date": product["date"], "platform": platform, "precision": "day", "region": "japan",
            "source": "official_registry", "date_basis": "japan_official_calendar_day",
            "source_date": base.get("source_date") if igdb_record else product["date"],
            "source_timestamp": base.get("source_timestamp") if igdb_record else None,
            "source_region": base.get("source_region") if igdb_record else "japan",
            "time_zone": "Asia/Taipei",
            "timestamp_taipei_date": base.get("timestamp_taipei_date") if igdb_record else None,
            "timezone_status": "japan_official_date", "taiwan_release_confirmed": False,
            "official_source_url": url, "official_source_name": name, "official_verified_at": confirmed_at,
            "official_product_id": None, "official_concept_id": None, "official_release_time_utc": None}


def summary(due_count, reads, catalog_rows, request_count):
    """Today's lookups (found_by_code: the versions only their codes found;
    found_by_app: those their program IDs' title IDs found) and the published
    versions showing a Japan day."""
    outcomes = {}
    for read in reads:
        key = "found" if read["found"] else read["status"] if read["status"] != "ok" else "not_found"
        outcomes[key] = outcomes.get(key, 0) + 1
    shown = {platform: sum(1 for row in catalog_rows for release in row["releases"]
                           if release["platform"] == platform and release["region"] == "japan"
                           and release["source"] == "official_registry")
             for platform in PLATFORMS}
    return {"source": SEARCH_URL, "due_count": due_count, "checked_count": len(reads),
            "request_count": request_count, "outcomes": outcomes,
            "found_by_code": sum(len(read.get("by_code") or ()) for read in reads),
            "found_by_app": sum(len(read.get("by_app") or ()) for read in reads), "japan_day_count": shown}


class NintendoJapanClient:
    """Nintendo Japan's software search, by name or by software code: at most
    MAX_REQUESTS a run, no redirects or retries."""
    def __init__(self, session=None, *, max_requests=MAX_REQUESTS, pause=PAUSE_SECONDS, sleep=time.sleep):
        self.session = session or requests.Session()
        self._owns_session = session is None
        if self._owns_session:
            self.session.trust_env = False
        self.max_requests, self.pause, self.sleep = max_requests, pause, sleep
        self.request_count, self.stopped = 0, None

    def search(self, name):
        """{"status": ok|unavailable|rate_limited|budget_exhausted, "products": [...] or None}."""
        return self._read({"q": name, "limit": RESULT_LIMIT})

    def search_code(self, software):
        """The products of a software (the first four characters of its code), as search does."""
        if not isinstance(software, str) or not _SOFTWARE.fullmatch(software):
            return {"status": "unavailable", "products": None}
        return self._read({"fq": f"icode_s:{software}*", "limit": RESULT_LIMIT})

    def search_nsuid(self, nsuid):
        """The products with a Japan eShop title ID (one a program ID found), as search does."""
        if not isinstance(nsuid, str) or not _NSUID.fullmatch(nsuid):
            return {"status": "unavailable", "products": None}
        return self._read({"fq": f"nsuid_s:{nsuid}", "limit": RESULT_LIMIT})

    def _read(self, params):
        if self.stopped:
            return {"status": self.stopped, "products": None}
        if self.request_count >= self.max_requests:
            return {"status": "budget_exhausted", "products": None}
        if self.request_count:
            self.sleep(self.pause)
        self.request_count += 1
        try:
            response = self.session.get(SEARCH_URL, params=params, timeout=TIMEOUT_SECONDS, allow_redirects=False)
        except requests.RequestException:
            return {"status": "unavailable", "products": None}
        if response.status_code == 429:
            self.stopped = "rate_limited"
            return {"status": "rate_limited", "products": None}
        if response.status_code != 200 or len(response.content) > MAX_BYTES:
            return {"status": "unavailable", "products": None}
        try:
            products = parse_results(response.json())
        except ValueError:
            products = None
        return {"status": "ok", "products": products} if products is not None else {"status": "unavailable", "products": None}

    def close(self):
        if self._owns_session:
            self.session.close()
