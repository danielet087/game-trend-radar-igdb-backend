"""When an NS or NS2 version really went on sale, from the eShops' launch discounts.

The eShops publish a day, never the hour a product unlocks. The owner
(2026-12-22 21:10, 「2. 對」): keep the real time when it can be measured, and
check the site's release-time rules against it. The price service gives a sale
price's start (nintendo_eshop); a discount a product launches with starts at the
moment it goes on sale. A start counts when the product is on sale, the start is
past, and it is within MAX_HOURS of the version's day at 00:00 Taiwan time:
farther off is a seasonal sale or a preorder's discount. The first one found
stays, whatever sale comes later, unless the version's day moves farther away.

Taiwan's and Hong Kong's starts come with the prices already read (one product
ID for both). A version neither measures is asked for in Japan (its product in
nintendo_japan) and the United States (its product on the US eShop pages,
nintendo_codes), from SOON_DAYS before its day until ASK_DAYS after it.

Most products launch without a discount. The hourly looks of the launch nights
(nintendo_watch) give those the hour they went on sale. The same product's discount,
exact to the second, takes its place when the two are within an hour; farther apart
the look stays (it saw the product still closed, or already on sale) and the receipt
says so.

Nothing here is shown on the site or changes a day; the refresh receipt says
how each rule did (summary).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import re
from statistics import median
from zoneinfo import ZoneInfo

FIELD = "nintendo_launch"
PLATFORMS = ("NS", "NS2")
# The price service's countries in the order they are believed, as the site's regions.
REGIONS = {"TW": "taiwan", "HK": "hong_kong", "JP": "japan", "US": "north_america"}
# Countries asked for the time alone; the others' starts come with the prices.
ASKED = ("JP", "US")
BASIS = "launch_discount"
WATCHED = "hourly_watch"
MAX_HOURS = 36
# The looks go on until 04:59 Taiwan time two days after the version's day began.
MAX_WATCH_HOURS = 53
SOON_DAYS, ASK_DAYS = 2, 30
RULES = ("same_day_in_japan", "day_later_in_japan", "japan_only", "igdb_only", "other")
TAIPEI, NEW_YORK = ZoneInfo("Asia/Taipei"), ZoneInfo("America/New_York")
_NSUID = re.compile(r"7001\d{10}")


def _stamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.utcoffset() is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _midnight(day):
    return datetime.combine(day, time(), tzinfo=TAIPEI)


def near(at, day, basis=BASIS):
    """Whether an instant is close enough to a version's day to be its launch."""
    return abs(at - _midnight(day)) <= timedelta(hours=MAX_WATCH_HOURS if basis == WATCHED else MAX_HOURS)


def validated_state(game, state, checked_at, days):
    """The stored launch times of this game, or None. days: {platform: the
    version's day}; a time too far from its day is dropped and measured again,
    one whose version has no day now is kept."""
    now = _stamp(checked_at)
    if not now or not isinstance(state, dict) or state.get("igdb_id") != game.get("id"):
        return None
    result = {}
    for platform in PLATFORMS:
        entry = state.get(platform)
        if not isinstance(entry, dict) or set(entry) != {"time_utc", "country", "nsuid", "basis"}:
            continue
        at, day = _stamp(entry["time_utc"]), days.get(platform)
        if (at and at <= now and entry["country"] in REGIONS and entry["basis"] in (BASIS, WATCHED)
                and isinstance(entry["nsuid"], str) and _NSUID.fullmatch(entry["nsuid"])
                and (day is None or near(at, day, entry["basis"]))):
            result[platform] = dict(entry)
    return {"igdb_id": game["id"], **result} if result else None


def wanted(state, platform, day, today):
    """Whether a discount may still tell when a version launched, or tell it to the second."""
    return (((state or {}).get(platform) or {}).get("basis") != BASIS and day is not None
            and day - timedelta(days=SOON_DAYS) <= today <= day + timedelta(days=ASK_DAYS))


def look(state, platform, day, watched, checked_at):
    """The launch the hourly looks gave a version: the one stored, or watched, (country,
    product, hour) from nintendo_watch.opened; None when there is none near its day."""
    stored = (state or {}).get(platform)
    if stored:
        return stored if stored["basis"] == WATCHED else None
    at, now = _stamp(watched[2]) if watched else None, _stamp(checked_at)
    if day is None or not at or not now or at > now or not near(at, day, WATCHED):
        return None
    return {"time_utc": watched[2], "country": watched[0], "nsuid": watched[1], "basis": WATCHED}


def merge(state, game, platform, day, found, checked_at, seen=None):
    """The game's next state: found is {country: (the version's product there, its
    discount's start or None)}, seen its look. A discount already stored stays."""
    if ((state or {}).get(platform) or {}).get("basis") == BASIS or day is None:
        return state
    now, entry = _stamp(checked_at), seen
    for country in REGIONS:
        nsuid, start = found.get(country) or (None, None)
        at = _stamp(start)
        if at and at <= now and near(at, day) and (seen is None or nsuid == seen["nsuid"] and _agree(at, seen)):
            entry = {"time_utc": start, "country": country, "nsuid": nsuid, "basis": BASIS}
            break
    return {**(state or {}), "igdb_id": game["id"], platform: entry} if entry else state


def _agree(at, seen):
    return abs(at - _stamp(seen["time_utc"])) <= timedelta(hours=1)


def disagreement(seen, day, found):
    """The same product's discount start near the version's day but over an hour from its look, or None."""
    for nsuid, start in found.values() if seen else ():
        at = _stamp(start)
        if at and nsuid == seen["nsuid"] and near(at, day) and not _agree(at, seen):
            return {"watched_utc": seen["time_utc"], "discount_utc": start}
    return None


def public(state, days):
    """{platform: {"time_utc", "region", "basis"}} for the versions with a day."""
    return {platform: {"time_utc": state[platform]["time_utc"], "region": REGIONS[state[platform]["country"]],
                       "basis": state[platform]["basis"]}
            for platform in PLATFORMS if platform in (state or {}) and days.get(platform) is not None}


def rule(release):
    """(the rule the site dates a release row by, the instant it stands for)."""
    day = date.fromisoformat(release["date"])
    japan = date.fromisoformat(release["japan_date"]) if release.get("japan_date") else None
    official, region = release.get("source") == "official_registry", release.get("region")
    if official and region == "japan":
        return "japan_only", _midnight(day) - timedelta(hours=1)
    if japan == day:
        return "same_day_in_japan", _midnight(day)
    if japan == day + timedelta(days=1):
        return "day_later_in_japan", _midnight(japan) - timedelta(hours=1)
    if release.get("source") == "IGDB" and region in ("worldwide", "north_america"):
        # The site takes IGDB's day from 00:00 in New York (the owner, 2026-12-09).
        opens = datetime.combine(date.fromisoformat(release.get("source_date") or release["date"]), time(), tzinfo=NEW_YORK)
        return "igdb_only", opens if opens.astimezone(TAIPEI).date() == day else _midnight(day)
    return "other", _midnight(day)


def summary(rows, reads):
    """The receipt: per rule, the versions measured, those whose Taiwan day the
    site has right, and how many hours after the site's instant they opened
    (negative: before it); each version with a wrong day; reads: {country: the
    read made for the time alone}."""
    found = {name: [] for name in RULES}
    wrong, regions = [], {}
    for row in rows:
        measured = row.get("platform_on_sale") or {}
        for release in (row.get("releases") or []) + (row.get("earlier_releases") or []):
            entry = measured.get(release.get("platform"))
            if not entry:
                continue
            name, shown = rule(release)
            at = _stamp(entry["time_utc"])
            right = at.astimezone(TAIPEI).date() == shown.astimezone(TAIPEI).date()
            found[name].append((right, round((at - shown).total_seconds() / 3600, 1)))
            regions[entry["region"]] = regions.get(entry["region"], 0) + 1
            if not right:
                wrong.append({"id": row["id"], "platform": release["platform"], "rule": name,
                              "shown_utc": shown.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                              "time_utc": entry["time_utc"], "region": entry["region"]})
    rules = {}
    for name, values in found.items():
        hours = [value for _, value in values]
        rules[name] = {"measured": len(values), "right_day": sum(right for right, _ in values),
                       "hours": {"min": min(hours), "median": median(hours), "max": max(hours)} if hours else None}
    return {"measured": sum(row["measured"] for row in rules.values()), "regions": dict(sorted(regions.items())),
            "rules": rules, "wrong_day": wrong,
            "reads": {country: {key: read[key] for key in ("status", "requested", "request_count")}
                      for country, read in reads.items()}}
