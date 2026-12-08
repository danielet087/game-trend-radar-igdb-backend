"""Nintendo Taiwan's own data on every Switch and Switch 2 product (2026-12-05).

The site's search (https://www.nintendo.com/tw/search) reads
https://www.nintendo.com/tw/api/search: every product Nintendo Taiwan lists,
about 4,800, also the download-only ones that its software list and release
schedule leave out. Each has its eShop title ID, its Taiwan release day (盒裝版,
下載版), the languages it supports and its software code (nintendo_codes). Searching "Switch" returns all of them
(every product's hardware is a Nintendo Switch), the latest day first, 1,000 a
page: about five requests a day, no redirects or retries. A read counts only
when every page came back; a partial list would look like products gone.
"""
from __future__ import annotations

from datetime import date
import re
import time
from urllib.parse import urlencode

import requests

SEARCH_URL = "https://www.nintendo.com/tw/search"
API_URL = "https://www.nintendo.com/tw/api/search"
SECTION = "search"
PAGE_SIZE = 1000
MAX_PAGES = 10
MAX_BYTES = 4_000_000
TIMEOUT_SECONDS = 20
PAUSE_SECONDS = 1.0
HARDWARE = {"Nintendo Switch": "NS", "Nintendo Switch 2": "NS2", "Nintendo Switch 2 Edition": "NS2"}
# A product sold as a game; one that is only a demo (體驗版) is not.
GAME_FORMATS = {"盒裝版", "下載版"}
# The site's language names. A list with a name not here is not used: it
# would no longer be the product's complete list.
LANGUAGES = {
    "Traditional Chinese": "zh-Hant", "Simplified Chinese": "zh-Hans", "English": "en", "Japanese": "ja",
    "Korean": "ko", "French": "fr", "German": "de", "Italian": "it", "Spanish": "es",
    "Latin American Spanish": "es-419", "Portuguese": "pt", "Brazilian Portuguese": "pt-BR", "Russian": "ru",
    "Dutch": "nl", "Polish": "pl", "Czech": "cs", "Ukrainian": "uk", "Arabic": "ar", "Thai": "th",
    "Turkish": "tr", "Hungarian": "hu", "Swedish": "sv", "Danish": "da", "Finnish": "fi", "Norwegian": "no",
    "Romanian": "ro", "Bulgarian": "bg", "Greek": "el", "Vietnamese": "vi", "Indonesian": "id",
}
_NSUID = re.compile(r"7001\d{10}")
_CODE = re.compile(r"[A-Z0-9]{5}")
_STAMP = re.compile(r"(\d{4})-(\d{2})-(\d{2})T\d{2}:\d{2}:\d{2}Z")


def page_url(title):
    """The site's search for a product's title: where a reader finds its day."""
    return SEARCH_URL + "?" + urlencode({"k": title})


def _day(value):
    """The calendar day the site shows for a stamp ("2026-11-30T00:00:00Z"); None otherwise."""
    found = _STAMP.fullmatch(value) if isinstance(value, str) else None
    if not found:
        return None
    try:
        return date(int(found[1]), int(found[2]), int(found[3]))
    except ValueError:
        return None


def release_day(item):
    """A product's Taiwan day: the earlier of its 盒裝版 and 下載版 days, else its
    release day; None while the site says it is not set (a year or a month)."""
    if item.get("releaseDateUndecided"):
        return None
    days = [day for day in (_day(item.get("releaseDatePackage")), _day(item.get("releaseDateDownload"))) if day]
    day = min(days) if days else _day(item.get("releaseDate"))
    return day.isoformat() if day else None


def languages(names):
    """The product's language codes in the site's order, or None (no list, or a name not known)."""
    if not isinstance(names, list) or not names or len(names) > 40:
        return None
    codes = []
    for name in names:
        code = LANGUAGES.get(name) if isinstance(name, str) else None
        if code is None:
            return None
        if code not in codes:
            codes.append(code)
    return codes


def software_code(value):
    """The product's five-character software code ("bq4fa" -> "BQ4FA"), or None."""
    code = value.upper() if isinstance(value, str) else None
    return code if code and _CODE.fullmatch(code) else None


def parse_items(items):
    """The products in the schedules' shape (platform, title, date, nsuid), with
    their languages and software code; a demo, another region or another
    hardware is left out."""
    result = []
    for item in items:
        if not isinstance(item, dict) or item.get("region") != "taiwan":
            continue
        platform = HARDWARE.get(item.get("hardwareCategory"))
        formats = item.get("category")
        title = " ".join(item["title"].split()) if isinstance(item.get("title"), str) else ""
        if not platform or not isinstance(formats, list) or not GAME_FORMATS & set(formats) or not 0 < len(title) <= 240:
            continue
        nsuid = item.get("nsuid")
        publisher = item.get("publisher")
        result.append({"platform": platform, "title": title, "date": release_day(item),
                       # The site says the day is not set (a product on sale whose
                       # data carries no day is not undecided).
                       "undecided": bool(item.get("releaseDateUndecided")),
                       "nsuid": nsuid if isinstance(nsuid, str) and _NSUID.fullmatch(nsuid) else None,
                       "publisher": " ".join(publisher.split())[:240] if isinstance(publisher, str) else "",
                       "section": SECTION, "chinese": False, "languages": languages(item.get("supportedLanguages")),
                       "code": software_code(item.get("softCode"))})
    return result


class NintendoTaiwanSearchClient:
    """Every page of the site's product search, or nothing."""
    def __init__(self, session=None, *, pause=PAUSE_SECONDS, sleep=time.sleep):
        self.session = session or requests.Session()
        self._owns_session = session is None
        if self._owns_session:
            self.session.trust_env = False
        self.pause, self.sleep = pause, sleep
        self.request_count = 0

    def _page(self, number):
        self.request_count += 1
        response = self.session.get(API_URL, params={"k": "Switch", "directory": "software", "size": PAGE_SIZE,
                                                     "p": number}, timeout=TIMEOUT_SECONDS, allow_redirects=False)
        if response.status_code == 429:
            return "rate_limited"
        if response.status_code != 200 or len(response.content) > MAX_BYTES:
            return None
        document = response.json()
        if (not isinstance(document, dict) or type(document.get("total")) is not int or document["total"] < 0
                or not isinstance(document.get("items"), list) or type(document.get("more")) is not bool):
            return None
        return document

    def fetch(self):
        try:
            items, total = [], None
            for number in range(1, MAX_PAGES + 1):
                if number > 1:
                    self.sleep(self.pause)
                document = self._page(number)
                if document == "rate_limited":
                    return {"status": "rate_limited", "entries": None}
                if document is None or (total is not None and document["total"] != total):
                    return {"status": "unavailable", "entries": None}
                total = document["total"]
                items += document["items"]
                if not document["more"]:
                    break
            else:
                return {"status": "unavailable", "entries": None}
            # Every page came back, and they add up to the total.
            if not items or len(items) != total:
                return {"status": "unavailable", "entries": None}
            return {"status": "ok", "entries": parse_items(items)}
        except (requests.RequestException, UnicodeError, ValueError):
            return {"status": "unavailable", "entries": None}
        finally:
            if self._owns_session:
                self.session.close()
