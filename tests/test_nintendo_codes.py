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
    assert client.read(HELA) == {"status": "ok", "codes": ["BEEPAA2RA"]}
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


def read(status, codes=None):
    return {"status": status, "codes": codes if codes is not None else ([] if status == "missing" else None)}


def test_a_code_is_kept_while_igdb_links_the_page_and_others_are_read_again():
    other = "https://www.nintendo.com/us/store/products/other-switch/"
    raw = game(HELA, other)
    assert C.due_links(raw, None, TODAY) == [HELA, other]
    state = C.merge(None, raw, {HELA: read("ok", ["BEEPAA2RA"]), other: read("missing")}, CHECKED)
    assert state == {"igdb_id": 1, "links": {
        HELA: {"codes": ["BEEPAA2RA"], "checked_at": CHECKED, "attempted_at": CHECKED},
        other: {"codes": [], "checked_at": CHECKED, "attempted_at": CHECKED}}}
    assert C.codes(state) == {"AA2RA"} and C.validated_state(raw, state, CHECKED) == state
    # The code is never read again; a page without one is, after a week.
    assert C.due_links(raw, state, date(2026, 12, 11)) == []
    assert C.due_links(raw, state, date(2026, 12, 12)) == [other]
    # A read without an answer keeps what was known and is repeated the next day.
    later = "2026-12-12T00:30:00Z"
    kept = C.merge(state, raw, {other: read("unavailable")}, later)
    assert kept["links"][other] == {"codes": [], "checked_at": CHECKED, "attempted_at": later}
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
    assert C.summary(2, [read("ok", ["BEEPAA2RA"]), read("missing")], [state, None], 2) == {
        "source": C.SOURCE, "due_count": 2, "request_count": 2, "outcomes": {"ok": 1, "missing": 1},
        "games_with_codes": 1}
