"""Daily exchange rates to Taiwan dollars for the prices the site shows in Hong
Kong dollars or yen (the owner, 2026-12-06: 「幫我定期抓匯率 港幣換台幣 日圓換台幣 然後
HK$ 398 後面加上小字寫 約NT 多少錢 無條件進位到整數」).

fawazahmed0's currency-api (CC0, no key, updated daily): its jsDelivr address
and the fallback the project itself names, one request each per currency; the
newer day of the two answers is used. A currency the run could not read keeps
its last rate; the site stops showing the conversion once a rate is over a week
old. No redirects or retries.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timezone
import math
import re

import requests

SOURCES = ("https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/{}.json",
           "https://latest.currency-api.pages.dev/v1/currencies/{}.json")
SOURCE_NAME = "fawazahmed0/currency-api"
CURRENCIES = ("HKD", "JPY")
FIELD = "exchange_rates"
TIMEOUT_SECONDS = 10
MAX_BYTES = 1_000_000
# A believable Taiwan-dollar rate for each currency (HK$1 ≈ NT$4, ¥1 ≈ NT$0.2).
BOUNDS = {"HKD": (1.0, 10.0), "JPY": (0.05, 1.0)}
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def parse(document, currency):
    """{"twd": rate, "date": day} from one reply, or None when it is off."""
    code = currency.lower()
    if not isinstance(document, dict) or not isinstance(document.get(code), dict):
        return None
    day, rate = document.get("date"), document[code].get("twd")
    low, high = BOUNDS[currency]
    if (not isinstance(day, str) or not _DAY.fullmatch(day) or type(rate) not in (int, float)
            or not math.isfinite(rate) or not low <= rate <= high):
        return None
    try:
        date.fromisoformat(day)
    except ValueError:
        return None
    return {"twd": float(rate), "date": day}


class ExchangeRateClient:
    """The day's rates for CURRENCIES, two requests each."""
    def __init__(self, session=None):
        self.session = session or requests.Session()
        self._owns_session = session is None
        if self._owns_session:
            self.session.trust_env = False
        self.request_count = 0

    def fetch(self):
        """{"status": ok|partial|unavailable, "rates": {currency: {"twd", "date", "source_url"}}}."""
        rates = {}
        try:
            for currency in CURRENCIES:
                found = []
                for template in SOURCES:
                    url = template.format(currency.lower())
                    self.request_count += 1
                    try:
                        response = self.session.get(url, timeout=TIMEOUT_SECONDS, allow_redirects=False)
                        if response.status_code != 200 or len(response.content) > MAX_BYTES:
                            continue
                        value = parse(response.json(), currency)
                    except (requests.RequestException, ValueError):
                        continue
                    if value:
                        found.append({**value, "source_url": url})
                if found:
                    # The newer day; the first address on a tie.
                    rates[currency] = max(found, key=lambda row: row["date"])
            status = "ok" if len(rates) == len(CURRENCIES) else "partial" if rates else "unavailable"
            return {"status": status, "rates": rates}
        finally:
            if self._owns_session:
                self.session.close()


def _valid(row):
    return (isinstance(row, dict) and type(row.get("twd")) is float and math.isfinite(row["twd"])
            and isinstance(row.get("date"), str) and _DAY.fullmatch(row["date"])
            and isinstance(row.get("source_url"), str) and isinstance(row.get("checked_at"), str))


def merge(previous, fetched, checked_at):
    """The kept rates: each currency read now replaces its stored one; the others stay."""
    result = {currency: deepcopy(row) for currency, row in (previous or {}).items()
              if currency in CURRENCIES and _valid(row)}
    for currency, row in ((fetched or {}).get("rates") or {}).items():
        if currency in CURRENCIES:
            result[currency] = {**row, "checked_at": checked_at}
    return result


def public(rates):
    """The site's rows: {currency: {"twd", "date", "source", "source_url", "checked_at"}}."""
    return {currency: {"twd": row["twd"], "date": row["date"], "source": SOURCE_NAME,
                       "source_url": row["source_url"], "checked_at": row["checked_at"]}
            for currency, row in sorted((rates or {}).items()) if _valid(row)}
