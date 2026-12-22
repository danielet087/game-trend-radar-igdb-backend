"""The Hong Kong Nintendo eShop: a product's page and its current price; the
Taiwan eShop's price for the same product, in Taiwan dollars, which the site
shows when Taiwan sells it (the owner, 2026-12-22; the link stays Hong Kong's:
Taiwan's product pages do not open, in Taiwan either); and the Japan eShop's price, in yen, for a version only Japan's eShop sells (the owner,
2026-12-06: 「用日圓」, Coral Island's Switch 2 version).

Title IDs come only from Nintendo's own Taiwan and Hong Kong listings
(nintendo_official). Prices come from the eShop's price service
(https://api.ec.nintendo.com/v1/price, country HK, at most 50 IDs a request),
in Hong Kong dollars: the regular price, and a sale price with its end time.
A product on sale, for preorder, or not yet on sale with its price listed has
a price (the owner, 2026-12-06: 「未發售但已標價 "HK$148" 就好」).
No redirects or retries; a rate limit stops the run's requests.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re

import requests

PRICE_URL = "https://api.ec.nintendo.com/v1/price"
SOURCE_NAME = "任天堂 eShop 香港"
CURRENCY = "HKD"
TAIWAN_SOURCE_NAME = "任天堂 eShop 台灣"
TAIWAN_CURRENCY = "TWD"
JAPAN_SOURCE_NAME = "任天堂 eShop 日本"
JAPAN_CURRENCY = "JPY"
# The price service's country: its currency and language. Taiwan and Hong Kong
# give a product the same ID. The United States is asked only for launch times (nintendo_launch).
COUNTRIES = {"HK": (CURRENCY, "zh"), "TW": (TAIWAN_CURRENCY, "zh"), "JP": (JAPAN_CURRENCY, "ja"), "US": ("USD", "en")}
MAX_IDS = 50
MAX_REQUESTS = 6
TIMEOUT_SECONDS = 10
MAX_BYTES = 1_000_000
_NSUID = re.compile(r"7001\d{10}")
_AMOUNT = re.compile(r"(?:0|[1-9]\d{0,6})(?:\.\d{1,2})?")
PRICED = {"onsale", "preorder", "unreleased"}


def title_url(nsuid):
    """The product's page on the Hong Kong eShop."""
    return f"https://ec.nintendo.com/HK/zh/titles/{nsuid}" if isinstance(nsuid, str) and _NSUID.fullmatch(nsuid) else None


def _cents(value, currency=CURRENCY):
    if not isinstance(value, dict) or value.get("currency") != currency:
        return None
    raw = value.get("raw_value")
    if not isinstance(raw, str) or not _AMOUNT.fullmatch(raw):
        return None
    whole, _, fraction = raw.partition(".")
    return int(whole) * 100 + int((fraction + "00")[:2])


def _stamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (AttributeError, TypeError, ValueError):
        return None


def parse_price(row, now, currency=CURRENCY):
    """One price row: {status, regular_cents, final_cents, discount_ends_at} or None (no price listed).
    Amounts are in hundredths of the currency (yen too).

    A sale price counts only between its start and end; without both it is
    not shown.
    """
    if not isinstance(row, dict) or row.get("sales_status") not in PRICED:
        return None
    regular = _cents(row.get("regular_price"), currency)
    if regular is None:
        return None
    result = {"status": row["sales_status"], "regular_cents": regular, "final_cents": regular, "discount_ends_at": None}
    discount = row.get("discount_price")
    if isinstance(discount, dict):
        cents = _cents(discount, currency)
        start, end = _stamp(discount.get("start_datetime")), _stamp(discount.get("end_datetime"))
        current = now.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        if cents is not None and start and end and start <= current < end and cents < regular:
            result.update(final_cents=cents, discount_ends_at=end)
    return result


def discount_start(row, now):
    """When the discount of a product on sale started, or None: the time it went on
    sale when it launched with one (nintendo_launch)."""
    discount = row.get("discount_price")
    if row.get("sales_status") != "onsale" or not isinstance(discount, dict):
        return None
    start = _stamp(discount.get("start_datetime"))
    return start if start and datetime.fromisoformat(start.replace("Z", "+00:00")) <= now else None


def _rows(document, requested, country):
    """{nsuid: its row} for the requested IDs, or None when the reply is off."""
    if (country not in COUNTRIES or not isinstance(document, dict) or document.get("country") != country
            or not isinstance(document.get("prices"), list)):
        return None
    rows = {}
    for row in document["prices"]:
        if not isinstance(row, dict) or type(row.get("title_id")) is not int:
            return None
        nsuid = str(row["title_id"])
        if nsuid not in requested or nsuid in rows:
            return None
        rows[nsuid] = row
    return rows if set(rows) == set(requested) else None


def parse_prices(document, requested, now, country="HK"):
    """{nsuid: price or None} for the requested IDs, or None when the reply is off."""
    rows = _rows(document, requested, country)
    return None if rows is None else {nsuid: parse_price(row, now, COUNTRIES[country][0]) for nsuid, row in rows.items()}


def parse_starts(document, requested, now, country="HK"):
    """{nsuid: its discount's start} for the requested IDs that have one, or None when the reply is off."""
    rows = _rows(document, requested, country)
    return None if rows is None else {nsuid: start for nsuid, row in rows.items() if (start := discount_start(row, now))}


def parse_sales(document, requested, country="HK"):
    """{nsuid: the price service's sales_status, or None} for the requested IDs,
    or None when the reply is off."""
    rows = _rows(document, requested, country)
    return None if rows is None else {nsuid: row["sales_status"] if isinstance(row.get("sales_status"), str) else None
                                      for nsuid, row in rows.items()}


class NintendoPriceClient:
    """Hong Kong eShop prices for the matched products (country TW: the Taiwan
    eShop's, in Taiwan dollars; JP: the Japan eShop's, in yen; US: for launch times
    alone), a few requests a day."""
    def __init__(self, session=None, *, clock=None, country="HK"):
        if country not in COUNTRIES:
            raise ValueError("unknown eShop country")
        self.country = country
        self.session = session or requests.Session()
        self._owns_session = session is None
        if self._owns_session:
            self.session.trust_env = False
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.request_count = 0

    def _read(self, nsuids, parse):
        """(ok|partial|unavailable|rate_limited, {nsuid: parse's value}), MAX_IDS a request."""
        ids = sorted({value for value in nsuids if isinstance(value, str) and _NSUID.fullmatch(value)})
        found, status = {}, "ok"
        for offset in range(0, len(ids), MAX_IDS):
            batch = ids[offset:offset + MAX_IDS]
            if self.request_count >= MAX_REQUESTS:
                status = "partial" if found else "unavailable"
                break
            self.request_count += 1
            try:
                response = self.session.get(PRICE_URL, params={"country": self.country, "lang": COUNTRIES[self.country][1],
                                                                "ids": ",".join(batch)},
                                            timeout=TIMEOUT_SECONDS, allow_redirects=False)
            except requests.RequestException:
                status = "partial" if found else "unavailable"
                continue
            if response.status_code == 429:
                status = "rate_limited"
                break
            if response.status_code != 200 or len(response.content) > MAX_BYTES:
                status = "partial" if found else "unavailable"
                continue
            try:
                parsed = parse(response.json(), set(batch))
            except ValueError:
                parsed = None
            if parsed is None:
                status = "partial" if found else "unavailable"
                continue
            found.update(parsed)
        if status == "unavailable" and found:
            status = "partial"
        return status if ids else "ok", found

    def fetch(self, nsuids):
        """{"status": ok|partial|unavailable|rate_limited, "prices": {nsuid: price or None},
        "starts": {nsuid: its discount's start, for a product on sale with one}}."""
        starts = {}

        def parse(document, batch):
            now = self.clock()
            starts.update(parse_starts(document, batch, now, self.country) or {})
            return parse_prices(document, batch, now, self.country)
        try:
            status, prices = self._read(nsuids, parse)
            return {"status": status, "prices": prices, "starts": starts}
        finally:
            if self._owns_session:
                self.session.close()

    def sales(self, nsuids):
        """{"status": as fetch's, "sales": {nsuid: the price service's sales_status,
        or None}}: sales_termination is a product the eShop no longer sells. Before
        fetch, which closes the client's own session."""
        status, sales = self._read(nsuids, lambda document, batch: parse_sales(document, batch, self.country))
        return {"status": status, "sales": sales}
