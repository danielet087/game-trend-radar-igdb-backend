"""Did tonight's NS and NS2 games go on sale yet? Asked once an hour, 22:05 to 04:05 Taiwan time.

The eShops publish a day, never the hour (nintendo_launch), and most products launch
without a discount that tells it. The owner (2026-12-22 21:10, 「5. 想要」): look every
hour on the nights a game launches. A small workflow in the Twitch backend runs
`python -m nintendo_backend.nintendo_watch` in each of the night's HOURS; two files
pass between it and the daily collection through the GitHub Actions cache, never the
database (the daily Steam work holds its write lock at midnight):

- the list, written by the daily collection: the versions whose nights are among the
  next three (one failed morning leaves the next night its list);
- what was seen, written by the hourly look: each version's last look and, once found,
  the hour it went on sale; each night's looks.

A version is looked for on the night before its day and, while it is not on sale, the
two nights after. It opened in the hour of a look that finds it on sale when the look
of the hour before, in the same eShop, found it not on sale yet; without that look (a
missed run, a failed read) nothing is recorded, never guessed. Nothing is asked on a
night without a launch, and a rate limit ends the night's requests. Taiwan's eShop is
asked first, Hong Kong's for what Taiwan does not sell (one product ID for both),
Japan's for a version only Japan sells; the United States opens at other hours.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from zoneinfo import ZoneInfo

from . import nintendo_eshop

TAIPEI = ZoneInfo("Asia/Taipei")
HOURS = (22, 23, 0, 1, 2, 3, 4)
PLATFORMS = ("NS", "NS2")
# The nights a version is looked for, counted from its day: the night before it to EXTRA after.
FIRST, EXTRA = -1, 1
LIST_NIGHTS = 3
KEEP_DAYS = 14
MAX_VERSIONS = 300
WAITING, ON_SALE = ("unreleased", "preorder"), "onsale"
COUNTRY_SETS = (["TW", "HK"], ["JP"])
_ID = re.compile(r"igdb:[1-9]\d{0,9}")
_NSUID = re.compile(r"7001\d{10}")
_PROBE = re.compile(r"(TW|HK|JP):(7001\d{10})")


def _day(value):
    try:
        return date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        return None


def _hour(value):
    """A stored hour, "2027-01-07T16:00:00Z", or None."""
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:00:00Z")
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=timezone.utc)


def _text(instant):
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def night_of(now):
    """The day whose evening started this night, or None outside its hours."""
    local = now.astimezone(TAIPEI)
    if local.hour not in HOURS:
        return None
    return local.date() if local.hour >= HOURS[0] else local.date() - timedelta(days=1)


def _due(day, night):
    return FIRST <= (night - day).days <= EXTRA


def plan(rows, today, checked_at):
    """The list for the nights from today on. rows: (game id, platform, its day,
    Taiwan's and Hong Kong's product, Japan's product), only versions not measured yet."""
    versions = []
    for id_, platform, day, shared, japanese in rows:
        nsuid = shared or japanese
        if day and nsuid and any(_due(day, today + timedelta(days=n)) for n in range(LIST_NIGHTS)):
            versions.append({"id": id_, "platform": platform, "day": day.isoformat(), "nsuid": nsuid,
                             "countries": ["TW", "HK"] if shared else ["JP"]})
    versions.sort(key=lambda row: (row["day"], row["id"], row["platform"]))
    return {"schema_version": 1, "generated_at": checked_at, "versions": versions[:MAX_VERSIONS]}


def valid_list(document):
    """The versions of a list read back from the cache; anything malformed is left out."""
    rows = document.get("versions") if isinstance(document, dict) and document.get("schema_version") == 1 else None
    result = {}
    for row in rows[:MAX_VERSIONS] if isinstance(rows, list) else ():
        if (isinstance(row, dict) and set(row) == {"id", "platform", "day", "nsuid", "countries"}
                and isinstance(row["id"], str) and _ID.fullmatch(row["id"]) and row["platform"] in PLATFORMS and _day(row["day"])
                and isinstance(row["nsuid"], str) and _NSUID.fullmatch(row["nsuid"]) and row["countries"] in COUNTRY_SETS):
            result[f"{row['id']}|{row['platform']}"] = row
    return result


def valid_seen(document, now):
    """What earlier looks saw, read back from the cache; anything malformed, still to
    come or over KEEP_DAYS old is left out."""
    good = isinstance(document, dict) and document.get("schema_version") == 1
    oldest = now - timedelta(days=KEEP_DAYS)
    versions, nights = {}, {}
    source = document.get("versions") if good else None
    for key, row in source.items() if isinstance(source, dict) else ():
        id_, _, platform = key.partition("|")
        if not (_ID.fullmatch(id_) and platform in PLATFORMS and isinstance(row, dict)
                and isinstance(row.get("nsuid"), str) and _NSUID.fullmatch(row["nsuid"]) and row.get("country") in ("TW", "HK", "JP")
                and row.get("status") in (*WAITING, ON_SALE)):
            continue
        hour, opened = _hour(row.get("hour")), _hour(row.get("opened"))
        if hour is None or not oldest <= hour <= now or (opened and (opened > hour or row["status"] != ON_SALE)):
            continue
        versions[key] = {**{name: row[name] for name in ("nsuid", "country", "status", "hour")},
                         **({"opened": row["opened"]} if opened else {})}
    source = document.get("nights") if good else None
    for key, row in source.items() if isinstance(source, dict) else ():
        night = _day(key)
        if (night and oldest.date() <= night <= now.astimezone(TAIPEI).date() and isinstance(row, dict)
                and isinstance(row.get("hours"), list) and all(type(hour) is int and hour in HOURS for hour in row["hours"])
                and all(type(row.get(name)) is int and row[name] >= 0 for name in ("requests", "failed"))
                and type(row.get("rate_limited")) is bool):
            nights[key] = {"hours": [hour for hour in HOURS if hour in row["hours"]],
                           **{name: row[name] for name in ("requests", "failed", "rate_limited")}}
    return {"schema_version": 1, "versions": versions, "nights": nights}


def look(listed, seen, now, client):
    """One hourly look: (what is seen now, lines for the log); seen is None when the
    night has no launch, and nothing is asked. client: a function of the country."""
    night = night_of(now)
    if night is None:
        return None, ["現在不是看的時段（台灣 22:00～04:59），沒有向任天堂發請求。"]
    tonight = {key: row for key, row in listed.items() if _due(_day(row["day"]), night)}
    if not tonight:
        return None, ["今晚沒有遊戲要上市，沒有向任天堂發請求。"]
    versions = dict(seen["versions"])
    record = {"hours": [], "requests": 0, "failed": 0, "rate_limited": False, **seen["nights"].get(night.isoformat(), {})}
    local = now.astimezone(TAIPEI)
    record["hours"] = [hour for hour in HOURS if hour in {*record["hours"], local.hour}]
    waiting = {key: row for key, row in tonight.items()
               if not (key in versions and versions[key]["nsuid"] == row["nsuid"] and versions[key]["status"] == ON_SALE)}
    lines = [f"今晚看 {len(tonight)} 個版本，還沒看到開賣的有 {len(waiting)} 個。"]
    if record["rate_limited"]:
        waiting = {}
        lines.append("任天堂今晚回過 429，剩下的不問了。")
    this_hour = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    for country in ("TW", "HK", "JP"):
        asked = {key: row for key, row in waiting.items() if country in row["countries"]}
        if not asked:
            continue
        shop = client(country)
        read = shop.sales(sorted({row["nsuid"] for row in asked.values()}))
        record["requests"] += shop.request_count
        for key, row in asked.items():
            status = read["sales"].get(row["nsuid"])
            if row["nsuid"] not in read["sales"]:
                waiting.pop(key)  # Not answered: Hong Kong's answer would not say what Taiwan's is.
                continue
            if status not in (*WAITING, ON_SALE):
                continue  # Not sold in this eShop: the next one is asked.
            waiting.pop(key)
            last = versions.get(key)
            entry = {"nsuid": row["nsuid"], "country": country, "status": status, "hour": _text(this_hour)}
            if (status == ON_SALE and last and last["status"] in WAITING and last["country"] == country
                    and last["nsuid"] == row["nsuid"] and this_hour - _hour(last["hour"]) <= timedelta(hours=1)):
                entry["opened"] = entry["hour"]
            versions[key] = entry
            lines.append(f"{key} {country} {row['nsuid']}：{status}"
                         + (f"，{local:%m/%d %H} 點這個小時開賣" if "opened" in entry else ""))
        lines.append(f"{country}：{read['status']}，{shop.request_count} 個請求")
        if read["status"] == "rate_limited":
            record["rate_limited"] = True
            lines.append("任天堂回 429，今晚剩下的不問了。")
            break
        record["failed"] += read["status"] != "ok"
    return {"schema_version": 1, "versions": versions, "nights": {**seen["nights"], night.isoformat(): record}}, lines


def opened(seen, id_, platform, products):
    """(country, product, the hour it went on sale) where the looks found it for one of the version's products, or None."""
    row = seen["versions"].get(f"{id_}|{platform}") or {}
    return (row["country"], row["nsuid"], row["opened"]) if "opened" in row and products.get(row["country"]) == row["nsuid"] else None


def report(listed, seen, today):
    """The daily receipt: last night's looks."""
    night = today - timedelta(days=1)
    due = [key for key, row in listed.items() if _due(_day(row["day"]), night)]
    record = seen["nights"].get(night.isoformat()) or {"hours": [], "requests": 0, "failed": 0, "rate_limited": False}
    return {"night": night.isoformat(), "versions": len(due), "looks": len(record["hours"]),
            "missed": len(HOURS) - len(record["hours"]) if due else 0,
            **{name: record[name] for name in ("requests", "failed", "rate_limited")},
            "opened": {key: seen["versions"][key]["opened"] for key in sorted(due) if "opened" in seen["versions"].get(key, {})}}


def read(path):
    """A file from the cache, or None: a missing or unreadable one counts as absent."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


def write(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(document, handle, ensure_ascii=False, indent=1)
    Path(handle.name).replace(path)


def probe(text, client):
    """Ask for the given products now, whatever the night, and keep nothing."""
    asks = {}
    for part in filter(None, (part.strip() for part in text.split(","))):
        if not (found := _PROBE.fullmatch(part)):
            raise ValueError("probe takes TW:, HK: or JP: and a product ID, separated by commas")
        asks.setdefault(found[1], []).append(found[2])
    lines = []
    for country, nsuids in asks.items():
        read_ = client(country).sales(nsuids[:nintendo_eshop.MAX_IDS])
        lines += [f"{country}：{read_['status']}", *(f"{country} {nsuid}：{status}" for nsuid, status in sorted(read_["sales"].items()))]
    return lines


def main(argv=None, *, now=None, client=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", default="watch/list/list.json")
    parser.add_argument("--seen", default="watch/seen/seen.json")
    parser.add_argument("--probe", default="")
    args = parser.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    client = client or (lambda country: nintendo_eshop.NintendoPriceClient(country=country))
    if args.probe.strip():
        lines, changed = probe(args.probe, client), False
    else:
        seen, lines = look(valid_list(read(args.list)), valid_seen(read(args.seen), now), now, client)
        changed = seen is not None
        if changed:
            write(args.seen, seen)
    print("\n".join(lines))
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"changed={'true' if changed else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
