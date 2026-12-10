from datetime import date

from nintendo_backend import nintendo_official as O
from nintendo_backend.nintendo_schedule import HK_URL, TW_URL
from nintendo_backend.nintendo_taiwan import LIST_URL
from nintendo_backend.nintendo_taiwan_search import SEARCH_URL


def schedule(title="暗喻幻想：ReFantazio（Metaphor: ReFantazio）", day="2026-11-12", platform="NS2",
             nsuid="70010000105918", **changes):
    return {"platform": platform, "title": title, "date": day, "publisher": "SEGA", "nsuid": nsuid,
            "formats": "下載版", **changes}


def listing(title="闇夜王國", day="2026-11-05", nsuid="70010000129453", **changes):
    return {"section": "on_sale", "title": title, "hardware": "Nintendo Switch", "date": day, "publisher": "DANGEN",
            "nsuid": nsuid, "chinese": True, **changes}


def game(name="Metaphor: ReFantazio", **changes):
    return {"id": 1, "name": name, **changes}


def test_paired_titles_match_either_part_and_give_their_chinese_part():
    keys = O.title_keys("慟哭幽光／CRYMELIGHT")
    assert {O.normalize("慟哭幽光"), O.normalize("CRYMELIGHT")} <= keys
    assert O.normalize("Metaphor: ReFantazio") in O.title_keys("暗喻幻想：ReFantazio（Metaphor: ReFantazio）")
    # A slash in an English title is not a pair.
    assert O.title_keys("Fate/Samurai Remnant") == {O.normalize("Fate/Samurai Remnant")}
    assert O.chinese_title("暗喻幻想：ReFantazio（Metaphor: ReFantazio）") == "暗喻幻想：ReFantazio"
    assert O.chinese_title("慟哭幽光／CRYMELIGHT") == "慟哭幽光"
    assert O.chinese_title("劍星™ 完全版") == "劍星 完全版"
    assert O.chinese_title("Warhammer 40,000: Boltgun 2") is None
    assert O.chinese_title("ドラゴンクエスト") is None and O.chinese_title(None) is None


def test_one_product_per_title_id_with_the_earliest_taiwan_day():
    rows = O.products({
        LIST_URL: O.list_entries([listing(), listing(title="Switch 2 only", hardware="Nintendo Switch 2")]),
        TW_URL: [schedule(), schedule(title="闇夜王國", day="2026-11-06", platform="NS", nsuid="70010000129453")],
        HK_URL: [schedule(day="2026-11-11"), schedule(title="闇夜王國", day="2026-11-05", platform="NS", nsuid="70010000129453")],
    })
    by_id = {row["nsuid"]: row for row in rows}
    assert set(by_id) == {"70010000105918", "70010000129453"}
    kingdom = by_id["70010000129453"]
    # The list's day is earlier than the schedule's; Hong Kong's day is not a Taiwan day.
    assert kingdom["taiwan"] == {"source_url": LIST_URL, "title": "闇夜王國", "date": "2026-11-05", "chinese": True,
                                 "section": "on_sale"}
    metaphor = by_id["70010000105918"]
    assert metaphor["taiwan"]["source_url"] == TW_URL and metaphor["taiwan"]["date"] == "2026-11-12"
    assert metaphor["days"] == ["2026-11-11", "2026-11-12"] and metaphor["hk_title"] == metaphor["tw_title"]
    # Only Hong Kong's page: a product without a Taiwan day.
    [hong_kong] = O.products({HK_URL: [schedule()]})
    assert hong_kong["taiwan"] is None and hong_kong["tw_title"] is None and hong_kong["hk_title"]


def test_a_title_only_list_entry_joins_the_one_product_with_its_title():
    rows = O.products({LIST_URL: O.list_entries([listing(nsuid=None)]),
                       TW_URL: [schedule(title="闇夜王國", platform="NS", nsuid="70010000129453")]})
    assert len(rows) == 1 and rows[0]["taiwan"]["source_url"] == LIST_URL
    alone = O.products({LIST_URL: O.list_entries([listing(nsuid=None)])})
    assert len(alone) == 1 and alone[0]["nsuid"] is None


def test_match_needs_one_product_one_game_the_platform_and_a_nearby_day():
    rows = O.products({TW_URL: [schedule(), schedule(title="闇夜王國", platform="NS", nsuid="70010000129453")]})
    games = {"igdb:1": (game(), {}, {"NS2": date(2026, 11, 12), "PS5": date(2026, 11, 12)})}
    found = O.match(rows, games)["igdb:1"]
    assert set(found) == {"NS2"} and found["NS2"]["nsuid"] == "70010000105918"
    # A Chinese name from IGDB matches the Chinese title.
    chinese = {"igdb:2": ({"id": 2, "name": "Kingdom of Night"}, {"name_zh_tw": "闇夜王國"}, {"NS": None})}
    assert O.match(rows, chinese)["igdb:2"]["NS"]["nsuid"] == "70010000129453"
    # Another hardware, a far day, a twin claim or two products with the title match nothing.
    assert O.match(rows, {"igdb:1": (game(), {}, {"NS": date(2026, 11, 12)})}) == {}
    assert O.match(rows, {"igdb:1": (game(), {}, {"NS2": date(2027, 2, 1)})}) == {}
    twins = {**games, "igdb:3": (game(), {}, {"NS2": None})}
    assert O.match(rows, twins) == {}
    doubled = O.products({TW_URL: [schedule(), schedule(nsuid="70010000105919")]})
    assert O.match(doubled, games) == {}
    # An undated product still matches by title.
    undated = O.products({TW_URL: [schedule(day=None)]})
    assert O.match(undated, games)["igdb:1"]["NS2"]["taiwan"] is None


def searched(title="暗喻幻想：ReFantazio（Metaphor: ReFantazio）", day="2026-11-12", platform="NS2",
             nsuid="70010000105918", languages=("en", "ja", "zh-Hans", "zh-Hant"), **changes):
    return {"platform": platform, "title": title, "date": day, "nsuid": nsuid, "publisher": "SEGA",
            "section": "search", "chinese": False, "languages": list(languages) if languages else None, **changes}


def test_the_site_search_joins_the_product_and_gives_its_languages():
    [joined] = O.products({TW_URL: [schedule()], SEARCH_URL: [searched(title="Metaphor: ReFantazio")]})
    # The same day: the schedule comes first, its title too; the search gives the languages.
    assert joined["taiwan"]["source_url"] == TW_URL and joined["tw_title"] == schedule()["title"]
    assert joined["languages"] == {"title": "Metaphor: ReFantazio", "supported_languages": ["en", "ja", "zh-Hans", "zh-Hant"]}
    assert joined["sources"] == sorted([TW_URL, SEARCH_URL])
    # A game only the search lists: its day and title come from it.
    [alone] = O.products({SEARCH_URL: [searched(title="像素英雄大混戰 Plus", day="2026-11-30", platform="NS",
                                                nsuid="70010000107173")]})
    assert alone["taiwan"] == {"source_url": SEARCH_URL, "title": "像素英雄大混戰 Plus", "date": "2026-11-30",
                               "chinese": False, "section": "search"}
    assert alone["tw_title"] == "像素英雄大混戰 Plus"
    # Without a list (a name it does not know) the product has no languages.
    [unlisted] = O.products({SEARCH_URL: [searched(languages=None)]})
    assert unlisted["languages"] is None


def test_an_older_product_with_the_same_title_does_not_hide_the_games_own():
    rows = O.products({SEARCH_URL: [searched(title="Tetris", nsuid="70010000000001", day="2019-05-01"),
                                    searched(title="Tetris", nsuid="70010000000002", day="2026-11-20")]})
    games = {"igdb:1": (game("Tetris"), {}, {"NS2": date(2026, 11, 20)})}
    assert O.match(rows, games)["igdb:1"]["NS2"]["nsuid"] == "70010000000002"
    # Without a day to go by, two products with the title are still one too many.
    assert O.match(rows, {"igdb:1": (game("Tetris"), {}, {"NS2": None})}) == {}


def test_a_japanese_form_of_a_character_matches_taiwans_form():
    rows = O.products({SEARCH_URL: [searched(title="進擊的巨人３", day="2026-12-10", nsuid="70010000136975")]})
    found = O.match(rows, {"igdb:1": ({"id": 1, "name": "Attack on Titan 3"}, {"name_zh_tw": "進撃的巨人３"},
                                      {"NS2": date(2026, 12, 10)})})
    assert found["igdb:1"]["NS2"]["nsuid"] == "70010000136975"
    # Characters both scripts use with other meanings stay as they are.
    assert O.normalize("台灣") != O.normalize("臺灣")


def test_a_software_code_finds_the_product_whatever_its_title_and_day():
    rows = O.products({SEARCH_URL: [searched(title="Hela：魔鼠無敵", day="2026-12-01", nsuid="70010000141000",
                                             code="AA2RA"),
                                    searched(title="Hela", day="2019-05-01", nsuid="70010000000001", code="ZZ9ZA")]})
    assert {row["nsuid"]: row["codes"] for row in rows} == {"70010000141000": ["AA2RA"], "70010000000001": ["ZZ9ZA"]}
    hela = {"igdb:1": (game("Hela: of Mice & Magic"), {"name_zh_tw": "Hela：鼠鼠奇旅"}, {"NS2": date(2027, 3, 1)})}
    # No title matches, and IGDB's day is 90 days off: the code still says which product it is.
    assert O.match(rows, hela) == {}
    assert O.match(rows, hela, {"igdb:1": {"AA2RA"}})["igdb:1"]["NS2"]["nsuid"] == "70010000141000"
    # The same software, another region's version: the first four characters.
    assert O.match(rows, hela, {"igdb:1": {"AA2RB"}})["igdb:1"]["NS2"]["nsuid"] == "70010000141000"
    # A code Nintendo Taiwan does not have: the names, as before (the old "Hela" is too far off).
    named = {"igdb:1": (game("Hela"), {}, {"NS2": date(2026, 12, 1)})}
    assert O.match(rows, named, {"igdb:1": {"QQ1QA"}}) == {}
    # Codes are matched on either hardware: a Switch 2 Edition keeps the Switch game's code.
    edition = O.products({SEARCH_URL: [searched(title="異度神劍3 Nintendo Switch 2 Edition", nsuid="70010000122705",
                                                code="AZ3HA"),
                                       searched(title="異度神劍3", platform="NS", day="2022-07-29",
                                                nsuid="70010000053400", code="AZ3HA")]})
    xenoblade = {"igdb:2": (game("Xenoblade Chronicles 3"), {}, {"NS2": date(2026, 12, 3)})}
    assert O.match(edition, xenoblade, {"igdb:2": {"AZ3HA"}})["igdb:2"]["NS2"]["nsuid"] == "70010000122705"


def test_among_products_of_one_code_the_game_is_the_one_with_its_name_or_the_shortest_title():
    rows = O.products({SEARCH_URL: [
        searched(title="《雙人成行》── 好友通行證 (It Takes Two - Friend's Pass)", nsuid="70010000136132", code="AB5CA"),
        searched(title="雙人成行 (It Takes Two)", nsuid="70010000121109", code="AB5CA"),
        searched(title="Never Grave: The Witch and The Curse Deluxe Edition", nsuid="70010000120064", code="BMZLA"),
        searched(title="Never Grave: The Witch and The Curse", nsuid="70010000091318", code="BMZLA"),
        searched(title="Pokémon FireRed Version（日文版）", nsuid="70010000113123", code="BPUJA"),
        searched(title="Pokémon FireRed Version（英文版）", nsuid="70010000118616", code="BPUJB")]})
    games = {"igdb:1": (game("It Takes Two"), {}, {"NS2": None}),
             "igdb:2": (game("ネバーグレイブ"), {}, {"NS2": None}),
             "igdb:3": (game("Pokémon FireRed Version"), {}, {"NS2": None})}
    codes = {"igdb:1": {"AB5CA"}, "igdb:2": {"BMZLA"}, "igdb:3": {"BPUJE"}}
    found = O.match(rows, games, codes)
    assert found["igdb:1"]["NS2"]["nsuid"] == "70010000121109"  # The one with the game's name.
    assert found["igdb:2"]["NS2"]["nsuid"] == "70010000091318"  # The shortest title.
    # Two versions with the game's name and the same length: left open, and the names do not decide either.
    assert "igdb:3" not in found


def test_a_product_claimed_by_code_goes_to_that_game():
    rows = O.products({SEARCH_URL: [searched(title="Tetris", nsuid="70010000000002", day="2026-11-20", code="AB1CA")]})
    old = {"igdb:1": (game("Tetris"), {}, {"NS2": date(2026, 11, 20)})}
    new = {"igdb:2": (game("Tetris Forever"), {}, {"NS2": date(2026, 11, 20)})}
    # By name only the old game claims it; the new game's code says it is the new game's.
    assert O.match(rows, old)["igdb:1"]["NS2"]["nsuid"] == "70010000000002"
    found = O.match(rows, {**old, **new}, {"igdb:2": {"AB1CA"}})
    assert set(found) == {"igdb:2"}
    # Two games with the code: the one with the product's name; neither or both, nobody.
    assert set(O.match(rows, {**old, **new}, {"igdb:1": {"AB1CA"}, "igdb:2": {"AB1CA"}})) == {"igdb:1"}
    twins = {**new, "igdb:3": (game("Tetris 99"), {}, {"NS2": None})}
    assert O.match(rows, twins, {"igdb:2": {"AB1CA"}, "igdb:3": {"AB1CA"}}) == {}


def test_a_program_id_finds_the_product_before_a_code_or_a_name():
    # 2026-12-10, ticket 任天堂港日eShop程式ID對應: 掘地求財：土給得 (NS2) leads to 70010000131073,
    # the Nintendo Taiwan product its names and codes missed.
    rows = O.products({SEARCH_URL: [searched(title="掘地求財：土給得", day="2026-12-04", nsuid="70010000131073", code="AB7QA"),
                                    searched(title="Dig Dig", day="2026-12-04", nsuid="70010000000003", code="ZZ1ZA")]})
    dig = {"igdb:1": (game("Dig Dig"), {}, {"NS2": date(2026, 12, 4)})}
    assert O.match(rows, dig)["igdb:1"]["NS2"]["nsuid"] == "70010000000003"  # By name.
    found = O.match(rows, dig, {"igdb:1": {"ZZ1ZA"}}, apps={"igdb:1": {"NS2": "70010000131073"}})
    assert found["igdb:1"]["NS2"]["nsuid"] == "70010000131073" and found["igdb:1"]["NS2"]["matched_by"] == "app"
    # A version its program ID found is matched by nothing else, even with no row for that product today.
    assert O.match(rows, dig, {"igdb:1": {"ZZ1ZA"}}, apps={"igdb:1": {"NS2": "70010000999999"}}) == {}
    # A product claimed by program ID goes to that game, before another's code or name.
    other = {"igdb:2": (game("掘地求財：土給得"), {}, {"NS2": date(2026, 12, 4)})}
    both = O.match(rows, {**dig, **other}, {"igdb:2": {"AB7QA"}}, apps={"igdb:1": {"NS2": "70010000131073"}})
    assert both["igdb:1"]["NS2"]["nsuid"] == "70010000131073" and "igdb:2" not in both
    # Another hardware's product is not the version's.
    switch = {"igdb:1": (game("Dig Dig"), {}, {"NS": date(2026, 12, 4)})}
    assert O.match(rows, switch, apps={"igdb:1": {"NS": "70010000131073"}}) == {}


def test_a_program_ids_product_replaces_a_binding_by_code_or_name_and_stays_so():
    rows = O.products({SEARCH_URL: [searched(title="鎖鏈獸 (CHAINED BEASTS)", nsuid="70010000115468", code="BCH3A"),
                                    searched(title="Chained Beasts", nsuid="70010000000004", code="ZZ2ZA")]})
    by_app = {**next(row for row in rows if row["nsuid"] == "70010000115468"), "matched_by": "app"}
    by_code = {**next(row for row in rows if row["nsuid"] == "70010000000004"), "matched_by": "code"}
    bound_code = {"nsuid": "70010000000004", "matched_by": "code"}
    # Today's program ID match corrects a binding by code.
    assert O.follow(rows, {"igdb:1": {"NS2": by_app}}, {"igdb:1": {"NS2": bound_code}})["igdb:1"]["NS2"] == by_app
    # A binding by program ID is followed over today's code match, and keeps its basis.
    bound_app = {"nsuid": "70010000115468", "matched_by": "app"}
    followed = O.follow(rows, {"igdb:1": {"NS2": by_code}}, {"igdb:1": {"NS2": bound_app}})["igdb:1"]["NS2"]
    assert followed["nsuid"] == "70010000115468" and followed["matched_by"] == "app"
    same = {**by_app, "matched_by": "name"}
    assert O.follow(rows, {"igdb:1": {"NS2": same}}, {"igdb:1": {"NS2": bound_app}})["igdb:1"]["NS2"]["matched_by"] == "app"
    # A product another game claims today by program ID is not followed.
    assert O.follow(rows, {"igdb:2": {"NS2": by_app}}, {"igdb:1": {"NS2": {"nsuid": "70010000115468"}}}) == {
        "igdb:2": {"NS2": by_app}}


def product(**changes):
    return {"nsuid": "70010000105918", "titles": ["暗喻幻想：ReFantazio（Metaphor: ReFantazio）"],
            "tw_title": "暗喻幻想：ReFantazio（Metaphor: ReFantazio）", "hk_title": None,
            "matched_at": "2026-11-20T00:30:00Z", **changes}


def test_an_official_chinese_name_fills_only_a_game_without_its_own():
    english = {"display_name": "Metaphor: ReFantazio", "name_en": "Metaphor: ReFantazio", "name_zh_tw": None,
               "name_source": "IGDB name", "name_url": None, "name_evidence": None}
    named = O.official_name(game(), [("NS2", product())], english)
    assert (named["display_name"], named["name_source"], named["name_url"]) == (
        "暗喻幻想：ReFantazio", "任天堂台灣官網", "https://ec.nintendo.com/HK/zh/titles/70010000105918")
    assert named["name_evidence"]["provider"] == "nintendo_official" and named["name_evidence"]["converted"] is False
    hong_kong = O.official_name(game(), [("NS2", product(tw_title=None, hk_title=product()["titles"][0]))], english)
    assert hong_kong["name_source"] == "任天堂香港官網"
    # The game's own Traditional name stays; a converted Simplified one is replaced.
    own = {**english, "name_zh_tw": "暗喻幻想", "name_evidence": {"converted": False}}
    assert O.official_name(game(), [("NS2", product())], own) is None
    converted = {**english, "name_zh_tw": "暗喻幻想", "name_evidence": {"converted": True}}
    assert O.official_name(game(), [("NS2", product())], converted)["name_zh_tw"] == "暗喻幻想：ReFantazio"
    # An English-only or Simplified title is no Chinese name.
    assert O.official_name(game(), [("NS2", product(titles=["Metaphor"], tw_title="Metaphor"))], english) is None
    assert O.official_name(game(), [("NS2", product(titles=["暗喻幻想：隐喻"], tw_title="暗喻幻想：隐喻"))], english) is None


def test_the_matched_products_give_their_hong_kong_eshop_pages():
    rows = O.description_candidates(game(), [("NS2", product()), ("NS", product(nsuid="70010000129453"))])
    assert [row["url"] for row in rows] == ["https://ec.nintendo.com/HK/zh/titles/70010000105918",
                                            "https://ec.nintendo.com/HK/zh/titles/70010000129453"]
    assert rows[0]["platform"] == "NS2" and rows[0]["titles"] == [
        "Metaphor: ReFantazio", "暗喻幻想：ReFantazio（Metaphor: ReFantazio）", "暗喻幻想：ReFantazio"]
