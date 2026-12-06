import pytest
import requests

from nintendo_backend import exchange_rates as X

CHECKED = "2026-12-06T00:30:00Z"


def reply(currency, rate, day="2026-12-06"):
    return {"date": day, currency.lower(): {"twd": rate, "usd": 0.1}}


class Response:
    def __init__(self, status=200, payload=None):
        self.status_code, self.payload, self.content = status, payload, b"{}"

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class Session:
    def __init__(self, replies):
        self.replies, self.calls = replies, []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        value = self.replies.get(url)
        if isinstance(value, Exception):
            raise value
        return value or Response(404)


def url(source, currency):
    return X.SOURCES[source].format(currency.lower())


def test_a_reply_gives_the_taiwan_dollar_rate_and_its_day():
    # 2026-12-05 (the discussion room): HK$1 = NT$4.2209, ¥1 = NT$0.2057.
    assert X.parse(reply("HKD", 4.22094919, "2026-12-05"), "HKD") == {"twd": 4.22094919, "date": "2026-12-05"}
    assert X.parse(reply("JPY", 0.2057), "JPY") == {"twd": 0.2057, "date": "2026-12-06"}
    for bad in (reply("HKD", 42.2), reply("HKD", "4.22"), reply("HKD", float("nan")), reply("HKD", 4.22, "2026-13-01"),
                reply("HKD", 4.22, "today"), {"hkd": {"twd": 4.22}}, None, reply("JPY", 4.22)):
        assert X.parse(bad, "HKD" if bad is None or "hkd" in bad else "JPY") is None


def test_both_sources_are_read_and_the_newer_day_is_used():
    session = Session({url(0, "HKD"): Response(payload=reply("HKD", 4.2209, "2026-12-05")),
                       url(1, "HKD"): Response(payload=reply("HKD", 4.2206, "2026-12-06")),
                       url(0, "JPY"): Response(payload=reply("JPY", 0.2057, "2026-12-06")),
                       url(1, "JPY"): Response(payload=reply("JPY", 0.2056, "2026-12-06"))})
    client = X.ExchangeRateClient(session)
    result = client.fetch()
    assert result == {"status": "ok", "rates": {
        "HKD": {"twd": 4.2206, "date": "2026-12-06", "source_url": url(1, "HKD")},
        "JPY": {"twd": 0.2057, "date": "2026-12-06", "source_url": url(0, "JPY")}}}
    assert client.request_count == 4 and all(kwargs["allow_redirects"] is False for _, kwargs in session.calls)


def test_a_currency_neither_source_answers_is_left_out():
    session = Session({url(0, "HKD"): requests.ConnectionError("down"), url(1, "HKD"): Response(payload=ValueError("not json")),
                       url(0, "JPY"): Response(payload=reply("JPY", 0.2057))})
    assert X.ExchangeRateClient(session).fetch() == {"status": "partial", "rates": {
        "JPY": {"twd": 0.2057, "date": "2026-12-06", "source_url": url(0, "JPY")}}}
    assert X.ExchangeRateClient(Session({})).fetch() == {"status": "unavailable", "rates": {}}


def test_a_rate_read_now_replaces_its_stored_one_and_the_others_stay():
    kept = {"HKD": {"twd": 4.2, "date": "2026-12-04", "source_url": url(0, "HKD"), "checked_at": "2026-12-05T00:30:00Z"},
            "JPY": {"twd": 0.2, "date": "2026-12-04", "source_url": url(0, "JPY"), "checked_at": "2026-12-05T00:30:00Z"},
            "USD": {"twd": 32.0, "date": "2026-12-04", "source_url": "x", "checked_at": "x"}}
    fetched = {"status": "partial", "rates": {"HKD": {"twd": 4.2209, "date": "2026-12-05", "source_url": url(0, "HKD")}}}
    rates = X.merge(kept, fetched, CHECKED)
    assert rates == {"HKD": {"twd": 4.2209, "date": "2026-12-05", "source_url": url(0, "HKD"), "checked_at": CHECKED},
                     "JPY": kept["JPY"]}
    assert X.merge(kept, None, CHECKED) == {key: kept[key] for key in ("HKD", "JPY")}
    assert X.public(rates) == {
        "HKD": {"twd": 4.2209, "date": "2026-12-05", "source": "fawazahmed0/currency-api", "source_url": url(0, "HKD"), "checked_at": CHECKED},
        "JPY": {"twd": 0.2, "date": "2026-12-04", "source": "fawazahmed0/currency-api", "source_url": url(0, "JPY"),
                "checked_at": "2026-12-05T00:30:00Z"}}
    assert X.public(None) == {} and X.merge(None, None, CHECKED) == {}
