from datetime import date

import pytest

from nintendo_backend import nintendo_japan as J
from nintendo_backend.catalog import build_documents, normalize_game

TODAY = date(2026, 12, 5)
CHECKED = "2026-12-05T00:30:00Z"
NSUID, NSUID_2 = "70010000101687", "70010000101770"


def item(title="ほの暮しの庭", hard="1_HAC", sform="HAC_DOWNLOADABLE", sctg="dl_soft", day="2026.7.30",
         dsdate="2026-07-30 00:00:00", nsuid=NSUID, **changes):
    row = {"title": title, "hard": hard, "sform": sform, "sctg": sctg, "sdate": day, "dsdate": dsdate,
           "nsuid": nsuid, "id": nsuid, "ssitu": "onsale"}
    row.update(changes)
    return row


def reply(*items, status=0):
    return {"query": {"q": "x"}, "status": status, "result": {"total": len(items), "items": list(items)}}


def game(**changes):
    row = {"id": 358537, "name": "Village in the Shade", "hypes": 40, "category": 0, "summary": "A farming life.",
           "platforms": [{"id": 130}, {"id": 508}],
           "alternative_names": [{"name": "Honogurashi no Niwa", "comment": "Japanese title - romanization"}],
           "game_localizations": [{"name": "ほの暮しの庭", "region": {"identifier": "ja-JP"}},
                                  {"name": "고요한 시골 정원 이야기", "region": {"identifier": "ko-KR"}}],
           "release_dates": [{"id": 1, "platform": {"id": 130}, "category": 0, "y": 2026, "m": 12, "d": 27, "region": 8},
                             {"id": 2, "platform": {"id": 508}, "category": 0, "y": 2026, "m": 12, "d": 27, "region": 8}]}
    row.update(changes)
    return row


def products(*items):
    return J.parse_results(reply(*items))


def test_only_full_games_on_switch_hardware_with_an_exact_day_are_products():
    assert J.parse_item(item()) == {"platform": "NS", "title": "ほの暮しの庭", "date": "2026-07-30", "nsuid": NSUID,
                                    "code": None, "lang": [], "players": None, "download": True, "ended": False}
    assert J.parse_item(item(ssitu="sales_termination"))["ended"] is True
    # The eShop sells a download (or a package and its download); a package alone is not on it.
    assert [J.parse_item(item(sform=sform))["download"] for sform in ("HAC_DL", "HAC_DOWNLOADABLE", "HAC_CARD")] == [
        True, True, False]
    assert J.parse_item(item(icode="bvg3a"))["code"] == "BVG3A"
    for code in ("BVG3", "BVG3AA", "BV-3A", 12345):
        assert J.parse_item(item(icode=code))["code"] is None
    for sform, platform in (("HAC_DL", "NS"), ("HAC_CARD", "NS"), ("BEE_DL", "NS2"), ("BEE_DOWNLOADABLE", "NS2"),
                            ("BEE_CARD", "NS2")):
        assert J.parse_item(item(sform=sform, hard="1_HAC" if platform == "NS" else "05_BEE"))["platform"] == platform
    # Announced but not on the eShop yet: Nintendo Japan's day without a product page.
    assert J.parse_item(item(sctg=None, nsuid=None, id="4817"))["nsuid"] is None
    for changes in ({"sctg": "aoc", "sform": "DLC"}, {"sctg": "bundle", "sform": "DL_DLC"}, {"hard": "2_CTR"},
                    {"sform": "CTRWARE"}, {"day": "2027年春", "dsdate": "2027-12-31 00:00:00"},
                    {"dsdate": "2026-07-31 00:00:00"}, {"dsdate": None}, {"day": "2026.2.30", "dsdate": "2026-02-30 00:00:00"},
                    {"title": ""}, {"title": "a\nb"}, {"title": None}):
        assert J.parse_item(item(**changes)) is None, changes
    # A DLC-like or foreign ID is no eShop page.
    assert J.parse_item(item(nsuid="70050000075707"))["nsuid"] is None


def test_an_off_reply_is_none_and_an_empty_one_is_empty():
    assert products(item(), item(sctg="aoc", sform="DLC")) == [J.parse_item(item())]
    assert J.parse_results({"status": 0, "result": {"total": 0, "items": None}}) == []
    for document in (None, [], {"status": 1, "result": {"items": []}}, {"status": 0}, {"status": 0, "result": {"items": {}}},
                     {"status": 0, "result": {"total": 3, "items": None}}):
        assert J.parse_results(document) is None


def test_the_japanese_title_is_searched_before_the_igdb_name():
    assert J.queries(game()) == ["ほの暮しの庭", "Village in the Shade"]
    kana_alias = game(game_localizations=[], alternative_names=[{"name": "ほのぐらしのにわ"}])
    assert J.queries(kana_alias) == ["ほのぐらしのにわ", "Village in the Shade"]
    assert J.queries(game(game_localizations=[], alternative_names=[])) == ["Village in the Shade"]


def test_a_version_matches_only_its_exact_title_on_its_hardware():
    raw = game()
    found = J.match(raw, {}, products(item(), item(hard="05_BEE", sform="BEE_DOWNLOADABLE", nsuid=NSUID_2)),
                    {"NS": date(2026, 12, 27), "NS2": date(2026, 12, 27)}, TODAY)
    assert found == {"NS": {"title": "ほの暮しの庭", "date": "2026-07-30", "nsuid": NSUID, "lang": [], "players": None},
                     "NS2": {"title": "ほの暮しの庭", "date": "2026-07-30", "nsuid": NSUID_2, "lang": [], "players": None}}
    # Only the versions looked for, and never another title.
    assert set(J.match(raw, {}, products(item()), {"NS2": None}, TODAY)) == set()
    assert J.match(raw, {}, products(item(title="ほの暮しの庭 デジタルデラックスエディション")), {"NS": None}, TODAY) == {}
    # "Japanese (English)" titles match either part; a Switch 2 Edition suffix only on Switch 2.
    sponge = game(name="SpongeBob SquarePants: Titans of the Tide", game_localizations=[], alternative_names=[])
    title = "スポンジ・ボブ：海の荒神たち (SpongeBob SquarePants: Titans of the Tide)"
    assert J.match(sponge, {}, products(item(title=title)), {"NS": None}, TODAY)["NS"]["title"] == title
    rock = game(name="Deep Rock Galactic: Survivor", game_localizations=[], alternative_names=[])
    edition = "Deep Rock Galactic: Survivor - Nintendo Switch 2 Edition"
    assert set(J.match(rock, {}, products(item(title=edition, hard="05_BEE", sform="BEE_DL")), {"NS2": None}, TODAY)) == {"NS2"}
    assert J.match(rock, {}, products(item(title=edition)), {"NS": None}, TODAY) == {}


def test_a_version_with_several_days_needs_igdb_to_choose_and_old_products_never_count():
    raw = game()
    old_and_new = products(item(day="2026.7.30"), item(day="2025.7.1", dsdate="2025-07-01 00:00:00", nsuid="70010000000001"))
    # The product from more than a year before the check never counts.
    assert J.match(raw, {}, old_and_new, {"NS": None}, TODAY)["NS"]["date"] == "2026-07-30"
    two = products(item(day="2026.7.30"), item(day="2027.12.1", dsdate="2027-12-01 00:00:00", nsuid="70010000000002"))
    assert J.match(raw, {}, two, {"NS": None}, TODAY) == {}
    assert J.match(raw, {}, two, {"NS": date(2026, 6, 1)}, TODAY)["NS"]["date"] == "2026-07-30"
    assert J.match(raw, {}, two, {"NS": date(2027, 3, 1)}, TODAY) == {}  # Both near IGDB's day.
    # One day on two listings (a package and a download) is one day: the eShop product wins.
    pair = products(item(nsuid=None, sctg=None), item())
    assert J.match(raw, {}, pair, {"NS": None}, TODAY)["NS"]["nsuid"] == NSUID


def test_a_software_code_finds_the_version_before_names():
    hela = game(name="Hela: of Mice & Magic", game_localizations=[], alternative_names=[])
    found = products(item(title="Hela：ちいさなねずみと魔法の森", hard="05_BEE", sform="BEE_DOWNLOADABLE", day="2026.12.1",
                          dsdate="2026-12-01 00:00:00", icode="AA2RB"))
    assert J.match(hela, {}, found, {"NS2": date(2026, 12, 1)}, TODAY) == {}
    # The US code is AA2RA: the same software (its first four characters), Japan's version.
    assert J.match(hela, {}, found, {"NS2": date(2026, 12, 1)}, TODAY, {"AA2RA"}) == {
        "NS2": {"title": "Hela：ちいさなねずみと魔法の森", "date": "2026-12-01", "nsuid": NSUID, "code": "AA2RB", "lang": [],
                "players": None}}
    # An exact code comes before the same software's other version.
    two = products(item(title="Version B", icode="AA2RB", nsuid=NSUID_2),
                   item(title="Version A", icode="AA2RA", day="2026.8.6", dsdate="2026-08-06 00:00:00"))
    assert J.match(hela, {}, two, {"NS": None}, TODAY, {"AA2RA"})["NS"]["title"] == "Version A"
    # Among one code's products of the day, the game's name, else the shortest title (not its Deluxe Edition).
    deluxe = products(item(title="ほの暮しの庭 デジタルデラックスエディション", icode="BVG3A", nsuid=NSUID_2),
                      item(title="ほの暮しの庭 Plus", icode="BVG3A"))
    assert J.match(game(), {}, deluxe, {"NS": None}, TODAY, {"BVG3A"})["NS"]["title"] == "ほの暮しの庭 Plus"
    named = products(item(title="ほの暮しの庭 デラックス", icode="BVG3A", nsuid=NSUID_2), item(icode="BVG3A"))
    assert J.match(game(), {}, named, {"NS": None}, TODAY, {"BVG3A"})["NS"]["title"] == "ほの暮しの庭"
    # A code that finds products of several days IGDB cannot choose between gives way to the names.
    days = products(item(title="Other", icode="BVG3A", nsuid=NSUID_2, day="2026.9.1", dsdate="2026-09-01 00:00:00"),
                    item(title="Other 2", icode="BVG3A", nsuid="70010000000003"), item(title="ほの暮しの庭", nsuid=None, sctg=None))
    assert J.match(game(), {}, days, {"NS": None}, TODAY, {"BVG3A"})["NS"] == {
        "title": "ほの暮しの庭", "date": "2026-07-30", "nsuid": None, "lang": [], "players": None}


class Client:
    """Nintendo Japan's search: replies by name, codes by software (its first four characters)."""
    def __init__(self, replies, codes=None):
        self.replies, self.codes, self.names, self.request_count = replies, codes or {}, [], 0

    def search(self, name):
        self.names.append(name)
        self.request_count += 1
        answer = self.replies.get(name, [])
        return answer if isinstance(answer, dict) else {"status": "ok", "products": products(*answer)}

    def search_code(self, software):
        self.names.append("code:" + software)
        self.request_count += 1
        answer = self.codes.get(software, [])
        return answer if isinstance(answer, dict) else {"status": "ok", "products": products(*answer)}

    def search_nsuid(self, nsuid):
        self.names.append("nsuid:" + nsuid)
        self.request_count += 1
        answer = self.replies.get("nsuid:" + nsuid, [])
        return answer if isinstance(answer, dict) else {"status": "ok", "products": products(*answer)}


def test_the_title_id_a_program_id_found_picks_the_product_with_no_name_to_agree():
    # 2026-12-10, ticket 任天堂港日eShop程式ID對應: Hello, Luigi! (NS) leads to 70010000133319 on
    # the Japan eShop, a product its names did not find.
    luigi = game(name="Hello, Luigi!", game_localizations=[], alternative_names=[])
    own = item(title="ハロー、ルイージ！", day="2026.12.10", dsdate="2026-12-10 00:00:00", nsuid="70010000133319",
               icode="AL7GA")
    days = {"NS": date(2026, 12, 10), "NS2": None}
    found = Client({"nsuid:70010000133319": [own, item(title="ハロー、ルイージ！ 体験版", nsuid="70010000133320")],
                    "Hello, Luigi!": []})
    read = J.lookup(found, luigi, {}, days, TODAY, nsuids={"NS": "70010000133319"})
    assert read == {"status": "ok", "by_code": [], "by_app": ["NS"], "found": {"NS": {
        "title": "ハロー、ルイージ！", "date": "2026-12-10", "nsuid": "70010000133319", "code": "AL7GA", "lang": [],
        "players": None}}}
    # Names are searched for the other version only.
    assert found.names == ["nsuid:70010000133319", "Hello, Luigi!"]
    only = Client({"nsuid:70010000133319": [own]})
    assert J.lookup(only, luigi, {}, {"NS": date(2026, 12, 10)}, TODAY, nsuids={"NS": "70010000133319"})["by_app"] == ["NS"]
    assert only.names == ["nsuid:70010000133319"]
    # A title ID whose product ended its sale, or is not that hardware's full game, gives nothing,
    # and no name stands in for it.
    for items in ([{**own, "ssitu": "sales_termination"}], [{**own, "hard": "05_BEE", "sform": "BEE_DL"}], []):
        none = Client({"nsuid:70010000133319": items, "Hello, Luigi!": [own]})
        assert J.lookup(none, luigi, {}, {"NS": date(2026, 12, 10)}, TODAY, nsuids={"NS": "70010000133319"}) == {
            "status": "ok", "found": {}, "by_code": [], "by_app": []}
        assert none.names == ["nsuid:70010000133319"]
    # A search that does not answer stops the lookup.
    down = Client({"nsuid:70010000133319": {"status": "rate_limited", "products": None}})
    assert J.lookup(down, luigi, {}, days, TODAY, nsuids={"NS": "70010000133319"})["status"] == "rate_limited"
    assert down.names == ["nsuid:70010000133319"]


def test_a_lookup_stops_once_every_version_has_its_day():
    raw, days = game(), {"NS": date(2026, 12, 27), "NS2": date(2026, 12, 27)}
    both = Client({"ほの暮しの庭": [item(), item(hard="05_BEE", sform="BEE_DL", nsuid=NSUID_2)]})
    assert set(J.lookup(both, raw, {}, days, TODAY)["found"]) == {"NS", "NS2"} and both.names == ["ほの暮しの庭"]
    # The English name is searched for the versions still missing.
    english = Client({"ほの暮しの庭": [item()], "Village in the Shade": [item(title="Village in the Shade", hard="05_BEE",
                                                                            sform="BEE_DL", nsuid=NSUID_2)]})
    read = J.lookup(english, raw, {}, days, TODAY)
    assert read["status"] == "ok" and set(read["found"]) == {"NS", "NS2"}
    assert english.names == ["ほの暮しの庭", "Village in the Shade"]
    # A search that stops early says why, with what it found.
    stopped = Client({"ほの暮しの庭": [item()], "Village in the Shade": {"status": "budget_exhausted", "products": None}})
    assert J.lookup(stopped, raw, {}, days, TODAY) == {"status": "budget_exhausted", "by_code": [], "by_app": [], "found": {
        "NS": {"title": "ほの暮しの庭", "date": "2026-07-30", "nsuid": NSUID, "lang": [], "players": None}}}


def test_a_package_alone_with_another_day_gives_way_to_the_eshops_download():
    # Armatus (2026-12-09): one product, its download on 2027-01-08 and its package alone on 2027-01-07.
    armatus = game(name="Armatus", game_localizations=[], alternative_names=[])
    days = {"NS2": date(2027, 1, 7)}
    listings = products(item(title="Armatus", hard="05_BEE", sform="BEE_DL", day="2027.1.8", dsdate="2027-01-08 00:00:00",
                             icode="ABLVA"),
                        item(title="Armatus", hard="05_BEE", sform="BEE_CARD", day="2027.1.7", dsdate="2027-01-07 00:00:00",
                             icode="ABLVA", ssitu="not_found"))
    for codes in ((), {"ABLVA"}):  # By name and by code.
        assert J.match(armatus, {}, listings, days, TODAY, codes)["NS2"] == {
            "title": "Armatus", "date": "2027-01-08", "nsuid": NSUID, "code": "ABLVA", "lang": [], "players": None}
    # Two downloads of different days still need IGDB to choose.
    two = products(item(title="Armatus", hard="05_BEE", sform="BEE_DL", day="2027.1.8", dsdate="2027-01-08 00:00:00"),
                   item(title="Armatus", hard="05_BEE", sform="BEE_DOWNLOADABLE", day="2027.1.7",
                        dsdate="2027-01-07 00:00:00", nsuid=NSUID_2))
    assert J.match(armatus, {}, two, days, TODAY) == {}


P4 = game(name="Persona 4 Revival", game_localizations=[], alternative_names=[])
REVIVAL = item(title="ペルソナ４ リバイバル", hard="05_BEE", sform="BEE_DOWNLOADABLE", day="2027.5.20",
               dsdate="2027-05-20 00:00:00", icode="ACRDA", nsuid=NSUID_2)


def test_a_version_its_names_miss_is_found_by_its_own_software_code():
    # Persona 4 Revival (2026-12-09): IGDB has no Japanese title and Japan's search has no English one.
    # Nintendo Taiwan's product is ACRDA, Japan's too; a code is searched as its software (ACRD*).
    client = Client({}, codes={"ACRD": [REVIVAL]})
    read = J.lookup(client, P4, {}, {"NS2": date(2027, 5, 20)}, TODAY, version_codes={"NS2": {"ACRDA"}})
    assert read == {"status": "ok", "by_code": ["NS2"], "by_app": [], "found": {"NS2": {
        "title": "ペルソナ４ リバイバル", "date": "2027-05-20", "nsuid": NSUID_2, "code": "ACRDA", "lang": [], "players": None}}}
    assert client.names == ["Persona 4 Revival", "code:ACRD"]
    # The same software in another region's code (Taiwan's ACPEB, Japan's ACPEA).
    assert J.lookup(Client({}, codes={"ACRD": [REVIVAL]}), P4, {}, {"NS2": None}, TODAY,
                    version_codes={"NS2": {"ACRDB"}})["found"]["NS2"]["code"] == "ACRDA"
    # Without codes of its own, a version is not searched by code.
    plain = Client({}, codes={"ACRD": [REVIVAL]})
    assert J.lookup(plain, P4, {}, {"NS2": None}, TODAY, {"ACRDA"}) == {"status": "ok", "found": {}, "by_code": [], "by_app": []}
    assert plain.names == ["Persona 4 Revival"]


def test_a_code_never_finds_a_similar_name_another_software_or_another_hardware():
    # Another game of the series by name, and by code products of another software or on Switch.
    golden = item(title="ペルソナ４ ザ・ゴールデン", hard="05_BEE", sform="BEE_DL", day="2026.11.12",
                  dsdate="2026-11-12 00:00:00", icode="A4TQA")
    on_switch = {**REVIVAL, "hard": "1_HAC", "sform": "HAC_DL"}
    client = Client({"Persona 4 Revival": [golden]}, codes={"ACRD": [golden, on_switch]})
    assert J.lookup(client, P4, {}, {"NS2": None}, TODAY, version_codes={"NS2": {"ACRDA"}})["found"] == {}
    # Melty Blood: Twi-Lumina is not MELTY BLOOD: TYPE LUMINA.
    melty = game(name="Melty Blood: Twi-Lumina", game_localizations=[], alternative_names=[])
    lumina = products(item(title="MELTY BLOOD: TYPE LUMINA", day="2026.9.30", dsdate="2026-09-30 00:00:00", icode="AYUVA"))
    assert J.match(melty, {}, lumina, {"NS": None}, TODAY) == {}
    # A code finds only its own version: Switch 2's AB3SA is not looked for for the Switch version.
    gx = game(name="Yu-Gi-Oh! Tag Force GX", game_localizations=[], alternative_names=[])
    ns2 = item(title="遊戯王 TAG FORCE GX", hard="05_BEE", sform="BEE_DOWNLOADABLE", day="2027.2.16",
               dsdate="2027-02-16 00:00:00", icode="AB3SA", nsuid=NSUID_2)
    only = Client({}, codes={"AB3S": [ns2]})
    assert J.lookup(only, gx, {}, {"NS": None}, TODAY, version_codes={"NS": {"AB3SA"}})["found"] == {}
    # A launcher no longer sold on its own, the game inside it sold as bundles: not the game's product
    # (Call of Duty: Modern Warfare 4's code AA8KA is 「Call of Duty®」, free, sales_termination).
    mw4 = game(name="Call of Duty: Modern Warfare 4", game_localizations=[], alternative_names=[])
    launcher = item(title="Call of Duty®", hard="05_BEE", sform="BEE_DL", day="2026.10.17", dsdate="2026-10-17 00:00:00",
                    icode="AA8KA", ssitu="sales_termination")
    cod = Client({}, codes={"AA8K": [launcher]})
    assert J.lookup(cod, mw4, {}, {"NS2": None}, TODAY, version_codes={"NS2": {"AA8KA"}})["found"] == {}
    assert J.lookup(Client({}, codes={"AA8K": [{**launcher, "ssitu": "onsale"}]}), mw4, {}, {"NS2": None}, TODAY,
                    version_codes={"NS2": {"AA8KA"}})["found"]["NS2"]["nsuid"] == NSUID


def test_one_version_found_by_name_and_the_other_by_its_own_code():
    # Yu-Gi-Oh! Tag Force GX (2026-12-09): the Switch 2 version is AB3SA (its US eShop page's), the
    # Switch version BUZXA (Nintendo Taiwan's); the names find neither, the US code finds Switch 2.
    gx = game(name="Yu-Gi-Oh! Tag Force GX", game_localizations=[], alternative_names=[])
    ns2 = item(title="遊戯王 TAG FORCE GX", hard="05_BEE", sform="BEE_DOWNLOADABLE", day="2027.2.16",
               dsdate="2027-02-16 00:00:00", icode="AB3SA", nsuid=NSUID_2)
    ns = item(title="遊戯王 TAG FORCE GX", sform="HAC_DOWNLOADABLE", day="2027.2.16", dsdate="2027-02-16 00:00:00",
              icode="BUZXA")
    client = Client({"Yu-Gi-Oh! Tag Force GX": [ns2, ns]}, codes={"BUZX": [ns], "AB3S": [ns2]})
    days = {"NS": date(2027, 2, 16), "NS2": date(2027, 2, 16)}
    read = J.lookup(client, gx, {}, days, TODAY, {"AB3SA"}, {"NS": {"BUZXA"}, "NS2": {"AB3SA"}})
    assert {platform: product["code"] for platform, product in read["found"].items()} == {"NS2": "AB3SA", "NS": "BUZXA"}
    assert read["by_code"] == ["NS"] and client.names == ["Yu-Gi-Oh! Tag Force GX", "code:BUZX"]


def test_code_searches_stop_with_the_names_and_report_why():
    # A name search that did not answer: no code search.
    down = Client({"Persona 4 Revival": {"status": "unavailable", "products": None}}, codes={"ACRD": [REVIVAL]})
    assert J.lookup(down, P4, {}, {"NS2": None}, TODAY, version_codes={"NS2": {"ACRDA"}}) == {
        "status": "unavailable", "found": {}, "by_code": [], "by_app": []}
    assert down.names == ["Persona 4 Revival"]
    stopped = Client({}, codes={"ACRD": {"status": "budget_exhausted", "products": None}})
    assert J.lookup(stopped, P4, {}, {"NS2": None}, TODAY, version_codes={"NS2": {"ACRDA"}}) == {
        "status": "budget_exhausted", "found": {}, "by_code": [], "by_app": []}
    # At most MAX_CODE_SEARCHES softwares a lookup.
    many = Client({})
    J.lookup(many, P4, {}, {"NS": None, "NS2": None}, TODAY,
             version_codes={"NS": {"AAAAA", "BBBBA", "CCCCA"}, "NS2": {"DDDDA", "EEEEA", "bad"}})
    assert many.names == ["Persona 4 Revival", "code:AAAA", "code:BBBB", "code:CCCC", "code:DDDD"]


def state(outcome="confirmed", checked=CHECKED, attempted=CHECKED, **platforms):
    result = {"igdb_id": 358537, "name_en": "Village in the Shade", "outcome": outcome, "checked_at": checked,
              "attempted_at": attempted}
    result.update(platforms)
    return result


def entry(day="2027-01-14", confirmed=CHECKED, nsuid=NSUID, lang=(), players=None):
    return {"product": {"title": "ほの暮しの庭", "date": day, "nsuid": nsuid, "lang": list(lang), "players": players},
            "confirmed_at": confirmed}


def test_games_are_looked_up_every_three_days_daily_near_their_day_and_once_after_it():
    assert J.is_due(None, date(2027, 1, 14), TODAY)
    # An unanswered lookup is repeated the next day.
    assert not J.is_due(state("rate_limited", checked=None), None, TODAY)
    assert J.is_due(state("budget_exhausted", checked=None), None, TODAY)  # Not searched yet.
    assert J.is_due(state("rate_limited", checked=None, attempted="2026-12-04T00:30:00Z"), None, TODAY)
    two_days_ago = "2026-12-03T00:30:00Z"
    assert not J.is_due(state(checked=two_days_ago, attempted=two_days_ago), date(2027, 1, 14), TODAY)
    assert J.is_due(state(checked="2026-12-02T00:30:00Z", attempted="2026-12-02T00:30:00Z"), date(2027, 1, 14), TODAY)
    assert not J.is_due(state(checked=two_days_ago, attempted=two_days_ago), None, TODAY)
    yesterday = "2026-12-04T00:30:00Z"
    assert J.is_due(state(checked=yesterday, attempted=yesterday), date(2026, 12, 19), TODAY)
    assert not J.is_due(state(), date(2026, 12, 19), TODAY)
    # Once after the day, then never again.
    assert J.is_due(state(checked=yesterday, attempted=yesterday), date(2026, 12, 5), TODAY)
    july = "2026-07-01T00:30:00Z"
    assert J.is_due(state(checked=july, attempted=july), date(2026, 7, 30), TODAY)


def test_a_lookup_from_before_a_program_id_found_the_product_is_repeated_once():
    # Checked after its day (final), then the program ID found Japan's title ID.
    today, checked, found_at = date(2026, 12, 12), "2026-12-12T00:30:00Z", "2026-12-12T00:40:00Z"
    other = {"product": {**entry(day="2026-11-20", nsuid="70010000000009")["product"], "code": "AAAAA"},
             "confirmed_at": checked}
    done = state(checked=checked, attempted=checked, NS=other)
    assert not J.is_due(done, date(2026, 11, 20), today)
    assert J.is_due(done, date(2026, 11, 20), today, apps={"NS": (NSUID, found_at)})
    # Not after a lookup since, nor when the product is already that one.
    since = "2026-12-12T00:45:00Z"
    assert not J.is_due(state(checked=since, attempted=since, NS=other), date(2026, 11, 20), today,
                        apps={"NS": (NSUID, found_at)})
    same = {"product": {**other["product"], "nsuid": NSUID}, "confirmed_at": checked}
    assert not J.is_due(state(checked=checked, attempted=checked, NS=same), date(2026, 11, 20), today,
                        apps={"NS": (NSUID, found_at)})


def test_a_final_lookup_from_before_codes_is_repeated_once_where_codes_add_something():
    before, after = "2026-12-04T00:30:00Z", "2026-12-05T08:30:00Z"
    released = date(2026, 7, 30)
    # A product found without its code: once more, for Nintendo Taiwan's match by code.
    uncoded = {"NS": entry(day="2026-07-30", confirmed=before)}
    assert J.is_due(state(checked=before, attempted=before, **uncoded), released, TODAY)
    assert not J.is_due(state(checked=after, attempted=after, **uncoded), released, TODAY)
    # Nothing found: once more only if the game has codes to look for.
    assert not J.is_due(state("unconfirmed", checked=before, attempted=before), released, TODAY)
    assert J.is_due(state("unconfirmed", checked=before, attempted=before), released, TODAY, {"BVG3A"})
    assert not J.is_due(state("unconfirmed", checked=after, attempted=after), released, TODAY, {"BVG3A"})


def test_a_lookup_from_before_code_searches_is_repeated_once_where_a_missing_version_has_codes():
    day, before, after = date(2026, 12, 10), "2026-12-08T00:30:00Z", "2026-12-10T00:30:00Z"
    nothing = state("unconfirmed", checked=before, attempted=before)
    # Not on its cadence (two days ago, its day far ahead), or final (checked after its day): once more.
    for release in (date(2027, 5, 20), date(2026, 12, 1)):
        assert J.is_due(nothing, release, day, coded=("NS2",))
        assert not J.is_due(nothing, release, day)
        assert not J.is_due(state("unconfirmed", checked=after, attempted=after), release, day, coded=("NS2",))
    # A version already found, or a game whose day is over a year behind (no older product counts), is not.
    found = state(checked=before, attempted=before, NS2=entry(day="2027-05-20", confirmed=before))
    assert not J.is_due(found, date(2027, 5, 20), day, coded=("NS2",))
    assert J.is_due(found, date(2027, 5, 20), day, coded=("NS", "NS2"))
    assert not J.is_due(nothing, date(2025, 11, 1), day, coded=("NS2",))


def test_the_products_codes_are_kept_and_given_for_taiwans_match():
    raw = game()
    found = {"NS": {"title": "ほの暮しの庭", "date": "2027-01-14", "nsuid": NSUID, "code": "BVG3A"},
             "NS2": {"title": "ほの暮しの庭", "date": "2027-01-14", "nsuid": NSUID_2}}
    merged = J.merge(None, raw, {"status": "ok", "found": found}, CHECKED)
    kept = J.validated_state(raw, merged, CHECKED)
    assert kept["NS"]["product"]["code"] == "BVG3A" and "code" not in kept["NS2"]["product"]
    assert J.codes(kept) == {"BVG3A"} and J.codes(None) == set()
    for code in ("BVG3", "bvg3a", None, 1):
        forged = J.merge(None, raw, {"status": "ok", "found": {"NS": {**found["NS"], "code": code}}}, CHECKED)
        assert "NS" not in (J.validated_state(raw, forged, CHECKED) or {})


def test_an_answer_replaces_the_days_and_no_answer_keeps_them():
    raw = game()
    found = {"NS": {"title": "ほの暮しの庭", "date": "2027-01-14", "nsuid": NSUID, "lang": [], "players": None}}
    first = J.merge(None, raw, {"status": "ok", "found": found}, CHECKED)
    assert first == state(NS=entry())
    later = "2026-12-08T00:30:00Z"
    # Not found any more: an unreleased day goes, a day confirmed on or after itself stays.
    assert J.merge(first, raw, {"status": "ok", "found": {}}, later) == state("unconfirmed", checked=later, attempted=later)
    final = state(NS=entry(day="2026-07-30"))
    assert J.merge(final, raw, {"status": "ok", "found": {}}, later)["NS"] == entry(day="2026-07-30")
    # No answer keeps everything, adds what it found and is tried again.
    kept = J.merge(first, raw, {"status": "unavailable", "found": {"NS2": found["NS"]}}, later)
    assert kept == {**state("unavailable", attempted=later, NS=entry()), "NS2": entry(confirmed=later)}
    assert J.merge(None, raw, {"status": "rate_limited", "found": {}}, later) == {
        "igdb_id": 358537, "name_en": "Village in the Shade", "attempted_at": later, "outcome": "rate_limited",
        "checked_at": None}
    # A game the budget did not reach was not looked up: it stays as it was, and due.
    assert J.merge(None, raw, {"status": "budget_exhausted", "found": {}}, later) is None
    assert J.merge(first, raw, {"status": "budget_exhausted", "found": {}}, later) == first
    assert J.is_due(J.merge(None, raw, {"status": "budget_exhausted", "found": {}}, later), date(2027, 1, 14), TODAY)


@pytest.mark.parametrize("changes", [
    {"igdb_id": 1}, {"name_en": "Other"}, {"outcome": "maybe"}, {"attempted_at": "2026-12-06T00:00:00Z"},
    {"checked_at": "2026-12-05T00:31:00Z"}, {"checked_at": None}, {"attempted_at": "yesterday"},
])
def test_a_stored_state_that_does_not_hold_up_is_none(changes):
    assert J.validated_state(game(), {**state(NS=entry()), **changes}, CHECKED) is None


def test_stored_days_are_checked_and_stand_until_a_lookup_answers_without_them():
    raw = game()
    assert J.validated_state(raw, state(NS=entry(), PS5=entry()), CHECKED) == state(NS=entry())
    assert J.validated_state(raw, state(NS=entry()), CHECKED, tracked=("NS2",)) == state()
    for bad in ({"product": {"title": "x", "date": "2027-02-30", "nsuid": NSUID}, "confirmed_at": CHECKED},
                {"product": {"title": "x", "date": "2027-01-14", "nsuid": "123"}, "confirmed_at": CHECKED},
                {"product": {"title": "x", "date": "2027-01-14", "nsuid": NSUID, "extra": 1}, "confirmed_at": CHECKED},
                entry(confirmed="2026-12-05T00:31:00Z")):
        assert "NS" not in J.validated_state(raw, state(NS=bad), CHECKED)
    stored = state(NS=entry())
    assert J.current(stored, "NS", "2026-12-19T00:30:00Z")[0]["date"] == "2027-01-14"
    # However long lookups go unanswered, the product found stands (2026-12-07:
    # 「有主機頁之後一直追主機頁」); before 2026-12-08 it lapsed after 14 days.
    assert J.current(stored, "NS", "2027-01-10T00:30:01Z") == (entry()["product"], CHECKED)
    assert J.current(stored, "NS", "2026-12-05T00:29:59Z") == (None, None)
    released = state(NS=entry(day="2026-07-30"))
    assert J.current(released, "NS", "2027-06-01T00:00:00Z")[1] == CHECKED


def test_the_calendar_row_names_nintendo_japan_and_keeps_igdbs_day_as_its_source():
    igdb = {"source_date": "2026-12-27", "source_timestamp": None, "source_region": "worldwide",
            "timestamp_taipei_date": None}
    row = J.japan_release(entry()["product"], CHECKED, igdb, "NS")
    assert row == {"date": "2027-01-14", "platform": "NS", "precision": "day", "region": "japan",
                   "source": "official_registry", "date_basis": "japan_official_calendar_day",
                   "source_date": "2026-12-27", "source_timestamp": None, "source_region": "worldwide",
                   "time_zone": "Asia/Taipei", "timestamp_taipei_date": None, "timezone_status": "japan_official_date",
                   "taiwan_release_confirmed": False,
                   "official_source_url": "https://store-jp.nintendo.com/item/software/D" + NSUID,
                   "official_source_name": "Nintendo 日本 eShop", "official_verified_at": CHECKED,
                   "official_product_id": None, "official_concept_id": None, "official_release_time_utc": None}
    alone = J.japan_release({**entry()["product"], "nsuid": None}, CHECKED, None, "NS2")
    assert (alone["source_date"], alone["source_region"], alone["official_source_url"], alone["official_source_name"]) == (
        "2027-01-14", "japan", "https://www.nintendo.com/jp/schedule/", "任天堂日本")


START, END = date(2026, 12, 5), date(2027, 12, 5)


def test_japans_day_replaces_igdbs_and_a_taiwan_day_still_comes_first():
    raw = game()
    row = normalize_game(raw, START, END, CHECKED, japan_state=state(NS=entry(), NS2=entry(day="2027-01-21")))
    assert [(r["platform"], r["date"], r["region"], r["source_date"]) for r in row["releases"]] == [
        ("NS", "2027-01-14", "japan", "2026-12-27"), ("NS2", "2027-01-21", "japan", "2026-12-27")]
    assert row[J.FIELD]["NS"] == entry()
    # Weeks without a new answer: Japan's day still stands (2026-12-07: 「有主機頁之後
    # 一直追主機頁」); only a lookup that answers without the product takes it away.
    stale = normalize_game(raw, START, END, "2026-12-26T00:30:01Z", japan_state=state(NS=entry()))
    assert [(r["platform"], r["region"]) for r in stale["releases"]] == [("NS", "japan"), ("NS2", "worldwide")]
    gone = J.merge(state(NS=entry()), raw, {"status": "ok", "found": {}}, "2026-12-26T00:30:01Z")
    dropped = normalize_game(raw, START, END, "2026-12-26T00:30:01Z", japan_state=gone)
    assert [(r["platform"], r["region"]) for r in dropped["releases"]] == [("NS", "worldwide"), ("NS2", "worldwide")]
    # A Japan day before the calendar's first day takes the version off the calendar.
    early = normalize_game(raw, START, END, CHECKED, japan_state=state(NS=entry(day="2026-07-30"),
                                                                       NS2=entry(day="2026-07-30")))
    assert early["releases"] == [] and "no_exact_release_in_window" in early["eligibility_reasons"]


def test_the_japan_state_stays_private_and_the_rebuild_reaches_the_same_rows():
    raw = game()
    master, public, _ = build_documents([raw], start=START, checked_at=CHECKED,
                                        japan_states={"igdb:358537": state(NS=entry())})
    assert master["games"]["igdb:358537"][J.FIELD] == state(NS=entry())
    [row] = public["games"]
    assert J.FIELD not in row and row["releases"][0]["official_source_name"] == "Nintendo 日本 eShop"
    rebuilt, rebuilt_public, _ = build_documents([raw], start=START, checked_at=CHECKED, previous=master)
    assert rebuilt_public["games"] == public["games"] and rebuilt["games"] == master["games"]
    assert public["source"]["release_date_policy"] == "taiwan_store_then_nintendo_japan_then_igdb_taipei_v2"


class Response:
    def __init__(self, status=200, document=None, content=b"{}"):
        self.status_code, self.document, self.content = status, document, content

    def json(self):
        if self.document is None:
            raise ValueError("not JSON")
        return self.document


class Session:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def test_the_client_reads_without_redirects_pauses_between_requests_and_stops_on_a_rate_limit():
    pauses = []
    session = Session(Response(document=reply(item())), Response(429), Response(document=reply()))
    client = J.NintendoJapanClient(session, sleep=pauses.append)
    assert client.search("ほの暮しの庭") == {"status": "ok", "products": products(item())}
    url, options = session.calls[0]
    assert url == J.SEARCH_URL and options == {"params": {"q": "ほの暮しの庭", "limit": 50}, "timeout": 10,
                                               "allow_redirects": False}
    assert client.search("x") == {"status": "rate_limited", "products": None}
    assert client.search("y") == {"status": "rate_limited", "products": None} and len(session.calls) == 2
    assert pauses == [J.PAUSE_SECONDS]


def test_the_client_searches_a_software_code_and_counts_it_in_the_budget():
    session = Session(Response(document=reply(REVIVAL)), Response(document=reply()))
    client = J.NintendoJapanClient(session, max_requests=2, sleep=lambda _: None)
    assert client.search_code("ACRD") == {"status": "ok", "products": products(REVIVAL)}
    url, options = session.calls[0]
    assert url == J.SEARCH_URL and options == {"params": {"fq": "icode_s:ACRD*", "limit": 50}, "timeout": 10,
                                               "allow_redirects": False}
    # Only four letters or digits; nothing is sent otherwise.
    for software in ("ACR", "ACRDA", "acrd", "AC*D", None):
        assert client.search_code(software) == {"status": "unavailable", "products": None}
    assert client.search("x")["status"] == "ok" and client.search_code("ACRD")["status"] == "budget_exhausted"
    assert len(session.calls) == 2


def test_the_client_has_a_request_budget_and_reports_bad_replies_as_unavailable():
    session = Session(Response(500), Response(document=None), Response(document=reply(), content=b"x" * (J.MAX_BYTES + 1)),
                      Response(document={"status": 1}))
    client = J.NintendoJapanClient(session, max_requests=4, sleep=lambda _: None)
    assert [client.search("x")["status"] for _ in range(5)] == ["unavailable"] * 4 + ["budget_exhausted"]
    assert client.request_count == 4


def test_a_product_keeps_the_languages_nintendo_japan_lists():
    assert J.parse_item(item(lang=["ja", "en_US", "zh_CN", "ko", "en_US"]))["lang"] == ["ja", "en_US", "zh_CN", "ko"]
    for lang in ("ja", ["ja", 1], ["Japanese"], ["ja"] * 41 + ["en"]):
        assert J.parse_item(item(lang=lang))["lang"] == [], lang
    raw = game()
    found = J.match(raw, {}, products(item(lang=["ja", "en_US"])), {"NS": None}, TODAY)
    assert found["NS"]["lang"] == ["ja", "en_US"]
    kept = J.validated_state(raw, J.merge(None, raw, {"status": "ok", "found": found}, CHECKED), CHECKED)
    assert kept["NS"]["product"]["lang"] == ["ja", "en_US"]
    forged = J.merge(None, raw, {"status": "ok", "found": {"NS": {**found["NS"], "lang": ["ja", "ja"]}}}, CHECKED)
    assert "NS" not in J.validated_state(raw, forged, CHECKED)


def test_a_lookup_from_before_languages_is_repeated_once():
    before, after = "2026-12-05T08:30:00Z", "2026-12-05T14:00:00Z"
    old = {"NS": {"product": {"title": "ほの暮しの庭", "date": "2026-07-30", "nsuid": NSUID, "code": "BVG3A",
                              "players": None}, "confirmed_at": before}}
    assert J.is_due(state(checked=before, attempted=before, **old), date(2026, 7, 30), date(2026, 12, 6))
    assert not J.is_due(state(checked=after, attempted=after, **old), date(2026, 7, 30), date(2026, 12, 6))
    # Looked up with its languages (none listed is an answer too): its own turns.
    assert not J.is_due(state(checked=before, attempted=before, NS=entry(day="2026-07-30", confirmed=before)),
                        date(2026, 7, 30), date(2026, 12, 6))


def test_japans_languages_fill_only_a_version_nothing_else_gives():
    from nintendo_backend.languages import unknown_support
    japan = state(NS2=entry(day="2026-12-08", lang=["ja", "fr", "de", "es", "ko", "zh_CN", "pt_US", "en_US", "th"]))
    languages = {"NS2": unknown_support()}
    assert J.apply_languages(languages, japan, CHECKED) == ["NS2"]
    support = languages["NS2"]
    assert (support["status"], support["region"], support["complete"], support["source"], support["source_url"]) == (
        "confirmed", "japan", True, "Nintendo 日本 eShop", "https://store-jp.nintendo.com/item/software/D" + NSUID)
    assert support["languages"] == {"tchinese": False, "schinese": True, "english": True, "chinese": True}
    assert [row["code"] for row in support["supported_languages"]] == ["ja", "fr", "de", "es", "ko", "zh-Hans", "pt-BR", "en", "th"]
    # A language the site cannot name: what it can, as a partial list.
    odd = state(NS2=entry(day="2026-12-08", lang=["ja", "xx_YY"]))
    languages = {"NS2": unknown_support()}
    J.apply_languages(languages, odd, CHECKED)
    assert languages["NS2"]["status"] == "partial" and languages["NS2"]["languages"]["tchinese"] is None
    # Taiwan's or Hong Kong's list, any list, stays; no list or no eShop page: nothing.
    taiwan = {"NS2": {**unknown_support(), "status": "partial"}}
    assert J.apply_languages(taiwan, japan, CHECKED) == [] and taiwan["NS2"]["status"] == "partial"
    for other in (state(NS2=entry(day="2026-12-08")), state(NS2=entry(day="2026-12-08", nsuid=None, lang=["ja"])), None):
        languages = {"NS2": unknown_support()}
        assert J.apply_languages(languages, other, CHECKED) == [] and languages["NS2"]["status"] == "unknown"


def test_a_product_keeps_the_player_counts_nintendo_japan_lists():
    # One console, local wireless, online: the most players each way.
    assert J.parse_item(item(player=["1"], nplayer=["1~4"]))["players"] == {"local": 1, "wireless": None, "online": 4}
    assert J.parse_item(item(player=["1~4"], lplayer=["2~8"], nplayer=["2~24", "1"]))["players"] == {
        "local": 4, "wireless": 8, "online": 24}
    assert J.parse_item(item(player=["1～2"], lplayer=[]))["players"] == {"local": 2, "wireless": None, "online": None}
    # None listed, or one count off: no counts at all.
    assert J.parse_item(item())["players"] is None
    for changes in ({"player": "1"}, {"player": ["0"]}, {"player": ["4~2"]}, {"nplayer": ["1~100"]}, {"player": [1]},
                    {"player": ["1"], "nplayer": ["一人"]}, {"lplayer": ["2"] * 11}):
        assert J.parse_item(item(**changes))["players"] is None, changes
    raw = game()
    found = J.match(raw, {}, products(item(player=["1"], nplayer=["1~4"])), {"NS": None}, TODAY)
    assert found["NS"]["players"] == {"local": 1, "wireless": None, "online": 4}
    kept = J.validated_state(raw, J.merge(None, raw, {"status": "ok", "found": found}, CHECKED), CHECKED)
    assert kept["NS"]["product"]["players"] == {"local": 1, "wireless": None, "online": 4}
    for players in ({"local": 0, "wireless": None, "online": 4}, {"local": 1, "online": 4},
                    {"local": None, "wireless": None, "online": None}, {"local": "1", "wireless": None, "online": None}):
        forged = J.merge(None, raw, {"status": "ok", "found": {"NS": {**found["NS"], "players": players}}}, CHECKED)
        assert "NS" not in J.validated_state(raw, forged, CHECKED), players


def test_a_lookup_from_before_player_counts_is_repeated_once():
    before, after, today = "2026-12-05T14:00:00Z", "2026-12-05T16:30:00Z", date(2026, 12, 6)
    old = {"NS": {"product": {"title": "ほの暮しの庭", "date": "2026-07-30", "nsuid": NSUID, "lang": ["ja"]},
                  "confirmed_at": before}}
    for release in (date(2026, 7, 30), date(2027, 1, 14), None):
        assert J.is_due(state(checked=before, attempted=before, **old), release, today)
        assert not J.is_due(state(checked=after, attempted=after, **old), release, today)
    # Looked up with its counts (none listed is an answer too): its own turns.
    assert not J.is_due(state(checked=before, attempted=before, NS=entry(day="2026-07-30", confirmed=before)),
                        date(2026, 7, 30), today)


def test_japans_player_counts_say_whether_a_switch_version_plays_together():
    url = "https://store-jp.nintendo.com/item/software/D" + NSUID
    rows = {"online": ({"local": 1, "wireless": None, "online": 4}, "multiplayer"),
            "couch": ({"local": 4, "wireless": 8, "online": None}, "multiplayer"),
            "wireless": ({"local": 1, "wireless": 4, "online": None}, "multiplayer"),
            "alone": ({"local": 1, "wireless": None, "online": 1}, "single")}
    for players, status in rows.values():
        modes = J.play_modes(state(NS2=entry(day="2026-12-08", players=players)), CHECKED)
        assert modes == {"NS2": {"status": status, "local_players": players["local"],
                                 "wireless_players": players["wireless"], "online_players": players["online"],
                                 "source": "Nintendo 日本 eShop", "source_url": url, "checked_at": CHECKED}}
    together = {"local": 1, "wireless": None, "online": 4}
    # Online alone without a console count, no counts, no eShop page, an untracked version: nothing.
    for japan, tracked in ((state(NS2=entry(day="2026-12-08", players={"local": None, "wireless": None, "online": 1})), ("NS2",)),
                           (state(NS2=entry(day="2026-12-08")), ("NS2",)),
                           (state(NS2=entry(day="2026-12-08", nsuid=None, players=together)), ("NS2",)),
                           (state(NS2=entry(day="2026-12-08", players=together)), ("NS",)),
                           (None, ("NS2",))):
        assert J.play_modes(japan, CHECKED, tracked) == {}
    # A product found weeks ago still stands.
    old = state(NS2=entry(day="2027-03-01", confirmed="2026-11-01T00:30:00Z", players=together))
    assert J.play_modes(old, CHECKED, ("NS2",))["NS2"]["checked_at"] == "2026-11-01T00:30:00Z"


def yen(final=297000, regular=297000, ends=None, status="unreleased"):
    return {"currency": "JPY", "status": status, "regular_cents": regular, "final_cents": final, "discount_ends_at": ends}


def test_a_japan_eshop_price_is_kept_with_its_product_and_published_in_yen():
    # 2026-12-06, the owner: 「用日圓」 (Coral Island's Switch 2 version, sold in neither Taiwan nor Hong Kong).
    url = "https://store-jp.nintendo.com/item/software/D" + NSUID
    assert J.shop_nsuid(url) == NSUID and J.shop_nsuid("https://ec.nintendo.com/HK/zh/titles/" + NSUID) is None
    fetched = {"status": "ok", "prices": {NSUID: {"status": "unreleased", "regular_cents": 297000, "final_cents": 297000,
                                                 "discount_ends_at": None}}}
    japan = J.merge_price(state(NS2=entry(day="2026-12-08")), "NS2", fetched, CHECKED)
    assert japan["NS2"]["price"] == yen() and japan["NS2"]["price_nsuid"] == NSUID
    kept = J.validated_state(game(), japan, CHECKED)
    assert kept["NS2"]["price"] == yen() and kept["NS2"]["price_checked_at"] == CHECKED
    assert J.price(kept, "NS2", CHECKED) == {"currency": "JPY", "free": False, "final_cents": 297000, "status": "unreleased",
                                             "source": "任天堂 eShop 日本", "source_url": url, "checked_at": CHECKED}
    # A reply that leaves the product out keeps the price; not for sale is no price.
    assert J.merge_price(japan, "NS2", {"status": "ok", "prices": {}}, CHECKED) == japan
    gone = J.merge_price(japan, "NS2", {"status": "ok", "prices": {NSUID: None}}, CHECKED)
    assert gone["NS2"]["price"] is None and J.price(J.validated_state(game(), gone, CHECKED), "NS2", CHECKED) is None
    # A new lookup of the same product keeps its price; another product's price does not carry over.
    again = J.merge(japan, game(), {"status": "ok", "found": {"NS2": entry(day="2026-12-08")["product"]}},
                    "2026-12-06T00:30:00Z", tracked=("NS2",))
    assert again["NS2"]["price"] == yen()
    other = J.merge(japan, game(), {"status": "ok", "found": {"NS2": entry(day="2026-12-08", nsuid=NSUID_2)["product"]}},
                    "2026-12-06T00:30:00Z", tracked=("NS2",))
    assert "price" not in other["NS2"]
    # A price that does not hold up, or for another product, is dropped.
    for bad in ({**japan["NS2"], "price": {**yen(), "currency": "HKD"}}, {**japan["NS2"], "price_nsuid": NSUID_2},
                {**japan["NS2"], "price_checked_at": "2026-12-06T00:30:00Z"}):
        assert "price" not in J.validated_state(game(), state(NS2=bad), CHECKED)["NS2"]
    # Over a week old: not shown.
    assert J.price(kept, "NS2", "2026-12-13T00:30:01Z") is None


def test_a_version_whose_shop_is_the_japan_eshop_shows_its_yen_price():
    raw = game(release_dates=[{"id": 2, "platform": {"id": 508}, "category": 0, "y": 2026, "m": 12, "d": 8, "region": 8}],
               platforms=[{"id": 508}])
    fetched = {"status": "ok", "prices": {NSUID: {"status": "onsale", "regular_cents": 297000, "final_cents": 207900,
                                                 "discount_ends_at": "2026-12-20T14:59:59Z"}}}
    japan = J.merge_price(state(NS2=entry(day="2026-12-08")), "NS2", fetched, CHECKED)
    row = normalize_game(raw, TODAY, date(2027, 12, 5), CHECKED, japan_state=japan)
    url = "https://store-jp.nintendo.com/item/software/D" + NSUID
    assert row["platform_urls"] == {"NS2": url}
    assert row["platform_prices"] == {"NS2": {"currency": "JPY", "free": False, "final_cents": 207900, "status": "onsale",
                                              "source": "任天堂 eShop 日本", "source_url": url, "checked_at": CHECKED,
                                              "original_cents": 297000, "discount_pct": 30,
                                              "discount_ends_at": "2026-12-20T14:59:59Z"}}
    # A page IGDB links in Taiwan or Hong Kong is the shop instead: no Japan link, no yen.
    local = normalize_game({**raw, "websites": [{"url": "https://www.nintendo.com/tw/software/abc"}]}, TODAY,
                           date(2027, 12, 5), CHECKED, japan_state=japan)
    assert "NS2" not in local["platform_prices"]
