from datetime import datetime, timezone

import pytest
import requests

from nintendo_backend import nintendo_eshop as E

NOW = datetime(2026, 11, 20, 0, 30, tzinfo=timezone.utc)


def row(title_id=70010000105918, status="onsale", regular="374", discount=None):
    result = {"title_id": title_id, "sales_status": status}
    if regular is not None:
        result["regular_price"] = {"amount": f"HKD {regular}", "currency": "HKD", "raw_value": regular}
    if discount:
        result["discount_price"] = discount
    return result


def sale(value="187", start="2026-11-13T15:00:00Z", end="2026-11-27T14:59:59Z"):
    return {"amount": f"HKD {value}", "currency": "HKD", "raw_value": value, "start_datetime": start, "end_datetime": end}


def test_title_pages_are_the_hong_kong_eshop_only():
    assert E.title_url("70010000105918") == "https://ec.nintendo.com/HK/zh/titles/70010000105918"
    assert E.title_url("7001000010591") is None and E.title_url("60010000105918") is None and E.title_url(None) is None


def test_prices_in_cents_with_a_running_sale_and_its_end():
    assert E.parse_price(row(), NOW) == {"status": "onsale", "regular_cents": 37400, "final_cents": 37400,
                                         "discount_ends_at": None}
    assert E.parse_price(row(discount=sale()), NOW) == {"status": "onsale", "regular_cents": 37400, "final_cents": 18700,
                                                        "discount_ends_at": "2026-11-27T14:59:59Z"}
    assert E.parse_price(row(status="preorder", regular="240"), NOW)["status"] == "preorder"
    # 2026-12-06, the owner: 「未發售但已標價 "HK$148" 就好」 (Sombras: Negative Frames, Switch 2).
    assert E.parse_price(row(status="unreleased", regular="148"), NOW) == {
        "status": "unreleased", "regular_cents": 14800, "final_cents": 14800, "discount_ends_at": None}
    assert E.parse_price(row(regular="0"), NOW)["final_cents"] == 0
    assert E.parse_price(row(regular="449.5"), NOW)["regular_cents"] == 44950
    # A sale not started, already over or without its times shows the regular price.
    for discount in (sale(start="2026-11-21T00:00:00Z"), sale(end="2026-11-19T00:00:00Z"), sale(start=None)):
        assert E.parse_price(row(discount=discount), NOW)["final_cents"] == 37400
    # Not for sale, no price listed yet, or no readable price: no price.
    for value in (row(status="not_found", regular=None), row(status="unreleased", regular=None),
                  row(status="sales_termination"), row(regular="HKD 374"),
                  {**row(), "regular_price": {"currency": "JPY", "raw_value": "374"}}):
        assert E.parse_price(value, NOW) is None


def test_a_reply_must_cover_exactly_the_requested_titles():
    requested = {"70010000105918", "70010000129453"}
    document = {"country": "HK", "prices": [row(), row(70010000129453, "not_found", None)]}
    assert E.parse_prices(document, requested, NOW) == {"70010000105918": E.parse_price(row(), NOW), "70010000129453": None}
    assert E.parse_prices({**document, "country": "JP"}, requested, NOW) is None
    assert E.parse_prices({"country": "HK", "prices": [row()]}, requested, NOW) is None
    assert E.parse_prices({"country": "HK", "prices": [row(), row(), row(70010000129453)]}, requested, NOW) is None
    assert E.parse_prices({"country": "HK", "prices": [row(), row(70010000999999)]}, requested, NOW) is None


class Response:
    def __init__(self, status=200, payload=None):
        self.status_code, self.payload = status, payload
        self.content = b"{}"

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class Session:
    def __init__(self, handler):
        self.handler, self.calls = handler, []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.handler(url, kwargs)


def ok(url, kwargs):
    ids = kwargs["params"]["ids"].split(",")
    return Response(payload={"country": "HK", "prices": [row(int(value)) for value in ids]})


def ids(count):
    return [str(70010000100000 + index) for index in range(count)]


def test_prices_are_read_fifty_titles_a_request_without_redirects():
    session = Session(ok)
    client = E.NintendoPriceClient(session, clock=lambda: NOW)
    result = client.fetch(ids(120) + ["bad", "70010000100000"])
    assert result["status"] == "ok" and len(result["prices"]) == 120 and client.request_count == 3
    url, kwargs = session.calls[0]
    assert url == E.PRICE_URL and kwargs["allow_redirects"] is False and kwargs["timeout"] == E.TIMEOUT_SECONDS
    assert kwargs["params"]["country"] == "HK" and len(kwargs["params"]["ids"].split(",")) == 50
    assert E.NintendoPriceClient(Session(ok)).fetch([]) == {"status": "ok", "prices": {}, "starts": {}}


def test_a_rate_limit_stops_and_errors_leave_the_titles_unread():
    calls = []

    def limited(url, kwargs):
        calls.append(url)
        return Response(429) if len(calls) == 2 else ok(url, kwargs)
    result = E.NintendoPriceClient(Session(limited), clock=lambda: NOW).fetch(ids(150))
    assert result["status"] == "rate_limited" and len(result["prices"]) == 50 and len(calls) == 2

    def broken(url, kwargs):
        raise requests.ConnectionError("down")
    assert E.NintendoPriceClient(Session(broken), clock=lambda: NOW).fetch(ids(3)) == {"status": "unavailable", "prices": {}, "starts": {}}
    odd = E.NintendoPriceClient(Session(lambda url, kwargs: Response(payload=ValueError("not json"))), clock=lambda: NOW)
    assert odd.fetch(ids(3))["status"] == "unavailable"
    # At most MAX_REQUESTS requests a run.
    many = E.NintendoPriceClient(Session(ok), clock=lambda: NOW)
    result = many.fetch(ids(E.MAX_IDS * (E.MAX_REQUESTS + 1)))
    assert result["status"] == "partial" and many.request_count == E.MAX_REQUESTS


def test_the_sale_status_says_whether_the_eshop_still_sells_a_product():
    # 2026-12-10: the free 「決勝時刻® (Call of Duty)」 app (70010000103440) no longer sells in
    # Hong Kong; no price either.
    ended, sold = 70010000103440, 70010000105918

    def replies(url, kwargs):
        return Response(payload={"country": "HK", "prices": [
            row(ended, "sales_termination", None) if int(value) == ended else row(int(value))
            for value in kwargs["params"]["ids"].split(",")]})
    session = Session(replies)
    client = E.NintendoPriceClient(session, clock=lambda: NOW)
    assert client.sales([str(ended), str(sold), "bad"]) == {
        "status": "ok", "sales": {str(ended): "sales_termination", str(sold): "onsale"}}
    assert client.fetch([str(ended)]) == {"status": "ok", "prices": {str(ended): None}, "starts": {}}
    # One budget for both reads.
    assert client.request_count == 2 and len(session.calls) == 2
    assert E.parse_sales({"country": "HK", "prices": [{"title_id": ended}]}, {str(ended)}) == {str(ended): None}
    assert E.parse_sales({"country": "JP", "prices": [row(ended)]}, {str(ended)}) is None
    assert E.parse_sales({"country": "HK", "prices": [row(sold)]}, {str(ended)}) is None
    assert E.NintendoPriceClient(Session(lambda url, kwargs: Response(500))).sales([str(ended)]) == {
        "status": "unavailable", "sales": {}}


def test_the_japan_eshop_gives_its_prices_in_yen():
    # 2026-12-06, the owner: 「用日圓」 (Coral Island's Switch 2 version: 2,970円, not on sale yet).
    yen = {"title_id": 70010000128617, "sales_status": "unreleased",
           "regular_price": {"amount": "2,970円", "currency": "JPY", "raw_value": "2970"}}
    requested = {"70010000128617"}
    assert E.parse_prices({"country": "JP", "prices": [yen]}, requested, NOW, "JP") == {"70010000128617": {
        "status": "unreleased", "regular_cents": 297000, "final_cents": 297000, "discount_ends_at": None}}
    # Each country's own currency only.
    assert E.parse_prices({"country": "JP", "prices": [yen]}, requested, NOW) is None
    assert E.parse_prices({"country": "JP", "prices": [{**yen, "regular_price": {"currency": "HKD", "raw_value": "2970"}}]},
                          requested, NOW, "JP") == {"70010000128617": None}
    assert E.parse_prices({"country": "JP", "prices": [yen]}, requested, NOW, "KR") is None

    def japan(url, kwargs):
        return Response(payload={"country": "JP", "prices": [{**yen, "title_id": int(value)} for value in kwargs["params"]["ids"].split(",")]})
    session = Session(japan)
    result = E.NintendoPriceClient(session, clock=lambda: NOW, country="JP").fetch(["70010000128617"])
    assert result["status"] == "ok" and result["prices"]["70010000128617"]["final_cents"] == 297000
    assert session.calls[0][1]["params"]["country"] == "JP" and session.calls[0][1]["params"]["lang"] == "ja"
    with pytest.raises(ValueError):
        E.NintendoPriceClient(Session(japan), country="KR")


def test_a_products_running_discount_gives_its_start_only_while_it_is_on_sale():
    # The owner, 2026-12-22: 「2. 對」 (keep when a version really went on sale).
    assert E.discount_start(row(discount=sale()), NOW) == "2026-11-13T15:00:00Z"
    # Its amount and end do not matter; its start must be past and the product on sale.
    assert E.discount_start(row(discount={"start_datetime": "2026-11-13T15:00:00Z"}), NOW) == "2026-11-13T15:00:00Z"
    for value in (row(), row(discount=sale(start=None)), row(discount=sale(start="2026-11-20T00:30:01Z")),
                  row(status="preorder", discount=sale()), row(status="unreleased", discount=sale())):
        assert E.discount_start(value, NOW) is None

    def reply(url, kwargs):
        return Response(payload={"country": "US", "prices": [
            {**row(int(value), discount=sale() if value.endswith("0") else None), "regular_price": {"currency": "USD", "raw_value": "9.99"}}
            for value in kwargs["params"]["ids"].split(",")]})
    session = Session(reply)
    result = E.NintendoPriceClient(session, clock=lambda: NOW, country="US").fetch(["70010000000010", "70010000000011"])
    assert result["status"] == "ok" and result["starts"] == {"70010000000010": "2026-11-13T15:00:00Z"}
    assert session.calls[0][1]["params"]["lang"] == "en"
