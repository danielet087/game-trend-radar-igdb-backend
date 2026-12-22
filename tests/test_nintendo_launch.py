from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

import pytest

from nintendo_backend import nintendo_launch as L
from scripts.publish import FILES, PublishError, validate_bundle
from tests.test_nintendo_store import CHECKED, METAPHOR, OCARINA, NOW, Codes, Prices, collected, metaphor, ocarina, price

GAME = {"id": 1}
DAY = date(2026, 12, 10)
NSUID = "70010000115287"
TODAY = "2026-12-22T00:30:00Z"


def found(start, country="TW"):
    return {country: (NSUID, start)}


def stored(time_utc="2026-12-09T16:00:00Z", country="TW"):
    return {"igdb_id": 1, "NS": {"time_utc": time_utc, "country": country, "nsuid": NSUID, "basis": "launch_discount"}}


@pytest.mark.parametrize("start,kept", [
    ("2026-12-09T16:00:00Z", True),   # Taiwan's own midnight.
    ("2026-12-08T04:00:00Z", True),   # 36 hours before it, and
    ("2026-12-08T03:59:59Z", False),  # earlier: a preorder's discount.
    ("2026-12-11T04:00:00Z", True),
    ("2026-12-11T04:00:01Z", False),  # A sale after the launch.
    (None, False), ("soon", False),
])
def test_a_discounts_start_near_the_versions_day_is_its_launch(start, kept):
    state = L.merge(None, GAME, "NS", DAY, found(start), TODAY)
    assert state == (stored(start) if kept else None)


def test_the_first_time_found_stays_until_the_day_moves_away():
    first = L.merge(None, GAME, "NS", DAY, {**found("2026-12-09T15:00:00Z", "JP"), **found("2026-12-09T16:00:00Z")}, TODAY)
    assert first == stored()  # Taiwan's before Japan's.
    assert L.merge(first, GAME, "NS", DAY, found("2026-12-10T16:00:00Z"), TODAY) == first
    assert L.validated_state(GAME, first, TODAY, {"NS": DAY}) == first
    assert L.validated_state(GAME, first, TODAY, {"NS": date(2026, 12, 12)}) is None
    # Without a day for now it is kept, but not published.
    assert L.validated_state(GAME, first, TODAY, {}) == first and L.public(first, {}) == {}
    assert L.public(first, {"NS": DAY}) == {"NS": {"time_utc": "2026-12-09T16:00:00Z", "region": "taiwan", "basis": "launch_discount"}}
    # A start still to come, or no day, measures nothing.
    assert L.merge(None, GAME, "NS", DAY, found("2026-12-09T16:00:00Z"), "2026-12-09T15:59:59Z") is None
    assert L.merge(None, GAME, "NS", None, found("2026-12-09T16:00:00Z"), TODAY) is None


@pytest.mark.parametrize("change", [{"country": "KR"}, {"nsuid": "1"}, {"basis": "guess"}, {"time_utc": "2026-12-23T00:00:00Z"},
                                    {"time_utc": None}, {"extra": 1}])
def test_a_stored_time_that_does_not_hold_up_is_dropped(change):
    state = stored()
    state["NS"].update(change)
    assert L.validated_state(GAME, state, TODAY, {"NS": DAY}) is None
    assert L.validated_state({"id": 2}, stored(), TODAY, {"NS": DAY}) is None


def test_japan_and_the_united_states_are_asked_from_two_days_before_to_a_month_after():
    asked = [L.wanted(None, "NS", DAY, DAY + timedelta(days=days)) for days in (-3, -2, 30, 31)]
    assert asked == [False, True, True, False]
    assert not L.wanted(stored(), "NS", DAY, DAY) and L.wanted(stored(), "NS2", DAY, DAY) and not L.wanted(None, "NS", None, DAY)


def release(day, region, source="official_registry", japan=None, platform="NS"):
    return {"platform": platform, "date": day, "region": region, "source": source, **({"japan_date": japan} if japan else {})}


@pytest.mark.parametrize("row,name,shown", [
    (release("2026-12-10", "taiwan", japan="2026-12-10"), "same_day_in_japan", "2026-12-09T16:00:00+00:00"),
    (release("2026-12-10", "taiwan", japan="2026-12-11"), "day_later_in_japan", "2026-12-10T15:00:00+00:00"),
    (release("2026-12-18", "japan"), "japan_only", "2026-12-17T15:00:00+00:00"),
    (release("2026-12-10", "worldwide", "IGDB"), "igdb_only", "2026-12-10T05:00:00+00:00"),
    ({**release("2026-12-10", "north_america", "IGDB"), "source_date": "2026-12-09"}, "igdb_only", "2026-12-09T16:00:00+00:00"),
    (release("2026-12-10", "europe", "IGDB"), "other", "2026-12-09T16:00:00+00:00"),
    (release("2026-12-10", "taiwan"), "other", "2026-12-09T16:00:00+00:00"),
])
def test_each_release_row_is_checked_against_the_instant_the_site_gives_it(row, name, shown):
    assert L.rule(row)[0] == name and L.rule(row)[1].astimezone(timezone.utc).isoformat() == shown


def test_the_receipt_counts_each_rules_right_days_and_hours():
    def public(id_, row, time_utc, region="taiwan"):
        return {"id": id_, "releases": [row], "platform_on_sale": {row["platform"]: {"time_utc": time_utc, "region": region,
                                                                                      "basis": "launch_discount"}}}
    rows = [public("a", release("2026-12-10", "taiwan", japan="2026-12-10"), "2026-12-09T16:00:00Z"),
            public("b", release("2026-12-10", "taiwan", japan="2026-12-10"), "2026-12-09T18:00:00Z"),
            # An hour after Japan's midnight: already the next day in Taiwan.
            public("c", release("2026-12-18", "japan", platform="NS2"), "2026-12-17T16:00:00Z", "japan"),
            {"id": "d", "releases": [release("2026-12-10", "taiwan")], "platform_on_sale": {}}]
    summary = L.summary(rows, {"JP": {"status": "ok", "requested": 1, "request_count": 1, "more": 0}})
    assert summary["measured"] == 3 and summary["regions"] == {"japan": 1, "taiwan": 2}
    assert summary["rules"]["same_day_in_japan"] == {"measured": 2, "right_day": 2, "hours": {"min": 0.0, "median": 1.0, "max": 2.0}}
    assert summary["rules"]["japan_only"] == {"measured": 1, "right_day": 0, "hours": {"min": 1.0, "median": 1.0, "max": 1.0}}
    assert summary["wrong_day"] == [{"id": "c", "platform": "NS2", "rule": "japan_only", "shown_utc": "2026-12-17T15:00:00Z",
                                     "time_utc": "2026-12-17T16:00:00Z", "region": "japan"}]
    assert summary["rules"]["other"] == {"measured": 0, "right_day": 0, "hours": None}
    assert summary["reads"] == {"JP": {"status": "ok", "requested": 1, "request_count": 1}}


class Starts(Prices):
    def __init__(self, starts, **options):
        super().__init__(**options)
        self.starts = starts

    def fetch(self, nsuids):
        return {**super().fetch(nsuids), "starts": {nsuid: self.starts[nsuid] for nsuid in nsuids if nsuid in self.starts}}


def test_collect_keeps_a_launch_and_the_next_days_sale_does_not_replace_it():
    # Metaphor's Taiwan day is 2026-11-12; Zelda's is not measured by Taiwan.
    taiwan = Starts({METAPHOR: "2026-11-11T16:00:00Z"}, prices={METAPHOR: price(), OCARINA: price(44900, 44900)})
    japan, america = Starts({}), Starts({})
    (master, public, status), _ = collected(taiwan_prices=taiwan, launch_clients={"JP": japan, "US": america})
    games = {row["igdb_id"]: row for row in public["games"]}
    assert games[1001]["platform_on_sale"] == {"NS2": {"time_utc": "2026-11-11T16:00:00Z", "region": "taiwan",
                                                       "basis": "launch_discount"}}
    assert games[1002]["platform_on_sale"] == {} and L.FIELD not in games[1001]
    assert status["nintendo_launch_times"]["measured"] == 1
    assert status["nintendo_launch_times"]["reads"]["JP"] == {"status": "ok", "requested": 0, "request_count": 0}
    documents = dict(zip(FILES, (master, public, status)))
    validate_bundle(documents, now=NOW)
    # The publisher rebuilds the public time from the ledger.
    forged = deepcopy(documents)
    next(row for row in forged[FILES[1]]["games"] if row["igdb_id"] == 1001)["platform_on_sale"]["NS2"]["region"] = "japan"
    with pytest.raises(PublishError):
        validate_bundle(forged, now=NOW)
    sale = Starts({METAPHOR: "2026-11-12T16:00:00Z"}, prices={METAPHOR: price()})
    (master, public, _), _ = collected(master, "2026-11-21T00:30:00Z", date(2026, 11, 21), taiwan_prices=sale,
                                       launch_clients={"JP": japan, "US": america})
    assert {row["igdb_id"]: row for row in public["games"]}[1001]["platform_on_sale"]["NS2"]["time_utc"] == "2026-11-11T16:00:00Z"
    # A run without the clients keeps what is stored.
    (_, public, status), _ = collected(master, "2026-11-22T00:30:00Z", date(2026, 11, 22))
    assert {row["igdb_id"]: row for row in public["games"]}[1001]["platform_on_sale"] and "nintendo_launch_times" not in status


def test_collect_asks_the_united_states_only_for_a_version_taiwan_and_hong_kong_did_not_measure():
    pages = {number: f"https://www.nintendo.com/us/store/products/game-{number}-switch-2/" for number in (1001, 1002)}
    games = [metaphor(websites=[{"url": pages[1001]}]), ocarina(websites=[{"url": pages[1002]}])]
    codes = Codes({pages[1001]: {"status": "ok", "codes": ["BEEPAAAAA"], "nsuids": {"BEEPAAAAA": "70010000000001"}},
                   pages[1002]: {"status": "ok", "codes": ["BEEPBBBBB"], "nsuids": {"BEEPBBBBB": "70010000000002"}}})
    taiwan = Starts({METAPHOR: "2026-11-11T16:00:00Z"}, prices={METAPHOR: price()})
    america = Starts({"70010000000002": "2026-11-05T17:00:00Z"}, prices={})
    (master, public, status), _ = collected(games=games, codes=codes, taiwan_prices=taiwan, launch_clients={"US": america})
    zelda = next(row for row in public["games"] if row["igdb_id"] == 1002)
    assert america.calls == [["70010000000002"]]
    assert zelda["platform_on_sale"] == {"NS2": {"time_utc": "2026-11-05T17:00:00Z", "region": "north_america",
                                                 "basis": "launch_discount"}}
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
