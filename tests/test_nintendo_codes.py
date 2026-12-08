"""Software codes from the US eShop pages IGDB links (nintendo_codes)."""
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
    assert client.read(HELA) == {"status": "ok", "codes": ["BEEPAA2RA"], "languages": {}}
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
        HELA: {"codes": ["BEEPAA2RA"], "languages": {"BEEPAA2RA": ["English"]}, "checked_at": CHECKED,
               "attempted_at": CHECKED},
        other: {"codes": [], "languages": {}, "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.codes(state) == {"AA2RA"} and C.validated_state(raw, state, CHECKED) == state
    # The code (with its languages) is never read again; a page without one is, after a week.
    assert C.due_links(raw, state, date(2026, 12, 11)) == []
    assert C.due_links(raw, state, date(2026, 12, 12)) == [other]
    # A read without an answer keeps what was known and is repeated the next day.
    later = "2026-12-12T00:30:00Z"
    kept = C.merge(state, raw, {other: read("unavailable")}, later)
    assert kept["links"][other] == {"codes": [], "languages": {}, "checked_at": CHECKED, "attempted_at": later}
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
        "games_with_codes": 2, "games_with_languages": 1}


# The US eShop's language names, as its pages list them (Super Mario Odyssey's 「Supported languages」).
ODYSSEY = ["Japanese", "British English", "French", "German", "Italian", "Spanish", "Dutch", "Russian",
           "Simplified Chinese", "Latin American Spanish", "Canadian French", "Traditional Chinese", "American English"]
HITMAN = ["Japanese", "English", "Spanish", "French", "German", "Italian", "Russian", "Polish"]


def test_the_pages_own_product_lists_its_languages():
    products = [{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": "BEEPAA2RA", "supportedLanguages": HITMAN},
                {"urlKey": "other-switch", "productCode": "HACPAAAAA", "supportedLanguages": ["Korean"]}]
    assert C.parse_product(page(products), HELA) == {"codes": ["BEEPAA2RA"], "languages": {"BEEPAA2RA": HITMAN}}
    # No list, an empty one or one that does not hold up: the code alone.
    for value in (None, [], "English", ["English", 3], ["x" * 61], ["English"] * (C.MAX_LANGUAGES + 1)):
        product = [{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": "BEEPAA2RA", "supportedLanguages": value}]
        assert C.parse_product(page(product), HELA) == {"codes": ["BEEPAA2RA"], "languages": {}}
    # Names once each, as the page gives them.
    product = [{"urlKey": "hela-of-mice-and-magic-switch-2", "productCode": "BEEPAA2RA",
                "supportedLanguages": [" English ", "English", "French"]}]
    assert C.parse_product(page(product), HELA)["languages"] == {"BEEPAA2RA": ["English", "French"]}
    assert C.parse_product("<html></html>", HELA) is None
    client = C.NintendoCodeClient(Session(Response(text=page(products))), sleep=lambda _: None)
    assert client.read(HELA) == {"status": "ok", "codes": ["BEEPAA2RA"], "languages": {"BEEPAA2RA": HITMAN}}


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
    assert gone["links"][HELA] == {"codes": ["BEEPAA2RA"], "languages": {}, "checked_at": later, "attempted_at": later}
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
