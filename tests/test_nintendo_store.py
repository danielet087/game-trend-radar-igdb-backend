from copy import deepcopy
from datetime import date, datetime, timezone
import json
from pathlib import Path

import pytest

from nintendo_backend import nintendo_apps as A, nintendo_codes as C, nintendo_japan as J, nintendo_taiwan_search as Q, official_store as S
from nintendo_backend.catalog import normalize_game
from nintendo_backend.collect import collect
from nintendo_backend.nintendo_schedule import HK_URL, TW_URL, parse_schedule
from nintendo_backend.official_descriptions import OfficialDescriptionClient
from scripts.publish import FILES, PublishError, validate_bundle

FIXTURES = Path(__file__).parent / "fixtures"
TAIWAN = parse_schedule((FIXTURES / "nintendo_tw_schedule.html").read_text(encoding="utf-8"))
HONG_KONG = parse_schedule((FIXTURES / "nintendo_hk_schedule.html").read_text(encoding="utf-8"))
OCARINA_PAGE = (FIXTURES / "nintendo_hk_ocarina_product.html").read_text(encoding="utf-8")
START, END = date(2026, 11, 20), date(2027, 11, 20)
CHECKED = "2026-11-20T00:30:00Z"
NOW = datetime(2026, 11, 20, 0, 45, tzinfo=timezone.utc)
METAPHOR, OCARINA = "70010000105918", "70010000130795"
METAPHOR_URL, OCARINA_URL = (f"https://ec.nintendo.com/HK/zh/titles/{nsuid}" for nsuid in (METAPHOR, OCARINA))


def stamp(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


def metaphor(**changes):
    row = {"id": 1001, "name": "Metaphor: ReFantazio", "hypes": 40, "category": 0, "summary": "A fantasy RPG.",
           "platforms": [{"id": 508}],
           "release_dates": [{"id": 11, "platform": {"id": 508}, "category": 0, "date": stamp("2026-11-11"), "region": 8}]}
    row.update(changes)
    return row


def ocarina(**changes):
    row = {"id": 1002, "name": "The Legend of Zelda: Ocarina of Time", "hypes": 80, "category": 0,
           "summary": "A remake of the adventure.", "platforms": [{"id": 508}],
           "game_localizations": [{"name": "薩爾達傳說 時之笛", "region": {"identifier": "zh-TW"}}],
           "release_dates": [{"id": 12, "platform": {"id": 508}, "category": 0, "date": stamp("2026-11-05"), "region": 8}]}
    row.update(changes)
    return row


def price(final=18700, regular=37400, ends="2026-11-27T14:59:59Z", status="onsale"):
    return {"status": status, "regular_cents": regular, "final_cents": final, "discount_ends_at": ends if final < regular else None}


def nintendo_state(raw, nsuid=METAPHOR, title="暗喻幻想：ReFantazio（Metaphor: ReFantazio）", **changes):
    entry = {"outcome": "confirmed", "checked_at": CHECKED, "attempted_at": CHECKED, "confirmed_at": CHECKED,
             "evidence": {"region": "taiwan", "source_url": TW_URL, "title": title, "date": "2026-11-12",
                          "nsuid": nsuid, "chinese": False, "section": "schedule"},
             "product": {"nsuid": nsuid, "titles": [title], "tw_title": title, "hk_title": title, "matched_at": CHECKED},
             "price": {"currency": "HKD", **price()}, "price_checked_at": CHECKED}
    entry.update(changes)
    return {"igdb_id": raw["id"], "name_en": raw["name"], "NS2": entry}


def test_a_switch_2_game_gets_its_taiwan_day_eshop_link_price_and_chinese_name():
    row = normalize_game(metaphor(), START, END, CHECKED, store_state=nintendo_state(metaphor()))
    [release] = row["releases"]
    assert (release["date"], release["source"], release["official_source_url"], release["official_source_name"]) == (
        "2026-11-12", "official_registry", TW_URL, "任天堂台灣官網")
    assert release["source_date"] == "2026-11-11"
    assert row["platform_urls"] == {"NS2": METAPHOR_URL}
    assert row["platform_prices"] == {"NS2": {
        "currency": "HKD", "free": False, "final_cents": 18700, "status": "onsale", "source": "任天堂 eShop 香港",
        "source_url": METAPHOR_URL, "checked_at": CHECKED, "original_cents": 37400, "discount_pct": 50,
        "discount_ends_at": "2026-11-27T14:59:59Z"}}
    assert (row["display_name"], row["name_source"], row["name_evidence"]["provider"]) == (
        "暗喻幻想：ReFantazio", "任天堂台灣官網", "nintendo_official")
    # A week later without a new read the price is gone; the link and name stay.
    later = normalize_game(metaphor(), START, END, "2026-11-27T00:30:01Z", store_state=nintendo_state(metaphor()))
    assert later["platform_prices"] == {} and later["platform_urls"] == {"NS2": METAPHOR_URL}
    # The game's own Chinese name stays.
    named = metaphor(game_localizations=[{"name": "暗喻幻想", "region": {"identifier": "zh-TW"}}])
    assert normalize_game(named, START, END, CHECKED, store_state=nintendo_state(named))["display_name"] == "暗喻幻想"


@pytest.mark.parametrize("changes", [
    {"product": {"nsuid": "7001", "titles": ["x"], "tw_title": None, "hk_title": None, "matched_at": CHECKED}},
    {"product": {"nsuid": METAPHOR, "titles": [], "tw_title": None, "hk_title": None, "matched_at": CHECKED}},
    {"product": {"nsuid": METAPHOR, "titles": ["x"], "tw_title": "y", "hk_title": None, "matched_at": CHECKED}},
    {"product": {"nsuid": METAPHOR, "titles": ["x"], "tw_title": None, "hk_title": None, "matched_at": "2026-11-21T00:00:00Z"}},
])
def test_a_product_that_does_not_hold_up_gives_no_link_price_or_name(changes):
    row = normalize_game(metaphor(), START, END, CHECKED, store_state=nintendo_state(metaphor(), **changes))
    assert row["platform_urls"] == {} and row["platform_prices"] == {} and row["display_name"] == "Metaphor: ReFantazio"


def test_a_price_read_after_the_collection_or_in_another_currency_is_not_shown():
    for changes in ({"price_checked_at": "2026-11-20T00:30:01Z"}, {"price": {"currency": "TWD", **price()}},
                    {"price": {"currency": "HKD", **price(final=40000)}}):
        row = normalize_game(metaphor(), START, END, CHECKED, store_state=nintendo_state(metaphor(), **changes))
        assert row["platform_prices"] == {} and row["platform_urls"] == {"NS2": METAPHOR_URL}


def read(taiwan=(TW_URL,)):
    return {"status": "ok", "taiwan": set(taiwan)}


def test_the_product_stays_after_the_schedules_drop_it_and_changes_with_a_new_match():
    from nintendo_backend import nintendo_official as O
    raw = metaphor()
    [found] = O.products({TW_URL: [row for row in TAIWAN if row["nsuid"] == METAPHOR]})
    first = S.merge_nintendo(None, raw, "NS2", read(), found, CHECKED)["NS2"]
    assert first["product"]["nsuid"] == METAPHOR and first["evidence"]["date"] == "2026-11-12"
    assert first["product"]["matched_at"] == CHECKED and first["price"] is None
    priced = S.merge_price({"igdb_id": raw["id"], "name_en": raw["name"], "NS2": first}, "NS2",
                           {"status": "ok", "prices": {METAPHOR: price()}}, CHECKED)
    # The next month the schedule no longer lists it (released): product and price stay, the final day too.
    later = "2026-12-20T00:30:00Z"
    final = deepcopy(priced)
    final["NS2"]["confirmed_at"] = "2026-11-12T00:30:00Z"
    kept = S.merge_nintendo(final, raw, "NS2", read(), None, later)["NS2"]
    assert kept["product"] == first["product"] and kept["price"] == priced["NS2"]["price"]
    assert kept["evidence"]["date"] == "2026-11-12"
    # Hong Kong's page alone adds its title to the same product.
    [hong_kong] = O.products({HK_URL: [row for row in HONG_KONG if row["nsuid"] == METAPHOR]})
    joined = S.merge_nintendo(priced, raw, "NS2", read(()), hong_kong, later)["NS2"]
    assert joined["product"]["matched_at"] == CHECKED and joined["product"]["hk_title"] and joined["price"]
    # Another product replaces it, without the old price.
    other = deepcopy(found)
    other["nsuid"] = "70010000105919"
    moved = S.merge_nintendo(priced, raw, "NS2", read(), other, later)["NS2"]
    assert moved["product"]["nsuid"] == "70010000105919" and moved["product"]["matched_at"] == later
    assert moved["price"] is None
    # A price reply without the product keeps the price; "not for sale" removes it.
    assert S.merge_price(priced, "NS2", {"status": "ok", "prices": {}}, later) == priced
    gone = S.merge_price(priced, "NS2", {"status": "ok", "prices": {METAPHOR: None}}, later)["NS2"]
    assert gone["price"] is None and gone["price_checked_at"] == later


class API:
    request_count, retry_count = 4, 0

    def __init__(self, results):
        self.results = list(results)

    def verify_platforms(self):
        pass

    def query(self, endpoint, query):
        return [] if endpoint == "popularity_primitives" else self.results.pop(0)


def api(games=None):
    games = games or [metaphor(), ocarina()]
    rows = [{"id": index, "game": game["id"], "platform": game["platforms"][0]["id"]}
            for index, game in enumerate(games, 1)]
    return API([{"count": len(rows)}, rows, {"count": len(rows)}, games])


class Schedules:
    def __init__(self, taiwan="ok", hong_kong="ok"):
        self.statuses = taiwan, hong_kong

    def fetch(self):
        return {"taiwan": {"status": self.statuses[0], "entries": TAIWAN if self.statuses[0] == "ok" else None},
                "hong_kong": {"status": self.statuses[1], "entries": HONG_KONG if self.statuses[1] == "ok" else None}}


class Prices:
    def __init__(self, prices=None, status="ok", sales=None, sales_status="ok"):
        self.prices, self.status, self.request_count, self.calls = prices, status, 0, []
        self.sale_statuses, self.sales_status, self.sale_calls = sales or {}, sales_status, []

    def sales(self, nsuids):
        """Whether the Hong Kong eShop still sells them: on sale unless told otherwise."""
        self.sale_calls.append(list(nsuids))
        self.request_count += 1
        if self.sales_status != "ok":
            return {"status": self.sales_status, "sales": {}}
        return {"status": "ok", "sales": {nsuid: self.sale_statuses.get(nsuid, "onsale") for nsuid in nsuids}}

    def fetch(self, nsuids):
        self.calls.append(list(nsuids))
        self.request_count += 1
        if self.prices is None:
            return {"status": self.status, "prices": {}}
        return {"status": self.status, "prices": {nsuid: self.prices.get(nsuid) for nsuid in nsuids}}


class Response:
    def __init__(self, url, status=200, text=""):
        self.url, self.status_code, self.text = url, status, text
        self.headers = {"Content-Type": "text/html; charset=utf-8"}

    def iter_content(self, chunk_size=16384):
        yield self.text.encode("utf-8")

    def close(self):
        pass


class Pages:
    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        return Response(url, text=OCARINA_PAGE) if url == OCARINA_URL else Response(url, 404)


def collected(previous=None, checked_at=CHECKED, start=START, schedules=None, prices=None, pages=None, japan=None,
              games=None, search=None, codes=None, japan_prices=None, rates=None, apps=None, taiwan_prices=None,
              launch_clients=None, watched=None):
    pages, cache = pages or Pages(), {}
    # As in a run: the product pages read for languages are reused for the descriptions.
    descriptions = OfficialDescriptionClient(pages, cache=cache)
    return collect(api(games), start=start, checked_at=checked_at, previous=previous,
                   nintendo_schedule_client=schedules or Schedules(),
                   nintendo_price_client=prices or Prices({METAPHOR: price(), OCARINA: price(44900, 44900)}),
                   official_description_client=descriptions,
                   nintendo_page_client=OfficialDescriptionClient(pages, cache=cache),
                   nintendo_japan_client=japan, nintendo_search_client=search, nintendo_code_client=codes,
                   nintendo_japan_price_client=japan_prices, exchange_rate_client=rates,
                   nintendo_app_client=apps, nintendo_taiwan_price_client=taiwan_prices,
                   nintendo_launch_clients=launch_clients, nintendo_watched=watched), pages


def test_collect_reads_the_schedules_and_prices_once_and_the_gate_rebuilds_every_row():
    prices = Prices({METAPHOR: price(), OCARINA: price(44900, 44900)})
    (master, public, status), pages = collected(prices=prices)
    games = {row["igdb_id"]: row for row in public["games"]}
    meta, zelda = games[1001], games[1002]
    assert meta["releases"][0]["date"] == "2026-11-12" and meta["releases"][0]["official_source_url"] == TW_URL
    assert meta["platform_urls"] == {"NS2": METAPHOR_URL} and meta["platform_prices"]["NS2"]["final_cents"] == 18700
    assert meta["display_name"] == "暗喻幻想：ReFantazio"
    # The Hong Kong eShop page is matched to Zelda, but its text is not kept; Zelda's own Chinese name stays.
    assert master["games"][zelda["id"]]["description_official"]["source_url"] == OCARINA_URL
    assert zelda["short_description_source"] != "official_zh_tw" and "科奇里" not in str((master, public))
    assert zelda["display_name"] == "薩爾達傳說 時之笛" and zelda["name_source"] == "IGDB game_localizations"
    assert zelda["platform_prices"]["NS2"]["final_cents"] == 44900 and "original_cents" not in zelda["platform_prices"]["NS2"]
    assert prices.calls == [sorted([METAPHOR, OCARINA])]
    # Zelda's eShop page, read once for its languages and its match: its JSON-LD's two "zh"
    # prove both scripts, in a partial list.
    assert pages.calls.count(OCARINA_URL) == 1 and pages.calls.count(METAPHOR_URL) == 1
    languages = zelda["platform_language_support"]["NS2"]
    assert (languages["status"], languages["source"], languages["source_url"], languages["evidence_type"]) == (
        "partial", "任天堂 eShop 香港", OCARINA_URL, "official_product_languages")
    assert languages["languages"] == {"tchinese": True, "schinese": True, "english": True, "chinese": True}
    assert languages["complete"] is False and len(languages["supported_languages"]) == 13
    assert meta["platform_language_support"]["NS2"]["status"] == "unknown"  # Its page did not answer.
    summary = status["nintendo_official"]
    assert summary["pages"][TW_URL] == {"status": "ok", "entry_count": 7}
    assert summary["platforms"]["NS2"] == {"game_count": 2, "matched_count": 2, "taiwan_date_count": 2,
                                           "eshop_link_count": 2, "price_count": 2, "taiwan_price_count": 0, "eshop_language_count": 1,
                                           "taiwan_language_count": 0}
    assert summary["languages"] == {"due_count": 2, "request_count": 2, "outcomes": {"ok": 1, "unavailable": 1}}
    assert summary["official_name_count"] == 1 and summary["price"]["product_count"] == 2
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)


@pytest.mark.parametrize("forge", [
    lambda master, public: public["platform_prices"]["NS2"].update(final_cents=10000),
    lambda master, public: [row["platform_prices"]["NS2"].update(final_cents=10000) for row in (master, public)],
    lambda master, public: [row["platform_urls"].update(NS2="https://ec.nintendo.com/HK/zh/titles/70010000999999")
                            for row in (master, public)],
    lambda master, public: [row.update(display_name="假名稱", name_zh_tw="假名稱") for row in (master, public)],
    lambda master, public: master["official_store"]["NS2"].update(price_checked_at="2026-11-20T00:31:00Z"),
    lambda master, public: master.pop("official_store"),
    lambda master, public: master["official_store"]["NS2"].update(languages={
        "nsuid": METAPHOR, "checked_at": CHECKED, "supported_languages": ["zh-Hant"], "complete": True,
        "evidence_type": "official_product_languages", "official_title": "暗喻幻想"}),
    lambda master, public: public["platform_language_support"]["NS2"]["languages"].update(tchinese=True),
])
def test_nintendo_rows_cannot_be_forged(forge):
    (master, public, status), _ = collected()
    key = next(key for key, row in master["games"].items() if row["igdb_id"] == 1001)
    forge(master["games"][key], next(row for row in public["games"] if row["id"] == key))
    with pytest.raises(PublishError):
        validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)


def test_the_next_day_without_any_page_keeps_everything_and_a_failed_price_read_keeps_the_price():
    (master, _, _), _ = collected()
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    (_, public, status), _ = collected(previous=master, checked_at=later, start=day,
                                       schedules=Schedules("unavailable", "unavailable"), prices=Prices(status="unavailable"))
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    assert meta["releases"][0]["date"] == "2026-11-12" and meta["platform_prices"]["NS2"]["checked_at"] == CHECKED
    assert status["nintendo_official"]["pages"][TW_URL]["status"] == "unavailable"
    # Zelda's languages stay until its page is due again; Metaphor's unanswered page is read again.
    zelda = next(row for row in public["games"] if row["igdb_id"] == 1002)
    assert zelda["platform_language_support"]["NS2"]["checked_at"] == CHECKED
    assert status["nintendo_official"]["languages"] == {"due_count": 1, "request_count": 1, "outcomes": {"unavailable": 1}}


def test_prices_are_read_only_until_30_days_after_a_games_latest_day():
    # 2026-12-06, the owner: 「以最新平台一個月後 就刪掉遊戲價格」.
    (master, public, _), _ = collected()
    latest = {row["igdb_id"]: max(r["date"] for r in row["releases"]) for row in public["games"]}
    assert latest == {1001: "2026-11-12", 1002: "2026-11-05"}
    prices = Prices({METAPHOR: price(), OCARINA: price(44900, 44900)})
    (_, public, status), _ = collected(previous=master, checked_at="2026-12-08T00:30:00Z", start=date(2026, 12, 8),
                                       prices=prices)
    assert prices.calls == [[METAPHOR]]  # Zelda's prices ended on 12/5.
    games = {row["igdb_id"]: row for row in public["games"]}
    assert games[1001]["platform_prices"]["NS2"]["checked_at"] == "2026-12-08T00:30:00Z"
    assert "NS2" not in (games[1002].get("platform_prices") or {})  # Its last price is over a week old.
    assert status["nintendo_official"]["price"]["product_count"] == 1


def test_an_unreleased_product_with_its_price_listed_shows_it():
    # 2026-12-06, the owner: 「未發售但已標價 "HK$148" 就好」.
    prices = Prices({METAPHOR: price(14800, 14800, status="unreleased"), OCARINA: price(44900, 44900)})
    (master, public, status), _ = collected(prices=prices)
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    assert meta["platform_prices"]["NS2"]["status"] == "unreleased" and meta["platform_prices"]["NS2"]["final_cents"] == 14800
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)


class Japan:
    """Nintendo Japan's search: {name: [search result items]}, codes {software: [items]}."""
    def __init__(self, replies=None, status="ok", codes=None):
        self.replies, self.status, self.codes, self.names, self.request_count = replies or {}, status, codes or {}, [], 0

    def search(self, name):
        self.names.append(name)
        self.request_count += 1
        if self.status != "ok":
            return {"status": self.status, "products": None}
        items = self.replies.get(name, [])
        return {"status": "ok", "products": J.parse_results({"status": 0, "result": {"total": len(items), "items": items}})}

    def search_code(self, software):
        self.names.append("code:" + software)
        self.request_count += 1
        if self.status != "ok":
            return {"status": self.status, "products": None}
        items = self.codes.get(software, [])
        return {"status": "ok", "products": J.parse_results({"status": 0, "result": {"total": len(items), "items": items}})}

    def search_nsuid(self, nsuid):
        self.names.append("nsuid:" + nsuid)
        self.request_count += 1
        items = self.replies.get("nsuid:" + nsuid, [])
        return {"status": "ok", "products": J.parse_results({"status": 0, "result": {"total": len(items), "items": items}})}


def japan_item(title, day, nsuid="70010000999999", code="ABC2A", lang=None, **counts):
    year, month, date_ = (int(part) for part in day.split("-"))
    return {"title": title, "hard": "05_BEE", "sform": "BEE_DL", "sctg": "dl_soft", "sdate": f"{year}.{month}.{date_}",
            "dsdate": day + " 00:00:00", "nsuid": nsuid, "icode": code, **({"lang": lang} if lang else {}), **counts}


JAPAN_URL = "https://store-jp.nintendo.com/item/software/D70010000999999"


def test_a_switch_versions_play_mode_follows_its_japan_eshop_player_counts():
    japan = Japan({"Metaphor: ReFantazio": [japan_item("Metaphor: ReFantazio", "2026-11-19", player=["1"], nplayer=["1~4"])]})
    (master, public, status), _ = collected(japan=japan, schedules=Schedules("unavailable", "unavailable"))
    games = {row["igdb_id"]: row for row in public["games"]}
    assert games[1001]["platform_play_modes"] == {"NS2": {
        "status": "multiplayer", "local_players": 1, "wireless_players": None, "online_players": 4,
        "source": "Nintendo 日本 eShop", "source_url": JAPAN_URL, "checked_at": games[1001]["checked_at"]}}
    assert master["games"]["igdb:1001"][J.FIELD]["NS2"]["product"]["players"] == {"local": 1, "wireless": None, "online": 4}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)


def test_without_a_taiwan_day_japans_day_shows_and_the_publisher_rebuilds_it():
    japan = Japan({"Metaphor: ReFantazio": [japan_item("Metaphor: ReFantazio", "2026-11-19")]})
    (master, public, status), _ = collected(japan=japan, schedules=Schedules("unavailable", "unavailable"))
    games = {row["igdb_id"]: row for row in public["games"]}
    [release] = games[1001]["releases"]
    assert (release["date"], release["region"], release["official_source_url"], release["source_date"]) == (
        "2026-11-19", "japan", JAPAN_URL, "2026-11-11")
    assert games[1002]["releases"][0]["region"] == "worldwide"  # Not on Nintendo Japan: IGDB's day.
    assert master["games"]["igdb:1001"][J.FIELD]["NS2"]["product"] == {
        "title": "Metaphor: ReFantazio", "date": "2026-11-19", "nsuid": "70010000999999", "code": "ABC2A", "lang": [],
        "players": None}
    assert J.FIELD not in games[1001]
    assert japan.names == ["Metaphor: ReFantazio", "The Legend of Zelda: Ocarina of Time"]
    assert status["nintendo_japan"] == {"source": J.SEARCH_URL, "due_count": 2, "checked_count": 2, "request_count": 2,
                                        "outcomes": {"found": 1, "not_found": 1}, "found_by_code": 0, "found_by_app": 0,
                                        "japan_day_count": {"NS": 0, "NS2": 1}}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    for forge in (lambda m, p: p["releases"][0].update(date="2026-11-18"),
                  lambda m, p: m[J.FIELD]["NS2"]["product"].update(date="2026-11-18"),
                  lambda m, p: m.pop(J.FIELD)):
        bundle = deepcopy((master, public, status))
        forge(bundle[0]["games"]["igdb:1001"], next(row for row in bundle[1]["games"] if row["igdb_id"] == 1001))
        with pytest.raises(PublishError):
            validate_bundle(dict(zip(FILES, bundle)), now=NOW)
    # The next day nothing is due: both were checked after their days, which are final now.
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    again = Japan({})
    (_, public, status), _ = collected(previous=master, checked_at=later, start=day, japan=again,
                                       schedules=Schedules("unavailable", "unavailable"))
    assert again.names == [] and status["nintendo_japan"]["due_count"] == 0
    assert next(row for row in public["games"] if row["igdb_id"] == 1001)["releases"][0]["region"] == "japan"


def test_a_version_with_japans_day_alone_is_looked_for_on_the_taiwan_and_hong_kong_lists_for_a_month():
    # The owner, 2026-12-06 21:05: 「後端還會持續追蹤一個月 有沒有台灣、香港商店頁／則一個月後就停止追蹤
    # 只保留日本商店頁」. Japan's day 11/12 while the lists are down.
    japan = Japan({"Metaphor: ReFantazio": [japan_item("Metaphor: ReFantazio", "2026-11-12")]})
    (master, public, _), _ = collected(japan=japan, schedules=Schedules("unavailable", "unavailable"))
    meta = lambda rows: next(row for row in rows["games"] if row["igdb_id"] == 1001)
    assert meta(public)["releases"][0]["region"] == "japan"
    # 12/12 (Japan's day + 30) the lists still count: Taiwan's day and shop. From 12/13 they do not.
    for day, region in ((date(2026, 12, 12), "taiwan"), (date(2026, 12, 13), "japan")):
        checked = f"{day.isoformat()}T00:30:00Z"
        (later_master, later, status), _ = collected(previous=master, checked_at=checked, start=day, japan=Japan({}))
        assert meta(later)["releases"][0]["region"] == region, day
        if region == "japan":
            assert meta(later)["platform_urls"]["NS2"] == JAPAN_URL
            assert not S.nintendo_products(later_master["games"]["igdb:1001"].get(S.FIELD))
        validate_bundle(dict(zip(FILES, (later_master, later, status))),
                        now=datetime(day.year, day.month, day.day, 0, 45, tzinfo=timezone.utc))


def test_a_taiwan_day_comes_first_and_japans_day_lets_it_match_a_far_igdb_day():
    far = metaphor(release_dates=[{"id": 11, "platform": {"id": 508}, "category": 0, "date": stamp("2027-03-01"), "region": 8}])
    # IGDB's 3/1 is 109 days from Nintendo Taiwan's 11/12: no match without another day to go by.
    (_, public, _), _ = collected(games=[far, ocarina()])
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    assert (meta["releases"][0]["date"], meta["releases"][0]["region"]) == ("2027-03-01", "worldwide")
    # Nintendo Japan's 11/12 is that other day; Taiwan's own day then comes first.
    japan = Japan({"Metaphor: ReFantazio": [japan_item("Metaphor: ReFantazio", "2026-11-12")]})
    (master, public, status), _ = collected(games=[far, ocarina()], japan=japan)
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    assert (meta["releases"][0]["date"], meta["releases"][0]["region"], meta["releases"][0]["official_source_url"]) == (
        "2026-11-12", "taiwan", TW_URL)
    assert meta["releases"][0]["source_date"] == "2027-03-01"
    assert status["nintendo_japan"]["japan_day_count"] == {"NS": 0, "NS2": 0}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)


def test_an_unanswered_search_keeps_the_stored_day_and_is_repeated_the_next_day():
    japan = Japan({"Metaphor: ReFantazio": [japan_item("Metaphor: ReFantazio", "2026-11-19")]})
    (master, _, _), _ = collected(japan=japan, schedules=Schedules("unavailable", "unavailable"))
    stored = master["games"]["igdb:1001"][J.FIELD]
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    # Zelda's day (11/05) passed before the first check: checked once after it, then final.
    zelda = master["games"]["igdb:1002"][J.FIELD]
    assert zelda["outcome"] == "unconfirmed" and not J.is_due(zelda, date(2026, 11, 5), day)
    down = Japan(status="unavailable")
    (master2, public, status), _ = collected(previous={**master, "games": {**master["games"], "igdb:1001": {
        **master["games"]["igdb:1001"], J.FIELD: {**stored, "checked_at": "2026-11-17T00:30:00Z",
                                                 "attempted_at": "2026-11-17T00:30:00Z"}}}},
        checked_at=later, start=day, japan=down, schedules=Schedules("unavailable", "unavailable"))
    assert down.names == ["Metaphor: ReFantazio"]
    kept = master2["games"]["igdb:1001"][J.FIELD]
    assert (kept["outcome"], kept["attempted_at"], kept["checked_at"]) == ("unavailable", later, "2026-11-17T00:30:00Z")
    assert kept["NS2"] == stored["NS2"]
    assert next(row for row in public["games"] if row["igdb_id"] == 1001)["releases"][0]["date"] == "2026-11-19"
    assert status["nintendo_japan"]["outcomes"] == {"unavailable": 1}


SEARCH_ITEMS = json.loads((FIXTURES / "nintendo_tw_search.json").read_text(encoding="utf-8"))["items"]
PIXEL = "70010000107173"
PIXEL_PAGE = Q.page_url("像素英雄大混戰 Plus")


class Search:
    """Nintendo Taiwan's site search, every page read (or none)."""
    def __init__(self, status="ok"):
        self.status, self.request_count = status, 0

    def fetch(self):
        self.request_count += 1
        return {"status": self.status, "entries": Q.parse_items(SEARCH_ITEMS) if self.status == "ok" else None}


def pixel(**changes):
    row = {"id": 1003, "name": "PixelHeroScramble Plus", "hypes": 40, "category": 0, "summary": "A tower defense.",
           "platforms": [{"id": 130}],
           "game_localizations": [{"name": "像素英雄大混戰 Plus", "region": {"identifier": "zh-TW"}}],
           "release_dates": [{"id": 13, "platform": {"id": 130}, "category": 0, "date": stamp("2026-11-29"), "region": 8}]}
    row.update(changes)
    return row


def test_a_version_its_names_miss_is_found_by_its_taiwan_products_software_code():
    # 2026-12-09 (ticket 日本eShop沒對到): Nintendo Taiwan's site data gives every product its
    # software code; once a version is bound to its Taiwan product, Nintendo Japan is searched
    # by that code for it when its names find nothing (Japan's own title, its own title ID).
    games = [metaphor(), ocarina(), pixel()]
    on_japan = {**japan_item("ピクセルヒーロースクランブル プラス", "2026-11-30", nsuid="70010000107170", code="BQ4FA"),
                "hard": "1_HAC", "sform": "HAC_DL"}
    first = Japan(codes={"BQ4F": [on_japan]})
    (master, _, _), _ = collected(games=games, search=Search(), japan=first)
    assert first.names == ["PixelHeroScramble Plus", "Metaphor: ReFantazio", "The Legend of Zelda: Ocarina of Time"]
    assert "NS" not in master["games"]["igdb:1003"][J.FIELD]  # Not bound to its Taiwan product before the run.
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    again = Japan(codes={"BQ4F": [on_japan]})
    (master, public, status), _ = collected(previous=master, checked_at=later, start=day, games=games, search=Search(),
                                            japan=again)
    assert again.names == ["PixelHeroScramble Plus", "code:BQ4F"]
    assert master["games"]["igdb:1003"][J.FIELD]["NS"]["product"] == {
        "title": "ピクセルヒーロースクランブル プラス", "date": "2026-11-30", "nsuid": "70010000107170", "code": "BQ4FA",
        "lang": [], "players": None}
    [release] = next(row for row in public["games"] if row["igdb_id"] == 1003)["releases"]
    assert (release["date"], release["region"], release["japan_date"]) == ("2026-11-30", "taiwan", "2026-11-30")
    assert status["nintendo_japan"]["found_by_code"] == 1
    validate_bundle(dict(zip(FILES, (master, public, status))), now=datetime(2026, 11, 21, 0, 45, tzinfo=timezone.utc))


def test_the_site_search_gives_a_download_only_game_its_taiwan_day_languages_and_shop():
    games = [metaphor(), ocarina(), pixel()]
    (master, public, status), pages = collected(games=games, search=Search())
    rows = {row["igdb_id"]: row for row in public["games"]}
    hero = rows[1003]
    [release] = hero["releases"]
    assert (release["date"], release["region"], release["official_source_name"], release["official_source_url"]) == (
        "2026-11-30", "taiwan", "任天堂台灣官網", PIXEL_PAGE)
    assert release["source_date"] == "2026-11-29" and hero["platform_urls"] == {"NS": f"https://ec.nintendo.com/HK/zh/titles/{PIXEL}"}
    languages = hero["platform_language_support"]["NS"]
    assert (languages["status"], languages["region"], languages["source"], languages["source_url"]) == (
        "confirmed", "taiwan", "任天堂台灣官網", PIXEL_PAGE)
    assert languages["languages"] == {"tchinese": True, "schinese": True, "english": True, "chinese": True}
    # The schedules' games keep the schedule's day; Taiwan's full lists come before the eShop pages,
    # which are then not read for languages (Zelda's still is, once, for its match).
    meta, zelda = rows[1001], rows[1002]
    assert meta["releases"][0]["official_source_url"] == TW_URL
    assert meta["platform_language_support"]["NS2"]["region"] == "taiwan"
    assert zelda["platform_language_support"]["NS2"]["complete"] is True
    assert zelda["short_description_source"] == "igdb_original" and pages.calls.count(OCARINA_URL) == 1
    summary = status["nintendo_official"]
    assert summary["languages"]["due_count"] == 0
    assert summary["pages"][Q.SEARCH_URL] == {"status": "ok", "entry_count": 7}
    assert summary["platforms"]["NS"]["taiwan_language_count"] == 1
    assert summary["platforms"]["NS2"]["taiwan_language_count"] == 2
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    for forge in (lambda m, p: m[S.FIELD]["NS"]["taiwan_languages"].update(supported_languages=["en"]),
                  lambda m, p: p["platform_language_support"]["NS"]["languages"].update(schinese=False),
                  lambda m, p: p["releases"][0].update(official_source_url=Q.page_url("別的遊戲"))):
        bundle = deepcopy((master, public, status))
        forge(bundle[0]["games"]["igdb:1003"], next(row for row in bundle[1]["games"] if row["igdb_id"] == 1003))
        with pytest.raises(PublishError):
            validate_bundle(dict(zip(FILES, bundle)), now=NOW)
    # The next day without the search: its day and list stay.
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    (_, public, status), _ = collected(previous=master, checked_at=later, start=day, games=games,
                                       search=Search("unavailable"))
    hero = next(row for row in public["games"] if row["igdb_id"] == 1003)
    assert hero["releases"][0]["date"] == "2026-11-30" and hero["platform_language_support"]["NS"]["checked_at"] == CHECKED
    assert status["nintendo_official"]["pages"][Q.SEARCH_URL]["status"] == "unavailable"


PIXEL_US = "https://www.nintendo.com/us/store/products/pixel-hero-scramble-plus-switch/"


class Codes:
    """The US eShop pages: {url: read}."""
    def __init__(self, reads=None):
        self.reads, self.urls, self.request_count = reads or {}, [], 0

    def read(self, url):
        self.urls.append(url)
        self.request_count += 1
        return self.reads.get(url, {"status": "missing", "codes": []})


def test_the_us_eshop_pages_code_finds_a_product_whose_title_is_not_the_games():
    hero = pixel(name="Pixel Hero Scramble Plus", game_localizations=[], websites=[{"url": PIXEL_US}])
    games = [metaphor(), ocarina(), hero]
    (_, public, _), _ = collected(games=games, search=Search())
    assert next(row for row in public["games"] if row["igdb_id"] == 1003)["releases"][0]["region"] == "worldwide"
    codes = Codes({PIXEL_US: {"status": "ok", "codes": ["HACPBQ4FA"]}})
    (master, public, status), _ = collected(games=games, search=Search(), codes=codes)
    row = next(row for row in public["games"] if row["igdb_id"] == 1003)
    [release] = row["releases"]
    assert (release["date"], release["region"], release["official_source_url"]) == ("2026-11-30", "taiwan", PIXEL_PAGE)
    assert row["platform_language_support"]["NS"]["status"] == "confirmed"
    assert master["games"]["igdb:1003"][C.FIELD] == {"igdb_id": 1003, "links": {PIXEL_US: {
        "codes": ["HACPBQ4FA"], "checked_at": CHECKED, "attempted_at": CHECKED, "languages": {}, "applications": {},
        "nsuids": {}}}}
    assert C.FIELD not in row and codes.urls == [PIXEL_US]
    assert status["nintendo_codes"] == {"source": C.SOURCE, "due_count": 1, "request_count": 1,
                                        "outcomes": {"ok": 1}, "guess_outcomes": {}, "games_with_codes": 1,
                                        "games_with_languages": 0}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # A stored read that does not hold up fails the rebuild. (The reads only steer the matching;
    # what they found is the Taiwan evidence, checked on its own.)
    bundle = deepcopy((master, public, status))
    bundle[0]["games"]["igdb:1003"][C.FIELD]["links"][PIXEL_US].update(codes=["HACPBQ4F"])
    with pytest.raises(PublishError):
        validate_bundle(dict(zip(FILES, bundle)), now=NOW)
    # The next day the code is kept, not read again.
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    again = Codes()
    (master, public, status), _ = collected(previous=master, checked_at=later, start=day, games=games,
                                            search=Search(), codes=again)
    assert again.urls == [] and status["nintendo_codes"]["due_count"] == 0
    assert next(row for row in public["games"] if row["igdb_id"] == 1003)["releases"][0]["region"] == "taiwan"
    assert master["games"]["igdb:1003"][C.FIELD]["links"][PIXEL_US]["checked_at"] == CHECKED


PIXEL_GUESS = "https://www.nintendo.com/us/store/products/pixelheroscramble-plus-switch/"


def test_a_version_sold_in_neither_taiwan_hong_kong_nor_japan_gets_its_us_eshop_page_by_name():
    # Wish Upon A Llama (the owner, 2026-12-08): out on consoles the next day with only IGDB's
    # page as its shop. Its US eShop page, by the game's name, is the shop.
    games = [metaphor(), ocarina(), pixel()]
    found = {"status": "ok", "codes": ["HACPBQ4FA"], "languages": {"HACPBQ4FA": ["English"]},
             "titles": {"HACPBQ4FA": "PixelHeroScramble Plus"}, "days": {"HACPBQ4FA": "2026-11-29"}}
    codes = Codes({PIXEL_GUESS: found})
    (master, public, status), _ = collected(games=games, codes=codes)
    rows = {row["igdb_id"]: row for row in public["games"]}
    # Only the version with no other shop: the others' Hong Kong eShop pages came first.
    assert codes.urls == [PIXEL_GUESS]
    assert rows[1003]["platform_urls"] == {"NS": PIXEL_GUESS} and rows[1003]["nintendo_url"] is None
    assert rows[1001]["platform_urls"] == {"NS2": METAPHOR_URL}
    assert rows[1003]["platform_language_support"]["NS"]["region"] == "north_america"
    assert status["nintendo_codes"]["guess_outcomes"] == {"ok": 1}
    # The receipt: per platform, the versions with no shop page, those of them out within
    # 30 days, and those whose shop is a US store page.
    assert status["store_pages"] == {"schema_version": 1, "platforms": {
        "NS": {"version_count": 1, "without_store_count": 0, "without_store_soon_count": 0, "us_store_count": 1},
        "NS2": {"version_count": 2, "without_store_count": 0, "without_store_soon_count": 0, "us_store_count": 0},
        "PS5": {"version_count": 0, "without_store_count": 0, "without_store_soon_count": 0, "us_store_count": 0}}}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # A stored read that does not hold up fails the rebuild.
    bundle = deepcopy((master, public, status))
    bundle[0]["games"]["igdb:1003"][C.FIELD]["links"][PIXEL_GUESS].update(codes=["BEEPBQ4FA"], languages={})
    with pytest.raises(PublishError):
        validate_bundle(dict(zip(FILES, bundle)), now=NOW)
    # The next day it is kept, not read again.
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    again = Codes()
    (_, public, _), _ = collected(previous=master, checked_at=later, start=day, games=games, codes=again)
    assert again.urls == [] and next(row for row in public["games"] if row["igdb_id"] == 1003)["platform_urls"] == {
        "NS": PIXEL_GUESS}
    # Another game at that address is not this one: no shop yet, looked for again the next day.
    other = Codes({PIXEL_GUESS: {**found, "titles": {"HACPBQ4FA": "Pixel Party"}}})
    (master, public, status), _ = collected(games=games, codes=other)
    assert next(row for row in public["games"] if row["igdb_id"] == 1003)["platform_urls"] == {}
    assert status["nintendo_codes"]["guess_outcomes"] == {"missing": 1}
    assert status["store_pages"]["platforms"]["NS"] == {
        "version_count": 1, "without_store_count": 1, "without_store_soon_count": 1, "us_store_count": 0}
    again = Codes()
    collected(previous=master, checked_at=later, start=day, games=games, codes=again)
    assert again.urls == [PIXEL_GUESS]
    # A Taiwan listing (Nintendo Taiwan's site search) is the shop instead: not looked for.
    searched = Codes()
    collected(games=games, codes=searched, search=Search())
    assert searched.urls == []


def test_the_us_eshops_languages_are_the_last_source_and_the_publisher_rebuilds_them():
    # Hitman: Absolution's Switch version (the owner, 2026-12-08): sold in neither Taiwan,
    # Hong Kong nor Japan, its US eShop page lists its languages.
    games = [metaphor(), ocarina(), pixel(websites=[{"url": PIXEL_US}])]
    codes = Codes({PIXEL_US: {"status": "ok", "codes": ["HACPBQ4FA"],
                              "languages": {"HACPBQ4FA": ["English", "French", "Klingon"]}}})
    (master, public, status), _ = collected(games=games, codes=codes)
    row = next(row for row in public["games"] if row["igdb_id"] == 1003)
    support = row["platform_language_support"]["NS"]
    assert (support["status"], support["region"], support["source"], support["source_url"], support["checked_at"]) == (
        "partial", "north_america", "任天堂 eShop 美國", PIXEL_US, CHECKED)
    assert support["languages"] == {"tchinese": None, "schinese": None, "english": True, "chinese": None}
    assert status["nintendo_codes"]["games_with_languages"] == 1
    # The receipt: where each version's languages come from, and how many have none.
    assert status["nintendo_languages"] == {"schema_version": 1, "platforms": {
        "NS": {"version_count": 1, "unknown_count": 0, "regions": {"north_america": 1}},
        "NS2": {"version_count": 2, "unknown_count": 1, "regions": {"hong_kong": 1}}}}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    for forge in (lambda m, p: m[C.FIELD]["links"][PIXEL_US]["languages"].update(HACPBQ4FA=["Japanese"]),
                  lambda m, p: p["platform_language_support"]["NS"]["languages"].update(tchinese=True)):
        bundle = deepcopy((master, public, status))
        forge(bundle[0]["games"]["igdb:1003"], next(row for row in bundle[1]["games"] if row["igdb_id"] == 1003))
        with pytest.raises(PublishError):
            validate_bundle(dict(zip(FILES, bundle)), now=NOW)
    # A Taiwan list comes first: the US eShop's is then not used.
    (_, public, _), _ = collected(games=games, codes=codes, search=Search())
    row = next(row for row in public["games"] if row["igdb_id"] == 1003)
    assert row["platform_language_support"]["NS"]["region"] == "taiwan"


def test_japans_languages_reach_the_page_and_the_publisher_rebuilds_them():
    # Coral Island (the owner, 2026-12-05): no Taiwan or Hong Kong list; Nintendo Japan lists its languages.
    japan = Japan({"Metaphor: ReFantazio": [japan_item("Metaphor: ReFantazio", "2026-11-19", lang=["ja", "en_US", "zh_CN"])]})
    (master, public, status), _ = collected(japan=japan, schedules=Schedules("unavailable", "unavailable"))
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    support = meta["platform_language_support"]["NS2"]
    assert (support["region"], support["source_url"], support["complete"]) == ("japan", JAPAN_URL, True)
    assert support["languages"]["tchinese"] is False and support["languages"]["schinese"] is True
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    bundle = deepcopy((master, public, status))
    next(row for row in bundle[1]["games"] if row["igdb_id"] == 1001)["platform_language_support"]["NS2"]["languages"].update(tchinese=True)
    with pytest.raises(PublishError):
        validate_bundle(dict(zip(FILES, bundle)), now=NOW)


def test_without_a_taiwan_or_hong_kong_shop_the_japan_eshop_page_is_the_shop():
    # Coral Island (the owner, 2026-12-05): 「任天堂 eShop（日本）」.
    japan = Japan({"Metaphor: ReFantazio": [japan_item("Metaphor: ReFantazio", "2026-11-19")]})
    (master, public, status), _ = collected(japan=japan, schedules=Schedules("unavailable", "unavailable"))
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    assert meta["platform_urls"]["NS2"] == JAPAN_URL
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)


def test_a_version_only_the_japan_eshop_sells_gets_its_yen_price_and_the_publisher_rebuilds_it():
    # 2026-12-06, the owner: 「用日圓」 (Coral Island's Switch 2 version).
    japan = Japan({"Metaphor: ReFantazio": [japan_item("Metaphor: ReFantazio", "2026-11-19")]})
    yen = Prices({"70010000999999": price(297000, 297000, status="unreleased")})
    (master, public, status), _ = collected(japan=japan, schedules=Schedules("unavailable", "unavailable"), japan_prices=yen)
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    assert yen.calls == [["70010000999999"]]
    assert meta["platform_prices"]["NS2"] == {"currency": "JPY", "free": False, "final_cents": 297000, "status": "unreleased",
                                              "source": "任天堂 eShop 日本", "source_url": JAPAN_URL,
                                              "checked_at": meta["checked_at"]}
    assert status["nintendo_japan_prices"] == {"status": "ok", "request_count": 1, "requested": 1, "priced": 1}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # A version Hong Kong sells has its HK$ price; the Japan eShop is not read for it.
    yen = Prices({"70010000999999": price(297000, 297000, status="unreleased")})
    (_, public, status), _ = collected(japan=japan, japan_prices=yen)
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    assert meta["platform_prices"]["NS2"]["currency"] == "HKD" and yen.calls == []


class Rates:
    def __init__(self, rates):
        self.rates, self.request_count = rates, 0

    def fetch(self):
        self.request_count += 4
        return {"status": "ok" if len(self.rates) == 2 else "partial", "rates": self.rates}


def test_the_days_exchange_rates_are_published_and_kept_when_a_run_cannot_read_them():
    # 2026-12-06, the owner: 「幫我定期抓匯率 港幣換台幣 日圓換台幣」.
    from nintendo_backend import exchange_rates as X
    hkd = {"twd": 4.2209, "date": "2026-11-19", "source_url": X.SOURCES[0].format("hkd")}
    jpy = {"twd": 0.2057, "date": "2026-11-19", "source_url": X.SOURCES[0].format("jpy")}
    (master, public, status), _ = collected(rates=Rates({"HKD": hkd, "JPY": jpy}))
    assert public["exchange_rates"] == {
        "HKD": {**hkd, "source": "fawazahmed0/currency-api", "checked_at": CHECKED},
        "JPY": {**jpy, "source": "fawazahmed0/currency-api", "checked_at": CHECKED}}
    assert master["exchange_rates"]["HKD"]["checked_at"] == CHECKED
    assert status["exchange_rates"] == {"status": "ok", "request_count": 4, "dates": {"HKD": "2026-11-19", "JPY": "2026-11-19"}}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # The next run reads only the yen rate: the Hong Kong one stays as it was.
    later = "2026-11-21T00:30:00Z"
    (master, public, status), _ = collected(previous=master, checked_at=later, start=date(2026, 11, 21),
                                            rates=Rates({"JPY": {**jpy, "date": "2026-11-20"}}))
    assert public["exchange_rates"]["HKD"]["checked_at"] == CHECKED
    assert public["exchange_rates"]["JPY"]["date"] == "2026-11-20" and status["exchange_rates"]["status"] == "partial"


class Apps:
    """Nintendo's program ID redirects ({(program ID, region): title ID}) and Hong Kong
    eShop pages ({title ID: (sold, name)}; a page not listed is sold, without a name)."""
    def __init__(self, answers=None, pages=None):
        self.answers, self.pages, self.calls, self.request_count = answers or {}, pages or {}, [], 0

    def locate(self, application, region):
        self.calls.append(("locate", application, region))
        self.request_count += 1
        return {"status": "ok", "nsuid": self.answers.get((application, region))}

    def page(self, nsuid, platform, title=False):
        self.calls.append(("page", nsuid, platform, title))
        self.request_count += 1
        sold, name = self.pages.get(nsuid, (True, None))
        return {"status": "ok", "sold": sold, "title": name if sold and title else None}


HERO_APP = "0100aaaabbbb0000"
HERO_HK, HERO_JP = "70010000555555", "70010000107170"


def hero_codes():
    # Its US eShop page: a code Nintendo Taiwan does not have, and its program ID.
    return Codes({PIXEL_US: {"status": "ok", "codes": ["HACPZZ9ZA"], "applications": {"HACPZZ9ZA": HERO_APP}}})


def test_a_versions_program_id_finds_its_hong_kong_and_japan_eshop_products():
    # 2026-12-10, ticket 任天堂港日eShop程式ID對應: 鏈獸角鬥 (NS) leads to a Hong Kong product
    # no Nintendo Taiwan page lists, Hello, Luigi! to a Japan product its names miss.
    hero = pixel(name="Pixel Hero Scramble Plus", game_localizations=[], websites=[{"url": PIXEL_US}])
    games = [metaphor(), ocarina(), hero]
    apps = Apps({(HERO_APP, "HK"): HERO_HK, (HERO_APP, "JP"): HERO_JP}, {HERO_HK: (True, "像素英雄大亂鬥")})
    japan = Japan({"nsuid:" + HERO_JP: [{**japan_item("ピクセルヒーロー", "2026-11-30", nsuid=HERO_JP, code="BQ4FA"),
                                          "hard": "1_HAC", "sform": "HAC_DL"}]})
    (master, public, status), _ = collected(games=games, codes=hero_codes(), apps=apps, japan=japan)
    row = master["games"]["igdb:1003"]
    product = row[S.FIELD]["NS"]["product"]
    assert (product["nsuid"], product["matched_by"], product["titles"]) == (HERO_HK, "app", ["像素英雄大亂鬥"])
    assert row[J.FIELD]["NS"]["product"]["nsuid"] == HERO_JP and "nsuid:" + HERO_JP in japan.names
    assert "Pixel Hero Scramble Plus" not in japan.names  # Found by its title ID: no name searched.
    page = next(entry for entry in public["games"] if entry["igdb_id"] == 1003)
    assert page["platform_urls"] == {"NS": f"https://ec.nintendo.com/HK/zh/titles/{HERO_HK}"}
    assert A.FIELD not in page and row[A.FIELD]["apps"][HERO_APP]["HK"]["nsuid"] == HERO_HK
    # Asked once in each region; the product's page read once, for its name.
    assert apps.calls[:3] == [("locate", HERO_APP, "HK"), ("locate", HERO_APP, "JP"), ("page", HERO_HK, "NS", True)]
    assert sum(call[0] == "page" and call[1] == HERO_HK for call in apps.calls) == 1
    receipt = status["nintendo_apps"]
    assert receipt["outcomes"] == {"HK": {"found": 1}, "JP": {"found": 1}} and receipt["due_count"] == 2
    assert receipt["matched_by"]["NS"]["app"] == 1 and status["nintendo_japan"]["found_by_app"] == 1
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    bundle = deepcopy((master, public, status))
    bundle[0]["games"]["igdb:1003"][A.FIELD]["pages"][HERO_HK].update(sold=False)
    with pytest.raises(PublishError):
        validate_bundle(dict(zip(FILES, bundle)), now=NOW)
    # The next day: found, so not asked again; the product is followed.
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    again = Apps()
    (master, public, _), _ = collected(previous=master, checked_at=later, start=day, games=games, codes=hero_codes(),
                                       apps=again, japan=Japan())
    assert not any(call[0] == "locate" for call in again.calls)
    assert master["games"]["igdb:1003"][S.FIELD]["NS"]["product"]["nsuid"] == HERO_HK


def test_a_product_the_hong_kong_eshop_no_longer_sells_is_not_used():
    # 2026-12-10: Call of Duty: Modern Warfare 4's Switch 2 page leads to the free
    # 「決勝時刻® (Call of Duty)」 app (70010000103440), which no page lists and Hong Kong no
    # longer sells (the price service: sales_termination). The version keeps its US eShop page.
    hero = pixel(name="Pixel Hero Scramble Plus", game_localizations=[], websites=[{"url": PIXEL_US}])
    games = [metaphor(), ocarina(), hero]
    apps = Apps({(HERO_APP, "HK"): HERO_HK}, {HERO_HK: (True, "像素英雄大亂鬥")})
    prices = Prices({METAPHOR: price(), OCARINA: price(44900, 44900)}, sales={HERO_HK: "sales_termination"})
    (master, public, status), _ = collected(games=games, codes=hero_codes(), apps=apps, prices=prices)
    assert not S.nintendo_products(master["games"]["igdb:1003"].get(S.FIELD))
    assert next(row for row in public["games"] if row["igdb_id"] == 1003)["platform_urls"] == {"NS": PIXEL_US}
    assert prices.sale_calls == [[HERO_HK]] and HERO_HK not in prices.calls[0]
    assert status["nintendo_apps"]["sale_check"] == {"status": "ok", "asked": 1, "ended": 1}
    assert status["nintendo_apps"]["matched_by"]["NS"]["app"] == 0
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # Not known whether Hong Kong sells it (the price service did not answer): not used this
    # run, asked again the next.
    unread = Prices({METAPHOR: price(), OCARINA: price(44900, 44900)}, sales_status="unavailable")
    (master, _, status), _ = collected(games=games, codes=hero_codes(), apps=Apps({(HERO_APP, "HK"): HERO_HK}),
                                       prices=unread)
    assert not S.nintendo_products(master["games"]["igdb:1003"].get(S.FIELD))
    assert status["nintendo_apps"]["sale_check"] == {"status": "unavailable", "asked": 1, "ended": 0}
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    sold = Prices({METAPHOR: price(), OCARINA: price(44900, 44900)})
    (master, _, status), _ = collected(previous=master, checked_at=later, start=day, games=games, codes=hero_codes(),
                                       apps=Apps(pages={HERO_HK: (True, "像素英雄大亂鬥")}), prices=sold)
    assert master["games"]["igdb:1003"][S.FIELD]["NS"]["product"]["nsuid"] == HERO_HK
    assert sold.sale_calls == [[HERO_HK]]
    # Bound: not asked again.
    again = Prices({METAPHOR: price(), OCARINA: price(44900, 44900)})
    (master, _, _), _ = collected(previous=master, checked_at="2026-11-22T00:30:00Z", start=date(2026, 11, 22),
                                  games=games, codes=hero_codes(), apps=Apps(), prices=again)
    assert master["games"]["igdb:1003"][S.FIELD]["NS"]["product"]["nsuid"] == HERO_HK and again.sale_calls == []


def test_the_program_id_corrects_a_match_by_name_and_finds_a_taiwan_listed_product():
    # Nintendo Taiwan's site search lists PixelHeroScramble Plus (its Chinese name matches);
    # the program ID leads to the same product, which it now matches by.
    games = [metaphor(), ocarina(), pixel(websites=[{"url": PIXEL_US}])]
    apps = Apps({(HERO_APP, "HK"): PIXEL})
    (master, public, status), _ = collected(games=games, search=Search(), codes=hero_codes(), apps=apps)
    product = master["games"]["igdb:1003"][S.FIELD]["NS"]["product"]
    assert (product["nsuid"], product["matched_by"]) == (PIXEL, "app")
    assert next(row for row in public["games"] if row["igdb_id"] == 1003)["releases"][0]["official_source_url"] == PIXEL_PAGE
    # Listed today: no page read for its name.
    assert ("page", PIXEL, "NS", True) not in apps.calls
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)


def test_a_product_hong_kong_does_not_sell_links_to_nintendo_taiwans_site_search_without_a_price():
    # The Séance of Blake Manor (2026-12-07): Nintendo Taiwan lists it; its Hong Kong page answers 404.
    apps = Apps(pages={METAPHOR: (False, None)})
    (master, public, status), _ = collected(apps=apps)
    meta = next(row for row in public["games"] if row["igdb_id"] == 1001)
    title = master["games"]["igdb:1001"][S.FIELD]["NS2"]["evidence"]["title"]
    assert meta["platform_urls"]["NS2"] == Q.page_url(title) and "NS2" not in meta["platform_prices"]
    assert meta["releases"][0]["date"] == "2026-11-12"  # Its Taiwan day stays.
    assert ("page", METAPHOR, "NS2", False) in apps.calls and status["nintendo_apps"]["pages"]["not_sold"] == 1
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # Checked again a week later: on sale there now, its Hong Kong link is back.
    later, day = "2026-11-27T00:30:00Z", date(2026, 11, 27)
    (master, public, status), _ = collected(previous=master, checked_at=later, start=day, apps=Apps())
    assert next(row for row in public["games"] if row["igdb_id"] == 1001)["platform_urls"]["NS2"] == METAPHOR_URL


def test_a_version_without_a_taiwan_or_hong_kong_product_is_looked_for_until_a_month_after_its_day():
    # The owner, 2026-12-07 13:57: 「直到上市後一個月停止」. Metaphor's day on the page is IGDB's
    # 11/11 while no Taiwan page has been read; 12/11 is the first run's day, when every version
    # is looked for once.
    (first, _, _), _ = collected(schedules=Schedules("unavailable", "unavailable"))
    assert not S.nintendo_products(first["games"]["igdb:1001"].get(S.FIELD))
    for day, bound in ((date(2026, 12, 11), True), (date(2026, 12, 12), False)):
        checked = f"{day.isoformat()}T00:30:00Z"
        (master, public, status), _ = collected(previous=first, checked_at=checked, start=day, apps=Apps())
        found = S.nintendo_products(master["games"]["igdb:1001"].get(S.FIELD))
        assert bool(found) is bound, day
        validate_bundle(dict(zip(FILES, (master, public, status))),
                        now=datetime(day.year, day.month, day.day, 0, 45, tzinfo=timezone.utc))
    # Zelda's (11/05) too.
    assert status["nintendo_apps"]["asia"]["NS2"] == {"found": 0, "searching": 0, "stopped": 2}
    # A program ID's product still counts after the month.
    meta = metaphor(websites=[{"url": "https://www.nintendo.com/us/store/products/metaphor-refantazio-switch-2/"}])
    codes = Codes({"https://www.nintendo.com/us/store/products/metaphor-refantazio-switch-2/": {
        "status": "ok", "codes": ["BEEPAAAAA"], "applications": {"BEEPAAAAA": "0400aaaabbbb0000"}}})
    (master, _, status), _ = collected(previous=first, checked_at="2026-12-12T00:30:00Z", start=date(2026, 12, 12),
                                       games=[meta, ocarina()], codes=codes,
                                       apps=Apps({("0400aaaabbbb0000", "HK"): METAPHOR}))
    assert master["games"]["igdb:1001"][S.FIELD]["NS2"]["product"]["matched_by"] == "app"
    assert status["nintendo_apps"]["asia"]["NS2"]["found"] == 1


def test_a_version_the_taiwan_eshop_sells_shows_its_taiwan_dollar_price_and_the_hong_kong_link():
    """The owner, 2026-12-22: 「1. 對 2. 看不到」 (Taiwan's product page does not open)."""
    taiwan = Prices({METAPHOR: price(regular=199100, final=199100)})
    (master, public, status), _ = collected(taiwan_prices=taiwan)
    games = {row["igdb_id"]: row for row in public["games"]}
    assert taiwan.calls == [sorted([METAPHOR, OCARINA])]
    assert games[1001]["platform_prices"]["NS2"] == {
        "currency": "TWD", "free": False, "final_cents": 199100, "status": "onsale", "source": "任天堂 eShop 台灣",
        "source_url": METAPHOR_URL, "checked_at": CHECKED}
    assert games[1001]["platform_urls"] == {"NS2": METAPHOR_URL}
    # Taiwan does not sell it: Hong Kong's price, as before.
    assert (games[1002]["platform_prices"]["NS2"]["currency"], games[1002]["platform_prices"]["NS2"]["final_cents"]) == ("HKD", 44900)
    summary = status["nintendo_official"]
    assert summary["platforms"]["NS2"]["price_count"] == 2 and summary["platforms"]["NS2"]["taiwan_price_count"] == 1
    assert summary["taiwan_price"] == {"status": "ok", "request_count": 1, "product_count": 2, "priced_count": 1}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # The next day's failed Taiwan read keeps the Taiwan price (its check is under a week old).
    (_, public, _), _ = collected(master, "2026-11-21T00:30:00Z", date(2026, 11, 21),
                                  taiwan_prices=Prices(status="unavailable"))
    kept = {row["igdb_id"]: row for row in public["games"]}[1001]["platform_prices"]["NS2"]
    assert (kept["currency"], kept["checked_at"]) == ("TWD", CHECKED)
    # Taiwan answers that it no longer sells it: Hong Kong's again.
    (_, public, _), _ = collected(master, "2026-11-21T00:30:00Z", date(2026, 11, 21), taiwan_prices=Prices({}))
    assert {row["igdb_id"]: row for row in public["games"]}[1001]["platform_prices"]["NS2"]["currency"] == "HKD"


def test_a_version_hong_kong_does_not_sell_shows_only_a_taiwan_price():
    state = nintendo_state(metaphor())
    assert S.platform_prices(state, CHECKED, {"NS2"}) == {}
    state["NS2"].update(taiwan_price={"currency": "TWD", **price(regular=199100, final=199100)}, taiwan_price_checked_at=CHECKED)
    assert S.platform_prices(state, CHECKED, {"NS2"})["NS2"]["currency"] == "TWD"
