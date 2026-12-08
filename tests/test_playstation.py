from copy import deepcopy
import json

import pytest
import requests

from nintendo_backend import playstation as ps

PRODUCT = "HP0001-PPSA12345_00-BASEGAME00000000"
URL = "https://store.playstation.com/en-tw/product/" + PRODUCT


def metadata(**changes):
    product = {"id": PRODUCT, "__typename": "Product", "name": "A game (English/Chinese Ver.)",
        "invariantName": "A game", "platforms": ["PS5"], "concept": {"__ref": "Concept:10000001"},
        "edition": {"name": "", "type": "STANDARD"}, "storeDisplayClassification": "FULL_GAME",
        "topCategory": "GAME", "type": "GAME", "releaseDate": "2027-03-01T16:00:00Z",
        "screenLanguagesByPlatform": [
            {"platform": "PS4", "screenLanguages": [{"value": "Chinese (Simplified)"}]},
            {"platform": "PS5", "screenLanguages": [{"value": "Chinese (Traditional)"}, {"value": "English"}]}]}
    product.update(changes)
    return product


def html(product=None, locale="en-tw", extra=None):
    doc = {"args": {"productId": PRODUCT}, "overrides": {"locale": locale},
           "cache": {"Product:" + PRODUCT: product or metadata()}}
    body = '<script type="application/json">' + json.dumps(doc) + '</script>'
    if extra is not None:
        body += '<script type="application/json">' + json.dumps(extra) + '</script>'
    return body


def test_exact_native_store_metadata_uses_taiwan_day_and_ps5_languages():
    original = metadata()
    result = ps.parse_store_metadata(html(original), URL)
    assert result["date"] == "2027-03-02" and result["release_time_utc"] == "2027-03-01T16:00:00Z"
    assert result["region"] == "taiwan" and result["product_id"] == PRODUCT
    assert result["source_url"] == URL.replace("en-tw", "zh-hant-tw")
    assert result["supported_languages"] == ["zh-Hant", "en"] and result["complete"] is True
    assert original == metadata()


def test_concept_metadata_is_scoped_to_its_exact_product_and_concept():
    url = "https://store.playstation.com/en-tw/concept/10000001"
    assert ps.parse_store_metadata(html(), url)["product_id"] == PRODUCT
    assert ps.parse_store_metadata(html(), url.replace("10000001", "10000002")) is None


def test_generic_chinese_suffix_retains_unknown_scripts_when_language_metadata_is_empty():
    # 「(English/Chinese Ver.)」 lists English and Chinese without a script (2026-12-06: 「Ver.」 is read).
    product = metadata(screenLanguagesByPlatform=[{"platform": "PS5", "screenLanguages": []}])
    result = ps.parse_store_metadata(html(product), URL)
    assert result["supported_languages"] == ["en", "zh"] and result["complete"] is False
    assert result["evidence_type"] == "official_product_languages"
    alone = ps.parse_store_metadata(html({**product, "name": "A game (Chinese Ver.)"}), URL)
    assert alone["supported_languages"] == ["zh"] and alone["evidence_type"] == "official_chinese_unspecified"


def test_explicit_chinese_script_names_in_exact_native_product_title_are_positive_partial_evidence():
    product = metadata(name="A game (Simplified Chinese, English, Korean, Japanese, Traditional Chinese)",
                       screenLanguagesByPlatform=[{"platform": "PS5", "screenLanguages": []}])
    result = ps.parse_store_metadata(html(product), URL)
    assert result["supported_languages"] == ["zh-Hans", "en", "ko", "ja", "zh-Hant"]
    assert result["complete"] is False and result["evidence_type"] == "official_product_languages"


def test_store_title_trademark_does_not_change_exact_game_identity():
    result = ps.parse_store_metadata(html(metadata(name="A game™ (English/Chinese Ver.)", invariantName="A game®")), URL)
    assert result["product_id"] == PRODUCT


def test_ps4_general_or_unsupported_language_names_do_not_become_ps5_complete_evidence():
    product = metadata(name="A game", screenLanguagesByPlatform=[
        {"platform": "PS4", "screenLanguages": ["Chinese (Traditional)"]}])
    result = ps.parse_store_metadata(html(product), URL)
    assert result["supported_languages"] == [] and result["complete"] is False
    product["screenLanguagesByPlatform"] = [{"platform": "PS5", "screenLanguages": ["Unknown Language"]}]
    assert ps.parse_store_metadata(html(product), URL)["complete"] is False


@pytest.mark.parametrize("changes", [
    {"edition": {"name": "Digital Deluxe Edition", "type": "DELUXE"}},
    {"edition": {"name": "", "type": "DELUXE"}}, {"edition": {"name": "", "type": "PREMIUM"}},
    {"storeDisplayClassification": "PREMIUM_EDITION"}, {"storeDisplayClassification": "DEMO"},
    {"storeDisplayClassification": "ADD_ON"}, {"topCategory": "ADD_ON"},
    {"platforms": ["PS4"]}, {"id": "HP0001-PPSA12345_00-DIFFERENT0000000"},
])
def test_an_edition_demo_addon_or_other_platform_is_not_the_game(changes):
    assert ps.parse_store_metadata(html(metadata(**changes)), URL) is None


def test_missing_timezone_never_becomes_official_calendar_day():
    result = ps.parse_store_metadata(html(metadata(releaseDate="2027-03-01T16:00:00")), URL)
    assert "date" not in result and "release_time_utc" not in result


def test_conflicting_exact_product_metadata_is_rejected_but_partial_editions_merge():
    extra = {"args": {"productId": PRODUCT}, "overrides": {"locale": "en-tw"},
        "cache": {"Product:" + PRODUCT: {"id": PRODUCT, "__typename": "Product", "releaseDate": "2027-03-02T16:00:00Z"}}}
    assert ps.parse_store_metadata(html(extra=extra), URL) is None
    extra["cache"]["Product:" + PRODUCT].pop("releaseDate")
    extra["cache"]["Product:" + PRODUCT]["edition"] = {"name": "", "features": ["A game"]}
    assert ps.parse_store_metadata(html(extra=extra), URL)["date"] == "2027-03-02"


@pytest.mark.parametrize("url", [
    URL.replace("en-tw", "en-us"), URL.replace("https:", "http:"),
    URL.replace("store.playstation.com", "store.playstation.com.evil.test"),
    URL.replace("https://", "https://user@"), URL + "?secret=value", URL + "#other",
    URL.replace("store.playstation.com", "store.playstation.com:443"),
])
def test_unsafe_or_nonregional_urls_are_not_evidence(url):
    assert ps.official_url(url) is None
    assert ps.parse_store_metadata(html(), url) is None


class Response:
    def __init__(self, text=None, status=200, url=URL):
        self.status_code, self.url = status, url
        self.text = text or html()
        self.content = self.text.encode()


class Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def game(**changes):
    raw = {"id": 123, "name": "A game", "platforms": [{"id": 167}],
           "websites": [{"url": URL.replace("en-tw", "en-us")}], "hypes": 40}
    raw.update(changes)
    return raw


def test_investigation_uses_exact_id_regional_request_caches_and_never_mutates_source():
    rows = [game(), game(id=124)]
    original = deepcopy(rows)
    session = Session([Response()])
    report = ps.PlayStationStoreClient(session).investigate(rows)
    assert rows == original and report["request_count"] == 1
    assert session.calls == [(URL, {"timeout": 5, "allow_redirects": False})]
    assert report["games"]["igdb:123"]["status"] == "confirmed_product"
    assert report["games"]["igdb:124"]["evidence"]["product_id"] == PRODUCT


def test_the_store_number_igdb_links_is_the_game_whatever_the_names_say():
    # The owner, 2026-12-05: 「就不用名稱對應 只用商品編號」.
    for product in (metadata(name="A.O.T. 3 (English)", invariantName="A.O.T. 3"),
                    metadata(name="進擊的巨人３ (簡體中文, 英文)", invariantName=None),
                    metadata(edition={"name": "Coral Island", "type": None})):
        assert ps.parse_store_metadata(html(product), URL)["product_id"] == PRODUCT
    session = Session([Response(html(metadata(name="A.O.T. 3 (English)", invariantName="A.O.T. 3")))])
    report = ps.PlayStationStoreClient(session).investigate([game(name="Attack on Titan 3")])
    assert report["games"]["igdb:123"]["status"] == "confirmed_product"


def test_hong_kong_fallback_remains_hong_kong_evidence():
    hk_url = URL.replace("en-tw", "en-hk")
    session = Session([Response(status=404), Response(html(locale="en-hk"), url=hk_url)])
    report = ps.PlayStationStoreClient(session).investigate([game()])
    evidence = report["games"]["igdb:123"]["evidence"]
    assert evidence["region"] == "hong_kong" and "/zh-hant-hk/" in evidence["source_url"]


@pytest.mark.parametrize("response", [Response(status=429), Response(status=302),
    Response(url="https://www.example.com"), requests.Timeout("transport details")])
def test_failed_transport_redirect_limit_or_timeout_retains_unknown(response, monkeypatch):
    monkeypatch.setattr(ps, "MAX_PAGES", 1)
    report = ps.PlayStationStoreClient(Session([response])).investigate([game()])
    assert report["games"]["igdb:123"]["evidence"] is None
    assert report["request_count"] == 1


def test_bounded_request_and_elapsed_time_stop_investigation(monkeypatch):
    monkeypatch.setattr(ps, "MAX_PAGES", 1)
    rows = [game(), game(id=124, websites=[{"url": URL.replace(PRODUCT, "HP0001-PPSA12345_00-DIFFERENT0000000")}])]
    session = Session([Response()])
    report = ps.PlayStationStoreClient(session).investigate(rows)
    assert report["request_count"] == 1 and report["games"]["igdb:124"]["status"] == "budget_exhausted"
    ticks = iter([0, ps.DEADLINE_SECONDS + 1, ps.DEADLINE_SECONDS + 2])
    monkeypatch.setattr(ps.time, "monotonic", lambda: next(ticks))
    session = Session([])
    assert ps.PlayStationStoreClient(session).investigate([game()])["request_count"] == 0


def test_taiwan_outcome_tells_an_answer_from_an_error():
    report = ps.PlayStationStoreClient(Session([Response()])).investigate([game()])
    taiwan = report["games"]["igdb:123"]["taiwan"]
    assert taiwan["outcome"] == "confirmed" and taiwan["url"] == URL and taiwan["urls"] == [URL] and taiwan["listed"]
    assert taiwan["evidence"]["release_time_utc"] == "2027-03-01T16:00:00Z"
    hk_url = URL.replace("en-tw", "en-hk")
    # The Taiwan store does not have the item (404 or a redirect): an answer, even when Hong Kong does.
    for status in (404, 302):
        session = Session([Response(status=status), Response(html(locale="en-hk"), url=hk_url)])
        row = ps.PlayStationStoreClient(session).investigate([game()])["games"]["igdb:123"]
        assert row["taiwan"] == {"outcome": "unconfirmed", "urls": [URL], "url": None, "listed": False, "evidence": None}
        assert row["evidence"]["region"] == "hong_kong"
    # A page without the game itself (only its demo) is an answer too: the store has the item.
    other = ps.PlayStationStoreClient(Session([Response(html(metadata(storeDisplayClassification="DEMO", topCategory="DEMO"))),
                                               Response(status=404)])).investigate([game()])
    assert other["games"]["igdb:123"]["taiwan"]["outcome"] == "unconfirmed" and other["games"]["igdb:123"]["taiwan"]["listed"]
    # A server error, a timeout, the request budget or a rate limit is not.
    for response, outcome in ((Response(status=500), "unavailable"), (requests.Timeout("slow"), "unavailable"),
                              (Response(status=429), "rate_limited")):
        row = ps.PlayStationStoreClient(Session([response, Response(status=404)])).investigate([game()])["games"]["igdb:123"]
        assert row["taiwan"]["outcome"] == outcome and row["taiwan"]["evidence"] is None and not row["taiwan"]["listed"]
    assert ps.PlayStationStoreClient(Session([])).investigate([game(websites=[])])["games"]["igdb:123"]["taiwan"]["outcome"] == "no_url"


def test_taiwan_outcome_records_a_stopped_round():
    session = Session([Response(status=429)])
    report = ps.PlayStationStoreClient(session).investigate([game(), game(id=124)])
    assert [row["taiwan"]["outcome"] for row in report["games"].values()] == ["rate_limited", "rate_limited"]


def test_no_store_link_or_non_ps5_game_requires_no_request():
    session = Session([])
    report = ps.PlayStationStoreClient(session).investigate([game(websites=[]), game(id=124, platforms=[{"id": 130}])])
    assert session.calls == [] and set(report["games"]) == {"igdb:123"}
    assert report["games"]["igdb:123"]["status"] == "no_exact_store_url"


def test_store_429_stops_this_round_instead_of_trying_other_products_or_regions():
    session = Session([Response(status=429)])
    report = ps.PlayStationStoreClient(session).investigate([game(), game(id=124)])
    assert len(session.calls) == report["request_count"] == 1
    assert all(row["status"] == "rate_limited" and row["evidence"] is None for row in report["games"].values())


def test_actual_concept_args_and_vendor_codes_use_displayed_single_native_language_list():
    product = metadata(screenLanguagesByPlatform=[{"platform": "PS5", "screenLanguages": ["ch", "en", "zh"]}])
    doc = {"args": {"conceptId": "10000001"}, "overrides": {"locale": "en-tw"},
           "cache": {"Product:" + PRODUCT: product}}
    body = '<script type="application/json">' + json.dumps(doc) + '</script>' \
           '<dd data-qa="gameInfo#releaseInformation#subtitles-value">Chinese (Simplified), Chinese (Traditional), English</dd>'
    support = ps.parse_store_metadata(body, "https://store.playstation.com/en-tw/concept/10000001")
    assert support["complete"] is True and support["supported_languages"] == ["zh-Hans", "zh-Hant", "en"]
    product["platforms"] = ["PS4", "PS5"]
    doc["cache"]["Product:" + PRODUCT] = product
    body = '<script type="application/json">' + json.dumps(doc) + '</script>' \
           '<dd data-qa="gameInfo#releaseInformation#subtitles-value">Chinese (Traditional), English</dd>'
    support = ps.parse_store_metadata(body, "https://store.playstation.com/en-tw/concept/10000001")
    assert support["complete"] is False and support["supported_languages"] == ["en", "zh"]


CONCEPT = "10000001"
CONCEPT_URL = "https://store.playstation.com/en-tw/concept/" + CONCEPT


def concept_document():
    return {"args": {"conceptId": CONCEPT}, "overrides": {"locale": "en-tw"},
            "cache": {"Concept:" + CONCEPT: {
                "id": CONCEPT, "__typename": "Concept", "name": "A game", "invariantName": "A game",
                "isAnnounce": True, "defaultProduct": None, "products": [],
                "releaseDate": {"type": "DAY_MONTH_YEAR", "value": "2026-10-13T18:00:00Z"},
                "compatibilityNoticesByPlatform": {"PS5": [{"targetPlatforms": ["PS5"]}]}}}}


def concept_html(doc=None, *, release="13/10/2026 06:00 PM UTC", platform="PS5 Version", extra=None):
    body = '<script type="application/json">' + json.dumps(doc or concept_document()) + '</script>'
    if extra is not None:
        body += '<script type="application/json">' + json.dumps(extra) + '</script>'
    if release is not None:
        body += '<span data-qa="mfe-game-title#release-date">' + release + '</span>'
    if platform is not None:
        body += '<h3 data-qa="mfe-compatibility-notices#notices#notice0#compatTextHeader">' + platform + '</h3>'
    return body


@pytest.mark.parametrize("release,display,date,platform", [
    ("2026-10-13T18:00:00Z", "13/10/2026 06:00 PM UTC", "2026-10-14", "PS5 Version"),
    ("2026-10-13T00:00:00Z", "13/10/2026 12:00 AM UTC", "2026-10-13", "PS5版本"),
])
def test_announced_native_ps5_concept_converts_verified_instant_without_inventing_product_or_languages(
        release, display, date, platform):
    doc = concept_document()
    doc["cache"]["Concept:" + CONCEPT]["releaseDate"]["value"] = release
    original = deepcopy(doc)
    result = ps.parse_store_metadata(concept_html(doc, release=display, platform=platform), CONCEPT_URL)
    assert result is not None
    assert result["concept_id"] == CONCEPT and result["product_id"] is None
    assert result["date"] == date and result["release_time_utc"] == release
    assert result["region"] == "taiwan"
    assert result["source_url"] == CONCEPT_URL.replace("en-tw", "zh-hant-tw")
    assert result["evidence_type"] == "official_concept_release_time"
    assert result["supported_languages"] == [] and result["complete"] is False
    assert doc == original


@pytest.mark.parametrize("mutation", [
    lambda doc: doc["args"].update(conceptId="10000002"),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(id="10000002"),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(__typename="Product"),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].pop("name"),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(isAnnounce=False),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(defaultProduct={"__ref": "Product:" + PRODUCT}),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(products=[{"__ref": "Product:" + PRODUCT}]),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(compatibilityNoticesByPlatform={"PS4": [{"targetPlatforms": ["PS4"]}]}),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(compatibilityNoticesByPlatform={"PS4": [{"targetPlatforms": ["PS4"]}], "PS5": []}),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(compatibilityNoticesByPlatform={"PS5": [{"targetPlatforms": ["PS4"]}]}),
    lambda doc: doc["cache"]["Concept:" + CONCEPT].update(platforms=["PS4"]),
])
def test_announced_concept_requires_the_linked_announced_concept_and_not_another_platforms_version(mutation):
    doc = concept_document()
    mutation(doc)
    assert ps.parse_store_metadata(concept_html(doc), CONCEPT_URL) is None


@pytest.mark.parametrize("release", ["PS4 Version", "PS5 and PS4 Version"])
def test_a_concept_whose_page_shows_only_another_version_is_not_the_ps5_one(release):
    assert ps.parse_store_metadata(concept_html(platform=release), CONCEPT_URL) is None


@pytest.mark.parametrize("notices", [
    None,  # no notices at all (13Z, Danganronpa 2x2, Terranigma list none)
    {"PS4": [], "PS5": [], "Common": [{"type": "NO_OF_PLAYERS", "value": "2"}]},
    {"PS5": [{"targetPlatforms": ["PS5", "PS4"]}]},
])
def test_a_concept_igdb_links_is_the_ps5_version_unless_the_page_says_otherwise(notices):
    # 2026-12-06, the owner: 「目前PS有商店頁 則以PS商店頁為主」. IGDB links the page as the
    # game's; nothing on it says it is only another platform's.
    doc = concept_document()
    if notices is None:
        doc["cache"]["Concept:" + CONCEPT].pop("compatibilityNoticesByPlatform")
    else:
        doc["cache"]["Concept:" + CONCEPT]["compatibilityNoticesByPlatform"] = notices
    headers = None if notices is None or not notices.get("PS5") else "PS5 Version"
    result = ps.parse_store_metadata(concept_html(doc, platform=headers), CONCEPT_URL)
    assert (result["date"], result["release_time_utc"]) == ("2026-10-14", "2026-10-13T18:00:00Z")
    # Generic site wording is no proof either way.
    body = concept_html(doc, platform=None) + "<nav>PS4 Version</nav>"
    assert ps.parse_store_metadata(body, CONCEPT_URL)["date"] == "2026-10-14"


@pytest.mark.parametrize("value,type_,display", [
    ("2026-10-13T18:00:00", "DAY_MONTH_YEAR", "13/10/2026 06:00 PM UTC"),
    ("2026-10-13", "DAY_MONTH_YEAR", "13/10/2026 06:00 PM UTC"),
    ("2026-10-13T18:00:00Z", "DAY_MONTH_YEAR", "13/10/2026 05:00 PM UTC"),
    ("2026-10-13T18:00:00Z", "DAY_MONTH_YEAR", "2026/10/13 05:00 PM UTC"),
    ("2026-10-13T18:00:00Z", "SEASON", None),
    (None, "DAY_MONTH_YEAR", "13/10/2026 06:00 PM UTC"),
])
def test_concept_release_requires_an_aware_cache_instant_that_a_shown_utc_time_agrees_with(value, type_, display):
    doc = concept_document()
    doc["cache"]["Concept:" + CONCEPT]["releaseDate"] = {"type": type_, "value": value}
    assert ps.parse_store_metadata(concept_html(doc, release=display), CONCEPT_URL) is None


@pytest.mark.parametrize("display", ["13/10/2026 06:00 PM UTC", "2026/10/13 06:00 PM UTC"])
def test_a_concept_day_reads_the_shown_utc_time_either_way_round(display):
    # 2026-12-06 (補充3): the English page shows day/month/year, the Chinese one year/month/day
    # (埋谷季: 「2027/3/9 05:00 PM UTC」); the instant is the day in Taiwan time.
    doc = concept_document()
    result = ps.parse_store_metadata(concept_html(doc, release=display), CONCEPT_URL)
    assert (result["date"], result["release_time_utc"], result["evidence_type"]) == (
        "2026-10-14", "2026-10-13T18:00:00Z", "official_concept_release_time")


@pytest.mark.parametrize("display", [None, "13/10/2026", "2026/10/14"])
def test_a_concept_day_needs_the_shown_utc_time(display):
    assert ps.parse_store_metadata(concept_html(concept_document(), release=display), CONCEPT_URL) is None


def test_a_cross_generation_concept_gives_no_day_but_can_say_none():
    # 2026-12-06 (補充3): a page that lists a PS4 version too may show that version's day.
    doc = concept_document()
    doc["cache"]["Concept:" + CONCEPT]["compatibilityNoticesByPlatform"] = {
        "PS4": [{"targetPlatforms": ["PS4"]}], "PS5": [{"targetPlatforms": ["PS5"]}]}
    assert ps.parse_store_metadata(concept_html(doc), CONCEPT_URL) is None
    both = concept_html(concept_document()) + \
        '<h3 data-qa="mfe-compatibility-notices#notices#notice1#compatTextHeader">PS4 Version</h3>'
    assert ps.parse_store_metadata(both, CONCEPT_URL) is None
    # Whirlight: PS4 and PS5, coming soon — no day either way.
    doc["cache"]["Concept:" + CONCEPT]["releaseDate"] = {"type": "COMING_SOON", "value": None}
    result = ps.parse_store_metadata(concept_html(doc, release=None), CONCEPT_URL)
    assert result["release_status"] == "undated"


@pytest.mark.parametrize("type_,value,display", [
    ("COMING_SOON", None, None),            # 奇塔利亞童話 2: 「推出日期尚未決定」
    ("YEAR", "2026-12-31T00:00:00Z", "2026"),  # 歸零巡禮: 「2026」
    ("MONTH_YEAR", "2026-10-13T18:00:00Z", "13/10/2026 06:00 PM UTC"),
    ("QUARTER_YEAR", "2027-03-31T00:00:00Z", None),
])
def test_a_concept_the_store_lists_without_a_day_is_undated(type_, value, display):
    # 2026-12-06, the owner: 「PS商店頁 沒寫日期 那就是日期未定」.
    doc = concept_document()
    doc["cache"]["Concept:" + CONCEPT]["releaseDate"] = {"type": type_, "value": value}
    result = ps.parse_store_metadata(concept_html(doc, release=display), CONCEPT_URL)
    assert result["release_status"] == "undated" and result["store_release_type"] == type_
    assert "date" not in result and "release_time_utc" not in result
    assert result["concept_id"] == CONCEPT and result["product_id"] is None and result["evidence_type"] is None


def test_a_concept_with_no_game_for_sale_yet_gives_its_own_day():
    # Baptiste: the concept lists only its demo, sparsely; the concept's day is the game's.
    doc = concept_document()
    concept = doc["cache"]["Concept:" + CONCEPT]
    concept.update(isAnnounce=False, products=[{"__ref": "Product:" + PRODUCT}],
                   releaseDate={"type": "DAY_MONTH_YEAR", "value": "2027-03-24T15:00:00Z"})
    doc["cache"]["Product:" + PRODUCT] = {"id": PRODUCT, "__typename": "Product", "name": "A game (English)"}
    result = ps.parse_store_metadata(concept_html(doc, release="24/3/2027 03:00 PM UTC"), CONCEPT_URL)
    assert (result["date"], result["concept_id"], result["product_id"]) == ("2027-03-24", CONCEPT, None)
    # Not when the concept sells a game for another platform only.
    doc["cache"]["Product:" + PRODUCT].update(storeDisplayClassification="FULL_GAME", platforms=["PS4"], topCategory="GAME")
    assert ps.parse_store_metadata(concept_html(doc, release="24/3/2027 03:00 PM UTC"), CONCEPT_URL) is None


def test_a_base_game_the_concept_page_lists_without_a_day_takes_the_concepts_day():
    # Metro 2039: IGDB links the concept; its page lists the PS5 game without the
    # product's own day, the concept's is 2027-02-04T16:00Z, 2/5 in Taiwan.
    doc = concept_document()
    doc["cache"]["Concept:" + CONCEPT].update(isAnnounce=False, products=[{"__ref": "Product:" + PRODUCT}],
                                               releaseDate={"type": "DAY_MONTH_YEAR", "value": "2027-02-04T16:00:00Z"})
    doc["cache"]["Product:" + PRODUCT] = metadata()
    doc["cache"]["Product:" + PRODUCT].pop("releaseDate", None)
    html = concept_html(doc, release="4/2/2027 04:00 PM UTC")
    result = ps.parse_store_metadata(html, CONCEPT_URL)
    assert (result["product_id"], result["date"], result["release_time_utc"]) == (PRODUCT, "2027-02-05", "2027-02-04T16:00:00Z")
    # Coming soon: the game has no day.
    doc["cache"]["Concept:" + CONCEPT]["releaseDate"] = {"type": "COMING_SOON", "value": None}
    result = ps.parse_store_metadata(concept_html(doc, release=None), CONCEPT_URL)
    assert result["release_status"] == "undated" and "date" not in result
    # A concept that also lists a PS4-only product: its day may be that one's, so none.
    doc["cache"]["Concept:" + CONCEPT]["releaseDate"] = {"type": "DAY_MONTH_YEAR", "value": "2027-02-04T16:00:00Z"}
    other = "HP0001-CUSA12345_00-BASEGAME00000000"
    doc["cache"]["Concept:" + CONCEPT]["products"].append({"__ref": "Product:" + other})
    doc["cache"]["Product:" + other] = metadata(id=other, platforms=["PS4"], edition={"name": "", "type": None})
    result = ps.parse_store_metadata(concept_html(doc, release="4/2/2027 04:00 PM UTC"), CONCEPT_URL)
    assert result["product_id"] == PRODUCT and "date" not in result and "release_status" not in result


def test_conflicting_concept_release_caches_are_rejected():
    extra = concept_document()
    extra["cache"]["Concept:" + CONCEPT]["releaseDate"]["value"] = "2026-10-14T18:00:00Z"
    assert ps.parse_store_metadata(concept_html(extra=extra), CONCEPT_URL) is None


def test_concept_release_does_not_bypass_ambiguous_existing_product_identity():
    doc = concept_document()
    other_id = "HP0001-PPSA12345_00-DIFFERENT0000000"
    doc["cache"]["Product:" + PRODUCT] = metadata()
    doc["cache"]["Product:" + other_id] = metadata(id=other_id)
    assert ps.parse_store_metadata(concept_html(doc), CONCEPT_URL) is None


CTA = "GameCTA:ADD_TO_CART:ADD_TO_CART:" + PRODUCT + "-H001:OUTRIGHT"


def cta(base=179000, discounted=179000, **changes):
    price = {"__typename": "Price", "basePriceValue": base, "discountedValue": discounted, "currencyCode": "TWD",
             "serviceBranding": ["NONE"], "isTiedToSubscription": False, "isFree": False, "endTime": None}
    price.update(changes)
    return {"type": "ADD_TO_CART", "price": price}


def priced_html(*ctas, refs=None, product=None):
    keys = refs if refs is not None else [CTA if index == 0 else CTA.replace("H001", f"H00{index + 1}") for index in range(len(ctas))]
    product = product or metadata(webctas=[{"__ref": key} for key in keys])
    cache = {key: row for key, row in zip(keys, ctas)}
    # The buttons sit in another document of the same page, as on Sony's pages.
    return html(product, extra={"args": {}, "overrides": {"locale": "en-tw"}, "cache": cache})


def test_a_taiwan_product_page_gives_its_own_purchase_price_in_cents():
    assert ps.parse_store_metadata(priced_html(cta()), URL)["price"] == {
        "currency": "TWD", "status": "onsale", "regular_cents": 179000, "final_cents": 179000, "discount_ends_at": None}
    sale = ps.parse_store_metadata(priced_html(cta(discounted=125300, endTime="1764604740000")), URL)["price"]
    assert (sale["final_cents"], sale["discount_ends_at"]) == (125300, "2025-12-01T15:59:00Z")
    preorder = {**cta(), "type": "PREORDER"}
    assert ps.parse_store_metadata(priced_html(preorder), URL)["price"]["status"] == "preorder"
    free = cta(base=0, discounted=0, isFree=True)
    assert ps.parse_store_metadata(priced_html(free), URL)["price"]["final_cents"] == 0


@pytest.mark.parametrize("ctas", [
    (cta(serviceBranding=["PS_PLUS"], discounted=99000),),     # a member price only
    (cta(isTiedToSubscription=True),),
    (cta(currencyCode="HKD"),),
    (cta(), cta(base=209000, discounted=209000)),               # two prices: no price
    ({**cta(), "type": "UPSELL_PS_PLUS_DISCOUNT"},),
])
def test_member_other_currency_or_conflicting_prices_are_no_price(ctas):
    result = ps.parse_store_metadata(priced_html(*ctas), URL)
    assert result["product_id"] == PRODUCT and "price" not in result


def test_only_the_buttons_the_product_lists_count():
    other = "GameCTA:ADD_TO_CART:ADD_TO_CART:HP0001-PPSA12345_00-DELUXEEDITION000-H001:OUTRIGHT"
    page = priced_html(cta(base=209000, discounted=209000), refs=[other],
                       product=metadata(webctas=[{"__ref": CTA}]))
    assert "price" not in ps.parse_store_metadata(page, URL)
    # A Hong Kong page's price is not a Taiwan price.
    hong_kong = priced_html(cta()).replace("en-tw", "en-hk")
    assert "price" not in ps.parse_store_metadata(hong_kong, URL.replace("en-tw", "en-hk"))


DEMO = "HP0001-PPSA99999_00-DEMO000000000000"
DELUXE = "HP0001-PPSA12345_00-DELUXE0000000000"
CONCEPT_URL = "https://store.playstation.com/en-tw/concept/10000001"


def sibling(product, name, classification, top="GAME", features=(), edition_type=None):
    return {"id": product, "__typename": "Product", "name": name, "platforms": ["PS5"],
            "concept": {"__ref": "Concept:10000001"}, "storeDisplayClassification": classification,
            "topCategory": top, "edition": {"name": None if classification == "DEMO" else "Digital Deluxe Edition",
                                            "features": list(features), "type": edition_type}}


def concept_page(*others, locale="en-tw"):
    cache = {"Product:" + PRODUCT: metadata()}
    cache.update({"Product:" + row["id"]: row for row in others})
    doc = {"args": {"conceptId": "10000001"}, "overrides": {"locale": locale}, "cache": cache}
    return '<script type="application/json">' + json.dumps(doc) + '</script>'


def own_page(product, release, classification, edition=None, name="A game DEMO", locale="zh-hant-tw"):
    row = {"id": product, "__typename": "Product", "name": name, "releaseDate": release,
           "storeDisplayClassification": classification, "edition": {"name": edition}}
    doc = {"args": {"productId": product}, "overrides": {"locale": locale}, "cache": {"Product:" + product: row}}
    return '<script type="application/json">' + json.dumps(doc) + '</script>'


EARLY = sibling(DELUXE, "A game Digital Deluxe Edition", "PREMIUM_EDITION", features=["A game", "3-Day Early Access"],
                edition_type="PREMIUM")
TRIAL = sibling(DEMO, "A game DEMO", "DEMO", top="DEMO")


def test_the_page_names_the_games_demo_and_an_edition_that_plays_early():
    found = ps.parse_store_metadata(concept_page(EARLY, TRIAL), CONCEPT_URL)
    assert found["product_id"] == PRODUCT
    assert found["demo"] == {"product_id": DEMO} and found["early_access"] == [{"product_id": DELUXE}]
    # A product page lists them too (its editions and demo).
    page = html(extra={"args": {"productId": PRODUCT}, "overrides": {"locale": "en-tw"},
                       "cache": {"Product:" + DEMO: TRIAL, "Product:" + DELUXE: EARLY}})
    assert ps.parse_store_metadata(page, URL)["demo"] == {"product_id": DEMO}
    # A premium edition whose features say nothing of early play is read too: its own page's
    # time decides (2026-12-06, 古墓奇兵：亞特蘭提斯遺跡's 豪華版).
    plain = sibling(DELUXE, "A game Digital Deluxe Edition", "PREMIUM_EDITION", features=["A game", "Art book"])
    assert ps.parse_store_metadata(concept_page(plain), CONCEPT_URL)["early_access"] == [{"product_id": DELUXE}]
    # Beyond MAX_EXTRAS, those whose features say early come first.
    more = [sibling(f"HP0001-PPSA12345_00-DELUXE000000000{n}", "A game Edition", "PREMIUM_EDITION", features=["Art book"])
            for n in range(1, 4)]
    said = sibling("HP0001-PPSA12345_00-ULTIMATE00000000", "A game Ultimate Edition", "PREMIUM_EDITION",
                   features=["A game", "48 小時提前遊玩"])
    assert ps.parse_store_metadata(concept_page(*more, said), CONCEPT_URL)["early_access"] == [
        {"product_id": "HP0001-PPSA12345_00-ULTIMATE00000000"}, {"product_id": more[0]["id"]}, {"product_id": more[1]["id"]}]
    # Two demos, another concept's or the Hong Kong store's: none.
    twice = sibling("HP0001-PPSA99999_00-DEMO000000000001", "A game DEMO 2", "DEMO", top="DEMO")
    assert "demo" not in ps.parse_store_metadata(concept_page(TRIAL, twice), CONCEPT_URL)
    other = {**TRIAL, "concept": {"__ref": "Concept:10000002"}}
    assert "demo" not in ps.parse_store_metadata(concept_page(other), CONCEPT_URL)
    hong_kong = ps.parse_store_metadata(concept_page(EARLY, TRIAL, locale="en-hk"),
                                        CONCEPT_URL.replace("en-tw", "en-hk"))
    assert "demo" not in hong_kong and "early_access" not in hong_kong
    assert ps._EARLY_FEATURE.search("搶先暢享(發售前72小時)") and not ps._EARLY_FEATURE.search("官方美術設定集")


def test_a_products_own_page_gives_its_time():
    page = own_page(DEMO, "2027-02-14T16:00:00Z", "DEMO", name="遊戲 DEMO")
    assert ps.parse_product_release(page, DEMO) == {"name": "遊戲 DEMO", "classification": "DEMO", "edition": None,
                                                    "release_time_utc": "2027-02-14T16:00:00Z", "price": None}
    assert ps.parse_product_release(own_page(DELUXE, "2027-02-26T16:00:00Z", "PREMIUM_EDITION", "數位豪華版",
                                             name="遊戲 數位豪華版"), DELUXE)["edition"] == "數位豪華版"
    for bad in (own_page(DEMO, "2027-02-14T16:00:00Z", "DEMO", locale="en-tw"), own_page(DEMO, None, "DEMO"),
                own_page(DEMO, "2027-02-14T16:00:00", "DEMO"), own_page(DEMO, "2027-02-14T16:00:00Z", "DEMO", name="")):
        assert ps.parse_product_release(bad, DEMO) is None
    assert ps.parse_product_release(page, DELUXE) is None


def edition_page(own, *others, refs=True):
    """An edition's own page as the store sends it (進擊的巨人３'s 數位豪華版, 2026-12-06): its purchase
    button in three documents (one without the price), the game's and the demo's buttons beside it."""
    key = f"GameCTA:PREORDER:BUY_NOW:{DELUXE}-H001:OUTRIGHT"
    row = {"id": DELUXE, "__typename": "Product", "name": "遊戲 數位豪華版", "releaseDate": "2027-02-26T16:00:00Z",
           "storeDisplayClassification": "PREMIUM_EDITION", "edition": {"name": "數位豪華版"},
           **({"webctas": [{"__ref": key}]} if refs else {})}
    def document(ctas):
        return {"args": {"productId": DELUXE}, "overrides": {"locale": "zh-hant-tw"},
                "cache": {"Product:" + DELUXE: row, **ctas}}
    bare = {key: {"type": "PREORDER", "meta": {"preOrder": True}}}
    priced = {key: {"type": "PREORDER", "price": own}}
    beside = {f"GameCTA:{kind}:{kind}:{product}-H001": {"type": kind, "price": price} for kind, product, price in others}
    return "".join('<script type="application/json">' + json.dumps(document(ctas)) + '</script>'
                   for ctas in (bare, priced, {**priced, **beside}))


def twd(cents, final=None, **changes):
    return {"basePriceValue": cents, "discountedValue": cents if final is None else final, "currencyCode": "TWD",
            "serviceBranding": ["NONE"], "isTiedToSubscription": False, "isFree": cents == 0, "endTime": None, **changes}


def test_an_editions_own_page_gives_its_own_price():
    beside = (("PREORDER", "HP0001-PPSA12345_00-GAME000000000000", twd(199100)), ("DOWNLOAD_DEMO", DEMO, twd(0)))
    assert ps.parse_product_release(edition_page(twd(267000), *beside), DELUXE)["price"] == {
        "currency": "TWD", "status": "preorder", "regular_cents": 267000, "final_cents": 267000,
        "discount_ends_at": None}
    assert ps.parse_product_release(edition_page(twd(267000, 213600)), DELUXE)["price"]["final_cents"] == 213600
    # Without its own button, with a PS Plus price only, or with a price in another currency: no price.
    for page in (edition_page(twd(267000), *beside, refs=False), edition_page(twd(267000, isTiedToSubscription=True)),
                 edition_page(twd(267000, currencyCode="HKD"))):
        found = ps.parse_product_release(page, DELUXE)
        assert found["edition"] == "數位豪華版" and found["price"] is None


def test_the_demo_and_early_edition_get_their_times_from_their_own_pages():
    found = {"release_time_utc": "2027-03-01T16:00:00Z", "demo": {"product_id": DEMO},
             "early_access": [{"product_id": DELUXE}]}
    pages = {ps.product_page_url(DEMO): own_page(DEMO, "2027-02-14T16:00:00Z", "DEMO", name="遊戲 DEMO"),
             ps.product_page_url(DELUXE): own_page(DELUXE, "2027-02-26T16:00:00Z", "PREMIUM_EDITION", "數位豪華版",
                                                   name="遊戲 數位豪華版")}
    resolved = ps.resolve_extras(found, pages.get)
    assert resolved["demo"] == {"product_id": DEMO, "title": "遊戲 DEMO", "source_url": ps.product_page_url(DEMO),
                                "released_at": "2027-02-14T16:00:00Z"}
    assert resolved["early_access"] == {"product_id": DELUXE, "edition": "數位豪華版", "title": "遊戲 數位豪華版",
                                        "source_url": ps.product_page_url(DELUXE), "starts_at": "2027-02-26T16:00:00Z"}
    # With its own price on its page, the edition carries it.
    priced = dict(pages, **{ps.product_page_url(DELUXE): edition_page(twd(267000))})
    assert ps.resolve_extras(found, priced.get)["early_access"]["price"] == {
        "currency": "TWD", "status": "preorder", "regular_cents": 267000, "final_cents": 267000,
        "discount_ends_at": None}
    # 古墓奇兵：亞特蘭提斯遺跡 (2026-12-06): its 豪華版's features say nothing of early play,
    # its own page opens 48 hours before the game (02/11 02:00, the game 02/13 02:00).
    tomb = "UP5267-PPSA29000_00-TRLOADELX0000000"
    atlantis = {"release_time_utc": "2027-02-12T18:00:00Z", "early_access": [{"product_id": tomb}]}
    read = {ps.product_page_url(tomb): own_page(tomb, "2027-02-10T18:00:00Z", "PREMIUM_EDITION", "豪華版",
                                                 name="古墓奇兵：亞特蘭提斯遺跡 豪華版")}.get
    assert ps.resolve_extras(atlantis, read)["early_access"] == {
        "product_id": tomb, "edition": "豪華版", "title": "古墓奇兵：亞特蘭提斯遺跡 豪華版",
        "source_url": ps.product_page_url(tomb), "starts_at": "2027-02-10T18:00:00Z"}
    # Opening with the game is not early (a plain 豪華版); a page that is gone has none; one not read stands in for the stored one.
    pages[ps.product_page_url(DELUXE)] = own_page(DELUXE, "2027-03-01T16:00:00Z", "PREMIUM_EDITION", "數位豪華版")
    pages[ps.product_page_url(DEMO)] = ""
    resolved = ps.resolve_extras(found, pages.get)
    assert resolved["demo"] is None and resolved["early_access"] is None
    assert ps.resolve_extras(found, lambda url: None) == {**found, "demo": {"product_id": DEMO, "unread": True},
                                                          "early_access": {"product_id": DELUXE, "unread": True}}


def test_the_investigation_reads_the_demo_and_edition_pages_in_its_budget(monkeypatch):
    raw = game(websites=[{"url": "https://store.playstation.com/en-us/concept/10000001"}])
    responses = [Response(concept_page(EARLY, TRIAL), url=CONCEPT_URL),
                 Response(own_page(DEMO, "2027-02-14T16:00:00Z", "DEMO"), url=ps.product_page_url(DEMO)),
                 Response(own_page(DELUXE, "2027-02-26T16:00:00Z", "PREMIUM_EDITION", "數位豪華版"),
                          url=ps.product_page_url(DELUXE))]
    session = Session(responses)
    report = ps.PlayStationStoreClient(session).investigate([raw])
    evidence = report["games"]["igdb:123"]["taiwan"]["evidence"]
    assert evidence["demo"]["released_at"] == "2027-02-14T16:00:00Z"
    assert evidence["early_access"]["starts_at"] == "2027-02-26T16:00:00Z"
    assert report["request_count"] == 3 and [url for url, _ in session.calls][1:] == [
        ps.product_page_url(DEMO), ps.product_page_url(DELUXE)]
    # Out of pages: the game's own data still counts, the rest waits.
    monkeypatch.setattr(ps, "MAX_PAGES", 1)
    report = ps.PlayStationStoreClient(Session([Response(concept_page(EARLY, TRIAL), url=CONCEPT_URL)])).investigate([raw])
    evidence = report["games"]["igdb:123"]["taiwan"]["evidence"]
    assert report["games"]["igdb:123"]["taiwan"]["outcome"] == "confirmed" and report["request_count"] == 1
    assert evidence["demo"] == {"product_id": DEMO, "unread": True}


def concept_with(*rows, ctas=None):
    """A concept page listing these products (and these purchase buttons)."""
    cache = {"Product:" + row["id"]: row for row in rows}
    cache.update(ctas or {})
    doc = {"args": {"conceptId": "10000001"}, "overrides": {"locale": "en-tw"}, "cache": cache}
    return '<script type="application/json">' + json.dumps(doc) + '</script>'


def button(product, kind="ADD_TO_CART", cents=119000):
    key = f"GameCTA:{kind}:{kind}:{product}-H001"
    return key, {"type": kind, "price": {"basePriceValue": cents, "discountedValue": cents, "currencyCode": "TWD",
                                         "serviceBranding": ["NONE"], "isTiedToSubscription": False,
                                         "isFree": cents == 0, "endTime": None}}


def test_within_a_concept_the_game_is_the_product_the_store_sells_as_the_game():
    # Coral Island: one PS5 full game; its edition is named like the game.
    coral = metadata(edition={"name": "Coral Island", "type": None})
    assert ps.parse_store_metadata(concept_with(coral), CONCEPT_URL)["product_id"] == PRODUCT
    # Romancing SaGa 3: an Asian edition with a time and a price, a Japanese one without.
    asian, japanese = "HP0082-PPSA34812_00-ROMANCINGSAGA3RA", "JP0082-PPSA34811_00-ROMANCINGSAGA3RW"
    key, row = button(asian)
    page = concept_with(metadata(id=asian, edition={"name": "Standard Edition(SC/TC/KR)", "type": None}, webctas=[{"__ref": key}]),
                        metadata(id=japanese, releaseDate=None, edition={"name": "Standard Edition (JP/EN)", "type": "STANDARD"}),
                        ctas={key: row})
    assert ps.parse_store_metadata(page, CONCEPT_URL)["product_id"] == asian
    # A PS5 one and a PS4 & PS5 one, both on sale: the PS5 one.
    cross = "HP0001-PPSA12345_00-CROSSGEN00000000"
    keys = [button(PRODUCT), button(cross)]
    page = concept_with(metadata(webctas=[{"__ref": keys[0][0]}]),
                        metadata(id=cross, platforms=["PS4", "PS5"], webctas=[{"__ref": keys[1][0]}]), ctas=dict(keys))
    assert ps.parse_store_metadata(page, CONCEPT_URL)["product_id"] == PRODUCT
    # Two that the store tells apart in no way: none.
    other = "HP0001-PPSA12345_00-DIFFERENT0000000"
    assert ps.parse_store_metadata(concept_with(metadata(), metadata(id=other)), CONCEPT_URL) is None


def test_a_friends_pass_is_not_the_game_and_a_bundle_of_the_game_is():
    # It Takes Two: the PS5 full game listed is the free Friend's Pass (a trial);
    # the game is sold as a PS4 & PS5 bundle, next to a premium collection.
    game_id, pass_id, collection = ("UP0006-PPSA02342_00-ITTAKESTWORETAIL", "UP0006-PPSA02342_00-HAZELIGHTNUTS000",
                                    "UP0006-PPSA02342_00-HAZELIGHTCOLBDNA")
    trial, sale = button(pass_id, "DOWNLOAD_TRIAL", 0), button(game_id)
    page = concept_with(
        metadata(id=pass_id, releaseDate=None, webctas=[{"__ref": trial[0]}]),
        metadata(id=game_id, platforms=["PS4", "PS5"], storeDisplayClassification="GAME_BUNDLE",
                 edition={"name": "", "type": None}, releaseDate="2021-03-25T16:00:00Z", webctas=[{"__ref": sale[0]}]),
        metadata(id=collection, platforms=["PS4", "PS5"], storeDisplayClassification="GAME_BUNDLE",
                 edition={"name": None, "type": "PREMIUM"}),
        ctas=dict([trial, sale]))
    found = ps.parse_store_metadata(page, CONCEPT_URL)
    assert found["product_id"] == game_id and found["date"] == "2021-03-26" and found["price"]["final_cents"] == 119000
    # GTA VI: Standard and Ultimate bundles: the one the store calls standard.
    standard, ultimate = "EP1004-PPSA01547_00-GTAVISTANDARD001", "EP1004-PPSA01547_00-GTAVIULTIMATE000"
    page = concept_with(metadata(id=ultimate, storeDisplayClassification="GAME_BUNDLE", edition={"name": None, "type": None}),
                        metadata(id=standard, storeDisplayClassification="GAME_BUNDLE", edition={"name": "", "type": "STANDARD"}))
    assert ps.parse_store_metadata(page, CONCEPT_URL)["product_id"] == standard
    # A bundle is the game only when the concept sells no full game for PS5.
    page = concept_with(metadata(), metadata(id=standard, storeDisplayClassification="GAME_BUNDLE"))
    assert ps.parse_store_metadata(page, CONCEPT_URL)["product_id"] == PRODUCT


def test_every_listed_language_the_site_knows_makes_a_complete_list():
    product = metadata(screenLanguagesByPlatform=[{"platform": "PS5", "screenLanguages": ["zh", "en", "in", "pt"]}])
    doc = {"args": {"conceptId": "10000001"}, "overrides": {"locale": "en-tw"}, "cache": {"Product:" + PRODUCT: product}}
    body = ('<script type="application/json">' + json.dumps(doc) + '</script>'
            '<dd data-qa="gameInfo#releaseInformation#subtitles-value">Chinese (Simplified), English, Indonesian, '
            'Portuguese (Portugal), Vietnamese, Greek</dd>')
    found = ps.parse_store_metadata(body, CONCEPT_URL)
    assert found["complete"] is True and found["supported_languages"] == ["zh-Hans", "en", "id", "pt", "vi", "el"]
    # One the site cannot name: the list is not taken; the title's languages stand.
    assert ps.parse_store_metadata(body.replace("Greek", "Malay"), CONCEPT_URL)["complete"] is False


def notices(*rows, key="Common"):
    return {"__typename": "CompatibilityNotices", "PS4": None, "PS5": None,
            key: [{"__typename": "CompatibilityNotice", "type": kind, "value": value, "targetPlatforms": None}
                  for kind, value in rows]}


def test_the_products_player_counts_come_from_its_notices():
    # Coral Island: one player on the console, four online (with PS Plus).
    rows = [("NO_OF_PLAYERS", "1"), ("NO_OF_NETWORK_PLAYERS", "4"), ("NO_OF_NETWORK_PLAYERS_PS_PLUS", "4"),
            ("ONLINE_PLAY_MODE", "OPTIONAL"), ("PS_PLUS_REQUIRED", "true")]
    found = ps.parse_store_metadata(html(metadata(compatibilityNoticesByPlatform=notices(*rows))), URL)
    assert found["players"] == {"local": 1, "online": 4}
    assert ps.parse_store_metadata(html(metadata(compatibilityNoticesByPlatform=notices(("NO_OF_PLAYERS", "1-4"), key="PS5"))),
                                   URL)["players"] == {"local": 4, "online": None}
    # None listed, or one that cannot be read: no counts; the game is still read.
    for value in (notices(), notices(("NO_OF_PLAYERS", "many")), {"PS5": None, "PS4": None}):
        found = ps.parse_store_metadata(html(metadata(compatibilityNoticesByPlatform=value)), URL)
        assert found["product_id"] == PRODUCT and "players" not in found


# 2026-12-06, the owner: 「直接修」 — six PS5 versions whose names list languages showed
# 語言待確認: a list without Chinese was dropped, and 「… Ver.」 was not read.
def test_a_names_language_list_counts_without_chinese_and_with_the_games_other_editions():
    plain = {"platform": "PS5", "screenLanguages": []}
    english = ps.parse_store_metadata(html(metadata(name="Look Outside (English)", screenLanguagesByPlatform=[plain])), URL)
    assert english["supported_languages"] == ["en"] and english["complete"] is False
    assert english["evidence_type"] == "official_product_languages"
    # Tropico 7: the standard edition lists English, Korean and Japanese; its deluxe edition Chinese too.
    base = metadata(name="Tropico 7 (English, Korean, Japanese)", screenLanguagesByPlatform=[plain])
    deluxe = sibling(DELUXE, "Tropico 7 - Deluxe Edition (English/Chinese/Korean/Japanese Ver.)", "PREMIUM_EDITION",
                     edition_type="PREMIUM")
    page = concept_page(deluxe).replace(json.dumps(metadata()), json.dumps(base))
    found = ps.parse_store_metadata(page, CONCEPT_URL)
    assert found["product_id"] == PRODUCT and found["supported_languages"] == ["en", "ko", "ja", "zh"]
    assert found["complete"] is False and found["evidence_type"] == "official_product_languages"
    # An edition naming a script settles it; a demo's or an unknown label's name does not count.
    scripts = sibling(DELUXE, "Tropico 7 - Deluxe Edition (Traditional Chinese, English)", "PREMIUM_EDITION")
    page = concept_page(scripts).replace(json.dumps(metadata()), json.dumps(base))
    assert ps.parse_store_metadata(page, CONCEPT_URL)["supported_languages"] == ["en", "ko", "ja", "zh-Hant"]
    demo = sibling(DEMO, "Tropico 7 Demo (Chinese Ver.)", "DEMO", top="DEMO")
    page = concept_page(demo).replace(json.dumps(metadata()), json.dumps(base))
    assert ps.parse_store_metadata(page, CONCEPT_URL)["supported_languages"] == ["en", "ko", "ja"]
    unknown = metadata(name="A game (English, Klingon)", screenLanguagesByPlatform=[plain])
    assert ps.parse_store_metadata(html(unknown), URL)["supported_languages"] == []


def test_the_us_store_item_igdb_links_is_found_by_its_locale_alone():
    us = URL.replace("en-tw", "en-us")
    concept = "https://store.playstation.com/en-us/concept/10000001"
    assert ps.us_store_url({"websites": [{"url": URL}, {"url": us + "/"}, {"url": concept}]}) == us
    assert ps.us_store_url({"websites": [{"url": concept}]}) == concept
    for url in (URL, URL.replace("en-tw", "en-gb"), us + "?ref=igdb", us.replace("https:", "http:"),
                "https://www.playstation.com/en-us/games/a-game/", "https://store.playstation.com/en-us/search/a"):
        assert ps.us_store_url({"websites": [{"url": url}]}) is None
    assert ps.us_store_url({"websites": None}) is None and ps.us_store_url(None) is None
