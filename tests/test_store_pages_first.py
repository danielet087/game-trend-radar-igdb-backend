"""The console page comes first, IGDB only without one (the owner, 2026-12-07):
「主機清單收不收這款 應該要看主機頁 如果沒有再參考IGDB／之後追蹤順序就都會是 有沒有
主機頁 沒有主機頁就看IGDB／如果有主機頁 但主機頁沒有 公布日期 就表示日期未定 之後就
持續追蹤主機頁 IGDB 就不會去看了」."""
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path

from nintendo_backend import nintendo_japan as J, nintendo_official as O, nintendo_taiwan_search as Q, official_store as S
from nintendo_backend import popularity
import pytest
from nintendo_backend.catalog import build_documents, normalize_game, release_time_summary, store_page_versions
from nintendo_backend.collect import collect
from nintendo_backend.nintendo_schedule import TW_URL, parse_schedule
from scripts.publish import FILES, validate_bundle

FIXTURES = Path(__file__).parent / "fixtures"
TAIWAN = parse_schedule((FIXTURES / "nintendo_tw_schedule.html").read_text(encoding="utf-8"))
START, END = date(2026, 11, 20), date(2027, 11, 20)
CHECKED = "2026-11-20T00:30:00Z"
NOW = datetime(2026, 11, 20, 0, 45, tzinfo=timezone.utc)
METAPHOR, BOLTGUN, PAWS = "70010000105918", "70010000127597", "70010000133760"
PS5_PRODUCT = "HP0001-PPSA12345_00-BASEGAME00000000"
PS5_REQUEST = "https://store.playstation.com/en-tw/product/" + PS5_PRODUCT
PS5_PUBLIC = "https://store.playstation.com/zh-hant-tw/product/" + PS5_PRODUCT


def stamp(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


def exact(day, platform=508, id_=1):
    return {"id": id_, "platform": {"id": platform}, "category": 0, "date": stamp(day), "region": 8}


def month(year, month_, platform=508, id_=1):
    return {"id": id_, "platform": {"id": platform}, "category": 1, "date": stamp(f"{year}-{month_:02d}-01"),
            "y": year, "m": month_, "region": 8}


def tbd(platform=508, id_=1):
    return {"id": id_, "platform": {"id": platform}, "category": 7, "region": 8}


def raw_game(id_, name, *releases, hypes=40, platforms=(508,), **changes):
    row = {"id": id_, "name": name, "hypes": hypes, "category": 0, "summary": "An adventure.",
           "platforms": [{"id": platform} for platform in platforms], "release_dates": list(releases)}
    row.update(changes)
    return row


def metaphor():
    return raw_game(1001, "Metaphor: ReFantazio", exact("2026-11-11"))


def boltgun(*releases):
    return raw_game(2001, "Warhammer 40,000: Boltgun 2", *(releases or (month(2026, 11),)))


def paws(*releases):
    return raw_game(2002, "Haunted Paws", *(releases or (tbd(),)), hypes=35)


def read(taiwan=(TW_URL,)):
    return {"status": "ok", "taiwan": set(taiwan)}


def product(nsuid, sources):
    return next(row for row in O.products(sources) if row["nsuid"] == nsuid)


# Nintendo Taiwan's 發售日未定 and the site search's undecided mark.

def test_nintendo_taiwans_undecided_day_makes_the_version_undated_unless_japan_gives_one():
    found = product(PAWS, {TW_URL: TAIWAN})
    assert found["taiwan"] == {"source_url": TW_URL, "title": "鬧鬼爪子 (Haunted Paws)", "date": None, "chinese": False,
                               "section": "schedule", "release_status": "undated"}
    raw = paws(exact("2027-02-10"))
    state = S.merge_nintendo(None, raw, "NS2", read(), {**found, "matched_by": "name"}, CHECKED)
    entry = state["NS2"]
    assert entry["outcome"] == "confirmed" and entry["evidence"]["release_status"] == "undated"
    assert entry["evidence"]["date"] is None and entry["product"]["matched_by"] == "name"
    row = normalize_game(raw, START, END, CHECKED, store_state=state)
    # IGDB's 2027-02-10 no longer counts: the version is 日期未定.
    assert row["releases"] == [] and row["undated_releases"] == [{
        "platform": "NS2", "precision": "undated", "region": "taiwan", "source": "official_registry",
        "date_basis": "taiwan_official_undated", "store_release_type": "UNDECIDED", "official_source_url": TW_URL,
        "official_source_name": "任天堂台灣官網", "official_verified_at": CHECKED, "official_product_id": None,
        "official_concept_id": None}]
    assert row["eligibility_reasons"] == ["no_exact_release_in_window"]
    # Nintendo Japan's day comes before 日期未定.
    japan = {"igdb_id": 2002, "name_en": "Haunted Paws", "outcome": "confirmed", "checked_at": CHECKED,
             "attempted_at": CHECKED, "NS2": {"product": {"title": "ほーんてっど", "date": "2027-03-04",
                                                         "nsuid": "70010000999999"}, "confirmed_at": CHECKED}}
    with_japan = normalize_game(raw, START, END, CHECKED, store_state=state, japan_state=japan)
    assert [(r["platform"], r["date"], r["region"]) for r in with_japan["releases"]] == [("NS2", "2027-03-04", "japan")]
    assert with_japan["undated_releases"] == []
    # A day on a Taiwan page comes first; a schedule without the product drops the undated mark.
    dated = {**found, "taiwan": {"source_url": TW_URL, "title": found["taiwan"]["title"], "date": "2027-02-11",
                                 "chinese": False, "section": "schedule"}}
    later = "2026-11-21T00:30:00Z"
    moved = S.merge_nintendo(state, raw, "NS2", read(), dated, later)
    assert normalize_game(raw, START, END, later, store_state=moved)["releases"][0]["date"] == "2027-02-11"
    gone = S.merge_nintendo(state, raw, "NS2", read(), None, later)
    assert normalize_game(raw, START, END, later, store_state=gone)["releases"][0]["source"] == "IGDB"


# 2026-12-08 17:16, the owner: Nintendo Japan's eShop opens at 00:00 JST, the
# steadiest unlock time; a Taiwan or Hong Kong day carries Japan's when Japan
# lists the same day or the next one.

def test_a_taiwan_day_carries_japans_day_when_japan_lists_the_same_day_or_the_next():
    found = product(PAWS, {TW_URL: TAIWAN})
    dated = {**found, "matched_by": "name", "taiwan": {"source_url": TW_URL, "title": found["taiwan"]["title"],
                                                       "date": "2027-02-11", "chinese": False, "section": "schedule"}}
    raw = paws(exact("2027-02-10"))
    state = S.merge_nintendo(None, raw, "NS2", read(), dated, CHECKED)

    def japan(day):
        return {"igdb_id": 2002, "name_en": "Haunted Paws", "outcome": "confirmed", "checked_at": CHECKED,
                "attempted_at": CHECKED, "NS2": {"product": {"title": "ほーんてっど", "date": day,
                                                            "nsuid": "70010000999999"}, "confirmed_at": CHECKED}}

    def game(japan_state=None):
        return normalize_game(raw, START, END, CHECKED, store_state=state, japan_state=japan_state)

    for day, carried in (("2027-02-11", "2027-02-11"), ("2027-02-12", "2027-02-12"),
                         ("2027-02-13", None), ("2027-02-10", None)):
        [release] = game(japan(day))["releases"]
        # The official day stays the row's day and source; the site converts it.
        assert (release["region"], release["date"], release["timezone_status"], release.get("japan_date")) == (
            "taiwan", "2027-02-11", "taiwan_official_date", carried)
    assert "japan_date" not in game()["releases"][0]
    # The 08:30 receipt counts the versions at Japan's 00:00 and those kept as before.
    japan_only = normalize_game(raw, START, END, CHECKED, japan_state=japan("2027-03-01"))
    rows = [game(japan("2027-02-12")), game(japan("2027-02-13")), game(), japan_only]
    assert release_time_summary(rows) == {"NS": {"japan_time": 0, "kept": 0}, "NS2": {"japan_time": 2, "kept": 2}}


def test_the_site_searchs_undecided_product_is_undated_and_its_search_page_is_the_source():
    import json
    items = json.loads((FIXTURES / "nintendo_tw_search.json").read_text(encoding="utf-8"))
    found = product(PAWS, {Q.SEARCH_URL: Q.parse_items(items["items"])})
    assert found["taiwan"]["release_status"] == "undated" and found["taiwan"]["section"] == "search"
    raw = paws()
    state = S.merge_nintendo(None, raw, "NS2", read((Q.SEARCH_URL,)), found, CHECKED)
    [mark] = normalize_game(raw, START, END, CHECKED, store_state=state)["undated_releases"]
    assert mark["official_source_url"] == Q.page_url("鬧鬼爪子 (Haunted Paws)")
    # An entry that only lacks a day (on sale, no data) is not undecided.
    assert S.valid_switch_evidence({**state["NS2"]["evidence"], "release_status": None, "date": None}) is None
    # Only the schedule and the search can say 未定.
    listed = {**state["NS2"]["evidence"], "source_url": "https://www.nintendo.com/tw/software/switch", "section": "upcoming"}
    assert S.valid_switch_evidence(listed) is None


def test_a_store_page_stands_until_the_store_answers_without_it():
    raw = metaphor()
    found = product(METAPHOR, {TW_URL: TAIWAN})
    state = S.merge_nintendo(None, raw, "NS2", read(), {**found, "matched_by": "name"}, CHECKED)
    # Weeks of unread pages: the Taiwan day stands (before 2026-12-08 it lapsed after 14 days).
    weeks = "2026-11-10T00:30:00Z"
    early = deepcopy(state)
    for field in ("checked_at", "attempted_at", "confirmed_at"):
        early["NS2"][field] = "2026-10-20T00:30:00Z"
    early["NS2"]["product"]["matched_at"] = "2026-10-20T00:30:00Z"
    unread = S.merge_nintendo(early, raw, "NS2", {"status": "unavailable", "taiwan": set()}, None, weeks)
    assert normalize_game(raw, START, END, weeks, store_state=unread)["releases"][0]["official_source_url"] == TW_URL


# The product already matched is followed.

def test_a_bound_product_is_followed_and_only_a_software_code_replaces_one_matched_by_name():
    rows = O.products({TW_URL: TAIWAN})
    named = {"nsuid": METAPHOR, "matched_by": "name"}
    other = {**product(BOLTGUN, {TW_URL: TAIWAN}), "matched_by": "name"}
    # No match today (or another product by name): the bound product's own row.
    for matched in ({}, {"igdb:1": {"NS2": other}}):
        followed = O.follow(rows, matched, {"igdb:1": {"NS2": named}})
        assert followed["igdb:1"]["NS2"]["nsuid"] == METAPHOR and followed["igdb:1"]["NS2"]["matched_by"] == "name"
    # A software code corrects a match by name, or one from before bindings kept their basis.
    coded = {**other, "matched_by": "code"}
    for bound in (named, {"nsuid": METAPHOR}):
        assert O.follow(rows, {"igdb:1": {"NS2": coded}}, {"igdb:1": {"NS2": bound}})["igdb:1"]["NS2"]["nsuid"] == BOLTGUN
    # ... but not one matched by code.
    by_code = {"nsuid": METAPHOR, "matched_by": "code"}
    assert O.follow(rows, {"igdb:1": {"NS2": coded}}, {"igdb:1": {"NS2": by_code}})["igdb:1"]["NS2"]["nsuid"] == METAPHOR
    # The same product found by name today stays matched by its code.
    same = {"igdb:1": {"NS2": {**product(METAPHOR, {TW_URL: TAIWAN}), "matched_by": "name"}}}
    assert O.follow(rows, same, {"igdb:1": {"NS2": by_code}})["igdb:1"]["NS2"]["matched_by"] == "code"
    # The bound product no page lists today: no product today (the stored one stays).
    gone = {"nsuid": "70010000999999", "matched_by": "name"}
    assert O.follow(rows, {"igdb:1": {"NS2": other}}, {"igdb:1": {"NS2": gone}}) == {}
    # A product another game claims today by its code is not followed.
    claimed = {"igdb:2": {"NS2": {**product(METAPHOR, {TW_URL: TAIWAN}), "matched_by": "code"}}}
    assert O.follow(rows, claimed, {"igdb:1": {"NS2": named}}) == claimed


def test_a_listed_game_keeps_its_product_when_a_game_off_the_list_has_the_same_name():
    rows = O.products({TW_URL: TAIWAN})
    listed, other = metaphor(), raw_game(3001, "Metaphor: ReFantazio", tbd())
    games = {"igdb:1001": (listed, {}, {"NS2": None}), "igdb:3001": (other, {}, {"NS2": None})}
    assert O.match(rows, games) == {}  # Two games, one name: nothing.
    found = O.match(rows, games, secondary={"igdb:3001"})
    assert list(found) == ["igdb:1001"] and found["igdb:1001"]["NS2"]["matched_by"] == "name"


# Which games off the list are looked for.

def row_for(raw, start=START, **changes):
    row = normalize_game(raw, start, start.replace(year=start.year + 1), CHECKED)
    row.update(changes)
    return row


def test_the_games_off_the_list_looked_for_meet_every_condition_but_the_day():
    assert store_page_versions(row_for(boltgun()), START, None) == ("NS2",)
    assert store_page_versions(row_for(paws()), START, None) == ("NS2",)
    # Listed already, cancelled, or not a game: not looked for here.
    assert store_page_versions(row_for(metaphor()), START, None) == ()
    assert store_page_versions(row_for(boltgun(), eligibility_reasons=["cancelled_or_rumored", "no_exact_release_in_window"]),
                               START, None) == ()
    # Below the interest bar with IGDB's day in the window: the day is not what keeps it out.
    low = raw_game(2003, "Low", exact("2027-01-10"), hypes=3)
    assert store_page_versions(row_for(low), START, None) == ()
    # Below the hypes bar without a day: an NS/NS2 game whose PopScore is at the bar is looked for.
    quiet = row_for(raw_game(2004, "Quiet", tbd(), hypes=3))
    assert store_page_versions(quiet, START, {"visits": 0.5, "want_to_play": 0.5}) == ()
    quiet["popscore"] = {"visits": 0.6, "want_to_play": 0.0, "top_percent": None}
    assert store_page_versions(quiet, START, {"visits": 0.5, "want_to_play": 0.5}) == ("NS2",)
    ps5 = row_for(raw_game(2005, "Quiet PS5", tbd(167), hypes=3, platforms=(167,)))
    ps5["popscore"] = {"visits": 0.6, "want_to_play": 0.6, "top_percent": None}
    assert store_page_versions(ps5, START, {"visits": 0.5, "want_to_play": 0.5}) == ()
    # A version IGDB says came out before the window is not looked for; the other one is.
    both = raw_game(2006, "Both", exact("2025-03-01", 130, 1), tbd(508, 2), platforms=(130, 508))
    assert store_page_versions(row_for(both), START, None) == ("NS2",)
    year = raw_game(2007, "Year", {"id": 1, "platform": {"id": 130}, "category": 2, "y": 2025, "region": 8},
                    platforms=(130,))
    assert store_page_versions(row_for(year), START, None) == ()


@pytest.fixture
def on_request(monkeypatch):
    """The requested games listed on request (once the site reads such rows)."""
    monkeypatch.setattr(popularity, "REQUESTED_LISTED", True)


def test_with_the_switch_off_the_requested_games_are_tracked_not_listed_on_request(monkeypatch):
    monkeypatch.setattr(popularity, "REQUESTED_LISTED", False)
    exterminauts = raw_game(414975, "Exterminauts", tbd(167), hypes=2, platforms=(167,))
    row = normalize_game(exterminauts, START, END, CHECKED)
    assert row["eligibility_reasons"] == ["hypes_below_threshold", "no_exact_release_in_window"]
    # Its console pages are looked for all the same, the dates kept for later.
    assert store_page_versions(row, START, None) == ("PS5",)
    early = raw_game(414975, "Exterminauts", exact("2025-02-01", 167), hypes=2, platforms=(167,))
    master, public, _ = build_documents([early], start=START, checked_at=CHECKED)
    assert public["games"] == [] and master["games"]["igdb:414975"]["popularity_basis"] is None
    assert "listed_on_request" not in master["games"]["igdb:414975"]


def test_the_requested_games_are_listed_on_request_now():
    # On since 2026-12-08, with the site reading such rows.
    assert popularity.REQUESTED_LISTED is True
    early = raw_game(414975, "Exterminauts", exact("2025-02-01", 167), hypes=2, platforms=(167,))
    other = raw_game(2101, "Other", exact("2026-12-20", 167), hypes=40, platforms=(167,))
    _, public, _ = build_documents([early, other], start=START, checked_at=CHECKED)
    rows = {row["igdb_id"]: row for row in public["games"]}
    # The row says why the site sees no interest, day or type rule met.
    assert rows[414975]["listed_on_request"] is True and rows[414975]["popularity_basis"] == "owner_request"
    assert "listed_on_request" not in rows[2101]


def test_a_requested_game_is_listed_whatever_its_interest_or_day(on_request):
    exterminauts = 414975
    assert exterminauts in popularity.REQUESTED_GAMES
    # After the window, at hypes 2: on the calendar.
    late = raw_game(exterminauts, "Exterminauts", exact("2028-02-01", 167), hypes=2, platforms=(167,))
    row = normalize_game(late, START, END, CHECKED)
    assert row["calendar_eligible"] and row["eligibility_reasons"] == []
    assert [(r["platform"], r["date"]) for r in row["releases"]] == [("PS5", "2028-02-01")]
    # Out before the calendar: listed, with its earlier day only.
    early = raw_game(exterminauts, "Exterminauts", exact("2025-02-01", 167), hypes=2, platforms=(167,))
    master, public, _ = build_documents([early], start=START, checked_at=CHECKED)
    [shown] = public["games"]
    assert shown["releases"] == [] and shown["earlier_releases"][0]["date"] == "2025-02-01"
    assert shown["popularity_basis"] == "owner_request"
    # Without any day it waits for one; every version is looked for.
    none = raw_game(exterminauts, "Exterminauts", tbd(167), hypes=2, platforms=(167,))
    waiting = normalize_game(none, START, END, CHECKED)
    assert waiting["eligibility_reasons"] == ["no_exact_release_in_window"]
    assert store_page_versions(waiting, START, None) == ("PS5",)
    assert store_page_versions(normalize_game(early, START, END, CHECKED), START, None) == ()


def test_a_requested_game_is_listed_whatever_igdb_calls_it_and_does_not_move_the_popscore_bar(on_request):
    witcher = raw_game(415005, "The Witcher 3: Wild Hunt Remastered", exact("2026-09-29", 508, 1),
                       exact("2026-09-29", 167, 2), hypes=None, platforms=(508, 167), game_type={"type": "Update"})
    row = normalize_game(witcher, START, END, CHECKED)
    assert row["eligibility_reasons"] == [] and row["calendar_eligible"]
    assert [(r["platform"], r["date"]) for r in row["earlier_releases"]] == [("NS2", "2026-09-29"), ("PS5", "2026-09-29")]
    assert not popularity.pool_member(row, date(2026, 9, 1), END)
    # Another game IGDB calls an update stays off the list.
    other = normalize_game({**witcher, "id": 415006}, START, END, CHECKED)
    assert "not_standalone_game" in other["eligibility_reasons"]


def test_off_the_list_the_requested_games_are_looked_for_first():
    hyped = raw_game(2011, "Big Quest", {"id": 1, "platform": {"id": 167}, "category": 2, "y": 2027, "region": 8},
                     hypes=90, platforms=(167,), websites=[{"url": PS5_REQUEST.replace("en-tw", "en-us")}])
    asked = raw_game(414975, "Exterminauts", {"id": 2, "platform": {"id": 167}, "category": 2, "y": 2027, "region": 8},
                     hypes=2, platforms=(167,), websites=[{"url": PS5_REQUEST.replace("en-tw", "en-us")}])
    store = Store()
    collect(API([hyped, asked]), start=START, checked_at=CHECKED, playstation_client=store)
    assert store.asked == [414975, 2011]


class Lookup:
    """IGDB holding these games: the release query finds the first; game lookups answer by id."""
    request_count, retry_count = 4, 0

    def __init__(self, found, games):
        self.found, self.games, self.asked = found, {game["id"]: game for game in games}, []

    def verify_platforms(self):
        pass

    def query(self, endpoint, query):
        if endpoint == "popularity_primitives":
            return []
        if endpoint == "release_dates/count":
            return {"count": len(self.found)}
        if endpoint == "release_dates":
            return [{"id": index, "game": game["id"], "platform": game["platforms"][0]["id"]}
                    for index, game in enumerate(self.found, 1)]
        ids = [int(id_) for id_ in query.split("where id = (")[1].split(")")[0].split(",")]
        self.asked.append(ids)
        return [deepcopy(self.games[id_]) for id_ in ids if id_ in self.games]


def test_the_requested_games_are_looked_up_whatever_their_days(on_request):
    exterminauts = raw_game(414975, "Exterminauts", exact("2025-02-01", 167), hypes=2, platforms=(167,))
    api = Lookup([metaphor()], [metaphor(), exterminauts])
    master, public, status = collect(api, start=START, checked_at=CHECKED, requested_ids=(414975, 346968))
    # The release query does not find it (its day is before the window); the run looks it up.
    assert 414975 in api.asked[0] and 346968 in api.asked[0]
    shown = {row["id"]: row for row in public["games"]}
    assert shown["igdb:414975"]["earlier_releases"][0]["date"] == "2025-02-01"
    assert shown["igdb:414975"]["popularity_basis"] == "owner_request"
    # A requested game IGDB does not have is left out, not a failed run.
    assert "igdb:346968" not in master["games"] and status["complete"] is True
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)


def test_popscore_admits_a_switch_game_whose_console_page_gives_the_day():
    # Ten NS2 games IGDB dates make the pool; Boltgun 2 has only a month there.
    raw = [raw_game(id_, f"Game {id_}", exact("2026-12-03"), hypes=5) for id_ in range(1, 11)]
    scores = {id_: {"visits": id_ / 1000, "want_to_play": id_ / 2000} for id_ in range(1, 11)}
    quiet = boltgun()
    quiet["hypes"] = 4
    scores[2001] = {"visits": 0.02, "want_to_play": 0.0}
    found = product(BOLTGUN, {TW_URL: TAIWAN})
    states = {"igdb:2001": S.merge_nintendo(None, quiet, "NS2", read(), {**found, "matched_by": "name"}, CHECKED)}
    master, public, _ = build_documents(raw + [quiet], start=START, checked_at=CHECKED, popscore=scores,
                                        store_states=states)
    row = master["games"]["igdb:2001"]
    assert row["popularity_basis"] == "igdb_popscore" and row["calendar_eligible"] is True
    assert row["popscore"]["top_percent"] == 10 and master["source"]["popscore"]["pool_size"] == 10
    # IGDB's month alone: not admitted.
    master, _, _ = build_documents(raw + [quiet], start=START, checked_at=CHECKED, popscore=scores)
    assert master["games"]["igdb:2001"]["calendar_eligible"] is False


# The collection: the games off the list are looked for after the listed ones.

class API:
    request_count, retry_count = 4, 0

    def __init__(self, games):
        rows = [{"id": index, "game": game["id"], "platform": game["platforms"][0]["id"]}
                for index, game in enumerate(games, 1)]
        self.results = [{"count": len(rows)}, rows, {"count": len(rows)}, games]

    def verify_platforms(self):
        pass

    def query(self, endpoint, query):
        return [] if endpoint == "popularity_primitives" else self.results.pop(0)


class Schedules:
    def __init__(self, status="ok"):
        self.status = status

    def fetch(self):
        ok = self.status == "ok"
        return {"taiwan": {"status": self.status, "entries": TAIWAN if ok else None},
                "hong_kong": {"status": "unavailable", "entries": None}}


class Store:
    """The Taiwan PlayStation Store: a confirmed product for each game it is asked about."""
    def __init__(self, day="2027-05-20"):
        self.day, self.asked = day, []

    def investigate(self, games):
        self.asked += [game["id"] for game in games]
        found = {"product_id": PS5_PRODUCT, "concept_id": None, "official_title": "Tiny Quest", "region": "taiwan",
                 "source_url": PS5_PUBLIC, "supported_languages": ["zh-Hant", "en"], "complete": True,
                 "evidence_type": "official_product_languages", "release_time_utc": self.day + "T00:00:00Z",
                 "date": (datetime.fromisoformat(self.day + "T00:00:00+00:00")
                          .astimezone(S.TAIPEI).date().isoformat())}
        return {"request_count": len(games), "games": {"igdb:" + str(game["id"]): {
            "taiwan": {"outcome": "confirmed", "urls": [PS5_REQUEST], "url": PS5_REQUEST, "listed": True,
                       "evidence": found}} for game in games}}


def tiny_quest():
    return raw_game(2010, "Tiny Quest", {"id": 1, "platform": {"id": 167}, "category": 2, "y": 2027, "region": 8},
                    platforms=(167,), websites=[{"url": PS5_REQUEST.replace("en-tw", "en-us")}])


class Pages:
    """The Hong Kong eShop pages of the bound products (nintendo_apps): all on sale."""
    def __init__(self):
        self.request_count, self.pages = 0, []

    def locate(self, application, region):
        raise AssertionError("no program IDs here")

    def page(self, nsuid, platform, title=False):
        self.request_count += 1
        self.pages.append(nsuid)
        return {"status": "ok", "sold": True, "title": None}


def test_a_game_off_the_list_is_listed_by_its_console_pages_day_and_the_receipt_names_it():
    games = [metaphor(), boltgun(), paws(), tiny_quest()]
    store, pages = Store(), Pages()
    master, public, status = collect(API(deepcopy(games)), start=START, checked_at=CHECKED,
                                     nintendo_schedule_client=Schedules(), playstation_client=store,
                                     nintendo_app_client=pages)
    # The shown games' bound products have their Hong Kong pages checked (Boltgun 2, listed by
    # this run, the next day); the PlayStation receipt is built as before.
    assert pages.pages == [METAPHOR] and status["nintendo_apps"]["pages"] == {"sold": 1}
    assert status["playstation_investigation"]["due_count"] == 1
    shown = {row["id"]: row for row in public["games"]}
    # Boltgun 2: IGDB gives November only; Nintendo Taiwan's schedule gives the 20th.
    assert [(r["platform"], r["date"], r["region"]) for r in shown["igdb:2001"]["releases"]] == [("NS2", "2026-11-20", "taiwan")]
    # Tiny Quest: IGDB gives 2027 only; the Taiwan PlayStation Store gives the day.
    assert [(r["platform"], r["date"]) for r in shown["igdb:2010"]["releases"]] == [("PS5", "2027-05-20")]
    assert store.asked == [2010]
    # Haunted Paws: Nintendo Taiwan lists it under 發售日未定; tracked, off the calendar.
    assert "igdb:2002" not in shown and master["games"]["igdb:2002"]["undated_releases"][0]["platform"] == "NS2"
    summary = status["store_page_candidates"]
    assert summary["candidate_count"] == 3
    assert summary["checked"] == {"nintendo_japan": 0, "nintendo_lists": 2, "playstation": 1, "us_eshop": 0}
    assert summary["listed"] == [
        {"id": "igdb:2001", "name": "Warhammer 40,000: Boltgun 2", "new": True,
         "platforms": {"NS2": {"date": "2026-11-20", "source": "taiwan", "matched_by": "name"}}},
        {"id": "igdb:2010", "name": "Tiny Quest", "new": True,
         "platforms": {"PS5": {"date": "2027-05-20", "source": "taiwan"}}}]
    assert summary["listed_by_name"] == ["igdb:2001"]
    assert summary["undated"] == [{"id": "igdb:2002", "name": "鬧鬼爪子", "platforms": ["NS2"], "shown": "none"}]
    # Metaphor, listed by IGDB's day, keeps its own product and Taiwan day.
    assert shown["igdb:1001"]["releases"][0]["date"] == "2026-11-12"
    # The publisher rebuilds the same rows.
    validate_bundle(dict(zip(FILES, (master, public, status))), now=NOW)
    # The next day without the schedule: the Taiwan day stands, and Boltgun 2 stays on the list.
    later, day = "2026-11-21T00:30:00Z", date(2026, 11, 21)
    _, again, status = collect(API(deepcopy(games)), start=day, checked_at=later, previous=master,
                               nintendo_schedule_client=Schedules("unavailable"), playstation_client=Store())
    assert "igdb:2001" in {row["id"] for row in again["games"]}
    assert [entry["new"] for entry in status["store_page_candidates"]["listed"]] == [False, False]
