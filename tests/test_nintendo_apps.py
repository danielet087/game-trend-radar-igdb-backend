from datetime import date, timedelta
from pathlib import Path

import pytest

from nintendo_backend import nintendo_apps as A

FIXTURES = Path(__file__).parent / "fixtures"
OCARINA_PAGE = (FIXTURES / "nintendo_hk_ocarina_product.html").read_text(encoding="utf-8")
CHECKED = "2026-12-12T00:30:00Z"
TODAY = date(2026, 12, 12)
GAME = {"id": 7, "name": "Chained Beasts"}
APP, APP_2 = "0100f2b0230d0000", "0400a1b2c3d4e000"
HK_NSUID, JP_NSUID = "70010000115468", "70010000115470"


class Response:
    def __init__(self, status=200, location=None, text="", content_type="text/html; charset=utf-8"):
        self.status_code, self.text = status, text
        self.headers = {"Content-Type": content_type, **({"Location": location} if location else {})}
        self.closed, self.read = False, False

    def iter_content(self, chunk_size=16384):
        self.read = True
        yield self.text.encode("utf-8")

    def close(self):
        self.closed = True


class Session:
    def __init__(self, replies):
        self.replies, self.calls, self.responses = replies, [], []

    def get(self, url, **options):
        self.calls.append((url, options))
        reply = self.replies.get(url, Response(500))
        self.responses.append(reply)
        return reply


def client(replies, **options):
    return A.NintendoAppClient(Session(replies), sleep=lambda seconds: None, **options)


def test_the_redirect_gives_the_regions_product_or_says_it_is_not_sold_there():
    # Checked 2026-12-10: Hong Kong answers 307 to its product page, or to Nintendo Hong Kong's
    # software list when it does not sell the software; Japan to its product page, or 404.
    replies = {A.APPS_URL.format(APP, "HK"): Response(307, f"/HK/zh/titles/{HK_NSUID}"),
               A.APPS_URL.format(APP, "JP"): Response(307, f"https://ec.nintendo.com/JP/ja/titles/{JP_NSUID}"),
               A.APPS_URL.format(APP_2, "HK"): Response(307, "https://www.nintendo.com.hk/software/switch/"),
               A.APPS_URL.format(APP_2, "JP"): Response(404)}
    found = client(replies)
    assert found.locate(APP, "HK") == {"status": "ok", "nsuid": HK_NSUID}
    assert found.locate(APP, "JP") == {"status": "ok", "nsuid": JP_NSUID}
    assert found.locate(APP_2, "HK") == {"status": "ok", "nsuid": None}
    assert found.locate(APP_2, "JP") == {"status": "ok", "nsuid": None}
    assert found.request_count == 4
    # Never followed.
    assert all(options["allow_redirects"] is False for _, options in found.session.calls)
    # Another region's page, another host or an odd reply is no title ID of that region.
    odd = client({A.APPS_URL.format(APP, "HK"): Response(307, f"/JP/ja/titles/{JP_NSUID}"),
                  A.APPS_URL.format(APP, "JP"): Response(307, f"https://evil.example/JP/ja/titles/{JP_NSUID}")})
    assert odd.locate(APP, "HK") == {"status": "ok", "nsuid": None}
    assert odd.locate(APP, "JP") == {"status": "ok", "nsuid": None}
    assert client({}).locate(APP, "HK") == {"status": "unavailable", "nsuid": None}
    assert client(replies).locate("0100", "HK") == {"status": "unavailable", "nsuid": None}
    assert client(replies).locate(APP, "TW") == {"status": "unavailable", "nsuid": None}


def test_a_rate_limit_stops_the_run_and_the_budget_ends_it():
    limited = client({A.APPS_URL.format(APP, "HK"): Response(429)})
    assert limited.locate(APP, "HK") == {"status": "rate_limited", "nsuid": None}
    assert limited.locate(APP, "JP") == {"status": "rate_limited", "nsuid": None}
    assert limited.request_count == 1
    capped = client({A.APPS_URL.format(APP, "HK"): Response(404)}, max_requests=1)
    assert capped.locate(APP, "HK")["status"] == "ok"
    assert capped.page(HK_NSUID, "NS") == {"status": "budget_exhausted", "sold": None, "title": None}
    assert capped.request_count == 1
    # So is the time spent on the requests (pauses included), however Nintendo answers.
    ticks = iter(range(0, 1000, 100))
    slow = client({A.APPS_URL.format(APP, region): Response(404) for region in A.REGIONS}, max_seconds=150,
                  clock=lambda: next(ticks))
    assert [slow.locate(APP, region)["status"] for region in ("HK", "JP", "HK")] == ["ok", "ok", "budget_exhausted"]
    assert slow.request_count == 2 and slow.seconds == 200
    # Reading a page's body for its title counts as well.
    ticks = iter(range(0, 1000, 100))
    reading = client({A.title_url(HK_NSUID): Response(200, text=OCARINA_PAGE)}, max_seconds=250, clock=lambda: next(ticks))
    assert reading.page(HK_NSUID, "NS", title=True)["status"] == "ok" and reading.seconds == 200
    assert reading.page(HK_NSUID, "NS")["status"] == "ok" and reading.seconds == 400
    assert reading.page(HK_NSUID, "NS")["status"] == "budget_exhausted"


def test_the_hong_kong_page_says_whether_it_sells_the_product_and_gives_its_name():
    # The Séance of Blake Manor (2026-12-07): Nintendo Taiwan lists it, Hong Kong's page answers 404.
    url = f"https://ec.nintendo.com/HK/zh/titles/{HK_NSUID}"
    sold = client({url: Response(200, text=OCARINA_PAGE)})
    assert sold.page(HK_NSUID, "NS2") == {"status": "ok", "sold": True, "title": None}
    assert not sold.session.responses[0].read and sold.session.responses[0].closed  # Not read without a title to find.
    assert sold.page(HK_NSUID, "NS2", title=True) == {"status": "ok", "sold": True, "title": "薩爾達傳說 時之笛"}
    # The page's game must be on that hardware.
    assert sold.page(HK_NSUID, "NS", title=True) == {"status": "ok", "sold": True, "title": None}
    assert client({url: Response(404)}).page(HK_NSUID, "NS") == {"status": "ok", "sold": False, "title": None}
    assert client({url: Response(302, "/")}).page(HK_NSUID, "NS")["status"] == "unavailable"
    assert client({}).page("7001", "NS")["status"] == "unavailable"
    big = client({url: Response(200, text="x" * (A.MAX_BYTES + 1))})
    assert big.page(HK_NSUID, "NS2", title=True)["status"] == "unavailable"


def answer(nsuid=None, checked=CHECKED, attempted=None):
    return {"nsuid": nsuid, "checked_at": checked, "attempted_at": attempted or checked or CHECKED}


def state(apps=None, pages=None):
    return {"igdb_id": 7, "apps": apps or {}, "pages": pages or {}}


def test_a_program_id_is_asked_once_whatever_its_day_and_a_found_product_never_again():
    old = TODAY - timedelta(days=60)
    assert A.is_due(None, APP, "HK", old, TODAY, has_product=True)
    found = state({APP: {"HK": answer(HK_NSUID, "2026-12-11T00:30:00Z")}})
    assert not A.is_due(found, APP, "HK", TODAY, TODAY, has_product=False)
    # An ask that got no answer at all: the next day, whatever its day.
    unanswered = state({APP: {"HK": answer(None, None, "2026-12-11T00:30:00Z")}})
    assert A.is_due(unanswered, APP, "HK", old, TODAY, has_product=False)
    assert not A.is_due(unanswered, APP, "HK", old, date(2026, 12, 11), has_product=False)


@pytest.mark.parametrize("day, checked, due", [
    # Upcoming: every 3 days, daily from 14 days before its day.
    (date(2027, 2, 1), "2026-12-10T00:30:00Z", False),
    (date(2027, 2, 1), "2026-12-09T00:30:00Z", True),
    (date(2026, 12, 20), "2026-12-11T00:30:00Z", True),
    # After its day: daily until 30 days after it, then no more.
    (date(2026, 11, 12), "2026-12-11T00:30:00Z", True),
    (date(2026, 11, 11), "2026-12-11T00:30:00Z", False),
    # No day yet: every 3 days.
    (None, "2026-12-10T00:30:00Z", False),
    (None, "2026-12-09T00:30:00Z", True),
])
def test_a_version_not_found_is_asked_again_on_its_cadence_until_a_month_after_its_day(day, checked, due):
    current = state({APP: {"HK": answer(None, checked)}})
    assert A.is_due(current, APP, "HK", day, TODAY, has_product=False) is due
    # A version with a product of that region is not asked again.
    assert not A.is_due(current, APP, "HK", day, TODAY, has_product=True)


def test_the_month_deadline_starts_after_the_first_runs_day():
    day = A.SINCE - timedelta(days=90)
    assert A.searching(day, A.SINCE) and not A.searching(day, A.SINCE + timedelta(days=1))
    assert A.searching(None, date(2030, 1, 1))
    later = date(2027, 3, 1)
    assert A.searching(later - timedelta(days=A.SEARCH_DAYS), later)
    assert not A.searching(later - timedelta(days=A.SEARCH_DAYS + 1), later)


def test_answers_merge_and_a_missing_answer_keeps_the_last_one():
    first = A.merge_answer(None, GAME, APP, "HK", {"status": "ok", "nsuid": None}, "2026-12-11T00:30:00Z")
    assert first == state({APP: {"HK": answer(None, "2026-12-11T00:30:00Z")}})
    down = A.merge_answer(first, GAME, APP, "HK", {"status": "unavailable", "nsuid": None}, CHECKED)
    assert down["apps"][APP]["HK"] == {"nsuid": None, "checked_at": "2026-12-11T00:30:00Z", "attempted_at": CHECKED}
    assert A.merge_answer(first, GAME, APP, "HK", {"status": "budget_exhausted", "nsuid": None}, CHECKED) is first
    found = A.merge_answer(down, GAME, APP, "JP", {"status": "ok", "nsuid": JP_NSUID}, CHECKED)
    assert found["apps"][APP]["JP"] == answer(JP_NSUID)
    assert A.found(found, {"NS": [APP]}, "JP") == {"NS": JP_NSUID}
    assert A.found_at(found, {"NS": [APP]}, "JP") == {"NS": CHECKED}
    assert A.found(found, {"NS": [APP]}, "HK") == {}


def test_page_checks_merge_keep_a_name_read_before_and_are_due_weekly():
    read = A.merge_page(None, GAME, HK_NSUID, {"status": "ok", "sold": True, "title": "鎖鏈獸"}, "2026-12-05T00:30:00Z")
    assert read["pages"][HK_NSUID] == {"sold": True, "title": "鎖鏈獸", "checked_at": "2026-12-05T00:30:00Z",
                                       "attempted_at": "2026-12-05T00:30:00Z"}
    assert not A.page_due(read, HK_NSUID, date(2026, 12, 11)) and A.page_due(read, HK_NSUID, TODAY)
    again = A.merge_page(read, GAME, HK_NSUID, {"status": "ok", "sold": True, "title": None}, CHECKED)
    assert again["pages"][HK_NSUID]["title"] == "鎖鏈獸"
    gone = A.merge_page(again, GAME, HK_NSUID, {"status": "ok", "sold": False, "title": None}, CHECKED)
    assert gone["pages"][HK_NSUID] == {"sold": False, "title": None, "checked_at": CHECKED, "attempted_at": CHECKED}
    assert A.sold(gone, HK_NSUID) is False and A.sold(read, HK_NSUID) is True and A.sold(None, HK_NSUID) is None
    down = A.merge_page(read, GAME, HK_NSUID, {"status": "unavailable", "sold": None, "title": None}, CHECKED)
    assert down["pages"][HK_NSUID]["sold"] is True and down["pages"][HK_NSUID]["attempted_at"] == CHECKED
    assert A.page_due(down, HK_NSUID, TODAY + timedelta(days=1))
    # A name is read once a day until the page gives one.
    assert A.title_due(None, HK_NSUID, TODAY) and not A.title_due(read, HK_NSUID, TODAY)
    unnamed = A.merge_page(None, GAME, HK_NSUID, {"status": "ok", "sold": True, "title": None}, CHECKED)
    assert not A.title_due(unnamed, HK_NSUID, TODAY) and A.title_due(unnamed, HK_NSUID, TODAY + timedelta(days=1))


def test_only_the_program_ids_the_pages_give_today_and_valid_answers_are_kept():
    stored = state({APP: {"HK": answer(HK_NSUID), "JP": answer(None)}, APP_2: {"HK": answer(None)}},
                   {HK_NSUID: {"sold": True, "title": None, "checked_at": CHECKED, "attempted_at": CHECKED},
                    "70010000000001": {"sold": False, "title": None, "checked_at": CHECKED, "attempted_at": CHECKED}})
    kept = A.validated_state(GAME, stored, CHECKED, {"NS": [APP]})
    # The product the program ID found keeps its page check; another product's goes with its binding.
    assert kept == state({APP: stored["apps"][APP]}, {HK_NSUID: stored["pages"][HK_NSUID]})
    assert A.validated_state(GAME, stored, CHECKED, {"NS": [APP]}, {"70010000000001"})["pages"].keys() == {
        HK_NSUID, "70010000000001"}
    assert A.validated_state(GAME, stored, CHECKED, {}) is None
    assert A.validated_state({"id": 8, "name": "x"}, stored, CHECKED, {"NS": [APP]}) is None


@pytest.mark.parametrize("forge", [
    lambda s: s["apps"][APP]["HK"].update(nsuid="7001"),
    lambda s: s["apps"][APP]["HK"].update(checked_at=None),
    lambda s: s["apps"][APP]["HK"].update(attempted_at="2026-12-13T00:30:00Z"),
    lambda s: s["apps"][APP]["HK"].update(checked_at="2026-12-12T00:31:00Z"),
    lambda s: s["apps"][APP]["HK"].update(extra=1),
    lambda s: s["apps"][APP].update(TW=answer(None)),
])
def test_an_answer_that_does_not_hold_up_is_dropped(forge):
    stored = state({APP: {"HK": answer(HK_NSUID)}})
    forge(stored)
    assert A.validated_state(GAME, stored, CHECKED, {"NS": [APP]}) is None


@pytest.mark.parametrize("change", [
    {"sold": None},
    {"title": "x", "sold": False},
    {"checked_at": None},
    {"title": "two\nlines"},
    {"attempted_at": "2026-12-13T00:30:00Z"},
])
def test_a_page_check_that_does_not_hold_up_is_dropped(change):
    page = {"sold": True, "title": "鎖鏈獸", "checked_at": CHECKED, "attempted_at": CHECKED, **change}
    assert A.validated_state(GAME, state({}, {HK_NSUID: page}), CHECKED, {}, {HK_NSUID}) is None


def test_the_receipt_counts_asks_pages_bases_and_the_search():
    reads = [("HK", {"status": "ok", "nsuid": HK_NSUID}), ("HK", {"status": "ok", "nsuid": None}),
             ("JP", {"status": "ok", "nsuid": None}), ("JP", {"status": "unavailable", "nsuid": None})]
    pages = [{"status": "ok", "sold": True}, {"status": "ok", "sold": False}, {"status": "rate_limited"}]
    versions = [("NS", {"matched_by": "app"}, True), ("NS", {"matched_by": "code"}, True), ("NS", {}, False),
                ("NS2", {"matched_by": "name"}, True), ("NS2", None, True), ("NS2", None, False)]
    assert A.summary(5, reads, pages, 9, versions) == {
        "source": "https://ec.nintendo.com/apps/<program ID>/<HK|JP>", "due_count": 5, "request_count": 9,
        "outcomes": {"HK": {"found": 1, "not_sold": 1}, "JP": {"not_sold": 1, "unavailable": 1}},
        "pages": {"not_sold": 1, "rate_limited": 1, "sold": 1},
        "sale_check": {"status": "ok", "asked": 0, "ended": 0},
        "matched_by": {"NS": {"app": 1, "code": 1, "name": 0, "unknown": 1},
                       "NS2": {"app": 0, "code": 0, "name": 1, "unknown": 0}},
        "asia": {"NS": {"found": 3, "searching": 0, "stopped": 0}, "NS2": {"found": 1, "searching": 1, "stopped": 1}}}
    sale = {"status": "ok", "asked": 2, "ended": 1}
    assert A.summary(5, reads, pages, 9, versions, sale)["sale_check"] == sale
