"""Nintendo's own Taiwan and Hong Kong listings, matched to NS and NS2 games.

Read once a day: Nintendo Taiwan's Switch software list (nintendo_taiwan),
the Taiwan and Hong Kong release schedules (nintendo_schedule), which also list
Switch 2 games, and, since 2026-12-05, Nintendo Taiwan's data on every product
behind its site search (nintendo_taiwan_search), also the download-only games
the other pages leave out, with each product's languages and software code.
Entries for one eShop title ID are one product.

A product belongs to a game's platform by software code first (2026-12-05, the
owner): the codes of the US eShop pages IGDB links (nintendo_codes) and of the
game's Nintendo Japan products (nintendo_japan). An exact code first, else the
same software (the first four characters); a code names the game and its
editions (a Deluxe Edition, a Friend's Pass), of which the one with the game's
name, else the one with the shortest title, is the game. A code needs no near
day: it says which software the product is. Without a code match, a product
belongs to a game's platform only by an exact title (the game's IGDB name or an
alias, or its Chinese name; "中文 (English)" and "中文／English" match either
part), on that hardware, claimed by no other game and, when both have a day,
within 60 days of IGDB's or of Nintendo Japan's (nintendo_japan): an Asian
release often keeps Japan's day. Products far from those days drop out first,
so an older product with the same title does not hide the game's own. A
product claimed by code goes to the game whose code it has (to the one of
those with its name, if several); others claim it by name only when no game
does by code.

Before both, a version's program ID (2026-12-10, ticket 任天堂港日eShop程式ID對應;
nintendo_apps): the Hong Kong eShop product Nintendo's redirect finds for the
program ID of the version's US eShop page is the version's, with no name or day
to agree; a version so found is matched by nothing else. A product found so that
no page lists today comes as a row of its own (nintendo_apps.app_row).

Only the Taiwan pages give Taiwan days. The product's title ID then names its
Hong Kong eShop page (the shop link, its Chinese description) and its price
(nintendo_eshop): Taiwan has no eShop of its own, and Nintendo Taiwan lists its
prices in Hong Kong dollars too.
"""
from __future__ import annotations

from datetime import date
import re

from .nintendo_eshop import title_url
from .nintendo_taiwan import LIST_URL as TW_LIST_URL, game_keys, normalize, title_keys as _pair_keys
from .nintendo_taiwan_search import SEARCH_URL
from .nintendo_schedule import HK_URL, TW_URL, SOURCE_NAMES

MAX_DAYS_FROM_IGDB = 60
# How a product was matched, the strongest last: a program ID corrects a
# software code or a name, a software code a name (follow).
BASES = ("name", "code", "app")
# The Taiwan pages, in the order their titles come first.
TAIWAN_SOURCES = (TW_LIST_URL, TW_URL, SEARCH_URL)
# The Taiwan pages that can say a product has no day yet, in that order: the
# schedule's 發售日未定, the site search's undecided mark.
UNDATED_SOURCES = (TW_URL, SEARCH_URL)
_SLASH_PAIR = re.compile(r"(.+?)\s*[／/]\s*(.+)")
_HAN = re.compile(r"[㐀-䶿一-鿿]")
_KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
_PAIR = re.compile(r"(.+?)\s*[（(]([^()（）]+)[)）]")


def title_keys(title):
    """A title's keys: itself and both parts of "中文 (English)" or "中文／English"."""
    keys = set(_pair_keys(title))
    slash = _SLASH_PAIR.fullmatch(title.strip()) if isinstance(title, str) else None
    if slash and (_HAN.search(slash[1]) or _HAN.search(slash[2])):
        keys |= {normalize(slash[1]), normalize(slash[2])}
    return keys - {""}


def chinese_title(title):
    """The Chinese part of an official title, or None (English, Japanese or unclear)."""
    if not isinstance(title, str):
        return None
    value = " ".join(title.replace("™", "").replace("®", "").replace("©", "").split())
    for pattern in (_PAIR, _SLASH_PAIR):
        pair = pattern.fullmatch(value)
        if pair:
            parts = [part.strip() for part in (pair[1], pair[2])]
            chinese = [part for part in parts if _HAN.search(part)]
            if len(chinese) == 1:
                value = chinese[0]
            break
    if (not value or len(value) > 120 or not _HAN.search(value) or _KANA.search(value)
            or "<" in value or ">" in value or any(ord(char) < 32 for char in value)):
        return None
    return value


def official_name(game, products, naming):
    """A Chinese name from the game's matched eShop product (Switch 2 first,
    the Taiwan pages' title before Hong Kong's), when the game has no
    Traditional Chinese name of its own; a converted Simplified one is replaced.

    products: [(platform, product)] from official_store.nintendo_products.
    """
    from .descriptions import simplified  # descriptions reads this module's description candidates.
    evidence = naming.get("name_evidence")
    if naming.get("name_zh_tw") and isinstance(evidence, dict) and evidence.get("converted") is False:
        return None
    ordered = sorted(products, key=lambda item: item[0] != "NS2")
    for field, source in (("tw_title", SOURCE_NAMES[TW_URL]), ("hk_title", SOURCE_NAMES[HK_URL])):
        for platform, product in ordered:
            title = chinese_title(product.get(field))
            if title and not simplified(title):
                english = game["name"].strip()
                return {"display_name": title, "name_en": english, "name_zh_tw": title, "name_source": source,
                        "name_url": title_url(product["nsuid"]),
                        "name_evidence": {"provider": "nintendo_official", "locale": "zh-Hant", "converted": False,
                                          "igdb_id": game["id"], "name_en": english, "platform": platform,
                                          "nsuid": product["nsuid"], "official_title": product[field]}}
    return None


def description_candidates(game, products):
    """The matched products' Hong Kong eShop pages, for their Chinese descriptions."""
    rows = []
    for platform, product in products:
        url = title_url(product["nsuid"])
        if url and not any(row["url"] == url for row in rows):
            titles = [game["name"].strip(), *product["titles"]]
            titles += [title for title in map(chinese_title, product["titles"]) if title]
            rows.append({"url": url, "platform": platform, "titles": list(dict.fromkeys(titles))})
    return rows


def list_entries(entries):
    """Nintendo Taiwan's software list in the schedules' shape (it lists only Switch games)."""
    return [{**entry, "platform": "NS"} for entry in entries or []
            if isinstance(entry, dict) and entry.get("hardware") == "Nintendo Switch"]


def products(sources):
    """One row per (platform, eShop title ID) from the pages read today.

    sources: {page URL: entries}, where entries have platform (NS/NS2), title,
    date (or None) and nsuid (or None). A title-only entry joins the one product
    of that platform with the same title, if there is exactly one. The site
    search's entry gives the product's languages (its title goes with them).
    taiwan: the first Taiwan page's day; without one, a Taiwan page that lists
    it without a day (UNDATED_SOURCES, entries marked undecided) as a day not
    set yet (release_status "undated").
    """
    rows, loose = {}, []
    for url, entries in sources.items():
        for entry in entries or []:
            if entry.get("platform") not in {"NS", "NS2"} or not isinstance(entry.get("title"), str):
                continue
            if entry.get("nsuid"):
                key = (entry["platform"], entry["nsuid"])
                row = rows.setdefault(key, {"platform": entry["platform"], "nsuid": entry["nsuid"], "entries": []})
                row["entries"].append((url, entry))
            else:
                loose.append((url, entry))
    for url, entry in loose:
        keys = title_keys(entry["title"])
        same = [row for row in rows.values() if row["platform"] == entry["platform"]
                and any(title_keys(other["title"]) == keys for _, other in row["entries"])]
        if len(same) == 1:
            same[0]["entries"].append((url, entry))
        else:
            key = (entry["platform"], "title:" + "|".join(sorted(keys)))
            row = rows.setdefault(key, {"platform": entry["platform"], "nsuid": None, "entries": []})
            row["entries"].append((url, entry))
    result = []
    for row in rows.values():
        taiwan = [(url, entry) for url, entry in row["entries"] if url in TAIWAN_SOURCES and entry.get("date")]
        first = min(taiwan, key=lambda item: (item[1]["date"], TAIWAN_SOURCES.index(item[0]))) if taiwan else None
        undecided = None if first else min(
            ((url, entry) for url, entry in row["entries"] if url in UNDATED_SOURCES and entry.get("undecided")),
            key=lambda item: UNDATED_SOURCES.index(item[0]), default=None)
        days = sorted({entry["date"] for _, entry in row["entries"] if entry.get("date")})
        titles = list(dict.fromkeys(entry["title"] for _, entry in row["entries"]))
        taiwan_titles = sorted(((url, entry) for url, entry in row["entries"] if url in TAIWAN_SOURCES),
                               key=lambda item: TAIWAN_SOURCES.index(item[0]))
        tw_title = taiwan_titles[0][1]["title"] if taiwan_titles else None
        hk_title = next((entry["title"] for url, entry in row["entries"] if url == HK_URL), None)
        listed = next((entry for url, entry in row["entries"] if url == SEARCH_URL and entry.get("languages")), None)
        result.append({
            "platform": row["platform"], "nsuid": row["nsuid"], "titles": titles,
            "codes": sorted({entry["code"] for _, entry in row["entries"] if entry.get("code")}),
            "keys": set().union(*(title_keys(title) for title in titles)),
            "taiwan": {"source_url": first[0], "title": first[1]["title"], "date": first[1]["date"],
                       "chinese": any(entry.get("chinese") is True for url, entry in row["entries"] if url == TW_LIST_URL),
                       "section": first[1].get("section", "schedule")} if first
            else {"source_url": undecided[0], "title": undecided[1]["title"], "date": None, "chinese": False,
                  "section": undecided[1].get("section", "schedule"), "release_status": "undated"} if undecided
            else None,
            "languages": {"title": listed["title"], "supported_languages": list(listed["languages"])} if listed else None,
            "days": days, "tw_title": tw_title, "hk_title": hk_title,
            "sources": sorted({url for url, _ in row["entries"]})})
    return result


def _size(product):
    return min(len(normalize(title)) for title in product["titles"])


def edition(found, names):
    """The game among products of one software code: the one with the game's
    name, else the one with the shortest title (Deluxe and Friend's Pass
    editions add to the game's title), else None."""
    if len(found) == 1:
        return found[0]
    named = [product for product in found if product["keys"] & names]
    if len(named) == 1:
        return named[0]
    pool = sorted(named or found, key=_size)
    return pool[0] if _size(pool[0]) < _size(pool[1]) else None


def by_code(rows, platform, codes, names):
    """The game's product on the platform by software code: an exact code first,
    else the same software (the first four characters); None when neither finds
    one, or the products found leave it open."""
    for part in (lambda code: code, lambda code: code[:4]):
        wanted = {part(code) for code in codes}
        found = [product for product in rows if product["platform"] == platform
                 and {part(code) for code in product.get("codes") or ()} & wanted]
        if found:
            return edition(found, names)
    return None


def match(rows, games, codes=None, secondary=(), apps=None):
    """Each game's single product per platform: {key: {platform: product}},
    each product with how it was matched (matched_by: "app", "code" or "name").

    games: {key: (raw, row, {platform: a day, the days to be near (IGDB's,
    Nintendo Japan's), or None})}; codes: {key: the game's software codes};
    apps: {key: {platform: the Hong Kong title ID the version's program ID
    found}} (nintendo_apps). A program ID finds the product first: a version it
    found is matched by nothing else (none when no row has that product). Then
    a code; else names, where products far from those days drop out first and
    ambiguity among the rest, on either side, matches nothing. A product claimed
    by program ID goes only to a game claiming it so; one claimed by code only
    to a game claiming it by code.
    secondary: the games not on the list whose pages are looked for (the
    owner, 2026-12-07): a product a listed game claims is not theirs, so the
    listed games keep the products they would match without them.
    """
    claims = {}
    for key, (raw, row, days) in games.items():
        names = game_keys(raw, row)
        wanted = (codes or {}).get(key) or set()
        found = (apps or {}).get(key) or {}
        for platform, anchors in days.items():
            if found.get(platform):
                product = next((product for product in rows if product["platform"] == platform
                                and product["nsuid"] == found[platform]), None)
                if product is not None:
                    claims.setdefault(id(product), []).append((2, bool(product["keys"] & names), key, platform, product))
                continue  # Found by its program ID: no code or name decides.
            product = by_code(rows, platform, wanted, names) if wanted else None
            if product is not None:
                claims.setdefault(id(product), []).append((1, bool(product["keys"] & names), key, platform, product))
                continue
            if not names:
                continue
            anchors = (anchors,) if isinstance(anchors, date) else tuple(anchors or ())
            found_by_name = [product for product in rows if product["platform"] == platform and product["keys"] & names
                             and not (anchors and product["days"] and min(
                                 abs((date.fromisoformat(day) - anchor).days)
                                 for day in product["days"] for anchor in anchors) > MAX_DAYS_FROM_IGDB)]
            if len(found_by_name) != 1:
                continue
            product = found_by_name[0]
            claims.setdefault(id(product), []).append((0, True, key, platform, product))
    result = {}
    for claimed in claims.values():
        claimed = [claim for claim in claimed if claim[2] not in secondary] or claimed
        strongest = max(claim[0] for claim in claimed)
        pool = [claim for claim in claimed if claim[0] == strongest]
        if len(pool) > 1:
            pool = [claim for claim in pool if claim[1]]
        if len(pool) == 1:
            rank, _, key, platform, product = pool[0]
            result.setdefault(key, {})[platform] = {**product, "matched_by": BASES[rank]}
    return result


def _rank(product):
    """A binding's strength; one from before bindings kept their basis counts as a name's."""
    basis = product.get("matched_by")
    return BASES.index(basis) if basis in BASES else 0


def follow(rows, matched, bound):
    """Today's product for each version, following the one already bound to it
    (the owner, 2026-12-07: once matched, a product is followed and not changed
    because a day's match changed): its own row when a page lists it today;
    when none does, no product (the stored one stays, merge_nintendo). A
    stronger match to another product replaces a binding: a program ID's a
    binding by code or name, a code's one by name or from before bindings kept
    their basis; a product another game claims today by program ID or code is
    not followed. A binding keeps the stronger of its basis and today's.

    matched: match(); bound: {key: {platform: the stored product}}.
    """
    listed = {(row["platform"], row["nsuid"]): row for row in rows if row["nsuid"]}
    claimed = {(platform, product["nsuid"]): key for key, found in matched.items()
               for platform, product in found.items() if _rank(product) > 0 and product["nsuid"]}
    result = {key: dict(found) for key, found in matched.items()}
    for key, platforms in bound.items():
        for platform, product in platforms.items():
            today = result.get(key, {}).get(platform)
            if today is not None and today["nsuid"] == product["nsuid"]:
                if _rank(product) > _rank(today):
                    result[key][platform] = {**today, "matched_by": product["matched_by"]}  # Once so, always so.
                continue
            if today is not None and _rank(today) > _rank(product):
                continue  # The program ID corrects a code or a name; the code a name.
            if claimed.get((platform, product["nsuid"]), key) != key:
                continue  # Another game's program ID or software code.
            own = listed.get((platform, product["nsuid"]))
            if own is not None:
                result.setdefault(key, {})[platform] = {**own, "matched_by": product.get("matched_by")}
            else:
                result.get(key, {}).pop(platform, None)
    return {key: found for key, found in result.items() if found}
