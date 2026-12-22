"""Software codes from the US eShop pages IGDB links (nintendo_codes)."""
from copy import deepcopy
from datetime import date
import json

import pytest
import requests

from nintendo_backend import nintendo_codes as C

HELA = "https://www.nintendo.com/us/store/products/hela-of-mice-and-magic-switch-2/"
CHECKED = "2026-12-05T09:00:00Z"
TODAY = date(2026, 12, 5)


def page(products=None, slug="hela-of-mice-and-magic-switch-2"):
    products = products if products is not None else [{"urlKey": slug, "productCode": "BEEPAA2RA"}]
    state = {f'Product:{{"sku":"{index}"}}': {"__typename": "Product", **product}
             for index, product in enumerate(products)}
    state["ROOT_QUERY"] = {"__typename": "Query"}
    data = {"props": {"pageProps": {"initialApolloState": state}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>'


def game(*urls, **changes):
    return {"id": 1, "name": "Hela: of Mice & Magic", "websites": [{"url": url} for url in urls], **changes}


@pytest.mark.parametrize("url,expected", [
    (HELA, HELA),
    ("https://www.nintendo.com/us/store/products/hela-of-mice-and-magic-switch-2", HELA),
    ("https://www.nintendo.com/US/store/products/hela-of-mice-and-magic-switch-2/", HELA),
    ("https://www.nintendo.com/store/products/hela-of-mice-and-magic-switch-2/?srsltid=abc", HELA),
    ("https://www.nintendo.com/games/detail/hela-of-mice-and-magic-switch-2/", HELA),
    ("https://nintendo.com/us/store/products/hela-of-mice-and-magic-switch-2/#top", HELA),
    ("http://www.nintendo.com/us/store/products/hela-of-mice-and-magic-switch-2/", None),
    ("https://www.nintendo.com.evil.test/us/store/products/hela/", None),
    ("https://user@www.nintendo.com/us/store/products/hela/", None),
    ("https://www.nintendo.com:443/us/store/products/hela/", None),
    ("https://www.nintendo.com/jp/store/products/hela/", None),
    ("https://www.nintendo.com/us/store/products/Hela/", None),
    ("https://www.nintendo.com/us/store/products/hela/extra/", None),
    ("https://store-jp.nintendo.com/item/software/D70010000141000", None),
    (None, None), (12, None),
])
def test_only_us_eshop_product_pages_are_links(url, expected):
    assert C.store_url(url) == expected


def test_the_games_links_in_igdbs_order_once_each():
    other = "https://www.nintendo.com/us/store/products/other-switch/"
    assert C.links(game(other, HELA, HELA.rstrip("/"), "https://store.playstation.com/x")) == [other, HELA]
    assert C.links({"id": 1, "websites": None}) == [] and C.links(None) == []


def test_the_pages_own_product_code_only():
    assert C.parse_codes(page(), HELA) == ["BEEPAA2RA"]
    # Another product on the page (another slug) is not this one.
    related = [{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": "BEEPAA2RA"},
               {"urlKey": "other-switch", "productCode": "HACPAAAAA"}]
    assert C.parse_codes(page(related), HELA) == ["BEEPAA2RA"]
    # A page without a product code has none; one without the product data is no answer.
    assert C.parse_codes(page([{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": None}]), HELA) == []
    assert C.parse_codes(page([{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": "HACMAA2RA"}]), HELA) == []
    assert C.parse_codes("<html></html>", HELA) is None
    assert C.parse_codes('<script id="__NEXT_DATA__" type="application/json">{"props": 1}</script>', HELA) is None
    many = [{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": f"HACPAA2R{index}"} for index in range(5)]
    assert C.parse_codes(page(many), HELA) is None
    assert C.software_code("BEEPAA2RA") == "AA2RA"


class Response:
    def __init__(self, status=200, text="", url=HELA):
        self.status_code, self.text, self.url = status, text, url
        self.content = text.encode("utf-8")


class Session:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_a_read_says_whether_the_page_answered():
    pauses = []
    session = Session(Response(text=page()), Response(404), Response(text=page([])), Response(500),
                      requests.ConnectionError(), Response(text=page(), url="https://www.nintendo.com/us/store/"),
                      Response(text="x" * (C.MAX_BYTES + 1)))
    client = C.NintendoCodeClient(session, sleep=pauses.append)
    assert client.read(HELA) == {"status": "ok", "codes": ["BEEPAA2RA"], "languages": {}, "titles": {}, "days": {},
                                 "applications": {}, "nsuids": {}}
    assert client.read(HELA) == {"status": "missing", "codes": []}
    assert client.read(HELA) == {"status": "missing", "codes": []}
    assert client.read(HELA) == {"status": "unavailable", "codes": None}
    assert client.read(HELA) == {"status": "unavailable", "codes": None}
    # Moved away from the product page: no code there.
    assert client.read(HELA) == {"status": "missing", "codes": []}
    assert client.read(HELA) == {"status": "unavailable", "codes": None}
    assert pauses == [C.PAUSE_SECONDS] * 6 and session.calls[0][1]["timeout"] == C.TIMEOUT_SECONDS


def test_a_rate_limit_stops_the_runs_reads_and_the_budget_ends_them():
    session = Session(Response(429))
    client = C.NintendoCodeClient(session, sleep=lambda _: None)
    assert client.read(HELA)["status"] == "rate_limited"
    assert client.read(HELA) == {"status": "rate_limited", "codes": None} and len(session.calls) == 1
    budget = C.NintendoCodeClient(Session(Response(text=page())), max_requests=1, sleep=lambda _: None)
    assert budget.read(HELA)["status"] == "ok"
    assert budget.read(HELA) == {"status": "budget_exhausted", "codes": None} and budget.request_count == 1
    # So is the time spent on them (pauses included): on 2026-12-10 a page took up to 12 seconds.
    ticks = iter(range(0, 1000, 150))
    slow = C.NintendoCodeClient(Session(Response(text=page()), Response(text=page())), max_seconds=250,
                                sleep=lambda _: None, clock=lambda: next(ticks))
    assert [slow.read(HELA)["status"] for _ in range(3)] == ["ok", "ok", "budget_exhausted"]
    assert slow.request_count == 2 and slow.seconds == 300


def read(status, codes=None, languages=None):
    found = {"status": status, "codes": codes if codes is not None else ([] if status == "missing" else None)}
    if status == "ok":
        found["languages"] = languages if languages is not None else {code: ["English"] for code in codes}
    return found


def test_a_code_is_kept_while_igdb_links_the_page_and_others_are_read_again():
    other = "https://www.nintendo.com/us/store/products/other-switch/"
    raw = game(HELA, other)
    assert C.due_links(raw, None, TODAY) == [HELA, other]
    state = C.merge(None, raw, {HELA: read("ok", ["BEEPAA2RA"]), other: read("missing")}, CHECKED)
    assert state == {"igdb_id": 1, "links": {
        HELA: {"codes": ["BEEPAA2RA"], "languages": {"BEEPAA2RA": ["English"]}, "applications": {}, "nsuids": {},
               "checked_at": CHECKED, "attempted_at": CHECKED},
        other: {"codes": [], "languages": {}, "applications": {}, "nsuids": {}, "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.codes(state) == {"AA2RA"} and C.validated_state(raw, state, CHECKED) == state
    # Each version's own codes, by its product code's hardware (Nintendo Japan's search by code).
    assert C.version_codes(state) == {"NS2": {"AA2RA"}} and C.version_codes(None) == {}
    both = C.merge(None, raw, {HELA: read("ok", ["BEEPAA2RA", "HACPAZ3HA"]), other: read("missing")}, CHECKED)
    assert C.version_codes(both) == {"NS2": {"AA2RA"}, "NS": {"AZ3HA"}}
    # The code (with its languages) is never read again; a page without one is, after a week.
    assert C.due_links(raw, state, date(2026, 12, 11)) == []
    assert C.due_links(raw, state, date(2026, 12, 12)) == [other]
    # A read without an answer keeps what was known and is repeated the next day.
    later = "2026-12-12T00:30:00Z"
    kept = C.merge(state, raw, {other: read("unavailable")}, later)
    assert kept["links"][other] == {"codes": [], "languages": {}, "applications": {}, "nsuids": {}, "checked_at": CHECKED,
                                    "attempted_at": later}
    assert C.due_links(raw, kept, date(2026, 12, 12)) == [] and C.due_links(raw, kept, date(2026, 12, 13)) == [other]
    new = C.merge(None, raw, {HELA: read("rate_limited")}, CHECKED)
    assert new["links"] == {HELA: {"codes": [], "checked_at": None, "attempted_at": CHECKED}}
    assert C.due_links(raw, new, TODAY) == [other] and C.due_links(raw, new, date(2026, 12, 6)) == [HELA, other]
    # Not read (the run's budget ended): nothing stored.
    assert C.merge(None, raw, {}, CHECKED) is None


def test_a_link_igdb_drops_or_changes_drops_its_code():
    other = "https://www.nintendo.com/us/store/products/other-switch/"
    state = C.merge(None, game(HELA), {HELA: read("ok", ["BEEPAA2RA"])}, CHECKED)
    assert C.validated_state(game(other), state, CHECKED) is None
    assert C.due_links(game(other), C.validated_state(game(other), state, CHECKED), TODAY) == [other]
    assert C.merge(state, game(other), {}, CHECKED) is None


@pytest.mark.parametrize("forge", [
    lambda entry: entry.update(codes=["BEEPAA2R"]), lambda entry: entry.update(codes=["BEEPAA2RA", "BEEPAA2RA"]),
    lambda entry: entry.update(codes="BEEPAA2RA"), lambda entry: entry.update(checked_at=None),
    lambda entry: entry.update(attempted_at="2026-12-06T00:00:00Z"), lambda entry: entry.update(extra=1),
    lambda entry: entry.update(checked_at="2026-12-05T09:30:00Z"),
])
def test_a_stored_read_that_does_not_hold_up_is_dropped(forge):
    state = C.merge(None, game(HELA), {HELA: read("ok", ["BEEPAA2RA"])}, CHECKED)
    forge(state["links"][HELA])
    assert C.validated_state(game(HELA), state, "2026-12-05T10:00:00Z") is None
    assert C.validated_state(game(HELA, id=2), C.merge(None, game(HELA), {HELA: read("ok", ["BEEPAA2RA"])}, CHECKED),
                             CHECKED) is None


def test_the_summary_counts_reads_and_games_with_codes():
    state = C.merge(None, game(HELA), {HELA: read("ok", ["BEEPAA2RA"])}, CHECKED)
    bare = C.merge(None, game(HELA, id=2), {HELA: read("ok", ["BEEPAA2RA"], {})}, CHECKED)
    assert C.summary(2, [read("ok", ["BEEPAA2RA"]), read("missing")], [state, bare, None], 2) == {
        "source": C.SOURCE, "due_count": 2, "request_count": 2, "outcomes": {"ok": 1, "missing": 1},
        "guess_outcomes": {}, "games_with_codes": 2, "games_with_languages": 1}
    # The guessed pages' reads, as they counted (accept_guess).
    assert C.summary(1, [read("missing")], [None], 1, [read("missing")])["guess_outcomes"] == {"missing": 1}


# The US eShop's language names, as its pages list them (Super Mario Odyssey's 「Supported languages」).
ODYSSEY = ["Japanese", "British English", "French", "German", "Italian", "Spanish", "Dutch", "Russian",
           "Simplified Chinese", "Latin American Spanish", "Canadian French", "Traditional Chinese", "American English"]
HITMAN = ["Japanese", "English", "Spanish", "French", "German", "Italian", "Russian", "Polish"]


def test_the_pages_own_product_lists_its_languages():
    products = [{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": "BEEPAA2RA", "supportedLanguages": HITMAN},
                {"urlKey": "other-switch", "productCode": "HACPAAAAA", "supportedLanguages": ["Korean"]}]
    assert C.parse_product(page(products), HELA) == {"codes": ["BEEPAA2RA"], "languages": {"BEEPAA2RA": HITMAN},
                                                     "titles": {}, "days": {}, "applications": {}, "nsuids": {}}
    # No list, an empty one or one that does not hold up: the code alone.
    for value in (None, [], "English", ["English", 3], ["x" * 61], ["English"] * (C.MAX_LANGUAGES + 1)):
        product = [{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": "BEEPAA2RA", "supportedLanguages": value}]
        assert C.parse_product(page(product), HELA) == {"codes": ["BEEPAA2RA"], "languages": {}, "titles": {}, "days": {},
                                                        "applications": {}, "nsuids": {}}
    # Names once each, as the page gives them.
    product = [{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": "BEEPAA2RA",
                "supportedLanguages": [" English ", "English", "French"]}]
    assert C.parse_product(page(product), HELA)["languages"] == {"BEEPAA2RA": ["English", "French"]}
    assert C.parse_product("<html></html>", HELA) is None
    client = C.NintendoCodeClient(Session(Response(text=page(products))), sleep=lambda _: None)
    assert client.read(HELA) == {"status": "ok", "codes": ["BEEPAA2RA"], "languages": {"BEEPAA2RA": HITMAN},
                                 "titles": {}, "days": {}, "applications": {}, "nsuids": {}}


def test_a_page_read_before_languages_were_kept_is_read_once_more_and_keeps_its_code():
    raw = game(HELA)
    old = {"igdb_id": 1, "links": {HELA: {"codes": ["BEEPAA2RA"], "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.validated_state(raw, old, CHECKED) == old and C.due_links(raw, old, TODAY) == [HELA]
    later, day = "2026-12-08T00:30:00Z", date(2026, 12, 8)
    # Without an answer it is tried again the next day, the code kept.
    failed = C.merge(old, raw, {HELA: read("unavailable")}, later)
    assert failed["links"][HELA] == {**old["links"][HELA], "attempted_at": later}
    assert C.due_links(raw, failed, day) == [] and C.due_links(raw, failed, date(2026, 12, 9)) == [HELA]
    # Read: its languages are kept and it is not read again.
    listed = C.merge(old, raw, {HELA: read("ok", ["BEEPAA2RA"], {"BEEPAA2RA": HITMAN})}, later)
    assert listed["links"][HELA]["languages"] == {"BEEPAA2RA": HITMAN}
    assert C.due_links(raw, listed, date(2027, 6, 1)) == []
    # Gone since: the code stays, and the page is tried again a week later.
    gone = C.merge(old, raw, {HELA: read("missing")}, later)
    assert gone["links"][HELA] == {"codes": ["BEEPAA2RA"], "languages": {}, "applications": {}, "nsuids": {}, "checked_at": later,
                                   "attempted_at": later}
    assert C.codes(gone) == {"AA2RA"} and C.validated_state(raw, gone, later) == gone
    assert C.due_links(raw, gone, date(2026, 12, 14)) == [] and C.due_links(raw, gone, date(2026, 12, 15)) == [HELA]
    # A product that lists no languages yet: read again a week later.
    unlisted = C.merge(old, raw, {HELA: read("ok", ["BEEPAA2RA"], {})}, later)
    assert C.due_links(raw, unlisted, date(2026, 12, 14)) == [] and C.due_links(raw, unlisted, date(2026, 12, 15)) == [HELA]


@pytest.mark.parametrize("forge", [
    lambda entry: entry.update(languages={"HACPAAAAA": ["English"]}),
    lambda entry: entry.update(languages={"BEEPAA2RA": "English"}),
    lambda entry: entry.update(languages={"BEEPAA2RA": []}),
    lambda entry: entry.update(languages={"BEEPAA2RA": ["English", "English"]}),
    lambda entry: entry.update(languages=["English"]),
    lambda entry: entry.update(languages={}, checked_at=None, codes=[]),
])
def test_stored_languages_that_do_not_hold_up_are_dropped(forge):
    state = C.merge(None, game(HELA), {HELA: read("ok", ["BEEPAA2RA"])}, CHECKED)
    forge(state["links"][HELA])
    assert C.validated_state(game(HELA), state, CHECKED) is None


def unknown():
    return {"status": "unknown", "region": None}


def links_state(*pages):
    """A game's reads: (url, codes, {code: names})."""
    return {"igdb_id": 1, "links": {url: {"codes": codes, "languages": languages, "checked_at": CHECKED,
                                          "attempted_at": CHECKED} for url, codes, languages in pages}}


def test_the_us_eshop_list_is_the_last_source_for_each_version_its_code_names():
    switch = "https://www.nintendo.com/us/store/products/hitman-absolution-switch/"
    switch_2 = "https://www.nintendo.com/us/store/products/hitman-absolution-nintendo-switch-2-edition-switch-2/"
    state = links_state((switch, ["HACPBAAAA"], {"HACPBAAAA": HITMAN}),
                        (switch_2, ["BEEPBAAAA"], {"BEEPBAAAA": ODYSSEY}))
    known = {"status": "confirmed", "region": "japan"}
    languages = {"NS": unknown(), "NS2": known}
    assert C.apply_languages(languages, state) == ["NS"] and languages["NS2"] is known
    support = languages["NS"]
    assert (support["status"], support["region"], support["source"], support["source_url"], support["checked_at"]) == (
        "confirmed", "north_america", "任天堂 eShop 美國", switch, CHECKED)
    assert [row["code"] for row in support["supported_languages"]] == ["ja", "en", "es", "fr", "de", "it", "ru", "pl"]
    assert support["languages"] == {"tchinese": False, "schinese": False, "english": True, "chinese": False}
    languages = {"NS2": unknown()}
    assert C.apply_languages(languages, state) == ["NS2"]
    assert [row["code"] for row in languages["NS2"]["supported_languages"]] == [
        "ja", "en", "fr", "de", "it", "es", "nl", "ru", "zh-Hans", "es-419", "zh-Hant"]
    assert languages["NS2"]["languages"] == {"tchinese": True, "schinese": True, "english": True, "chinese": True}


def test_a_us_eshop_list_with_a_name_the_site_does_not_know_is_partial():
    languages = {"NS": unknown()}
    state = links_state((HELA, ["HACPAA2RA"], {"HACPAA2RA": ["English", "Klingon"]}))
    assert C.apply_languages(languages, state) == ["NS"]
    assert (languages["NS"]["status"], languages["NS"]["complete"]) == ("partial", False)
    assert languages["NS"]["languages"] == {"tchinese": None, "schinese": None, "english": True, "chinese": None}
    # 「Chinese」 alone: Chinese, its script unknown.
    languages = {"NS": unknown()}
    assert C.apply_languages(languages, links_state((HELA, ["HACPAA2RA"], {"HACPAA2RA": ["Chinese", "English"]})))
    assert languages["NS"]["languages"] == {"tchinese": None, "schinese": None, "english": True, "chinese": True}
    # No name the site knows: nothing.
    languages = {"NS": unknown()}
    assert C.apply_languages(languages, links_state((HELA, ["HACPAA2RA"], {"HACPAA2RA": ["Klingon"]}))) == []


def test_pages_that_disagree_or_list_nothing_leave_the_version_unknown():
    other = "https://www.nintendo.com/us/store/products/hela-deluxe-switch/"
    languages = {"NS": unknown()}
    state = links_state((HELA, ["HACPAA2RA"], {"HACPAA2RA": ["English"]}), (other, ["HACPAA2RB"], {"HACPAA2RB": ["French"]}))
    assert C.apply_languages(languages, state) == [] and languages["NS"] == unknown()
    # The same list in other words agrees.
    state = links_state((HELA, ["HACPAA2RA"], {"HACPAA2RA": ["American English", "British English"]}),
                        (other, ["HACPAA2RB"], {"HACPAA2RB": ["English"]}))
    assert C.apply_languages(languages, state) == ["NS"] and languages["NS"]["source_url"] == HELA
    for state in (None, links_state((HELA, ["HACPAA2RA"], {})), {"igdb_id": 1, "links": {HELA: {
            "codes": ["HACPAA2RA"], "checked_at": CHECKED, "attempted_at": CHECKED}}}):
        languages = {"NS": unknown()}
        assert C.apply_languages(languages, state) == [] and languages["NS"] == unknown()
    # A version the game does not have is left alone.
    languages = {"NS2": unknown()}
    assert C.apply_languages(languages, links_state((HELA, ["HACPAA2RA"], {"HACPAA2RA": ["English"]}))) == []


# A version sold in neither Taiwan, Hong Kong nor Japan (the owner, 2026-12-08,
# Wish Upon A Llama): its US eShop page by the game's name.
LLAMA = "https://www.nintendo.com/us/store/products/wish-upon-a-llama-switch/"
LLAMA_2 = "https://www.nintendo.com/us/store/products/wish-upon-a-llama-switch-2/"
LLAMA_EDITION = "https://www.nintendo.com/us/store/products/wish-upon-a-llama-nintendo-switch-2-edition-switch-2/"


def llama(*urls, **changes):
    return {"id": 7, "name": "Wish Upon A Llama", "websites": [{"url": url} for url in urls], **changes}


@pytest.mark.parametrize("name,expected", [
    ("Wish Upon A Llama", "wish-upon-a-llama"),
    ("Hela: of Mice & Magic", "hela-of-mice-and-magic"),
    ("CARD&CASINO", "card-and-casino"),
    ("EQ+", "eq-plus"),
    ("Pokémon Legends: Arceus", "pokemon-legends-arceus"),
    ("Luigi's Mansion 3", "luigis-mansion-3"),
    ("Luigi’s Mansion 3", "luigis-mansion-3"),
    ("Manalia Notes -A memory of innocence- ", "manalia-notes-a-memory-of-innocence"),
    ("Metaphor: ReFantazio™", "metaphor-refantazio"),
    ("ドラゴンクエスト", ""), (None, ""),
])
def test_a_name_gives_the_us_eshops_address_words(name, expected):
    assert C.slug(name) == expected


def test_the_versions_guessed_pages_only_when_igdb_links_no_nintendo_page():
    assert C.guesses(llama(), ("NS",)) == {LLAMA: "NS"}
    assert C.guesses(llama(), ("NS2",)) == {LLAMA_2: "NS2"}
    # On both: a Switch 2 version may be a Switch 2 Edition.
    assert C.guesses(llama(), ("NS", "NS2")) == {LLAMA: "NS", LLAMA_2: "NS2", LLAMA_EDITION: "NS2"}
    assert C.guesses(llama(), ("PS5",)) == {} and C.guesses(llama(name="ドラゴン"), ("NS",)) == {}
    # IGDB links a Nintendo page (any region): that page is the game's, nothing is guessed.
    for url in (HELA, "https://www.nintendo.com/jp/titles/70010000000001", "https://www.nintendo.co.jp/titles/1",
                "https://ec.nintendo.com/HK/zh/titles/70010000000001", "https://www.nintendo.com.hk/software/switch/"):
        assert C.guesses(llama(url), ("NS",)) == {}
    assert C.guesses(llama("https://store.steampowered.com/app/2262630/"), ("NS",)) == {LLAMA: "NS"}
    assert C.links(llama(), {LLAMA: "NS"}) == [LLAMA] and C.links(game(HELA), {LLAMA: "NS"}) == [HELA, LLAMA]


def test_a_page_gives_its_products_name_and_day():
    product = [{"urlKey": "wish-upon-a-llama-switch", "productCode": "HACPBLLMA", "name": " Wish Upon  a Llama ",
                "releaseDate": "2026-12-09T00:00:00.000Z"}]
    found = C.parse_product(page(product), LLAMA)
    assert (found["titles"], found["days"]) == ({"HACPBLLMA": "Wish Upon a Llama"}, {"HACPBLLMA": "2026-12-09"})
    for value in (None, "", "soon", "2026-13-01T00:00:00.000Z", 20261209):
        product[0]["releaseDate"] = value
        assert C.parse_product(page(product), LLAMA)["days"] == {}


def ok(code, title=None, day=None):
    return {"status": "ok", "codes": [code], "languages": {}, "titles": {code: title} if title else {},
            "days": {code: day} if day else {}}


def test_a_guessed_page_counts_only_when_its_product_is_the_games_version():
    day, today = date(2026, 12, 9), date(2026, 12, 8)
    good = ok("HACPBLLMA", "Wish Upon a Llama", "2026-12-09")
    assert C.accept_guess(good, llama(), "NS", day, today) == good
    # No name or day on the page: its address alone.
    assert C.accept_guess(ok("HACPBLLMA"), llama(), "NS", day, today)["status"] == "ok"
    missing = {"status": "missing", "codes": []}
    # Another game with the same name, out years before: not this one.
    assert C.accept_guess(ok("HACPBLLMA", "Wish Upon a Llama", "2019-03-01"), llama(), "NS", day, today) == missing
    assert C.accept_guess(ok("HACPBLLMA", "Wish Upon a Llama", "2019-03-01"), llama(), "NS", None, today) == missing
    assert C.accept_guess(ok("HACPBLLMA", "Wish Upon a Llama", "2027-06-01"), llama(), "NS", None, today)["status"] == "ok"
    # Another title at that address.
    assert C.accept_guess(ok("HACPBLLMA", "Llama Party Deluxe"), llama(), "NS", day, today) == missing
    # The other hardware's product.
    assert C.accept_guess(ok("BEEPBLLMA", "Wish Upon a Llama"), llama(), "NS", day, today) == missing
    assert C.accept_guess(ok("HACPBLLMA", "Wish Upon a Llama"), llama(), "NS2", day, today) == missing
    # A Switch 2 Edition is the game's Switch 2 version; an alias names the game too.
    edition = ok("BEEPBLLMA", "Wish Upon a Llama - Nintendo Switch 2 Edition")
    assert C.accept_guess(edition, llama(), "NS2", day, today) == edition
    aliased = llama(name="Wish Upon A Llama: Starry Night", alternative_names=[{"name": "Wish Upon A Llama"}])
    assert C.accept_guess(good, aliased, "NS", day, today) == good
    # No answer stays no answer.
    assert C.accept_guess({"status": "unavailable", "codes": None}, llama(), "NS", day, today)["status"] == "unavailable"
    # A DLC's page has no full game's code: no product there.
    dlc = [{"urlKey": "wish-upon-a-llama-switch", "productCode": "HACMBLLMA", "name": "Wish Upon a Llama"}]
    assert C.NintendoCodeClient(Session(Response(text=page(dlc), url=LLAMA)), sleep=lambda _: None).read(LLAMA) == missing


def test_a_guessed_page_is_looked_for_until_a_month_after_its_versions_day():
    raw, guessed = llama(), {LLAMA: "NS"}
    day = date(2026, 12, 9)
    # New: read at once, whenever the day is.
    for days in ({"NS": day}, {"NS": None}, {"NS": date(2027, 6, 1)}):
        assert C.due_links(raw, None, date(2026, 12, 8), guessed, days) == [LLAMA]
    # Not looked for (another shop): not read.
    assert C.due_links(raw, None, date(2026, 12, 8), {}, {"NS": day}) == []
    nothing = C.merge(None, raw, {LLAMA: {"status": "missing", "codes": []}}, CHECKED, guessed)
    assert nothing == {"igdb_id": 7, "links": {LLAMA: {"codes": [], "languages": {}, "applications": {}, "nsuids": {},
                                                       "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.validated_state(raw, nothing, CHECKED, guessed) == nothing and C.validated_state(raw, nothing, CHECKED) is None
    checked = date(2026, 12, 5)
    # Within 14 days of the day: daily, also after it, until 30 days after.
    assert C.due_links(raw, nothing, checked, guessed, {"NS": day}) == []
    assert C.due_links(raw, nothing, date(2026, 12, 6), guessed, {"NS": day}) == [LLAMA]
    assert C.due_links(raw, nothing, date(2027, 1, 8), guessed, {"NS": day}) == [LLAMA]
    assert C.due_links(raw, nothing, date(2027, 1, 9), guessed, {"NS": day}) == []
    # Further away, or with no day: every 3 days.
    for days in ({"NS": date(2027, 6, 1)}, {"NS": None}):
        assert C.due_links(raw, nothing, date(2026, 12, 7), guessed, days) == []
        assert C.due_links(raw, nothing, date(2026, 12, 8), guessed, days) == [LLAMA]
    # No answer: the next day.
    failed = C.merge(nothing, raw, {LLAMA: {"status": "unavailable", "codes": None}}, "2026-12-06T00:30:00Z", guessed)
    assert C.due_links(raw, failed, date(2026, 12, 6), guessed, {"NS": date(2027, 6, 1)}) == []
    assert C.due_links(raw, failed, date(2026, 12, 7), guessed, {"NS": date(2027, 6, 1)}) == [LLAMA]
    # Found, with its languages: kept, not read again.
    found = C.merge(nothing, raw, {LLAMA: read("ok", ["HACPBLLMA"])}, "2026-12-06T00:30:00Z", guessed)
    assert C.due_links(raw, found, date(2026, 12, 7), guessed, {"NS": day}) == []
    assert C.codes(found) == {"BLLMA"} and C.store_links(found) == {"NS": LLAMA}


def test_the_versions_store_page_is_the_first_page_with_its_hardware():
    raw = game(HELA, name="Hela")
    state = {"igdb_id": 1, "links": {
        HELA: {"codes": ["BEEPAA2RA"], "languages": {}, "checked_at": CHECKED, "attempted_at": CHECKED},
        LLAMA: {"codes": ["HACPAA2RB"], "languages": {}, "checked_at": CHECKED, "attempted_at": CHECKED},
        LLAMA_2: {"codes": ["BEEPAA2RC"], "languages": {}, "checked_at": CHECKED, "attempted_at": CHECKED},
        LLAMA_EDITION: {"codes": [], "languages": {}, "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.store_links(state) == {"NS2": HELA, "NS": LLAMA}
    assert C.store_links(None) == {} and C.validated_state(raw, state, CHECKED)["links"] == {HELA: state["links"][HELA]}
    assert C.us_store_page(LLAMA) and C.us_store_page("https://nintendo.com/us/store/products/x-switch")
    assert not any(C.us_store_page(url) for url in ("https://www.nintendo.com/games/detail/x-switch/",
                                                     "https://www.nintendo.com/en-gb/Games/x.html",
                                                     "http://www.nintendo.com/us/store/products/x-switch/", None))


def test_a_stored_guessed_page_must_hold_its_versions_product():
    guessed = {LLAMA: "NS", LLAMA_2: "NS2"}
    state = C.merge(None, llama(), {LLAMA: read("ok", ["HACPBLLMA"]), LLAMA_2: read("ok", ["BEEPBLLMA"])},
                    CHECKED, guessed)
    assert C.validated_state(llama(), state, CHECKED, guessed) == state
    forged = deepcopy(state)
    forged["links"][LLAMA]["codes"] = ["BEEPBLLMA"]
    forged["links"][LLAMA]["languages"] = {}
    assert C.validated_state(llama(), forged, CHECKED, guessed)["links"] == {LLAMA_2: state["links"][LLAMA_2]}


# Program IDs (2026-12-10, ticket 任天堂港日eShop程式ID對應): Chained Beasts' US page, The Séance of Blake Manor's.
CHAINED = "https://www.nintendo.com/us/store/products/chained-beasts-switch/"


def test_the_pages_own_product_gives_its_program_id():
    products = [{"urlKey": "chained-beasts-switch", "productCode": "HACPBTXSA", "applicationId": "0100b04026946000"},
                {"urlKey": "other-switch", "productCode": "HACPAAAAA", "applicationId": "0100000000000001"}]
    found = C.parse_product(page(products, slug="chained-beasts-switch"), CHAINED)
    assert found["applications"] == {"HACPBTXSA": "0100b04026946000"}
    # Not a program ID: left out, the code kept.
    for value in (None, 12, "0100B04026946000", "0200b04026946000", "0100b0402694600", "0100b04026946000 "):
        product = [{"urlKey": "chained-beasts-switch", "productCode": "HACPBTXSA", "applicationId": value}]
        found = C.parse_product(page(product, slug="chained-beasts-switch"), CHAINED)
        assert found["codes"] == ["HACPBTXSA"] and found["applications"] == {}


def test_a_page_with_a_code_read_before_program_ids_were_kept_is_read_once_more():
    raw = game(HELA)
    old = {"igdb_id": 1, "links": {HELA: {"codes": ["BEEPAA2RA"], "languages": {"BEEPAA2RA": HITMAN},
                                          "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.validated_state(raw, old, CHECKED) == old and C.due_links(raw, old, TODAY) == [HELA]
    later = "2026-12-10T00:30:00Z"
    read_again = C.merge(old, raw, {HELA: {**read("ok", ["BEEPAA2RA"], {"BEEPAA2RA": HITMAN}),
                                            "applications": {"BEEPAA2RA": "0400416026c2a000"}, "nsuids": {}}}, later)
    assert read_again["links"][HELA]["applications"] == {"BEEPAA2RA": "0400416026c2a000"}
    assert C.validated_state(raw, read_again, later) == read_again
    assert C.due_links(raw, read_again, date(2027, 6, 1)) == []
    # A product without a program ID (DLC, a bundle) is read once too, then not again.
    bare = C.merge(old, raw, {HELA: read("ok", ["BEEPAA2RA"], {"BEEPAA2RA": HITMAN})}, later)
    assert bare["links"][HELA]["applications"] == {} and C.due_links(raw, bare, date(2027, 6, 1)) == []


@pytest.mark.parametrize("forge", [
    lambda entry: entry.update(applications={"HACPAAAAA": "0400416026c2a000"}),
    lambda entry: entry.update(applications={"BEEPAA2RA": "0400416026C2A000"}),
    lambda entry: entry.update(applications={"BEEPAA2RA": 400416026}),
    lambda entry: entry.update(applications=["0400416026c2a000"]),
])
def test_a_stored_program_id_that_does_not_hold_up_drops_the_read(forge):
    state = C.merge(None, game(HELA), {HELA: {**read("ok", ["BEEPAA2RA"]),
                                               "applications": {"BEEPAA2RA": "0400416026c2a000"}, "nsuids": {}}}, CHECKED)
    assert C.validated_state(game(HELA), state, CHECKED) == state
    forge(state["links"][HELA])
    assert C.validated_state(game(HELA), state, CHECKED) is None


def test_each_versions_own_program_ids_by_hardware():
    other = "https://www.nintendo.com/us/store/products/other-switch/"
    state = {"igdb_id": 1, "links": {
        HELA: {"codes": ["BEEPAA2RA"], "languages": {}, "applications": {"BEEPAA2RA": "0400416026c2a000"}, "nsuids": {},
               "checked_at": CHECKED, "attempted_at": CHECKED},
        other: {"codes": ["HACPBTXSA"], "languages": {}, "applications": {"HACPBTXSA": "0100b04026946000"}, "nsuids": {},
                "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.version_applications(state) == {"NS2": ["0400416026c2a000"], "NS": ["0100b04026946000"]}
    # A Nintendo Switch 2 Edition's page: a Switch 2 product code with the Switch game's program ID,
    # which leads to the Switch product. No Switch 2 version's own.
    edition = {"igdb_id": 1, "links": {HELA: {"codes": ["BEEPAZ3HA"], "languages": {},
                                              "applications": {"BEEPAZ3HA": "010074f013262000"}, "nsuids": {},
                                              "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.version_applications(edition) == {} and C.version_applications(None) == {}


def test_the_pages_own_product_gives_its_us_product_id_and_an_older_read_is_repeated_once():
    products = [{"urlKey": "chained-beasts-switch", "productCode": "HACPBTXSA", "nsuid": "70010000115287"},
                {"urlKey": "other-switch", "productCode": "HACPAAAAA", "nsuid": "70010000000001"}]
    assert C.parse_product(page(products, slug="chained-beasts-switch"), CHAINED)["nsuids"] == {"HACPBTXSA": "70010000115287"}
    # A DLC's or a malformed ID: left out.
    for value in (None, 70010000115287, "70050000077649", "7001000011528"):
        product = [{"urlKey": "chained-beasts-switch", "productCode": "HACPBTXSA", "nsuid": value}]
        assert C.parse_product(page(product, slug="chained-beasts-switch"), CHAINED)["nsuids"] == {}
    raw = game(CHAINED)
    old = {"igdb_id": 1, "links": {CHAINED: {"codes": ["HACPBTXSA"], "languages": {"HACPBTXSA": ["English"]}, "applications": {},
                                             "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.validated_state(raw, old, CHECKED) == old and C.due_links(raw, old, TODAY) == [CHAINED]
    again = C.merge(old, raw, {CHAINED: {**read("ok", ["HACPBTXSA"], {"HACPBTXSA": ["English"]}),
                                         "nsuids": {"HACPBTXSA": "70010000115287"}}}, "2026-12-23T00:30:00Z")
    assert C.version_nsuids(again) == {"NS": "70010000115287"} and C.version_nsuids(old) == {} and C.version_nsuids(None) == {}
    assert C.validated_state(raw, again, "2026-12-23T00:30:00Z") == again and C.due_links(raw, again, date(2027, 6, 1)) == []
    for forged in ({"HACPAAAAA": "70010000115287"}, {"HACPBTXSA": "1"}, []):
        again["links"][CHAINED]["nsuids"] = forged
        assert C.validated_state(raw, again, "2026-12-23T00:30:00Z") is None
    # Two pages with two products for one version: neither.
    other = "https://www.nintendo.com/us/store/products/other-switch/"
    assert C.version_nsuids({"links": {url: {"codes": [], "nsuids": {"HACPBTXSA": nsuid}} for url, nsuid in (
        (CHAINED, "70010000115287"), (other, "70010000115288"))}}) == {}
