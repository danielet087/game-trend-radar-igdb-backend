from collections import deque
from datetime import date, datetime, timezone
import json

import pytest

from nintendo_backend.collect import GameLookupError, collect, load_existing, lookup_games, main
from nintendo_backend.chinese_names import SteamNameClient
from nintendo_backend.igdb import CollectionError


class Client:
    request_count, retry_count = 4, 0

    def __init__(self, results):
        self.results, self.calls = deque(results), []

    def verify_platforms(self):
        self.calls.append(("verify_platforms", ""))

    def query(self, endpoint, query):
        if endpoint == "popularity_primitives":
            return []  # No PopScore values unless a test scripts them.
        self.calls.append((endpoint, query))
        return self.results.popleft()


def test_collect_does_not_pre_filter_hypes_and_rehydrates_previous_games():
    raw1 = {"id": 1, "name": "One", "hypes": None, "platforms": [{"id": 508}], "category": 0}
    raw2 = {"id": 2, "name": "Two", "hypes": 0, "platforms": [{"id": 130}], "category": 0}
    api = Client([{"count": 1}, [{"id": 4, "game": 1, "platform": 508}], {"count": 1}, [raw1, raw2]])
    master, public, status = collect(api, start=date(2026, 10, 4), checked_at="2026-10-03T16:10:00Z",
                                   previous={"games": {"igdb:2": {"igdb_id": 2}}})
    assert set(master["games"]) == {"igdb:1", "igdb:2"}
    assert not public["games"]
    assert status["complete"] is True
    assert all("hypes >=" not in query for _, query in api.calls)
    assert "id = (1,2)" in api.calls[-1][1]
    assert "platform = (130,167,508)" in api.calls[1][1]
    assert status["source"]["platform_ids_verified"] == [130, 167, 508]


def test_collect_discovers_ps5_without_dropping_previous_nintendo_ledger():
    raw1 = {"id": 1, "name": "PS5 adventure", "hypes": 30, "platforms": [{"id": 167}], "category": 0,
        "summary": "An adventure.", "release_dates": [{"platform": {"id": 167}, "category": 0, "y": 2027, "m": 3, "d": 1, "region": 8}]}
    raw2 = {"id": 2, "name": "Previous NS", "hypes": 0, "platforms": [{"id": 130}], "category": 0}
    api = Client([{"count": 1}, [{"id": 4, "game": 1, "platform": 167}], {"count": 1}, [raw1, raw2]])
    master, public, status = collect(api, start=date(2026, 10, 4), checked_at="2026-10-04T03:00:00Z",
        previous={"games": {"igdb:2": {"igdb_id": 2}}})
    assert set(master["games"]) == {"igdb:1", "igdb:2"}
    assert public["games"][0]["releases"][0]["platform"] == "PS5"
    assert status["complete"] is True


def test_discovery_window_includes_previous_utc_year_that_is_new_year_in_taipei():
    stamp = int(datetime(2026, 12, 31, 16, tzinfo=timezone.utc).timestamp())
    raw = {"id": 1, "name": "New year adventure", "hypes": 30, "platforms": [{"id": 167}],
           "category": 0, "summary": "An adventure.", "release_dates": [
               {"platform": {"id": 167}, "category": 0, "date": stamp,
                "y": 2026, "m": 12, "d": 31, "region": 8}]}
    api = Client([{"count": 1}, [{"id": 4, "game": 1, "platform": 167}], {"count": 1}, [raw]])
    _, public, _ = collect(api, start=date(2027, 1, 1), checked_at="2026-12-31T16:00:00Z")
    query = api.calls[1][1]
    upper = int(datetime(2027, 12, 31, 16, tzinfo=timezone.utc).timestamp())
    assert f"date >= {stamp} & date < {upper}" in query
    assert public["games"][0]["releases"][0]["date"] == "2027-01-01"


TW_PRODUCT = "HP0001-PPSA12345_00-BASEGAME00000000"
TW_URL = "https://store.playstation.com/en-tw/product/" + TW_PRODUCT


def ps5_game(id_, hypes=30, year=2027, **changes):
    row = {"id": id_, "name": "Game " + str(id_), "hypes": hypes, "platforms": [{"id": 167}],
           "category": 0, "summary": "An adventure.",
           "websites": [{"url": TW_URL.replace("en-tw", "en-us")}],
           "release_dates": [{"platform": {"id": 167}, "category": 0, "y": year, "m": 3, "d": 1, "region": 8}]}
    row.update(changes)
    return row


def taiwan_result(game, outcome="confirmed", **evidence):
    url = "https://store.playstation.com/en-tw/product/" + TW_PRODUCT
    found = {"product_id": TW_PRODUCT, "official_title": game["name"], "region": "taiwan",
             "source_url": url.replace("en-tw", "zh-hant-tw"), "supported_languages": ["zh-Hant", "en"],
             "complete": True, "evidence_type": "official_product_languages",
             "release_time_utc": "2027-03-01T16:00:00Z", "date": "2027-03-02", **evidence}
    return {"igdb_id": game["id"], "name_en": game["name"], "status": "confirmed_product",
            "attempted_urls": [url], "checked_at": "2026-10-04T03:01:00Z", "evidence": found,
            "taiwan": {"outcome": outcome, "urls": [url], "url": url if outcome == "confirmed" else None,
                       "evidence": found if outcome == "confirmed" else None}}


def test_store_checks_go_to_due_future_ps5_games_first_and_unverified_reports_change_nothing():
    def release(platform, year):
        return {"platform": {"id": platform}, "category": 0, "y": year, "m": 3, "d": 1, "region": 8}
    raw1 = {"id": 1, "name": "Existing PS5 port", "hypes": 100, "platforms": [{"id": 167}, {"id": 508}],
        "category": 0, "summary": "An adventure.", "release_dates": [release(167, 2025), release(508, 2027)]}
    raw2 = {"id": 2, "name": "Future PS5 game", "hypes": 30, "platforms": [{"id": 167}],
        "category": 0, "summary": "An adventure.", "release_dates": [release(167, 2027)]}
    api = Client([{"count": 2}, [{"id": 4, "game": 1, "platform": 508}, {"id": 5, "game": 2, "platform": 167}],
                  {"count": 2}, [raw1, raw2]])
    class Store:
        def investigate(self, games):
            assert [row["id"] for row in games] == [2, 1]
            # Not a Taiwan answer: nothing is adopted.
            return {"evidence": {"date": "2027-09-01", "supported_languages": ["zh-Hant"]}}
    master, public, status = collect(api, start=date(2026, 10, 4), checked_at="2026-10-04T03:00:00Z", playstation_client=Store())
    future = next(row for row in public["games"] if row["igdb_id"] == 2)
    assert future["releases"][0]["date"] == "2027-03-01" and future["releases"][0]["source"] == "IGDB"
    assert future["platform_language_support"]["PS5"]["languages"]["tchinese"] is None
    assert status["playstation_investigation"]["due_count"] == 2
    assert status["playstation_investigation"]["adopted_date_count"] == 0
    assert "playstation_investigation" not in master
    assert all("official_store" not in row for row in master["games"].values())


def test_a_confirmed_taiwan_store_item_comes_before_igdb_and_is_kept_in_the_master():
    raw = ps5_game(2)
    api = Client([{"count": 1}, [{"id": 5, "game": 2, "platform": 167}], {"count": 1}, [raw]])
    class Store:
        def investigate(self, games):
            return {"request_count": 1, "games": {"igdb:2": taiwan_result(games[0])}}
    master, public, status = collect(api, start=date(2026, 10, 4), checked_at="2026-10-04T03:00:00Z",
                                     playstation_client=Store())
    [row] = public["games"]
    release = row["releases"][0]
    assert release["date"] == "2027-03-02" and release["region"] == "taiwan"
    assert release["source"] == "official_registry" and release["taiwan_release_confirmed"] is True
    assert release["official_release_time_utc"] == "2027-03-01T16:00:00Z"
    assert release["source_date"] == "2027-03-01"  # IGDB's own day, which the Taiwan one corrected.
    assert row["platform_language_support"]["PS5"]["languages"]["tchinese"] is True
    assert row["playstation_url"] == "https://store.playstation.com/zh-hant-tw/product/" + TW_PRODUCT
    assert "official_store" not in row
    state = master["games"]["igdb:2"]["official_store"]["PS5"]
    assert state["confirmed_at"] == state["checked_at"] == "2026-10-04T03:00:00Z"
    summary = status["playstation_investigation"]
    assert (summary["adopted_date_count"], summary["adopted_language_count"], summary["request_count"]) == (1, 1, 1)


def test_upcoming_games_are_checked_before_released_ones():
    games = [ps5_game(1, year=2026, release_dates=[{"platform": {"id": 167}, "category": 0, "y": 2026, "m": 10, "d": 10, "region": 8}]),
             ps5_game(2, year=2027), ps5_game(3, release_dates=[{"platform": {"id": 167}, "category": 0, "y": 2026, "m": 11, "d": 1, "region": 8}])]
    api = Client([{"count": 3}, [{"id": n, "game": n, "platform": 167} for n in (1, 2, 3)], {"count": 3}, games])
    requested = []
    class Store:
        def investigate(self, rows):
            requested.extend(row["id"] for row in rows)
            return {"games": {}}
    collect(api, start=date(2026, 10, 20), checked_at="2026-10-20T03:00:00Z", playstation_client=Store())
    assert requested == [3, 2, 1]


def test_an_old_ps5_version_is_read_while_another_version_is_coming_and_30_days_after():
    # 2026-12-06, the owner: 「從NS2平台被抓到要準備上市的時候 之前舊平台價格就要開始追蹤」,
    # until 30 days after the latest version's day; an old version's day is one before the calendar.
    def release(platform, year, month, day):
        return {"platform": {"id": platform}, "category": 0, "y": year, "m": month, "d": day, "region": 8}
    both = [{"id": 167}, {"id": 508}]
    coming = ps5_game(1, platforms=both, release_dates=[release(167, 2025, 3, 1), release(508, 2026, 12, 20)])
    done = ps5_game(2, platforms=both, release_dates=[release(167, 2025, 3, 1), release(508, 2026, 10, 10)])
    def run(checked_at, previous=None):
        api = Client([{"count": 2}, [{"id": 4, "game": 1, "platform": 508}, {"id": 5, "game": 2, "platform": 508}],
                      {"count": 2}, [coming, done]])
        requested = []
        class Store:
            def investigate(self, rows):
                requested.extend(row["id"] for row in rows)
                return {"games": {"igdb:" + str(row["id"]): taiwan_result(
                    row, date="2025-03-01", release_time_utc="2025-02-28T16:00:00Z") for row in rows}}
        master, public, _ = collect(api, start=date.fromisoformat(checked_at[:10]), checked_at=checked_at,
                                    previous=previous, playstation_client=Store())
        return master, public, requested
    master, public, requested = run("2026-12-07T03:00:00Z")
    assert requested == [1, 2]
    assert [row["earlier_releases"][0]["date"] for row in public["games"]] == ["2025-03-01", "2025-03-01"]
    # A week on: game 1's prices are read until 1/19, game 2's ended on 11/9.
    assert run("2026-12-14T03:00:00Z", master)[2] == [1]


def test_a_game_its_store_lists_without_a_day_is_published_apart_and_still_read():
    # 2026-12-06 (Warhammer 40,000: Dark Heresy; the owner: 「PS5版月曆不出現 只出現在遊戲頁那邊」):
    # its only console version undated, a Steam version: in undated_games, and its
    # store page read every 3 days until it gives a day.
    raw = ps5_game(7, websites=[{"url": TW_URL.replace("en-tw", "en-us")},
                                {"url": "https://store.steampowered.com/app/3710600/"}])
    def run(checked_at, found, previous=None):
        api = Client([{"count": 1}, [{"id": 9, "game": 7, "platform": 167}], {"count": 1}, [raw]])
        requested = []
        class Store:
            def investigate(self, rows):
                requested.extend(row["id"] for row in rows)
                return {"games": {"igdb:7": found}}
        master, public, status = collect(api, start=date(2026, 10, 4), checked_at=checked_at, previous=previous,
                                         playstation_client=Store())
        return master, public, status, requested
    undated = taiwan_result(raw, release_time_utc=None, date=None, release_status="undated",
                            store_release_type="COMING_SOON", supported_languages=[], complete=False, evidence_type=None)
    master, public, status, requested = run("2026-10-04T03:00:00Z", undated)
    assert requested == [7] and public["games"] == [] and status["undated_count"] == 1
    assert [row["id"] for row in public["undated_games"]] == ["igdb:7"]
    assert public["undated_games"][0]["undated_releases"][0]["store_release_type"] == "COMING_SOON"
    # Two days on it is not due; four days on it is, and the store's day puts it back on the calendar.
    assert run("2026-10-06T03:00:00Z", undated, master)[3] == []
    master, public, status, requested = run("2026-10-08T03:00:00Z", taiwan_result(raw), master)
    assert requested == [7] and public["undated_games"] == [] and status["undated_count"] == 0
    assert [(row["platform"], row["date"]) for row in public["games"][0]["releases"]] == [("PS5", "2027-03-02")]


def test_store_checks_follow_the_cadence_and_resume_from_the_master():
    games = [ps5_game(1, 100), ps5_game(2)]
    api = Client([{"count": 2}, [{"id": 4, "game": 1, "platform": 167}, {"id": 5, "game": 2, "platform": 167}], {"count": 2}, games])
    requested = []
    class Store:
        def investigate(self, rows):
            requested.extend(row["id"] for row in rows)
            return {"games": {}}
    from nintendo_backend.playstation import taiwan_store_urls
    # Game 1 was answered an hour ago; game 2 only hit the request budget.
    previous = {"games": {
        "igdb:1": {"igdb_id": 1, "official_store": {"igdb_id": 1, "name_en": "Game 1", "PS5": {
            "outcome": "unconfirmed", "urls": taiwan_store_urls(games[0]), "checked_at": "2026-10-04T02:00:00Z",
            "attempted_at": "2026-10-04T02:00:00Z", "request_url": None, "evidence": None, "confirmed_at": None}}},
        "igdb:2": {"igdb_id": 2, "official_store": {"igdb_id": 2, "name_en": "Game 2", "PS5": {
            "outcome": "budget_exhausted", "urls": taiwan_store_urls(games[1]), "checked_at": None,
            "attempted_at": "2026-10-04T02:00:00Z", "request_url": None, "evidence": None, "confirmed_at": None}}}}}
    master, _, _ = collect(api, start=date(2026, 10, 4), checked_at="2026-10-04T03:00:00Z", previous=previous,
                           playstation_client=Store())
    assert requested == [2]
    assert master["games"]["igdb:1"]["official_store"] == previous["games"]["igdb:1"]["official_store"]


def test_missing_batch_game_prevents_complete_snapshot():
    api = Client([{"count": 1}, [{"id": 4, "game": 1, "platform": 508}], {"count": 1}, [], [], []])
    with pytest.raises(GameLookupError, match="game_lookup_incomplete") as error:
        collect(api, start=date(2026, 10, 4))
    assert error.value.lookup_details["missing_ids"] == [1]
    assert error.value.lookup_details["recovery_requests"] == 2


def test_short_game_batch_recovers_only_missing_ids_with_individual_final_check():
    one, two, three = ({"id": id_, "name": str(id_)} for id_ in (1, 2, 3))
    api = Client([[one, three], [], [two]])
    rows, report = lookup_games(api, [1, 2, 3])
    assert rows == [one, two, three]
    assert "id = (1,2,3)" in api.calls[0][1]
    assert all("id = (2)" in query for _, query in api.calls[1:])
    assert report["initial_missing_count"] == report["recovered_count"] == 1
    assert report["recovery_requests"] == 2


def test_recovery_uses_small_batches_and_has_twenty_request_collection_bound():
    api = Client([[]] * 21)
    with pytest.raises(GameLookupError, match="game_lookup_incomplete") as error:
        lookup_games(api, list(range(1, 101)))
    assert len(api.calls) == 21  # one normal batch plus twenty bounded recovery queries
    assert "id = (1,2,3,4,5,6,7,8,9,10)" in api.calls[1][1]
    assert "id = (1)" in api.calls[11][1]
    assert error.value.lookup_details["missing_ids"] == list(range(1, 101))
    assert error.value.lookup_details["recovery_requests"] == 20


def test_recovery_budget_is_shared_by_all_original_batches():
    api = Client([[{"id": id_} for id_ in range(1, 100)], [{"id": 100}], []])
    with pytest.raises(GameLookupError) as error:
        lookup_games(api, list(range(1, 102)), max_recovery_requests=1)
    assert len(api.calls) == 3
    assert error.value.lookup_details["missing_ids"] == [101]
    assert error.value.lookup_details["recovery_requests"] == 1


@pytest.mark.parametrize("rows,unexpected,duplicates,invalid", [
    ([{"id": 1}, {"id": 99}], [99], [], 0),
    ([{"id": 1}, {"id": 1}], [], [1], 0),
    ([{"id": "1"}], [], [], 1),
    ({"sensitive": "raw-response-must-not-be-exposed"}, [], [], 1),
])
def test_corrupt_game_batch_remains_fatal_with_safe_id_diagnostics(rows, unexpected, duplicates, invalid):
    api = Client([rows])
    with pytest.raises(GameLookupError) as error:
        lookup_games(api, [1, 2])
    assert len(api.calls) == 1
    details = error.value.lookup_details
    assert details["requested_ids"] == [1, 2]
    assert details["unexpected_ids"] == unexpected
    assert details["duplicate_ids"] == duplicates
    assert details["invalid_rows"] == invalid
    assert "raw-response-must-not-be-exposed" not in json.dumps(details)


@pytest.mark.parametrize("reason,http_status", [("collection_deadline", None), ("http_error", 429)])
def test_recovery_preserves_http_or_deadline_failure_reason(reason, http_status):
    class FailingClient(Client):
        def query(self, endpoint, query):
            if self.calls:
                raise CollectionError(reason, http_status)
            return super().query(endpoint, query)

    api = FailingClient([[]])
    with pytest.raises(GameLookupError) as error:
        lookup_games(api, [23])
    assert error.value.reason == reason
    assert error.value.http_status == http_status
    assert error.value.lookup_details["missing_ids"] == [23]
    assert error.value.lookup_details["recovery_requests"] == 1


def test_game_lookup_diagnostics_are_written_without_replacing_existing_catalog(tmp_path, monkeypatch, capsys):
    output = tmp_path / "output"
    output.mkdir()
    old = '{"old":"catalog"}\n'
    (output / "nintendo_upcoming.json").write_text(old)
    (output / "nintendo_master.json").write_text(old)
    monkeypatch.setenv("TWITCH_CLIENT_ID", "test-client")
    monkeypatch.setenv("TWITCH_CLIENT_SECRET", "sensitive-test-secret")

    def fail(*args, **kwargs):
        raise GameLookupError(requested=[17, 23], missing=[23], unexpected=[91], recovery_requests=2)

    monkeypatch.setattr("nintendo_backend.collect.collect", fail)
    assert main(["--output-dir", str(output), "--existing", str(tmp_path / "missing.json")]) == 1
    assert (output / "nintendo_upcoming.json").read_text() == old
    assert (output / "nintendo_master.json").read_text() == old
    failure = json.loads((output / "nintendo_refresh_status.json").read_text())
    assert failure["complete"] is False
    assert failure["game_lookup"]["missing_ids"] == [23]
    assert failure["game_lookup"]["unexpected_ids"] == [91]
    assert "sensitive-test-secret" not in capsys.readouterr().out


def test_failure_preserves_existing_output_catalog_and_never_prints_secret(tmp_path, monkeypatch, capsys):
    output = tmp_path / "output"
    output.mkdir()
    old_public = '{"old":"catalog"}\n'
    old_master = '{"old":"master"}\n'
    (output / "nintendo_upcoming.json").write_text(old_public)
    (output / "nintendo_master.json").write_text(old_master)
    monkeypatch.delenv("TWITCH_CLIENT_ID", raising=False)
    monkeypatch.setenv("TWITCH_CLIENT_SECRET", "sensitive-test-secret")
    assert main(["--output-dir", str(output), "--existing", str(tmp_path / "missing.json")]) == 1
    assert (output / "nintendo_upcoming.json").read_text() == old_public
    assert (output / "nintendo_master.json").read_text() == old_master
    failure = json.loads((output / "nintendo_refresh_status.json").read_text())
    assert failure["complete"] is False and failure["reason"] == "missing_credentials"
    assert "sensitive-test-secret" not in capsys.readouterr().out


def test_malformed_previous_state_not_silently_replaced(tmp_path):
    path = tmp_path / "master.json"
    path.write_text('{"schema_version":1,"games":{"igdb:1":{"igdb_id":2}}}')
    with pytest.raises(CollectionError, match="invalid_previous_master"):
        load_existing(path)


def test_collect_enriches_only_qualified_names_with_verified_steam_identity():
    class Response:
        status_code = 200

        def json(self):
            return {"789": {"success": True, "data": {"steam_appid": 789, "type": "game", "name": "Steam 繁中遊戲"}}}

    class Session:
        calls = 0

        def get(self, *args, **kwargs):
            self.calls += 1
            return Response()

    raw = {"id": 1, "name": "One", "hypes": 30, "platforms": [{"id": 508}], "category": 0,
           "summary": "A tactical adventure.", "websites": [{"url": "https://store.steampowered.com/app/789/"}],
           "release_dates": [{"id": 9, "platform": {"id": 508}, "category": 0, "y": 2027, "m": 3, "d": 1, "region": 8}]}
    unqualified = {**raw, "id": 2, "name": "Two", "hypes": 29}
    api = Client([{"count": 2}, [{"id": 4, "game": 1, "platform": 508}, {"id": 5, "game": 2, "platform": 508}],
                  {"count": 2}, [raw, unqualified]])
    session = Session()
    names_api = SteamNameClient(session=session, clock=lambda: 0, sleep=lambda _: None)
    master, public, status = collect(api, start=date(2026, 10, 4), checked_at="2026-10-04T03:00:00Z", name_client=names_api)
    assert public["games"][0]["display_name"] == master["games"]["igdb:1"]["display_name"] == "Steam 繁中遊戲"
    assert session.calls == status["name_enrichment"]["steam_request_count"] == 1
    assert master["games"]["igdb:2"]["name_zh_tw"] is None
    assert "alternative_names.comment" in api.calls[-1][1] and "external_games.external_game_source.name" in api.calls[-1][1]


def test_invalid_name_registry_preserves_existing_outputs(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    old = '{"old":"catalog"}\n'
    (output / "nintendo_upcoming.json").write_text(old)
    registry = tmp_path / "chinese_names.json"
    registry.write_text('{"schema_version":1,"games":{"igdb:1":{"igdb_id":2}}}')
    assert main(["--output-dir", str(output), "--existing", str(tmp_path / "missing.json"),
                 "--chinese-names", str(registry)]) == 1
    assert (output / "nintendo_upcoming.json").read_text() == old
    assert json.loads((output / "nintendo_refresh_status.json").read_text())["reason"] == "invalid_chinese_name_registry"


def test_invalid_language_registry_preserves_existing_outputs_before_api_calls(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    old = '{"old":"catalog"}\n'
    (output / "nintendo_upcoming.json").write_text(old)
    path = tmp_path / "nintendo_languages.json"
    path.write_text('{"schema_version":1,"games":{"igdb:1":{"igdb_id":2}}}')
    assert main(["--output-dir", str(output), "--existing", str(tmp_path / "missing.json"),
                 "--nintendo-languages", str(path)]) == 1
    assert (output / "nintendo_upcoming.json").read_text() == old
    assert json.loads((output / "nintendo_refresh_status.json").read_text())["reason"] == "invalid_nintendo_language_registry"


def test_a_taiwan_products_demo_and_early_edition_are_published_and_rebuilt_by_the_gate():
    from copy import deepcopy
    from scripts.publish import FILES, PublishError, validate_bundle
    demo_id, deluxe_id = "HP0001-PPSA99999_00-DEMO000000000000", "HP0001-PPSA12345_00-DELUXE0000000000"
    page = "https://store.playstation.com/zh-hant-tw/product/"
    raw = ps5_game(2)
    api = Client([{"count": 1}, [{"id": 5, "game": 2, "platform": 167}], {"count": 1}, [raw]])
    extras = {"demo": {"product_id": demo_id, "title": "Game 2 DEMO", "source_url": page + demo_id,
                       "released_at": "2026-10-01T16:00:00Z"},
              "early_access": {"product_id": deluxe_id, "edition": "數位豪華版", "title": "Game 2 數位豪華版",
                               "source_url": page + deluxe_id, "starts_at": "2027-02-26T16:00:00Z",
                               "price": {"currency": "TWD", "status": "preorder", "regular_cents": 267000,
                                         "final_cents": 267000, "discount_ends_at": None}}}
    class Store:
        def investigate(self, games):
            return {"request_count": 3, "games": {"igdb:2": taiwan_result(games[0], **extras)}}
    master, public, status = collect(api, start=date(2026, 10, 4), checked_at="2026-10-04T03:00:00Z",
                                     playstation_client=Store())
    [row] = public["games"]
    assert row["platform_demos"] == {"PS5": {"title": "Game 2 DEMO", "url": page + demo_id,
                                             "released_at": "2026-10-01T16:00:00Z", "source": "PlayStation Store 台灣",
                                             "checked_at": "2026-10-04T03:00:00Z"}}
    assert row["platform_early_access"]["PS5"]["starts_at"] == "2027-02-26T16:00:00Z"
    assert row["platform_early_access"]["PS5"]["release_time_utc"] == "2027-03-01T16:00:00Z"
    assert row["platform_early_access"]["PS5"]["price"] == {
        "currency": "TWD", "free": False, "final_cents": 267000, "status": "preorder",
        "source": "PlayStation Store 台灣", "source_url": page + deluxe_id, "checked_at": "2026-10-04T03:00:00Z"}
    now = datetime(2026, 10, 4, 3, 30, tzinfo=timezone.utc)
    validate_bundle(dict(zip(FILES, (master, public, status))), now=now)
    for forge in (lambda m, p: p["platform_demos"]["PS5"].update(released_at="2026-09-01T16:00:00Z"),
                  lambda m, p: p["platform_early_access"]["PS5"].update(starts_at="2027-02-01T16:00:00Z"),
                  lambda m, p: p["platform_early_access"]["PS5"]["price"].update(final_cents=99000),
                  lambda m, p: m["official_store"]["PS5"]["evidence"]["early_access"].update(starts_at="2027-03-02T00:00:00Z")):
        bundle = deepcopy((master, public, status))
        forge(bundle[0]["games"]["igdb:2"], bundle[1]["games"][0])
        with pytest.raises(PublishError):
            validate_bundle(dict(zip(FILES, bundle)), now=now)


def test_a_ps5_version_without_a_day_is_checked_by_the_games_first_day():
    def release(platform, year, month, day):
        return {"platform": {"id": platform}, "category": 0, "y": year, "m": month, "d": day, "region": 8}
    soon = ps5_game(1, release_dates=[release(508, 2026, 10, 10)], platforms=[{"id": 167}, {"id": 508}])
    later = ps5_game(2, release_dates=[release(167, 2026, 12, 1)])
    api = Client([{"count": 2}, [{"id": 1, "game": 1, "platform": 508}, {"id": 2, "game": 2, "platform": 167}],
                  {"count": 2}, [soon, later]])
    requested = []
    class Store:
        def investigate(self, rows):
            requested.extend(row["id"] for row in rows)
            return {"games": {}}
    collect(api, start=date(2026, 10, 4), checked_at="2026-10-04T03:00:00Z", playstation_client=Store())
    # Game 1 has no PS5 day; its NS2 day (10/10) comes before game 2's PS5 day (12/01).
    assert requested == [1, 2]
