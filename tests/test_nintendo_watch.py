from datetime import date, datetime, timedelta, timezone
import json

import pytest

from nintendo_backend import nintendo_eshop, nintendo_launch as L, nintendo_watch as W
from nintendo_backend.collect import watch_list
from scripts.publish import FILES, validate_bundle
from tests.test_nintendo_launch import DAY, GAME, NSUID, TODAY, Starts, found, stored
from tests.test_nintendo_store import METAPHOR, NOW, OCARINA, collected, price

SHARED, JAPAN = "70010000112022", "70010000073325"
KEY = "igdb:1|NS2"


def taipei(day, hour, minute=6):
    return datetime(2027, 1, day, hour, minute, tzinfo=W.TAIPEI)


def listed(day="2027-01-08", nsuid=SHARED, countries=("TW", "HK"), id_="igdb:1"):
    return W.valid_list({"schema_version": 1, "versions": [
        {"id": id_, "platform": "NS2", "day": day, "nsuid": nsuid, "countries": list(countries)}]})


class Shop:
    """The price service: {country: {nsuid: sales_status}} and each country's read status."""
    def __init__(self, sales, status=None):
        self.answers, self.statuses, self.calls = sales, status or {}, []

    def __call__(self, country):
        shop = self

        class Client:
            request_count = 0

            def sales(self, nsuids):
                self.request_count += 1
                shop.calls.append((country, nsuids))
                status = shop.statuses.get(country, "ok")
                return {"status": status, "sales": {n: shop.answers.get(country, {}).get(n, "not_found") for n in nsuids}
                        if status == "ok" else {}}
        return Client()


def looks(steps, versions=None):
    """Run looks one after another, each with what the last one saved; [(now, shop)]."""
    seen, versions = None, versions or listed()
    for now, shop in steps:
        after, _ = W.look(versions, W.valid_seen(json.loads(json.dumps(seen)), now), now, shop)
        seen = after or seen
    return seen


def test_a_night_runs_from_the_evening_to_four_and_belongs_to_the_evening():
    assert W.night_of(taipei(7, 22)) == W.night_of(taipei(8, 4, 59)) == date(2027, 1, 7)
    assert W.night_of(taipei(8, 5, 0)) is None and W.night_of(taipei(7, 21, 59)) is None


@pytest.mark.parametrize("night,due", [(6, False), (7, True), (8, True), (9, True), (10, False)])
def test_a_version_is_asked_for_the_night_before_its_day_and_two_more(night, due):
    shop = Shop({"TW": {SHARED: "unreleased"}})
    seen, lines = W.look(listed(), W.valid_seen(None, taipei(night, 22)), taipei(night, 22), shop)
    assert bool(shop.calls) is due and (seen is not None) is due
    assert due or lines == ["今晚沒有遊戲要上市，沒有向任天堂發請求。"]


def test_outside_the_nights_hours_nothing_is_asked():
    shop = Shop({})
    assert W.look(listed(), W.valid_seen(None, taipei(8, 12)), taipei(8, 12), shop)[0] is None and not shop.calls


@pytest.mark.parametrize("before", ["unreleased", "preorder"])
def test_closed_an_hour_ago_and_on_sale_now_is_the_launch(before):
    closed, open_ = Shop({"TW": {SHARED: before}}), Shop({"TW": {SHARED: "onsale"}})
    seen = looks([(taipei(7, 23), closed), (taipei(8, 0), open_), (taipei(8, 1), open_)])
    assert seen["versions"][KEY] == {"nsuid": SHARED, "country": "TW", "status": "onsale",
                                     "hour": "2027-01-07T16:00:00Z", "opened": "2027-01-07T16:00:00Z"}
    # Seen on sale: not asked again, though the look is counted.
    assert len(open_.calls) == 1 and seen["nights"]["2027-01-07"]["hours"] == [23, 0, 1]
    products = {"TW": SHARED, "HK": SHARED, "JP": None}
    assert W.opened(seen, "igdb:1", "NS2", products) == ("TW", SHARED, "2027-01-07T16:00:00Z")
    # Another product, or another version, was not measured.
    assert W.opened(seen, "igdb:1", "NS2", {"TW": NSUID}) is None and W.opened(seen, "igdb:1", "NS", products) is None


def test_a_missed_look_a_failed_read_or_a_first_look_on_sale_records_nothing():
    closed, open_ = Shop({"TW": {SHARED: "unreleased"}}), Shop({"TW": {SHARED: "onsale"}})
    down = Shop({}, {"TW": "unavailable"})
    for steps in ([(taipei(7, 22), closed), (taipei(8, 0), open_)],
                  [(taipei(7, 22), closed), (taipei(7, 23), down), (taipei(8, 0), open_)],
                  [(taipei(7, 22), open_)],
                  # Closed at 04:05, on sale the next evening.
                  [(taipei(8, 4), closed), (taipei(8, 22), open_)]):
        seen = looks(steps)
        assert seen["versions"][KEY]["status"] == "onsale" and "opened" not in seen["versions"][KEY]
    assert down.calls == [("TW", [SHARED])]  # No answer from Taiwan is not a "not sold": Hong Kong is not asked.


def test_a_look_that_ran_late_still_follows_the_hour_before():
    closed, open_ = Shop({"TW": {SHARED: "unreleased"}}), Shop({"TW": {SHARED: "onsale"}})
    assert "opened" in looks([(taipei(7, 23, 6), closed), (taipei(8, 0, 58), open_)])["versions"][KEY]
    assert "opened" in looks([(taipei(8, 0, 2), closed), (taipei(8, 0, 7), open_)])["versions"][KEY]


def test_hong_kong_is_asked_for_what_taiwan_does_not_sell_and_japan_for_its_own():
    versions = {**listed(), **listed(nsuid=JAPAN, countries=("JP",), id_="igdb:2")}
    closed = Shop({"HK": {SHARED: "unreleased"}, "JP": {JAPAN: "preorder"}})
    open_ = Shop({"HK": {SHARED: "onsale"}, "JP": {JAPAN: "onsale"}})
    seen = looks([(taipei(7, 22), closed), (taipei(7, 23), open_)], versions)
    assert closed.calls == [("TW", [SHARED]), ("HK", [SHARED]), ("JP", [JAPAN])]
    assert {key: (row["country"], row["opened"]) for key, row in seen["versions"].items()} == {
        KEY: ("HK", "2027-01-07T15:00:00Z"), "igdb:2|NS2": ("JP", "2027-01-07T15:00:00Z")}
    # Taiwan starting to sell what only Hong Kong had is not a launch seen.
    assert "opened" not in looks([(taipei(7, 22), closed), (taipei(7, 23), Shop({"TW": {SHARED: "onsale"}}))])["versions"][KEY]


def test_a_rate_limit_ends_the_nights_requests_but_not_the_next_nights():
    versions = {**listed(), **listed(nsuid=JAPAN, countries=("JP",), id_="igdb:2")}
    limited, later = Shop({}, {"TW": "rate_limited"}), Shop({"TW": {SHARED: "unreleased"}})
    seen = looks([(taipei(7, 22), limited), (taipei(7, 23), later)], versions)
    assert limited.calls == [("TW", [SHARED])] and not later.calls
    assert seen["nights"]["2027-01-07"] == {"hours": [22, 23], "requests": 1, "failed": 0, "rate_limited": True}
    assert looks([(taipei(7, 22), limited), (taipei(8, 22), later)], versions) and later.calls[0] == ("TW", [SHARED])
    receipt = W.report(versions, seen, date(2027, 1, 8))
    assert receipt == {"night": "2027-01-07", "versions": 2, "looks": 2, "missed": 5, "requests": 1, "failed": 0,
                       "rate_limited": True, "opened": {}}


def test_the_receipt_of_a_night_without_a_launch_or_without_a_single_look():
    empty = W.valid_seen(None, NOW)
    assert W.report({}, empty, date(2027, 1, 8))["missed"] == 0
    assert W.report(listed(), empty, date(2027, 1, 8))["missed"] == 7


def test_the_list_covers_three_nights_and_leaves_out_what_has_no_product():
    rows = [("igdb:1", "NS2", date(2027, 1, day), SHARED, JAPAN) for day in (6, 7, 11, 12)]
    rows += [("igdb:2", "NS", date(2027, 1, 8), None, JAPAN), ("igdb:3", "NS", date(2027, 1, 8), None, None)]
    document = W.plan(rows, date(2027, 1, 8), "2027-01-08T00:30:00Z")
    assert [(row["id"], row["day"], row["countries"]) for row in document["versions"]] == [
        ("igdb:1", "2027-01-07", ["TW", "HK"]), ("igdb:2", "2027-01-08", ["JP"]), ("igdb:1", "2027-01-11", ["TW", "HK"])]
    assert len(W.valid_list(document)) == 2  # Keyed by version.


@pytest.mark.parametrize("change", [{"id": "igdb:1;"}, {"platform": "PS5"}, {"day": "soon"}, {"nsuid": "7001&x=1"},
                                    {"countries": ["US"]}, {"more": 1}])
def test_a_malformed_list_row_is_left_out(change):
    row = {**listed()[KEY], **change}
    assert W.valid_list({"schema_version": 1, "versions": [row]}) == {}


@pytest.mark.parametrize("document", [None, [], {}, {"schema_version": 1, "versions": 3, "nights": 3}, {"schema_version": 2}])
def test_a_missing_or_malformed_file_counts_as_absent(document):
    assert W.valid_list(document) == {} and W.valid_seen(document, NOW) == {"schema_version": 1, "versions": {}, "nights": {}}


@pytest.mark.parametrize("change", [{"hour": "2027-01-08T16:00:00Z"}, {"hour": "2026-12-20T16:00:00Z"}, {"hour": "2027-01-07T15:30:00Z"},
                                    {"status": "gone"}, {"country": "US"}, {"nsuid": 7}, {"opened": "2027-01-07T16:00:00Z"}])
def test_a_look_that_does_not_hold_up_is_dropped(change):
    good = {"nsuid": SHARED, "country": "TW", "status": "unreleased", "hour": "2027-01-07T15:00:00Z"}
    now = taipei(8, 0)
    assert W.valid_seen({"schema_version": 1, "versions": {KEY: good}}, now)["versions"] == {KEY: good}
    assert W.valid_seen({"schema_version": 1, "versions": {KEY: {**good, **change}}}, now)["versions"] == {}


def test_the_command_reads_and_writes_its_files_and_a_probe_keeps_nothing(tmp_path, monkeypatch, capsys):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    names = ["--list", str(tmp_path / "list.json"), "--seen", str(tmp_path / "seen" / "seen.json")]
    shop = Shop({"TW": {SHARED: "preorder"}})
    assert W.main(names, now=taipei(7, 22), client=shop) == 0 and not shop.calls
    assert "今晚沒有遊戲要上市" in capsys.readouterr().out and not (tmp_path / "seen").exists()
    W.write(tmp_path / "list.json", {"schema_version": 1, "versions": list(listed().values())})
    assert W.main(names, now=taipei(7, 22), client=shop) == 0
    assert W.read(tmp_path / "seen" / "seen.json")["versions"][KEY]["status"] == "preorder"
    assert W.main([*names, "--probe", f"TW:{SHARED}, JP:{JAPAN}"], now=taipei(8, 12), client=shop) == 0
    assert f"TW {SHARED}：preorder" in capsys.readouterr().out and shop.calls[-1] == ("JP", [JAPAN])
    assert output.read_text() == "changed=false\nchanged=true\nchanged=false\n"
    with pytest.raises(ValueError):
        W.probe("US:70010000000001", shop)


def test_the_look_speaks_the_price_clients_language():
    class Session:
        def get(self, url, params, **_):
            assert params["country"] == "TW" and params["ids"] == SHARED

            class Reply:
                status_code, content = 200, b"{}"

                @staticmethod
                def json():
                    return {"country": "TW", "prices": [{"title_id": int(SHARED), "sales_status": "unreleased"}]}
            return Reply()
    seen, _ = W.look(listed(), W.valid_seen(None, taipei(7, 22)), taipei(7, 22),
                     lambda country: nintendo_eshop.NintendoPriceClient(Session(), country=country))
    assert seen["versions"][KEY]["status"] == "unreleased" and seen["nights"]["2027-01-07"]["requests"] == 1


# What the daily collection does with an hour seen (nintendo_launch).
WATCHED = {"time_utc": "2026-12-09T16:00:00Z", "country": "TW", "nsuid": NSUID, "basis": "hourly_watch"}
SEEN = ("TW", NSUID, "2026-12-09T16:00:00Z")


def test_the_same_products_discount_replaces_the_hour_only_within_an_hour():
    seen = L.look(None, "NS", DAY, SEEN, TODAY)
    assert seen == WATCHED
    first = L.merge(None, GAME, "NS", DAY, {}, TODAY, seen)
    assert first == {"igdb_id": 1, "NS": WATCHED} and L.wanted(first, "NS", DAY, DAY)
    assert L.look(first, "NS", DAY, None, TODAY) == WATCHED
    exact = L.merge(first, GAME, "NS", DAY, found("2026-12-09T15:20:00Z"), TODAY, WATCHED)
    assert exact == stored("2026-12-09T15:20:00Z") and not L.wanted(exact, "NS", DAY, DAY)
    assert L.look(exact, "NS", DAY, SEEN, TODAY) is None  # A discount stored stays.
    late = found("2026-12-10T02:00:00Z")
    assert L.merge(first, GAME, "NS", DAY, late, TODAY, WATCHED) == first
    assert L.disagreement(WATCHED, DAY, late) == {"watched_utc": WATCHED["time_utc"], "discount_utc": "2026-12-10T02:00:00Z"}
    assert L.disagreement(WATCHED, DAY, found("2026-12-09T15:20:00Z")) is None and L.disagreement(None, DAY, late) is None
    # Another shop's product says nothing about this one.
    other = {"US": ("70010000000001", "2026-12-09T16:30:00Z")}
    assert L.merge(first, GAME, "NS", DAY, other, TODAY, WATCHED) == first and L.disagreement(WATCHED, DAY, other) is None


@pytest.mark.parametrize("hours,kept", [(52, True), (54, False), (-54, False)])
def test_an_hour_seen_is_kept_through_the_third_night(hours, kept):
    at = (datetime(2026, 12, 9, 16, tzinfo=timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    seen = L.look(None, "NS", DAY, ("TW", NSUID, at), TODAY)
    assert (seen is not None) is kept
    state = {"igdb_id": 1, "NS": {**WATCHED, "time_utc": at}}
    assert L.validated_state(GAME, state, TODAY, {"NS": DAY}) == (state if kept else None)


def test_collect_stores_the_hour_seen_and_lists_the_versions_of_the_next_nights():
    # Zelda's day is 2026-11-05 on IGDB; Metaphor's Taiwan day 2026-11-12.
    prices = {METAPHOR: price(), OCARINA: price(44900, 44900)}
    seen = {"schema_version": 1, "nights": {}, "versions": {"igdb:1001|NS2": {
        "nsuid": METAPHOR, "country": "TW", "status": "onsale", "hour": "2026-11-11T16:00:00Z", "opened": "2026-11-11T16:00:00Z"}}}
    japan, america = Starts({}), Starts({})
    (master, public, status), _ = collected(taiwan_prices=Starts({}, prices=prices), launch_clients={"JP": japan, "US": america},
                                            watched=seen)
    games = {row["igdb_id"]: row for row in public["games"]}
    assert games[1001]["platform_on_sale"] == {"NS2": {"time_utc": "2026-11-11T16:00:00Z", "region": "taiwan", "basis": "hourly_watch"}}
    assert status["nintendo_launch_times"]["measured"] == 1 and status["nintendo_launch_times"]["disagreements"] == []
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # The hour stays once the cache is gone; a discount exact to the second replaces it.
    again = dict(previous=master, checked_at="2026-11-21T00:30:00Z", start=date(2026, 11, 21), launch_clients={"JP": japan, "US": america})
    for starts, basis in (({}, "hourly_watch"), ({METAPHOR: "2026-11-11T16:00:05Z"}, "launch_discount")):
        (_, public, _), _ = collected(taiwan_prices=Starts(starts, prices=prices), **again)
        assert {row["igdb_id"]: row for row in public["games"]}[1001]["platform_on_sale"]["NS2"]["basis"] == basis
    # The list: Metaphor is measured, so only a version not measured yet is asked for.
    zelda = next(r["date"] for r in games[1002]["releases"] + games[1002]["earlier_releases"] if r["platform"] == "NS2")
    public = {"games": [games[1001], games[1002]]}
    rows = watch_list(master, public, date.fromisoformat(zelda), "2026-11-20T00:30:00Z")["versions"]
    assert rows == [{"id": "igdb:1002", "platform": "NS2", "day": zelda, "nsuid": OCARINA, "countries": ["TW", "HK"]}]
