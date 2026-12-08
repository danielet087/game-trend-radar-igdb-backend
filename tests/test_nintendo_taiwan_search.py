"""Nintendo Taiwan's site search: every Switch and Switch 2 product it lists."""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from nintendo_backend import nintendo_taiwan_search as Q

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "nintendo_tw_search.json").read_text(encoding="utf-8"))
ITEMS = FIXTURE["items"]
PIXEL, METAPHOR, POKEMON = "70010000107173", "70010000105918", "70010000094237"


def by_nsuid(entries):
    return {entry["nsuid"]: entry for entry in entries}


def test_the_products_in_the_schedules_shape_with_their_languages():
    entries = Q.parse_items(ITEMS)
    found = by_nsuid(entries)
    assert found[PIXEL] == {"platform": "NS", "title": "像素英雄大混戰 Plus", "date": "2026-11-30", "undecided": False,
                            "nsuid": PIXEL, "publisher": "oneoreight", "section": "search", "chinese": False,
                            "languages": ["en", "ja", "zh-Hans", "zh-Hant"], "code": "BQ4FA"}
    assert (found[METAPHOR]["platform"], found[METAPHOR]["date"]) == ("NS2", "2026-11-12")
    # The earlier of the 盒裝版 and 下載版 days, not the later "release" day; a list of one script stays as it is.
    assert (found[POKEMON]["date"], found[POKEMON]["languages"]) == ("2025-10-16", ["zh-Hant"])
    # A Switch 2 Edition is a Switch 2 product, with the Switch game's code.
    assert (found["70010000099368"]["platform"], found["70010000099368"]["code"]) == ("NS2", "ALZLA")
    assert found[POKEMON]["code"] == "ALZLA"
    # A day not set yet (a month) is no day, and the site says so (undecided, 2026-12-07);
    # a stamp's own calendar day counts, not its time.
    assert (found["70010000133760"]["date"], found["70010000133760"]["undecided"]) == (None, True)
    disney = next(entry for entry in entries if entry["title"].startswith("迪士尼奇幻島"))
    assert disney["date"] == "2023-07-28" and disney["title"] == "迪士尼奇幻島：米奇與好朋友大冒險"
    # A demo is not a game on sale.
    assert "70010000033105" not in found and len(entries) == 7


def test_a_list_with_a_name_it_does_not_know_is_no_list():
    assert Q.languages(["Traditional Chinese", "English", "English"]) == ["zh-Hant", "en"]
    for names in (["English", "Klingon"], [], None, "English", ["English", 1]):
        assert Q.languages(names) is None


@pytest.mark.parametrize("changes", [
    {"region": "hong_kong"}, {"hardwareCategory": "Nintendo 3DS"}, {"category": ["體驗版"]}, {"category": "下載版"},
    {"title": ""}, {"title": "x" * 241}, {"title": None},
])
def test_an_entry_that_is_not_a_taiwan_switch_game_is_left_out(changes):
    assert Q.parse_items([{**ITEMS[0], **changes}]) == []


def test_an_odd_title_id_day_or_code_is_none():
    [entry] = Q.parse_items([{**ITEMS[0], "nsuid": "7001", "releaseDateDownload": "2026-11-31T00:00:00Z",
                              "releaseDate": "2026/11/30", "softCode": "bc7v"}])
    assert entry["nsuid"] is None and entry["date"] is None and entry["code"] is None
    for value in ("bc7va1", "bc-va", "", None, 12345):
        assert Q.software_code(value) is None
    assert Q.software_code("bq4fa") == "BQ4FA"


def test_the_page_for_a_title_is_the_sites_search():
    url = Q.page_url("像素英雄大混戰 Plus")
    parts = urlsplit(url)
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "www.nintendo.com", "/tw/search")
    assert parse_qs(parts.query) == {"k": ["像素英雄大混戰 Plus"]}


class Response:
    def __init__(self, status=200, document=None, text=None):
        self.status_code = status
        self.content = (text if text is not None else json.dumps(document)).encode("utf-8")

    def json(self):
        return json.loads(self.content.decode("utf-8"))


class Session:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def page(items, total, more):
    return Response(document={"items": items, "total": total, "more": more})


def client(replies):
    pauses = []
    return Q.NintendoTaiwanSearchClient(Session(replies), pause=1.5, sleep=pauses.append), pauses


def test_every_page_is_read_and_they_must_add_up():
    reader, pauses = client([page(ITEMS[:5], 8, True), page(ITEMS[5:], 8, False)])
    found = reader.fetch()
    assert found["status"] == "ok" and len(found["entries"]) == 7
    assert reader.request_count == 2 and pauses == [1.5]
    calls = reader.session.calls
    assert [call[0] for call in calls] == [Q.API_URL, Q.API_URL]
    assert [call[1]["params"] for call in calls] == [
        {"k": "Switch", "directory": "software", "size": 1000, "p": 1},
        {"k": "Switch", "directory": "software", "size": 1000, "p": 2}]
    assert all(call[1]["allow_redirects"] is False for call in calls)


@pytest.mark.parametrize("replies,status", [
    ([page(ITEMS[:5], 8, True), page(ITEMS[5:], 9, False)], "unavailable"),  # The total moved.
    ([page(ITEMS[:5], 9, False)], "unavailable"),  # Fewer than the total.
    ([page([], 0, False)], "unavailable"),
    ([page(ITEMS[:5], 8, True), Response(429)], "rate_limited"),
    ([Response(500)], "unavailable"),
    ([Response(text="<html>")], "unavailable"),
    ([Response(document={"items": ITEMS, "total": "8", "more": False})], "unavailable"),
    ([Response(document=[])], "unavailable"),
    ([page(ITEMS[:5], 8, True), requests.ConnectionError()], "unavailable"),
    ([page(ITEMS[:1], 8, True)] * Q.MAX_PAGES, "unavailable"),  # More pages than it may read.
])
def test_a_read_that_did_not_get_everything_gives_nothing(replies, status):
    reader, _ = client(replies)
    assert reader.fetch() == {"status": status, "entries": None}
