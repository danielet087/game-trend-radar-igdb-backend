from copy import deepcopy
from datetime import date, datetime, timezone

import pytest

from nintendo_backend import official_store as S
from nintendo_backend.catalog import normalize_game
from nintendo_backend.languages import unknown_support

START, END = date(2026, 10, 4), date(2027, 10, 4)
CHECKED = "2026-10-04T03:00:00Z"
PRODUCT = "HP0001-PPSA12345_00-BASEGAME00000000"
REQUEST = "https://store.playstation.com/en-tw/product/" + PRODUCT
PUBLIC = "https://store.playstation.com/zh-hant-tw/product/" + PRODUCT


def game(**changes):
    stamp = int(datetime(2027, 3, 1, tzinfo=timezone.utc).timestamp())
    row = {"id": 123, "name": "A game", "hypes": 30, "category": 0, "summary": "An adventure.",
           "platforms": [{"id": 167}], "websites": [{"url": REQUEST.replace("en-tw", "en-us")}],
           "release_dates": [{"id": 9, "platform": {"id": 167}, "category": 0, "date": stamp, "region": 8}]}
    row.update(changes)
    return row


PLAYERS = {"local": 1, "online": 4}


def evidence(**changes):
    row = {"product_id": PRODUCT, "concept_id": None, "official_title": "A game", "region": "taiwan",
           "source_url": PUBLIC, "supported_languages": ["zh-Hant", "en"], "complete": True,
           "evidence_type": "official_product_languages", "release_time_utc": "2027-03-01T16:00:00Z",
           "date": "2027-03-02"}
    row.update(changes)
    return row


def state(confirmed=CHECKED, checked=CHECKED, **changes):
    entry = {"outcome": "confirmed", "urls": [REQUEST], "checked_at": checked, "attempted_at": checked,
             "request_url": REQUEST, "evidence": evidence(), "confirmed_at": confirmed}
    entry.update(changes)
    return {"igdb_id": 123, "name_en": "A game", "PS5": entry}


def report(outcome="confirmed", found=None):
    found = evidence() if found is None and outcome == "confirmed" else found
    return {"taiwan": {"outcome": outcome, "urls": [REQUEST], "url": REQUEST if outcome == "confirmed" else None,
                       "evidence": found}}


@pytest.mark.parametrize("changes", [
    {"region": "hong_kong"},
    {"source_url": PUBLIC.replace("zh-hant-tw", "zh-hant-hk")},
    {"source_url": PUBLIC.replace("zh-hant-tw", "en-tw")},
    {"product_id": "HP0001-PPSA12345_00-DIFFERENT0000000"},
    {"date": "2027-03-01"},
    {"release_time_utc": "2027-03-01T16:00:00"},
    {"supported_languages": ["zh-Hant", "xx"]},
    {"supported_languages": ["en", "en"]},
    {"complete": True, "evidence_type": "official_chinese_unspecified", "supported_languages": ["zh"]},
    {"complete": "yes"},
    {"official_title": ""},
    {"concept_id": "10000001"},
])
def test_invalid_taiwan_evidence_is_refused(changes):
    assert S.valid_evidence(evidence(**changes)) is None


def test_a_concept_needs_its_release_instant():
    concept = "https://store.playstation.com/zh-hant-tw/concept/10000001"
    row = evidence(source_url=concept, product_id=None, concept_id="10000001", supported_languages=[],
                   complete=False, evidence_type="official_concept_release_time")
    assert S.valid_evidence(row)["concept_id"] == "10000001"
    assert S.valid_evidence({**row, "release_time_utc": None, "date": None}) is None
    # Without a day, a product still proves its languages.
    assert S.valid_evidence(evidence(release_time_utc=None, date=None))["date"] is None


def test_state_is_bound_to_the_game_and_to_an_item_igdb_still_links():
    assert S.validated_state(game(), state(), CHECKED)["PS5"]["evidence"]["product_id"] == PRODUCT
    assert S.validated_state(game(name="A game Deluxe"), state(), CHECKED) is None
    assert S.validated_state(game(id=124), state(), CHECKED) is None
    unlinked = S.validated_state(game(websites=[]), state(), CHECKED)
    assert unlinked["PS5"]["evidence"] is None and unlinked["PS5"]["checked_at"] == CHECKED
    future = state(checked="2026-10-05T00:00:00Z")
    assert S.validated_state(game(), future, CHECKED) is None
    assert S.validated_state(game(), state(outcome="maybe"), CHECKED) is None


def test_evidence_stands_until_the_store_answers_without_the_item():
    current = S.validated_state(game(), state(confirmed="2026-09-20T03:00:00Z", checked="2026-09-20T03:00:00Z"), CHECKED)
    assert S.current_evidence(current, CHECKED)[0] is not None
    # However long checks go unanswered (2026-12-07: 「有主機頁之後一直追主機頁」);
    # before 2026-12-08 it lapsed after 14 days.
    old = S.validated_state(game(), state(confirmed="2026-09-19T02:00:00Z", checked="2026-09-19T02:00:00Z"), CHECKED)
    assert S.current_evidence(old, CHECKED)[1] == "2026-09-19T02:00:00Z"
    # The store answers without it: gone (merge).
    answered = S.merge(old, game(), {"taiwan": {"outcome": "unconfirmed", "listed": True}}, CHECKED)
    assert S.current_evidence(answered, CHECKED) == (None, None)
    unanswered = S.merge(old, game(), {"taiwan": {"outcome": "budget_exhausted"}}, CHECKED)
    assert S.current_evidence(unanswered, CHECKED)[1] == "2026-09-19T02:00:00Z"
    released = state(confirmed="2027-03-02T02:00:00Z", checked="2027-03-02T02:00:00Z")
    later = "2027-06-01T00:00:00Z"
    assert S.current_evidence(S.validated_state(game(), released, later), later)[1] == "2027-03-02T02:00:00Z"


def test_taiwan_release_keeps_igdb_day_as_the_corrected_source():
    stamp = int(datetime(2027, 3, 1, tzinfo=timezone.utc).timestamp())
    igdb = {"source_date": "2027-03-01", "source_timestamp": stamp, "source_region": "worldwide",
            "timestamp_taipei_date": "2027-03-01"}
    row = S.taiwan_release(evidence(), CHECKED, igdb)
    assert (row["date"], row["source_date"], row["source_timestamp"], row["timestamp_taipei_date"]) == (
        "2027-03-02", "2027-03-01", stamp, "2027-03-01")
    assert row["official_verified_at"] == CHECKED and row["official_source_name"] == "PlayStation Store 台灣"
    alone = S.taiwan_release(evidence(), CHECKED)
    assert (alone["source_date"], alone["source_timestamp"], alone["source_region"]) == ("2027-03-02", None, "taiwan")
    assert S.taiwan_release(evidence(date=None, release_time_utc=None), CHECKED) is None


def test_store_languages_fill_ps5_unless_a_reviewed_complete_list_says_more():
    languages = {"PS5": unknown_support()}
    assert S.apply_languages(languages, evidence(), CHECKED)
    assert languages["PS5"]["languages"]["tchinese"] is True and languages["PS5"]["product_id"] == PRODUCT
    reviewed = {"PS5": {**unknown_support(), "complete": True, "status": "confirmed"}}
    assert not S.apply_languages(reviewed, evidence(complete=False, evidence_type="official_product_languages"), CHECKED)
    assert S.apply_languages(reviewed, evidence(), CHECKED)
    assert not S.apply_languages({"NS": unknown_support()}, evidence(), CHECKED)


@pytest.mark.parametrize("checked,release,today,due", [
    (None, date(2027, 3, 2), date(2026, 10, 4), True),                  # never answered
    ("2026-10-02T03:00:00Z", date(2027, 3, 2), date(2026, 10, 4), False),  # far: every 3 days
    ("2026-10-01T03:00:00Z", date(2027, 3, 2), date(2026, 10, 4), True),
    ("2027-02-20T03:00:00Z", date(2027, 3, 2), date(2027, 2, 20), False),  # last 14 days: daily
    ("2027-02-20T03:00:00Z", date(2027, 3, 2), date(2027, 2, 21), True),
    ("2027-03-01T03:00:00Z", date(2027, 3, 2), date(2027, 3, 5), True),    # released since: one final check
    ("2027-03-02T03:00:00Z", date(2027, 3, 2), date(2027, 3, 4), False),   # checked on the day: its price
    ("2027-03-02T03:00:00Z", date(2027, 3, 2), date(2027, 3, 5), True),    # every 3 days for a month,
    ("2027-03-30T03:00:00Z", date(2027, 3, 2), date(2027, 4, 2), False),   # then done
    ("2026-10-02T03:00:00Z", None, date(2026, 10, 4), False),              # no day: every 3 days
    ("2026-10-01T03:00:00Z", None, date(2026, 10, 4), True),
])
def test_cadence(checked, release, today, due):
    assert S.is_due(state(checked=checked or CHECKED, **({"checked_at": None} if checked is None else {})),
                    game(), release, today) is due


def test_a_released_concept_has_no_price_to_read_again():
    concept = state(checked="2027-03-02T03:00:00Z", evidence=evidence(product_id=None, concept_id="10000001"))
    assert not S.is_due(concept, game(), date(2027, 3, 2), date(2027, 3, 5))


def test_a_version_the_store_has_not_confirmed_is_checked_daily_for_a_week_after_release():
    def due(checked, release, today):
        return S.is_due(state(checked=checked, evidence=None), game(), release, today)
    release = date(2027, 3, 2)
    assert due("2027-03-02T03:00:00Z", release, date(2027, 3, 3))      # the day after
    assert not due("2027-03-05T03:00:00Z", release, date(2027, 3, 5))  # checked today
    assert due("2027-03-08T03:00:00Z", release, date(2027, 3, 9))      # day 7
    assert not due("2027-03-09T03:00:00Z", release, date(2027, 3, 10))  # day 8: done
    # Until 2026-12-05 a version was checked once after release: one more check within 30 days.
    assert due("2026-11-13T03:00:00Z", date(2026, 11, 12), date(2026, 12, 5))
    assert not due("2026-12-06T08:00:00Z", date(2026, 11, 12), date(2026, 12, 7))
    # Over 30 days: only the one check by store number (NUMBERS_SINCE), then no more.
    assert due("2026-10-13T03:00:00Z", date(2026, 10, 12), date(2026, 12, 5))
    assert not due("2026-12-06T08:00:00Z", date(2026, 10, 12), date(2026, 12, 7))


def test_a_changed_igdb_link_is_checked_at_once():
    other = game(websites=[{"url": "https://store.playstation.com/en-us/concept/10000001"}])
    assert S.is_due(state(checked="2026-10-03T03:00:00Z"), other, date(2027, 3, 2), date(2026, 10, 4))


def test_merge_answers_replace_evidence_and_errors_keep_it():
    old = S.validated_state(game(), state(confirmed="2026-10-01T03:00:00Z", checked="2026-10-01T03:00:00Z"), CHECKED)
    confirmed = S.merge(old, game(), report(), CHECKED)["PS5"]
    assert confirmed["confirmed_at"] == confirmed["checked_at"] == CHECKED and confirmed["evidence"]["date"] == "2027-03-02"
    for outcome in ("unconfirmed", "no_url"):
        gone = S.merge(old, game(), report(outcome), CHECKED)["PS5"]
        assert gone["evidence"] is None and gone["checked_at"] == CHECKED
    for outcome in ("unavailable", "rate_limited", "budget_exhausted"):
        kept = S.merge(old, game(), report(outcome), CHECKED)["PS5"]
        assert kept["evidence"] == old["PS5"]["evidence"] and kept["checked_at"] == "2026-10-01T03:00:00Z"
        assert kept["attempted_at"] == CHECKED
    assert S.merge(old, game(), None, CHECKED) == old
    assert S.merge(None, game(), None, CHECKED) is None
    # A confirmed answer whose data does not hold up is not kept either.
    assert S.merge(old, game(), report(found=evidence(region="hong_kong")), CHECKED)["PS5"]["evidence"] is None


def test_normalized_game_puts_the_taiwan_store_day_first_inside_the_window_only():
    row = normalize_game(game(), START, END, CHECKED, store_state=state())
    assert row["releases"][0]["date"] == "2027-03-02" and row["releases"][0]["source"] == "official_registry"
    assert row["release_records"][0]["source"] == "IGDB"  # The audit keeps IGDB's own record.
    assert row["playstation_url"] == PUBLIC and row["official_store"]["PS5"]["evidence"]["product_id"] == PRODUCT
    outside = state(evidence=evidence(date="2027-10-05", release_time_utc="2027-10-04T16:00:00Z"))
    late = normalize_game(game(), START, END, CHECKED, store_state=outside)
    assert late["releases"] == [] and late["calendar_eligible"] is False
    # A store page found weeks ago still gives the day (2026-12-07).
    old = "2026-09-01T00:00:00Z"
    stale = normalize_game(game(), START, END, CHECKED, store_state=state(confirmed=old, checked=old))
    assert stale["releases"][0]["source"] == "official_registry" and stale["playstation_url"] == PUBLIC


def test_without_ps5_a_store_state_is_dropped_and_the_master_copy_is_what_counts():
    switch = game(platforms=[{"id": 508}], release_dates=[{"id": 9, "platform": {"id": 508}, "category": 0,
                  "date": int(datetime(2027, 3, 1, tzinfo=timezone.utc).timestamp()), "region": 8}])
    assert "official_store" not in normalize_game(switch, START, END, CHECKED, store_state=state())
    previous = {"official_store": state()}
    assert normalize_game(game(), START, END, CHECKED, previous=previous)["releases"][0]["date"] == "2027-03-02"
    # An explicit state for this run wins over the stored one.
    fresh = normalize_game(game(), START, END, CHECKED, previous=previous,
                           store_state=S.merge(state(), game(), report("unconfirmed"), CHECKED))
    assert fresh["releases"][0]["source"] == "IGDB"


def test_a_conflict_igdb_cannot_settle_is_settled_by_the_taiwan_store():
    stamp = int(datetime(2027, 3, 1, tzinfo=timezone.utc).timestamp())
    conflicting = game(release_dates=[{"id": 9, "platform": {"id": 167}, "category": 0, "date": stamp, "region": 8},
                                      {"id": 10, "platform": {"id": 167}, "category": 0, "date": stamp + 86400, "region": 8}])
    assert normalize_game(conflicting, START, END, CHECKED)["releases"] == []
    row = normalize_game(conflicting, START, END, CHECKED, store_state=state())
    assert row["releases"][0]["date"] == "2027-03-02" and row["releases"][0]["source_date"] == "2027-03-02"


PRICE = {"currency": "TWD", "status": "onsale", "regular_cents": 179000, "final_cents": 179000, "discount_ends_at": None}


@pytest.mark.parametrize("price,valid", [
    (PRICE, True),
    ({**PRICE, "status": "preorder"}, True),
    ({**PRICE, "final_cents": 143200, "discount_ends_at": "2026-10-10T15:59:00Z"}, True),
    ({**PRICE, "final_cents": 143200}, True),  # an open-ended sale
    ({**PRICE, "currency": "HKD"}, False),
    ({**PRICE, "final_cents": 200000}, False),
    ({**PRICE, "discount_ends_at": "2026-10-10T15:59:00Z"}, False),  # an end without a sale
    ({**PRICE, "regular_cents": "1790"}, False),
    ({**PRICE, "status": "free"}, False),
])
def test_a_taiwan_product_price_is_kept_only_when_it_holds_up(price, valid):
    assert (S.valid_evidence(evidence(price=price)) is not None) is valid
    # A concept has no price.
    concept = evidence(product_id=None, concept_id="10000001",
                       source_url="https://store.playstation.com/zh-hant-tw/concept/10000001",
                       evidence_type="official_concept_release_time", supported_languages=[], complete=False)
    assert S.valid_evidence({**concept, "price": PRICE}) is None and S.valid_evidence(concept)["price"] is None


def test_the_ps5_price_is_shown_for_a_week_and_a_finished_sale_shows_the_regular_price():
    priced = state(evidence=evidence(price=PRICE))
    row = normalize_game(game(), START, END, CHECKED, store_state=priced)
    assert row["platform_prices"] == {"PS5": {"currency": "TWD", "free": False, "final_cents": 179000, "status": "onsale",
                                              "source": "PlayStation Store 台灣", "source_url": PUBLIC, "checked_at": CHECKED}}
    week = normalize_game(game(), START, END, "2026-10-11T03:00:00Z", store_state=priced)
    assert week["platform_prices"]["PS5"]["final_cents"] == 179000
    assert normalize_game(game(), START, END, "2026-10-11T03:00:01Z", store_state=priced)["platform_prices"] == {}
    sale = state(evidence=evidence(price={**PRICE, "final_cents": 125300, "discount_ends_at": "2026-10-05T15:59:00Z"}))
    during = normalize_game(game(), START, END, CHECKED, store_state=sale)["platform_prices"]["PS5"]
    assert (during["final_cents"], during["original_cents"], during["discount_pct"], during["discount_ends_at"]) == (
        125300, 179000, 30, "2026-10-05T15:59:00Z")
    after = normalize_game(game(), START, END, "2026-10-06T03:00:00Z", store_state=sale)["platform_prices"]["PS5"]
    assert after["final_cents"] == 179000 and "original_cents" not in after


def test_a_released_games_day_stays_when_a_price_check_finds_no_item():
    final = S.validated_state(game(), state(evidence=evidence(price=PRICE), confirmed="2027-03-02T03:00:00Z",
                                            checked="2027-03-02T03:00:00Z"), "2027-03-05T03:00:00Z")
    gone = S.merge(final, game(), report("unconfirmed"), "2027-03-05T03:00:00Z")["PS5"]
    assert gone["evidence"]["date"] == "2027-03-02" and gone["evidence"]["price"] is None
    assert gone["confirmed_at"] == "2027-03-02T03:00:00Z" and gone["checked_at"] == "2027-03-05T03:00:00Z"
    again = S.merge(final, game(), report(found=evidence(price={**PRICE, "final_cents": 99000})), "2027-03-05T03:00:00Z")["PS5"]
    assert again["evidence"]["price"]["final_cents"] == 99000 and again["confirmed_at"] == "2027-03-05T03:00:00Z"


DEMO = "HP0001-PPSA99999_00-DEMO000000000000"
DELUXE = "HP0001-PPSA12345_00-DELUXE0000000000"


def demo(**changes):
    return {"product_id": DEMO, "title": "A game DEMO", "released_at": "2027-02-14T16:00:00Z",
            "source_url": "https://store.playstation.com/zh-hant-tw/product/" + DEMO, **changes}


def early(**changes):
    return {"product_id": DELUXE, "edition": "數位豪華版", "title": "A game 數位豪華版", "starts_at": "2027-02-26T16:00:00Z",
            "source_url": "https://store.playstation.com/zh-hant-tw/product/" + DELUXE, **changes}


def test_a_products_demo_and_early_edition_come_along_when_they_hold_up():
    kept = S.valid_evidence(evidence(demo=demo(), early_access=early()))
    assert kept["demo"] == demo() and kept["early_access"] == early()
    assert "demo" not in S.valid_evidence(evidence()) and S.valid_evidence(evidence(early_access=early(edition=None)))
    for changes in ({"demo": demo(source_url=PUBLIC)}, {"demo": demo(released_at="2027-02-14")},
                    {"demo": demo(extra=1)}, {"demo": demo(product_id="bad")}, {"demo": demo(title="")},
                    {"early_access": early(starts_at="2027-03-01T16:00:00Z")},  # Not before the game's own time.
                    {"early_access": early(edition="x" * 121)}, {"early_access": early(source_url=PUBLIC)}):
        checked = S.valid_evidence(evidence(**changes))
        assert checked and "demo" not in checked and "early_access" not in checked, changes
    # No release time, no early play.
    assert "early_access" not in S.valid_evidence(evidence(early_access=early(), release_time_utc=None, date=None))


DELUXE_PRICE = {"currency": "TWD", "status": "preorder", "regular_cents": 267000, "final_cents": 267000,
                "discount_ends_at": None}


def test_an_editions_own_price_comes_along_when_it_holds_up():
    kept = S.valid_evidence(evidence(early_access=early(price=DELUXE_PRICE)))
    assert kept["early_access"] == early(price=DELUXE_PRICE)
    # A price that does not hold up is left out; the edition stays.
    for price in (dict(DELUXE_PRICE, currency="HKD"), dict(DELUXE_PRICE, final_cents=300000),
                  dict(DELUXE_PRICE, status="soon"), "NT$2,670"):
        assert S.valid_evidence(evidence(early_access=early(price=price)))["early_access"] == early(), price
    # Anything else beside it: no edition.
    assert "early_access" not in S.valid_evidence(evidence(early_access=early(price=DELUXE_PRICE, extra=1)))


def test_a_demo_or_edition_not_read_today_keeps_the_stored_one_for_that_product():
    previous = state(evidence=evidence(demo=demo(), early_access=early()))
    unread = evidence(demo={"product_id": DEMO, "unread": True}, early_access={"product_id": DELUXE, "unread": True})
    merged = S.merge(previous, game(), report(found=unread), "2026-10-05T03:00:00Z")
    assert merged["PS5"]["evidence"]["demo"] == demo() and merged["PS5"]["evidence"]["early_access"] == early()
    other = evidence(demo={"product_id": "HP0001-PPSA99999_00-DEMO000000000001", "unread": True})
    merged = S.merge(previous, game(), report(found=other), "2026-10-05T03:00:00Z")
    assert "demo" not in merged["PS5"]["evidence"] and "early_access" not in merged["PS5"]["evidence"]
    assert "demo" not in S.merge(None, game(), report(found=unread), CHECKED)["PS5"]["evidence"]


def test_the_demo_and_early_edition_are_published_while_the_product_is_current():
    current = state(evidence=evidence(demo=demo(), early_access=early()))
    assert S.platform_demos(current, CHECKED) == {"PS5": {
        "title": "A game DEMO", "url": demo()["source_url"], "released_at": "2027-02-14T16:00:00Z",
        "source": S.SOURCE_NAME, "checked_at": CHECKED}}
    assert S.platform_early_access(current, CHECKED) == {"PS5": {
        "edition": "數位豪華版", "title": "A game 數位豪華版", "url": early()["source_url"],
        "starts_at": "2027-02-26T16:00:00Z", "release_time_utc": "2027-03-01T16:00:00Z",
        "source": S.SOURCE_NAME, "checked_at": CHECKED}}
    # With its own price, the edition's row carries it like platform_prices.
    priced = state(evidence=evidence(early_access=early(price=DELUXE_PRICE)))
    assert S.platform_early_access(priced, CHECKED)["PS5"]["price"] == {
        "currency": "TWD", "free": False, "final_cents": 267000, "status": "preorder", "source": S.SOURCE_NAME,
        "source_url": early()["source_url"], "checked_at": CHECKED}
    sale = state(evidence=evidence(early_access=early(price=dict(DELUXE_PRICE, final_cents=213600,
                                                                  discount_ends_at="2026-10-10T15:59:00Z"))))
    assert S.platform_early_access(sale, CHECKED)["PS5"]["price"] == {
        "currency": "TWD", "free": False, "final_cents": 213600, "status": "preorder", "source": S.SOURCE_NAME,
        "source_url": early()["source_url"], "checked_at": CHECKED, "original_cents": 267000, "discount_pct": 20,
        "discount_ends_at": "2026-10-10T15:59:00Z"}
    # Weeks later without another answer, the product's demo and edition stand.
    later = "2026-10-19T03:00:01Z"
    assert S.platform_demos(current, later)["PS5"]["checked_at"] == CHECKED
    assert S.platform_early_access(current, later)["PS5"]["checked_at"] == CHECKED
    assert S.platform_demos(state(), CHECKED) == {} and S.platform_early_access(None, CHECKED) == {}
    row = normalize_game(game(), START, END, CHECKED, store_state=current)
    assert row["platform_demos"]["PS5"]["released_at"] == "2027-02-14T16:00:00Z"
    assert row["platform_early_access"]["PS5"]["edition"] == "數位豪華版"


def test_checks_from_before_the_demo_and_aliases_are_repeated_once_for_upcoming_versions():
    before, after, today = "2026-12-05T07:24:23Z", "2026-12-05T09:00:00Z", date(2026, 12, 5)
    # Upcoming, or without a PS5 day: once more now, then the usual turns.
    read = evidence(players=PLAYERS)  # Read with its player counts (PLAYERS_SINCE).
    for release in (date(2026, 12, 20), date(2027, 3, 2), None):
        assert S.is_due(state(checked=before, evidence=read), game(), release, today)
        assert not S.is_due(state(checked=after, evidence=read), game(), release, today)
        assert S.is_due(state(checked=before, evidence=None, outcome="unconfirmed"), game(), release, today)
    # Released versions keep their own turns.
    assert not S.is_due(state(checked=before, evidence=read), game(), date(2026, 10, 1), today)
    # Before the change there was nothing to repeat.
    assert not S.is_due(state(checked="2026-11-29T03:00:00Z"), game(), date(2027, 3, 2), date(2026, 11, 30))


# A later one-time check switched off, to see an earlier one alone.
LATER = datetime(2099, 1, 1, tzinfo=timezone.utc)


def test_an_upcoming_version_whose_early_edition_has_no_price_is_checked_once_more(monkeypatch):
    monkeypatch.setattr(S, "PREMIUM_EDITIONS_SINCE", LATER)  # Only this rule's own check.
    before, after, today = "2026-12-06T08:00:00Z", "2026-12-06T09:40:00Z", date(2026, 12, 6)
    unpriced = evidence(players=PLAYERS, early_access=early())
    for release in (date(2026, 12, 10), None):
        assert S.is_due(state(checked=before, evidence=unpriced), game(), release, today)
        assert not S.is_due(state(checked=after, evidence=unpriced), game(), release, today)
    # One with its price, one without an edition, or one already out keeps its turns.
    for read, release in ((evidence(players=PLAYERS, early_access=early(price=DELUXE_PRICE)), date(2026, 12, 10)),
                          (evidence(players=PLAYERS), date(2026, 12, 10)), (unpriced, date(2026, 12, 1))):
        assert not S.is_due(state(checked=before, evidence=read), game(), release, today)


def test_an_upcoming_confirmed_version_is_checked_once_more_for_every_premium_edition():
    before, after, today = "2026-12-06T12:00:00Z", "2026-12-06T12:20:00Z", date(2026, 12, 6)
    read = evidence(players=PLAYERS, early_access=early(price=DELUXE_PRICE))
    for release in (date(2027, 2, 13), None):
        assert S.is_due(state(checked=before, evidence=read), game(), release, today)
        assert not S.is_due(state(checked=after, evidence=read), game(), release, today)
    # One already out keeps its turns; one the store never confirmed has no edition page to read.
    assert not S.is_due(state(checked=before, evidence=read), game(), date(2026, 12, 1), today)
    assert not S.is_due(state(checked=before, evidence=None), game(), date(2027, 2, 13), today)


def test_a_version_out_before_the_calendar_is_an_earlier_release_never_on_the_calendar():
    # Coral Island (the owner, 2026-12-05): its PS5 version came out on 2023-11-14 on the Taiwan store.
    old = int(datetime(2023, 11, 14, tzinfo=timezone.utc).timestamp())
    raw = game(release_dates=[{"id": 9, "platform": {"id": 167}, "category": 0, "date": old, "region": 8}])
    before = state(evidence=evidence(release_time_utc="2023-11-14T15:00:00Z", date="2023-11-14"))
    row = normalize_game(raw, START, END, CHECKED, store_state=before)
    assert row["releases"] == []
    assert [(item["platform"], item["date"], item["timezone_status"]) for item in row["earlier_releases"]] == [
        ("PS5", "2023-11-14", "taiwan_official_date")]
    # Without the store, IGDB's day.
    row = normalize_game(raw, START, END, CHECKED)
    assert [(item["platform"], item["date"], item["source"]) for item in row["earlier_releases"]] == [("PS5", "2023-11-14", "IGDB")]
    # A day in the window is the calendar's, not an earlier release.
    row = normalize_game(game(), START, END, CHECKED, store_state=state())
    assert row["earlier_releases"] == [] and row["releases"][0]["date"] == "2027-03-02"


def test_versions_the_name_checks_left_unconfirmed_are_checked_once_by_store_number():
    before, after, today = "2026-12-05T09:00:00Z", "2026-12-06T08:00:00Z", date(2026, 12, 6)
    # Unconfirmed, released long ago or upcoming or without a day: once more, then the usual turns.
    for release in (date(2023, 11, 14), date(2026, 10, 14), date(2027, 3, 2), None):
        assert S.is_due(state(checked=before, evidence=None, outcome="unconfirmed"), game(), release, today)
        assert not S.is_due(state(checked=after, evidence=None, outcome="unconfirmed"), game(), release, today)
    # A confirmed version keeps its turns.
    assert not S.is_due(state(checked=before, evidence=evidence(players=PLAYERS)), game(), date(2026, 10, 1), today)


def test_the_ps5_versions_play_mode_follows_its_store_notices():
    rows = {"together": ({"local": 1, "online": 4}, "multiplayer"), "couch": ({"local": 4, "online": None}, "multiplayer"),
            "alone": ({"local": 1, "online": None}, "single")}
    for players, status in rows.values():
        modes = S.platform_play_modes(state(evidence=evidence(players=players)), CHECKED)
        assert modes == {"PS5": {"status": status, "local_players": players["local"], "online_players": players["online"],
                                 "source": S.SOURCE_NAME, "source_url": PUBLIC, "checked_at": CHECKED}}
    # Online only or unread: nothing; forged counts are not kept.
    for players in ({"local": None, "online": 1}, None):
        assert S.platform_play_modes(state(evidence=evidence(players=players)), CHECKED) == {}
    for players in ({"local": 0, "online": 4}, {"local": "2", "online": None}, {"local": None, "online": None},
                    {"local": 1}, {"local": 1, "online": 4, "couch": 2}):
        assert "players" not in S.valid_evidence(evidence(players=players))
    assert S.valid_evidence(evidence(players={"local": 1, "online": 4}))["players"] == {"local": 1, "online": 4}
    # It reaches the page.
    row = normalize_game(game(), START, END, CHECKED, store_state=state(evidence=evidence(players={"local": 1, "online": 4})))
    assert row["platform_play_modes"]["PS5"]["status"] == "multiplayer"


def test_a_confirmed_version_read_before_player_counts_is_checked_once_more():
    before, after, today = "2026-12-05T13:10:00Z", "2026-12-05T15:40:00Z", date(2026, 12, 5)
    for release in (date(2023, 11, 14), date(2026, 12, 20), None):
        assert S.is_due(state(checked=before), game(), release, today)
        assert not S.is_due(state(checked=after), game(), release, today)


def test_a_version_whose_languages_named_no_chinese_is_checked_once_more_for_its_names():
    # 2026-12-06, the owner: 「直接修」 — names now count without Chinese, and with the game's other editions.
    before, after, today = "2026-12-05T15:40:00Z", "2026-12-06T02:30:00Z", date(2026, 12, 6)
    english = evidence(supported_languages=["en"], complete=False, players=PLAYERS)
    unread = evidence(supported_languages=[], complete=False, evidence_type=None, players=PLAYERS)
    for read in (english, unread):
        assert S.is_due(state(checked=before, evidence=read), game(), date(2026, 10, 1), today)
        assert not S.is_due(state(checked=after, evidence=read), game(), date(2026, 10, 1), today)
    # Chinese already named, or a complete list: their own turns.
    for read in (evidence(supported_languages=["zh"], complete=False, evidence_type="official_chinese_unspecified",
                          players=PLAYERS), evidence(supported_languages=["en", "ja"], players=PLAYERS)):
        assert not S.is_due(state(checked=before, evidence=read), game(), date(2026, 10, 1), today)


def test_a_games_prices_are_read_until_30_days_after_its_latest_day():
    # 2026-12-06, the owner: all versions together, until the latest one's day + 30
    # (Tropico 7: Steam 1/29 → 2/28); IGDB's PC day stands in for Steam's, 7 days later.
    assert S.price_until([date(2027, 1, 28)]) == date(2027, 2, 27)
    assert S.price_until([date(2027, 1, 28)], [date(2027, 1, 29)]) == date(2027, 3, 7)
    assert S.price_until([date(2023, 11, 14), date(2026, 12, 8)]) == date(2027, 1, 7)
    assert S.price_until([], [date(2026, 10, 30)]) == date(2026, 12, 6)
    assert S.price_until([]) is None


def test_an_old_ps5_versions_price_is_read_again_while_another_version_is_coming():
    # Coral Island: PS5 2023-11-14, Switch 2 12/8 → its PS5 price is read every 3 days until 1/7.
    old = date(2023, 11, 14)
    def due(checked, today, until):
        return S.is_due(state(checked=checked), game(), old, today, until)
    assert due("2026-12-06T03:00:00Z", date(2026, 12, 9), date(2027, 1, 7))
    assert not due("2026-12-07T03:00:00Z", date(2026, 12, 9), date(2027, 1, 7))  # Read 2 days ago.
    assert due("2027-01-04T03:00:00Z", date(2027, 1, 7), date(2027, 1, 7))
    assert not due("2027-01-04T03:00:00Z", date(2027, 1, 8), date(2027, 1, 7))  # Then no more,
    assert not due("2026-12-06T03:00:00Z", date(2026, 12, 9), None)  # nor on its own day's 30 days.
    # A PS5 version out 1/28 of a game whose PC day is 1/29: read past its own 30 days, to 3/7.
    later = state(checked="2027-03-01T03:00:00Z")
    assert S.is_due(later, game(), date(2027, 1, 28), date(2027, 3, 4), date(2027, 3, 7))
    assert not S.is_due(later, game(), date(2027, 1, 28), date(2027, 3, 4))


# 2026-12-24, the owner: 「有些遊戲上市後 DEMO被拿掉了 但我們網頁還顯示有DEMO」.
def test_a_released_version_with_a_demo_is_read_after_its_prices_are_not():
    old, until = date(2026, 8, 5), date(2026, 9, 4)
    with_demo = state(checked="2026-12-05T03:00:00Z", evidence=evidence(demo=demo()))
    assert S.is_due(with_demo, game(), old, date(2026, 12, 9), until)
    assert S.is_due(with_demo, game(), old, date(2026, 12, 9))
    assert not S.is_due(state(checked="2026-12-07T03:00:00Z", evidence=evidence(demo=demo())), game(), old,
                        date(2026, 12, 9), until)  # Read 2 days ago.
    assert not S.is_due(state(checked="2026-12-07T03:00:00Z"), game(), old, date(2026, 12, 25), until)  # No demo.


def test_a_demo_the_store_took_down_goes_and_one_it_did_not_answer_for_stays():
    price = {"currency": "TWD", "status": "onsale", "regular_cents": 199000, "final_cents": 199000,
             "discount_ends_at": None}
    later = "2027-04-20T03:00:00Z"
    before = state(confirmed="2027-03-05T03:00:00Z", checked="2027-03-05T03:00:00Z", evidence=evidence(demo=demo()))
    # The product's page no longer lists it, or the store no longer has the product.
    assert S.platform_demos(S.merge(before, game(), report(), later, priced=False), later) == {}
    gone = S.merge(before, game(), report("unconfirmed"), later, priced=False)
    assert S.platform_demos(gone, later) == {} and gone["PS5"]["evidence"]["date"] == "2027-03-02"
    # The demo's own page is gone (resolve_extras gives none).
    assert S.platform_demos(S.merge(before, game(), report(found=evidence(demo=None)), later), later) == {}
    # No answer says nothing about it.
    for outcome in ("unavailable", "rate_limited", "budget_exhausted"):
        assert S.platform_demos(S.merge(before, game(), report(outcome), later, priced=False), later), outcome
    unread = report(found=evidence(demo={"product_id": DEMO, "unread": True}))
    assert S.platform_demos(S.merge(before, game(), unread, later, priced=False), later)
    # A read for the demo alone brings no price back.
    found = report(found=evidence(demo=demo(), price=price, early_access=early(price=DELUXE_PRICE)))
    kept = S.merge(before, game(), found, later, priced=False)
    assert S.platform_demos(kept, later) and kept["PS5"]["evidence"]["price"] is None
    assert "price" not in S.platform_early_access(kept, later)["PS5"]
    assert S.merge(before, game(), found, later)["PS5"]["evidence"]["price"] == price


# 2026-12-06, the owner: 「目前PS有商店頁 則以PS商店頁為主 PS商店頁 沒寫日期 那就是日期未定
# 如果沒有PS商店頁 則一樣用 IGDB來表示」.
CONCEPT_PAGE = "https://store.playstation.com/zh-hant-tw/concept/10008772"


def undated(**changes):
    return evidence(**{"source_url": CONCEPT_PAGE, "product_id": None, "concept_id": "10008772",
                       "official_title": "Kitaria Fables 2", "supported_languages": [], "complete": False,
                       "evidence_type": None, "release_time_utc": None, "date": None,
                       "release_status": "undated", "store_release_type": "COMING_SOON", **changes})


def test_a_store_page_without_a_day_is_valid_undated_evidence():
    row = S.valid_evidence(undated())
    assert (row["release_status"], row["store_release_type"], row["date"]) == ("undated", "COMING_SOON", None)
    product = S.valid_evidence(evidence(release_time_utc=None, date=None, release_status="undated", store_release_type="YEAR"))
    assert product["release_status"] == "undated" and product["product_id"] == PRODUCT
    for bad in (undated(date="2027-04-22"), undated(release_time_utc="2027-04-21T16:00:00Z", date="2027-04-22"),
                undated(store_release_type="DAY_MONTH_YEAR"), undated(store_release_type=None),
                undated(release_status="soon")):
        assert S.valid_evidence(bad) is None
    # A dated row carries no status.
    assert "release_status" not in S.valid_evidence(evidence())


def test_a_ps5_version_its_store_lists_without_a_day_leaves_the_calendar_for_日期未定():
    stamp = int(datetime(2027, 4, 22, tzinfo=timezone.utc).timestamp())
    raw = game(name="Kitaria Fables 2", platforms=[{"id": 167}, {"id": 508}],
               websites=[{"url": "https://store.playstation.com/en-us/concept/10008772"}],
               release_dates=[{"id": 9, "platform": {"id": 167}, "category": 0, "date": stamp, "region": 8},
                              {"id": 10, "platform": {"id": 508}, "category": 0, "date": stamp, "region": 8}])
    request = "https://store.playstation.com/en-tw/concept/10008772"
    store = {"igdb_id": 123, "name_en": "Kitaria Fables 2", "PS5": {
        "outcome": "confirmed", "urls": [request], "checked_at": CHECKED, "attempted_at": CHECKED,
        "request_url": request, "evidence": undated(), "confirmed_at": CHECKED}}
    row = normalize_game(raw, START, END, CHECKED, store_state=store)
    assert [(item["platform"], item["date"]) for item in row["releases"]] == [("NS2", "2027-04-22")]
    assert row["earlier_releases"] == []
    assert row["undated_releases"] == [{
        "platform": "PS5", "precision": "undated", "region": "taiwan", "source": "official_registry",
        "date_basis": "taiwan_store_undated", "store_release_type": "COMING_SOON", "official_source_url": CONCEPT_PAGE,
        "official_source_name": "PlayStation Store 台灣", "official_verified_at": CHECKED, "official_product_id": None,
        "official_concept_id": "10008772"}]
    assert row["platform_urls"]["PS5"] == CONCEPT_PAGE
    # No store page: IGDB's day, as before.
    row = normalize_game(raw, START, END, CHECKED)
    assert [(item["platform"], item["date"]) for item in row["releases"]] == [("NS2", "2027-04-22"), ("PS5", "2027-04-22")]
    assert row["undated_releases"] == []
    # Weeks without another answer: still 日期未定, not IGDB's day (2026-12-07).
    late = "2026-10-20T03:00:00Z"
    assert normalize_game(raw, START, END, late, store_state=store)["undated_releases"][0]["platform"] == "PS5"
    # A PS5-only game the store lists without a day has no day on the calendar.
    alone = game(websites=[{"url": "https://store.playstation.com/en-us/concept/10008772"}])
    row = normalize_game(alone, START, END, CHECKED, store_state={**store, "name_en": "A game"})
    assert row["releases"] == [] and "no_exact_release_in_window" in row["eligibility_reasons"]


def test_a_game_with_only_an_undated_ps5_version_and_a_steam_version_is_published_apart():
    """2026-12-06, the owner: 「PS5版月曆不出現 只出現在遊戲頁那邊」 (Warhammer 40,000: Dark Heresy)."""
    from nintendo_backend.catalog import build_documents
    request = "https://store.playstation.com/en-tw/concept/10008772"
    store = {"igdb_id": 123, "name_en": "A game", "PS5": {
        "outcome": "confirmed", "urls": [request], "checked_at": CHECKED, "attempted_at": CHECKED,
        "request_url": request, "evidence": undated(), "confirmed_at": CHECKED}}
    steam = {"url": "https://store.steampowered.com/app/3710600/Warhammer_40000_Dark_Heresy/"}
    concept = {"url": "https://store.playstation.com/en-us/concept/10008772"}
    master, catalog, status = build_documents([game(websites=[concept, steam])], start=START, checked_at=CHECKED,
                                              store_states={"igdb:123": store})
    assert catalog["games"] == [] and status["public_count"] == 0 and status["undated_count"] == 1
    [row] = catalog["undated_games"]
    assert row["id"] == "igdb:123" and row["releases"] == [] and row["platform_urls"] == {"PS5": CONCEPT_PAGE}
    assert [item["platform"] for item in row["undated_releases"]] == ["PS5"]
    assert "raw" not in row and "official_store" not in row and not master["games"]["igdb:123"]["calendar_eligible"]
    # Without a Steam version (or with two), or not qualified otherwise: not published.
    for websites, changes in (([concept], {}), ([concept, steam, {"url": "https://store.steampowered.com/app/42/"}], {}),
                              ([concept, steam], {"hypes": 10})):
        _, catalog, status = build_documents([game(websites=websites, **changes)], start=START, checked_at=CHECKED,
                                             store_states={"igdb:123": store})
        assert catalog["games"] == [] and catalog["undated_games"] == [] and status["undated_count"] == 0
    # The store's day puts it back on the calendar.
    dated = {**store, "PS5": {**store["PS5"], "evidence": evidence(product_id=None, concept_id="10008772",
                                                                   source_url=CONCEPT_PAGE)}}
    _, catalog, _ = build_documents([game(websites=[concept, steam])], start=START, checked_at=CHECKED,
                                    store_states={"igdb:123": dated})
    assert [item["platform"] for item in catalog["games"][0]["releases"]] == ["PS5"] and catalog["undated_games"] == []


def test_games_not_out_yet_are_read_once_more_for_the_store_pages_own_day(monkeypatch):
    monkeypatch.setattr(S, "PREMIUM_EDITIONS_SINCE", LATER)  # Only this rule's own check.
    before, after, today = "2026-12-06T03:00:00Z", "2026-12-06T08:00:00Z", date(2026, 12, 6)
    for release, read in ((date(2027, 3, 9), evidence(players=PLAYERS)), (None, None), (date(2026, 12, 6), None)):
        assert S.is_due(state(checked=before, evidence=read), game(), release, today)
        assert not S.is_due(state(checked=after, evidence=read), game(), release, today)
    # A version already out keeps its turns once the store gave its day.
    assert not S.is_due(state(checked=before, evidence=evidence(players=PLAYERS)), game(), date(2026, 10, 1), today)
    # Past IGDB's day without one from the store (2026-12-06, 歸零巡禮: the page says
    # only 2026 and the site kept IGDB's 11/03): read once more as well.
    for read in (None, {k: v for k, v in evidence(players=PLAYERS).items() if k != "date"}):
        assert S.is_due(state(checked=before, evidence=read), game(), date(2026, 11, 3), today)
        assert not S.is_due(state(checked=after, evidence=read), game(), date(2026, 11, 3), date(2026, 12, 7))


US = REQUEST.replace("en-tw", "en-us")


def unmatched(**changes):
    return state(outcome="unconfirmed", evidence=None, confirmed_at=None, request_url=None, **changes)


def test_a_ps5_version_the_taiwan_store_does_not_have_links_the_us_store_item_igdb_links():
    # The owner (2026-12-08): 「PlayStation 商店（美國）」 when the Taiwan store does not have it.
    for store in (None, unmatched(listed=False),
                  state(outcome="unavailable", evidence=None, confirmed_at=None, request_url=None, checked_at=None)):
        row = normalize_game(game(), START, END, CHECKED, store_state=store)
        assert (row["platform_urls"], row["playstation_url"]) == ({"PS5": US}, None)
    # The Taiwan store has the item, unmatched (another platform, say): likely another product.
    assert normalize_game(game(), START, END, CHECKED, store_state=unmatched(listed=True))["platform_urls"] == {}
    # A check from before that was recorded: none until it is checked once more (is_due).
    assert normalize_game(game(), START, END, CHECKED, store_state=unmatched())["platform_urls"] == {}
    # Confirmed: the Taiwan item.
    assert normalize_game(game(), START, END, CHECKED, store_state=state())["platform_urls"] == {"PS5": PUBLIC}
    # Only the US store, and only an item page.
    for url in (REQUEST.replace("en-tw", "en-gb"), "https://www.playstation.com/en-us/games/a-game/"):
        assert normalize_game(game(websites=[{"url": url}]), START, END, CHECKED, store_state=None)["platform_urls"] == {}


def test_a_check_records_whether_the_taiwan_store_has_the_item_and_an_error_keeps_it():
    for listed in (True, False):
        found = S.merge(None, game(), {"taiwan": {**report("unconfirmed")["taiwan"], "listed": listed}}, CHECKED)
        assert found["PS5"]["listed"] is listed and S.validated_state(game(), found, CHECKED)["PS5"]["listed"] is listed
        later = S.merge(found, game(), report("unavailable"), "2026-10-05T03:00:00Z")
        assert later["PS5"]["listed"] is listed and S.taiwan_listed(later) is listed
    assert S.merge(None, game(), report(), CHECKED)["PS5"]["listed"] is True
    # Never answered: nothing recorded, nothing listed.
    unanswered = S.merge(None, game(), report("unavailable"), CHECKED)
    assert "listed" not in unanswered["PS5"] and not S.taiwan_listed(unanswered) and not S.taiwan_listed(None)
    # A forged value is dropped.
    forged = unmatched(listed="yes")
    assert "listed" not in S.validated_state(game(), forged, CHECKED)["PS5"]


def test_an_unmatched_check_from_before_listing_was_recorded_is_repeated_once_for_a_us_store_item():
    before, after, today = "2026-12-08T09:00:00Z", "2026-12-08T11:00:00Z", date(2026, 12, 8)
    for release in (date(2026, 12, 1), date(2027, 3, 1), None):
        assert S.is_due(unmatched(checked=before), game(), release, today)
        assert not S.is_due(unmatched(checked=after, listed=False), game(), release, today)
        # Without a US store item, or once listing is recorded: its turns as before.
        assert not S.is_due(unmatched(checked=before), game(websites=[{"url": REQUEST}]), release, today)
        assert not S.is_due(unmatched(checked=before, listed=True), game(), release, today)
