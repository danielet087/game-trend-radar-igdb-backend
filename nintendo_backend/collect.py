"""Collect a full ledger; publishable data is written only after full validation."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

from .catalog import (build_documents, igdb_record, igdb_status_summary, pc_days, release_time_summary, store_candidate_summary, store_page_summary,
                      store_page_versions, validate_retained_candidate)
from .chinese_names import SteamNameClient, enrich_documents, load_registry
from .igdb import CollectionError, IGDBClient, paginated_releases
from . import popularity
from .languages import load_combined_registry as load_language_registry
from .taiwan_releases import load_combined_registry as load_release_registry
from .playstation import PlayStationStoreClient, taiwan_store_urls
from . import exchange_rates, nintendo_apps, nintendo_codes, nintendo_japan, nintendo_launch, nintendo_official, nintendo_watch, official_store
from .exchange_rates import ExchangeRateClient
from .nintendo_apps import NintendoAppClient
from .nintendo_codes import NintendoCodeClient
from .nintendo_eshop import NintendoPriceClient
from .nintendo_japan import NintendoJapanClient
from .nintendo_schedule import HK_URL as HK_SCHEDULE_URL, NintendoScheduleClient, TW_URL as TW_SCHEDULE_URL
from .nintendo_taiwan import LIST_URL as TW_LIST_URL, NintendoTaiwanClient
from .nintendo_taiwan_search import NintendoTaiwanSearchClient, SEARCH_URL as TW_SEARCH_URL
from .persistence import decode_master
from .descriptions import enrich_documents as enrich_descriptions
from .official_descriptions import OfficialDescriptionClient

# Hong Kong eShop product pages read for their languages in one run: about 15
# a day on the cadence; the first run reads all 44 products matched on 11-25.
PRODUCT_PAGE_REQUESTS = 50

GAME_FIELDS = (
    "id,name,hypes,url,category,game_type.type,status,game_status.status,summary,storyline,"
    "game_modes.id,game_modes.name,multiplayer_modes.platform.id,"
    "multiplayer_modes.campaigncoop,multiplayer_modes.dropin,multiplayer_modes.lancoop,"
    "multiplayer_modes.offlinecoop,multiplayer_modes.offlinecoopmax,multiplayer_modes.offlinemax,"
    "multiplayer_modes.onlinecoop,multiplayer_modes.onlinecoopmax,multiplayer_modes.onlinemax,"
    "multiplayer_modes.splitscreen,multiplayer_modes.splitscreenonline,"
    "platforms.id,platforms.name,release_dates.id,release_dates.platform.id,release_dates.platform.name,"
    "release_dates.date,release_dates.date_format.format,release_dates.category,release_dates.y,release_dates.m,"
    "release_dates.d,release_dates.human,release_dates.region,release_dates.release_region.region,release_dates.status.name,"
    "themes.name,age_ratings.synopsis,age_ratings.rating_category.rating,age_ratings.organization.name,"
    "age_ratings.rating_content_descriptions.description,age_ratings.rating_content_descriptions.description_type.name,"
    "age_ratings.content_descriptions.description,game_localizations.name,game_localizations.region.identifier,"
    "alternative_names.name,alternative_names.comment,external_games.uid,external_games.game,"
    "external_games.external_game_source.name,cover.url,websites.url,"
    # The game page's profile: genres, companies, series and official media.
    "genres.name,franchises.name,involved_companies.company.name,involved_companies.developer,"
    "involved_companies.publisher,screenshots.image_id,screenshots.width,screenshots.height,"
    "artworks.image_id,artworks.width,artworks.height,videos.video_id,videos.name"
)


class GameLookupError(CollectionError):
    """Safe ID-only diagnostics; never expose raw API responses or credentials."""

    def __init__(self, *, requested, missing, recovery_requests, unexpected=(), duplicates=(),
                 invalid_rows=0, reason="game_lookup_incomplete", http_status=None):
        super().__init__(reason, http_status)
        self.lookup_details = {
            "requested_ids": sorted(requested), "missing_ids": sorted(missing),
            "unexpected_ids": sorted(set(unexpected))[:100],
            "duplicate_ids": sorted(set(duplicates))[:100],
            "unexpected_count": len(set(unexpected)), "duplicate_count": len(set(duplicates)),
            "invalid_rows": invalid_rows, "recovery_requests": recovery_requests,
        }


def lookup_games(client, ids, *, max_recovery_requests=20, retained_candidates=None, checked_at=None,
                 optional_ids=()):
    """Recover short HTTP-200 batches without treating missing games as deleted.

    Only absent IDs are retried: first in groups of ten, then individually.
    Recovery has one collection-wide request limit, in addition to the client's
    existing rate limit and deadline. Invalid/foreign/duplicate rows stay fatal.
    optional_ids: games looked up only because they were asked for (requested
    games, not found by the release query or kept from before): one IGDB no
    longer has is left out instead of failing the run.
    """
    raw_games, recovery_requests, initial_missing_count, unavailable = [], 0, 0, []
    for offset in range(0, len(ids), 100):
        batch = ids[offset:offset + 100]
        found = {}
        attempts = {id_: 0 for id_ in batch}

        def request(requested):
            for id_ in requested:
                attempts[id_] += 1
            joined = ",".join(str(id_) for id_ in requested)
            try:
                rows = client.query("games", f"fields {GAME_FIELDS}; where id = ({joined}); sort id asc; limit 100;")
            except CollectionError as error:
                raise GameLookupError(requested=requested, missing=set(batch) - found.keys(),
                    recovery_requests=recovery_requests, reason=error.reason, http_status=error.http_status) from None
            received, duplicates, invalid_rows = {}, set(), 0
            if not isinstance(rows, list):
                invalid_rows = 1
            else:
                for row in rows:
                    if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] <= 0:
                        invalid_rows += 1
                        continue
                    if row["id"] in received:
                        duplicates.add(row["id"])
                    received[row["id"]] = row
            unexpected = received.keys() - set(requested)
            if invalid_rows or unexpected or duplicates:
                raise GameLookupError(requested=requested,
                    missing=set(batch) - found.keys() - received.keys(),
                    unexpected=unexpected, duplicates=duplicates, invalid_rows=invalid_rows,
                    recovery_requests=recovery_requests)
            found.update(received)

        request(batch)
        initial_missing_count += len(set(batch) - found.keys())
        for size in (10, 1):
            pending = sorted(set(batch) - found.keys())
            for index in range(0, len(pending), size):
                requested = pending[index:index + size]
                if recovery_requests >= max_recovery_requests:
                    raise GameLookupError(requested=requested, missing=set(batch) - found.keys(),
                                          recovery_requests=recovery_requests)
                recovery_requests += 1
                request(requested)
        missing = set(batch) - found.keys()
        if missing:
            # A valid HTTP-200 absence after both recovery passes can quarantine
            # only a fully persisted, previously nonpublic candidate. Any new or
            # public identity, invalid row, HTTP error, or exhausted budget fails.
            for id_ in sorted(missing):
                prior = (retained_candidates or {}).get("igdb:" + str(id_))
                if prior is None and id_ in optional_ids:
                    continue  # Asked for, never collected, and not in IGDB.
                try:
                    validate_retained_candidate(prior, id_, checked_at)
                except CollectionError:
                    raise GameLookupError(requested=batch, missing=missing,
                                          recovery_requests=recovery_requests) from None
                unavailable.append({"igdb_id": id_, "reason": "missing_after_bounded_recovery",
                                    "last_checked_at": prior["checked_at"], "request_attempts": attempts[id_]})
        raw_games.extend(found[id_] for id_ in batch if id_ in found)
    return raw_games, {"initial_missing_count": initial_missing_count,
                       "recovered_count": initial_missing_count - len(unavailable),
                       "recovery_requests": recovery_requests,
                       "max_recovery_requests": max_recovery_requests,
                       "unavailable_ids": sorted(row["igdb_id"] for row in unavailable),
                       "unavailable": sorted(unavailable, key=lambda row: row["igdb_id"])}


def load_existing(path):
    path = Path(path)
    if not path.exists():
        return {"schema_version": 1, "games": {}}
    try:
        existing = decode_master(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        raise CollectionError("invalid_previous_master") from None
    if not isinstance(existing, dict) or existing.get("schema_version") != 1 or not isinstance(existing.get("games"), dict):
        raise CollectionError("invalid_previous_master")
    for key, row in existing["games"].items():
        if not isinstance(row, dict) or type(row.get("igdb_id")) is not int or row["igdb_id"] <= 0 or key != "igdb:" + str(row["igdb_id"]):
            raise CollectionError("invalid_previous_master")
    return existing


def nintendo_reads(taiwan_client, schedule_client, search_client=None):
    """Today's Nintendo pages: {page URL: {"status", "entries"}} (entries in the schedules' shape)."""
    unread = {"status": "unavailable", "entries": None}
    listing = taiwan_client.fetch() if taiwan_client is not None else unread
    schedules = schedule_client.fetch() if schedule_client is not None else {}
    searched = search_client.fetch() if search_client is not None else unread
    return {TW_LIST_URL: {"status": listing.get("status"), "entries": nintendo_official.list_entries(listing.get("entries"))
                          if listing.get("status") == "ok" else None},
            TW_SCHEDULE_URL: schedules.get("taiwan") or unread, HK_SCHEDULE_URL: schedules.get("hong_kong") or unread,
            TW_SEARCH_URL: {"status": searched.get("status"),
                            "entries": searched.get("entries") if searched.get("status") == "ok" else None}}


def _code_order(public, raw, today):
    """A game's turn for its US eShop pages: upcoming games first, the soonest first."""
    shown = sorted(date.fromisoformat(r["date"]) for r in public["releases"] if r["platform"] in nintendo_japan.PLATFORMS)
    upcoming = [day for day in shown if day >= today]
    release = upcoming[0] if upcoming else (shown[-1] if shown else None)
    return (release is None, not upcoming, abs((release - today).days) if release else 0,
            -(raw.get("hypes") or 0), raw["id"])


def collect(client, *, start: date, previous=None, checked_at=None, page_size=500, max_pages=100,
            name_registry=None, name_client=None, release_registry=None, language_registry=None,
            playstation_client=None, official_description_client=None, nintendo_taiwan_client=None,
            nintendo_schedule_client=None, nintendo_price_client=None, nintendo_page_client=None,
            nintendo_japan_client=None, nintendo_search_client=None, nintendo_code_client=None,
            nintendo_japan_price_client=None, exchange_rate_client=None, nintendo_app_client=None,
            nintendo_taiwan_price_client=None, nintendo_launch_clients=None, nintendo_watched=None, requested_ids=()):
    """requested_ids: IGDB games looked up whatever their days (the run passes
    popularity.REQUESTED_GAMES, the games the owner asked for).
    nintendo_page_client: an OfficialDescriptionClient for the matched products'
    Hong Kong eShop pages (their languages); sharing its page cache with
    official_description_client lets the descriptions reuse those pages.
    nintendo_japan_client: Nintendo Japan's software search (nintendo_japan).
    nintendo_search_client: Nintendo Taiwan's site search (nintendo_taiwan_search).
    nintendo_code_client: the US eShop pages IGDB links, for software codes (nintendo_codes).
    nintendo_japan_price_client: the Japan eShop's prices, in yen (nintendo_eshop, country JP).
    nintendo_taiwan_price_client: the Taiwan eShop's prices, in Taiwan dollars (country TW).
    nintendo_launch_clients: {country: the price service's client}, asked only for launch
    times (nintendo_launch.ASKED).
    nintendo_watched: what the hourly looks of the launch nights saw (nintendo_watch.valid_seen).
    exchange_rate_client: the day's Hong Kong dollar and yen rates to Taiwan dollars (exchange_rates).
    nintendo_app_client: Nintendo's program ID redirects and Hong Kong eShop pages (nintendo_apps)."""
    client.verify_platforms()
    end = start + timedelta(days=365)
    # The year branch also retains month/quarter/year dates overlapping the window.
    # A timestamp attached to a month is never mistaken for a precise day.
    # Query the same Taipei calendar window used by the date conversion. This
    # includes a previous UTC year's evening that becomes January 1 in Taipei.
    taipei = ZoneInfo("Asia/Taipei")
    lower = int(datetime.combine(start, datetime.min.time(), tzinfo=taipei).timestamp())
    upper = int(datetime.combine(end, datetime.min.time(), tzinfo=taipei).timestamp())
    where = f"platform = (130,167,508) & ((date >= {lower} & date < {upper}) | (y >= {start.year} & y <= {end.year}) | date = null)"
    releases = paginated_releases(client, where, page_size=page_size, max_pages=max_pages)
    game_ids = {row["game"] for row in releases}
    game_ids.update(row["igdb_id"] for row in (previous or {}).get("games", {}).values())
    optional_ids = set(requested_ids) - game_ids
    game_ids.update(requested_ids)
    if len(game_ids) > 50000:
        raise CollectionError("candidate_limit_exceeded")
    ids = sorted(game_ids)
    if checked_at is None:
        checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    raw_games, lookup_report = lookup_games(client, ids,
        retained_candidates=(previous or {}).get("games"), checked_at=checked_at, optional_ids=optional_ids)
    retained_ids = lookup_report["unavailable_ids"]
    # PopScore only widens NS/NS2 admission; if IGDB cannot serve it today the
    # stored values (and every earlier admission) carry the day.
    switch_ids = popularity.switch_game_ids(raw_games)
    popscore_report = {"requested": len(switch_ids), "games_with_values": 0, "status": "fresh"}
    try:
        popscore = popularity.fetch(client, switch_ids)
        if switch_ids and not popscore:
            raise CollectionError("empty_popscore")
        popscore_report["games_with_values"] = len(popscore)
    except CollectionError as error:
        popscore = None
        popscore_report.update(status="previous_values", reason=error.reason)
    launch_states = {}

    def build(store_states=None, japan_states=None, code_states=None, app_states=None):
        return build_documents(raw_games, start=start, checked_at=checked_at, previous=previous,
                               retained_unavailable_ids=retained_ids, popscore=popscore,
                               name_registry=name_registry,
                               release_registry=release_registry,
                               language_registry=language_registry, store_states=store_states,
                               japan_states=japan_states, code_states=code_states, app_states=app_states,
                               launch_states=launch_states,
                               source={"discovery_release_count": len(releases), "request_count": client.request_count,
                                       "retry_count": client.retry_count, "platform_ids_verified": [130, 167, 508],
                                       "game_lookup": lookup_report,
                                       "candidate_scope": "NS/NS2/PS5 native platform release records: window/overlapping year/undated, plus previous ledger"})
    master, catalog, status = build()
    # Taiwan store checks; this run's answers go into the documents built again below.
    today = datetime.fromisoformat(checked_at.replace("Z", "+00:00")).astimezone(ZoneInfo("Asia/Taipei")).date()
    raw_by_key = {"igdb:" + str(row["id"]): row for row in raw_games}
    # The games whose console pages are looked for, each with the versions looked
    # for and its turn: the listed games first (0); then those whose versions
    # their stores all list without a day, shown on their Steam pages
    # (undated_games, 1): the store's day, once it gives one, puts them back on
    # the calendar; then the games off the list that meet every condition but an
    # exact IGDB day in the window, the most hyped first (store_page_versions, 2;
    # the owner, 2026-12-07: 「主機清單收不收這款 應該要看主機頁 如果沒有再參考IGDB」).
    tracked = [(public, tuple(p["code"] for p in public["platforms"]), turn)
               for turn, rows in enumerate((catalog["games"], catalog.get("undated_games", []))) for public in rows]
    cuts = ((master.get("source") or {}).get("popscore") or {}).get("cuts")
    seen = {public["id"] for public, _, _ in tracked}
    for key, row in sorted(master["games"].items(), key=lambda item: (-(item[1].get("hypes") or 0), item[1]["igdb_id"])):
        if key not in seen and key in raw_by_key and (versions := store_page_versions(row, start, cuts)):
            tracked.append((row, versions, 2))
    candidate_keys = {public["id"] for public, _, turn in tracked if turn == 2}

    def off_request(turn, raw):
        """Off the list, a game the owner asked for (REQUESTED_GAMES) goes first."""
        return turn == 2 and raw["id"] not in popularity.REQUESTED_GAMES
    candidate_checks = {"playstation": 0, "nintendo_japan": 0, "us_eshop": 0, "nintendo_lists": 0}

    def igdb_days(public, codes, turn):
        """IGDB's own day for each version on the calendar (also when it shows the
        Taiwan or Japan one), or None; for a game off the list, the day IGDB gives
        outside the window. The listed games' matches stay as they were."""
        result = {}
        for code in codes:
            release = next((r for r in public["releases"] if r["platform"] == code), None)
            official = release and release["source"] == "official_registry" and release.get("source_date")
            record = None if release or not turn else igdb_record(
                master["games"][public["id"]].get("release_records") or [], code)
            day = (release["source_date"] if official else release["date"]) if release else record and record["date"]
            result[code] = date.fromisoformat(day) if day else None
        return result
    # The last day each game's prices are read: all its versions together.
    price_until = {public["id"]: official_store.price_until(
        [date.fromisoformat(r["date"]) for r in public["releases"] + (public.get("earlier_releases") or [])],
        pc_days(raw_by_key.get(public["id"]))) for public, _, _ in tracked}
    states, checked, due_games, switch, nintendo, language_read = {}, {}, [], None, None, None
    nintendo_taiwan_price = None
    if playstation_client is not None:
        # The Taiwan PlayStation Store, for the PS5 games that are due.
        due = []
        for public, versions, turn in tracked:
            if "PS5" not in versions:
                continue
            row, raw = master["games"][public["id"]], raw_by_key.get(public["id"])
            if turn == 2 and not taiwan_store_urls(raw):
                continue  # No store item to read for it.
            # The PS5 day, also one before the calendar (Coral Island: 2023-11-14).
            release = next((date.fromisoformat(r["date"]) for r in public["releases"] + (public.get("earlier_releases") or [])
                            if r["platform"] == "PS5"), None)
            state = row.get(official_store.FIELD)
            if raw is not None and official_store.is_due(state, raw, release, today, price_until[public["id"]]):
                # Upcoming games first, the soonest first; then final checks of
                # released games, the most recent first; never-answered games
                # before others of the same day. A PS5 version IGDB gives no day
                # at all goes by the game's first day on the calendar (進擊的巨人３:
                # 12/10); one whose day is outside the calendar keeps its place.
                last = ((state or {}).get("PS5") or {}).get("checked_at") or ""
                if release is None and not any(r.get("platform") == "PS5" and r.get("precision") == "day"
                                               for r in row.get("release_records") or []):
                    release = min((date.fromisoformat(r["date"]) for r in public["releases"]), default=None)
                upcoming = release is not None and release >= today
                distance = abs((release - today).days) if release else 0
                # The games off the list after the listed ones: the requested ones
                # first, then the most hyped.
                due.append(((turn == 2, off_request(turn, raw), release is None, not upcoming, distance,
                             bool(last), last, -(raw.get("hypes") or 0), raw["id"]), raw))
        due_games = [raw for _, raw in sorted(due, key=lambda item: item[0])]
        store_report = playstation_client.investigate(due_games)
        checked = store_report.get("games") if isinstance(store_report, dict) else None
        checked = checked if isinstance(checked, dict) else {}
        for raw in due_games:
            key = "igdb:" + str(raw["id"])
            until = price_until.get(key)
            merged = official_store.merge(master["games"][key].get(official_store.FIELD), raw,
                                          checked.get(key), checked_at, priced=until is None or today <= until)
            if merged is not None:
                states[key] = merged
            if key in candidate_keys and ((checked.get(key) or {}).get("taiwan") or {}).get("outcome") in official_store.ANSWERS:
                candidate_checks["playstation"] += 1
    code_states, code_report, code_reads, guess_reads = {}, None, [], []
    if nintendo_code_client is not None:
        # The software codes of the US eShop pages IGDB links, for the NS/NS2 games
        # looked for (nintendo_codes): the listed games first, upcoming games first,
        # the soonest first.
        due = []
        for public, versions, turn in tracked:
            raw = raw_by_key.get(public["id"])
            versions = [code for code in nintendo_japan.PLATFORMS if code in versions]
            if raw is None or not versions:
                continue
            state = master["games"][public["id"]].get(nintendo_codes.FIELD)
            links = nintendo_codes.due_links(raw, state, today)
            if links:
                due.append(((turn, off_request(turn, raw), *_code_order(public, raw, today)), public["id"], raw,
                            state, links, nintendo_codes.guesses(raw, versions)))
        for _, key, raw, state, links, guessed in sorted(due, key=lambda item: item[0]):
            found = {}
            for url in links:
                read = nintendo_code_client.read(url)
                if read["status"] == "budget_exhausted":
                    break  # Not read this run: still due.
                found[url] = read
                code_reads.append(read)
                candidate_checks["us_eshop"] += key in candidate_keys
            # The pages guessed from its name stay (read below).
            merged = nintendo_codes.merge(state, raw, found, checked_at, guessed)
            if merged != state:
                code_states[key] = merged
        code_report = sum(len(item[4]) for item in due)

    def software_codes(key):
        return nintendo_codes.codes(code_states.get(key, master["games"][key].get(nintendo_codes.FIELD)))

    def applications(key, platforms):
        """{platform: the program IDs of the version's own US eShop pages} (nintendo_codes)."""
        found = nintendo_codes.version_applications(code_states.get(key, master["games"][key].get(nintendo_codes.FIELD)))
        return {platform: values for platform, values in found.items() if platform in platforms}
    app_states, app_reads, page_reads, app_due, sale_report = {}, [], [], None, None

    def app_state(key):
        return app_states.get(key, master["games"][key].get(nintendo_apps.FIELD))

    def page_days(public, platforms):
        """Each version's day on the game page (also one before the calendar), or None."""
        return {code: next((date.fromisoformat(r["date"]) for r in public["releases"] + (public.get("earlier_releases") or [])
                            if r["platform"] == code), None) for code in platforms}
    if nintendo_app_client is not None:
        # Nintendo's redirects for the program IDs of the versions looked for
        # (nintendo_apps): Hong Kong's and Japan's eShop product for each; the
        # listed games first, upcoming games first, the soonest first.
        due = []
        for public, versions, turn in tracked:
            raw = raw_by_key.get(public["id"])
            platforms = [code for code in nintendo_japan.PLATFORMS if code in versions]
            if raw is None or not platforms or not (found := applications(public["id"], platforms)):
                continue
            key, row = public["id"], master["games"][public["id"]]
            has = {"HK": {code for code, _ in official_store.nintendo_products(states.get(key, row.get(official_store.FIELD)))},
                   "JP": {code for code in platforms
                          if (nintendo_japan.current(row.get(nintendo_japan.FIELD), code, checked_at)[0] or {}).get("nsuid")}}
            days = page_days(public, platforms)
            asks = [(application, region) for code, values in found.items() for application in values
                    for region in nintendo_apps.REGIONS
                    if nintendo_apps.is_due(app_state(key), application, region, days[code], today, code in has[region])]
            if asks:
                due.append(((turn, off_request(turn, raw), *_code_order(public, raw, today)), key, raw, asks))
        for _, key, raw, asks in sorted(due, key=lambda item: item[0]):
            state = app_state(key)
            for application, region in asks:
                read = nintendo_app_client.locate(application, region)
                if read["status"] == "budget_exhausted":
                    break  # Not asked this run: still due.
                app_reads.append((region, read))
                state = nintendo_apps.merge_answer(state, raw, application, region, read, checked_at)
            if state != master["games"][key].get(nintendo_apps.FIELD):
                app_states[key] = state
        app_due = sum(len(item[3]) for item in due)
    # Nintendo's Taiwan and Hong Kong pages, read once for every NS/NS2 game looked
    # for; before Nintendo Japan, which also looks for a version by the software
    # code Nintendo Taiwan gives its product (version_codes).
    taiwan_clients = (nintendo_taiwan_client, nintendo_schedule_client, nintendo_search_client)
    reads = nintendo_reads(*taiwan_clients) if any(item is not None for item in taiwan_clients) else None
    listed = {url: read["entries"] for url, read in (reads or {}).items() if read.get("status") == "ok"}
    taiwan_rows = nintendo_official.products(listed) if listed else []
    taiwan_codes = {(row["platform"], row["nsuid"]): set(row["codes"]) for row in taiwan_rows
                    if row["nsuid"] and row["codes"]}

    def version_codes(key):
        """{platform: the software codes of the version's own products, its US
        eShop page's and the Nintendo Taiwan product it is bound to}."""
        result = nintendo_codes.version_codes(code_states.get(key, master["games"][key].get(nintendo_codes.FIELD)))
        bound = states.get(key, master["games"][key].get(official_store.FIELD))
        for platform, product in official_store.nintendo_products(bound):
            result.setdefault(platform, set()).update(taiwan_codes.get((platform, product["nsuid"]), ()))
        return {platform: values for platform, values in result.items() if values}
    japan_states, japan_report = {}, None
    if nintendo_japan_client is not None:
        # Nintendo Japan's day for the NS/NS2 games looked for that are due (nintendo_japan).
        due = []
        for public, versions, turn in tracked:
            raw = raw_by_key.get(public["id"])
            codes = [code for code in nintendo_japan.PLATFORMS if code in versions]
            if raw is None or not codes:
                continue
            state = master["games"][public["id"]].get(nintendo_japan.FIELD)
            shown = sorted(date.fromisoformat(r["date"]) for r in public["releases"] if r["platform"] in codes)
            upcoming = [day for day in shown if day >= today]
            release = upcoming[0] if upcoming else (shown[-1] if shown else None)
            coded = [code for code in codes if code in version_codes(public["id"])]
            # The Japan eShop title IDs the versions' program IDs found (nintendo_apps).
            found = applications(public["id"], codes)
            since = nintendo_apps.found_at(app_state(public["id"]), found, "JP")
            apps = {code: (nsuid, since[code]) for code, nsuid in
                    nintendo_apps.found(app_state(public["id"]), found, "JP").items()}
            if nintendo_japan.is_due(state, release, today, software_codes(public["id"]), coded, apps):
                # The listed games first: upcoming games first, the soonest first;
                # never-answered games before others of the same day.
                last = (state or {}).get("checked_at") or ""
                distance = abs((release - today).days) if release else 0
                due.append(((turn, off_request(turn, raw), release is None, not upcoming, distance, bool(last),
                             last, -(raw.get("hypes") or 0), raw["id"]), public, raw, codes,
                            {code: nsuid for code, (nsuid, _) in apps.items()}))
        japan_reads = []
        for order, public, raw, codes, nsuids in sorted(due, key=lambda item: item[0]):
            # IGDB's own day for each version (also when the calendar shows another).
            read = nintendo_japan.lookup(nintendo_japan_client, raw, master["games"][public["id"]],
                                         igdb_days(public, codes, order[0]), today, software_codes(public["id"]),
                                         version_codes(public["id"]), nsuids)
            japan_reads.append(read)
            japan_states[public["id"]] = nintendo_japan.merge(
                master["games"][public["id"]].get(nintendo_japan.FIELD), raw, read, checked_at, tracked=tuple(codes))
            candidate_checks["nintendo_japan"] += public["id"] in candidate_keys and read["status"] == "ok"
        japan_report = (len(due), japan_reads, nintendo_japan_client.request_count)
    if reads is not None:
        # The Taiwan and Hong Kong pages read above.
        statuses = {read.get("status") for read in reads.values()}
        read = {"status": "ok" if listed else "rate_limited" if "rate_limited" in statuses else "unavailable",
                "taiwan": {url for url in nintendo_official.TAIWAN_SOURCES if url in listed}}
        games, days_by_game, game_codes, bound, shown_days, hong_kong = {}, {}, {}, {}, {}, {}
        for public, versions, turn in tracked:
            raw = raw_by_key.get(public["id"])
            codes = [code for code in official_store.NINTENDO_PLATFORMS if code in versions]
            if raw is None or not codes:
                continue
            days = {}
            japan = japan_states.get(public["id"], master["games"][public["id"]].get(nintendo_japan.FIELD))
            for code, day in igdb_days(public, codes, turn).items():
                # IGDB's own day, also when the calendar already shows the Taiwan or Japan one.
                anchors = [day] if day else []
                # And Nintendo Japan's day: an Asian release often keeps Japan's.
                product, _ = nintendo_japan.current(japan, code, checked_at)
                if product and date.fromisoformat(product["date"]) not in anchors:
                    anchors.append(date.fromisoformat(product["date"]))
                days[code] = tuple(anchors) or None
            games[public["id"]] = (raw, master["games"][public["id"]], days)
            if turn == 0:
                days_by_game[public["id"]] = days
            candidate_checks["nintendo_lists"] += turn == 2 and bool(listed)
            # The game's software codes: its US eShop pages', and its Nintendo Japan products'.
            game_codes[public["id"]] = software_codes(public["id"]) | nintendo_japan.codes(japan)
            # The products already bound to its versions: followed (nintendo_official.follow).
            current = states.get(public["id"], master["games"][public["id"]].get(official_store.FIELD))
            bound[public["id"]] = {code: product for code, product in official_store.nintendo_products(current)
                                   if code in codes}
            # Each version's day on the game page: the search ends a month after it (nintendo_apps.searching).
            shown_days[public["id"]] = page_days(public, codes)
            # The Hong Kong eShop products the versions' program IDs found (nintendo_apps).
            hong_kong[public["id"]] = nintendo_apps.found(app_state(public["id"]), applications(public["id"], codes), "HK")
        # A product a program ID found that no page lists today: a row of its own, by the
        # name its Hong Kong page gives (read once a day until it gives one) or the one
        # stored with it. Not one the Hong Kong eShop no longer sells (the price service's
        # sales_termination, asked before it is first bound; not known: the next run): the
        # version is matched by code or name instead, as nintendo_japan.by_nsuid skips one
        # (2026-12-10: the Switch 2 Modern Warfare 4 page's program ID leads to the free
        # 「決勝時刻® (Call of Duty)」 app, no longer sold; Modern Warfare 4 sells as bundles).
        listed_ids = {(row["platform"], row["nsuid"]) for row in taiwan_rows if row["nsuid"]}
        new = {nsuid for key, found in hong_kong.items() for code, nsuid in found.items()
               if (code, nsuid) not in listed_ids and (bound[key].get(code) or {}).get("nsuid") != nsuid}
        sale_check = (nintendo_price_client.sales(sorted(new)) if new and nintendo_price_client is not None
                      else {"status": "ok", "sales": dict.fromkeys(new)})
        sale_ended = {nsuid for nsuid, sale in sale_check["sales"].items() if sale == "sales_termination"}
        hong_kong = {key: {code: nsuid for code, nsuid in found.items() if nsuid not in sale_ended}
                     for key, found in hong_kong.items()}
        sale_report = {"status": sale_check["status"], "asked": len(new), "ended": len(sale_ended)}
        extra = {}
        for key, found in hong_kong.items():
            for code, nsuid in found.items():
                if (code, nsuid) in listed_ids or (code, nsuid) in extra:
                    continue
                if nsuid in new and nsuid not in sale_check["sales"]:
                    continue
                stored = bound[key].get(code) if (bound[key].get(code) or {}).get("nsuid") == nsuid else None
                titles = list(stored["titles"]) if stored else []
                page = nintendo_apps.page(app_state(key), nsuid) or {}
                if (not titles and not page.get("title") and nintendo_app_client is not None
                        and nintendo_apps.title_due(app_state(key), nsuid, today)):
                    page_read = nintendo_app_client.page(nsuid, code, title=True)
                    if page_read["status"] != "budget_exhausted":
                        page_reads.append(page_read)
                        app_states[key] = nintendo_apps.merge_page(app_state(key), games[key][0], nsuid, page_read,
                                                                   checked_at)
                        page = nintendo_apps.page(app_state(key), nsuid) or {}
                if page.get("title") and page["title"] not in titles:
                    titles.insert(0, page["title"])
                if titles:
                    extra[(code, nsuid)] = {**nintendo_apps.app_row(code, nsuid, titles[0]), "titles": titles[:10]}
        rows = taiwan_rows + list(extra.values())
        # The listed games keep the products they match without the others (secondary).
        secondary = {public["id"] for public, _, turn in tracked if turn}
        matched = nintendo_official.follow(rows, nintendo_official.match(rows, games, game_codes, secondary, hong_kong),
                                           bound) if listed else {}
        merged_states = {}
        for key, (raw, row, days) in games.items():
            current = states.get(key, row.get(official_store.FIELD))
            for code in days:
                product = matched.get(key, {}).get(code)
                if (code not in bound[key] and (product or {}).get("matched_by") != "app"
                        and not nintendo_apps.searching(shown_days[key][code], today)):
                    # Over a month after its day without a Taiwan or Hong Kong product: no
                    # longer looked for (the owner, 2026-12-07 13:57; a program ID still counts).
                    continue
                current = official_store.merge_nintendo(current, raw, code, read, product, checked_at) or current
            merged_states[key] = current
        if nintendo_app_client is not None:
            # The bound products' Hong Kong eShop pages, for the games the site shows,
            # every PAGE_DAYS: one Hong Kong does not sell links to Nintendo Taiwan's site
            # search instead (catalog). Never checked first, then the oldest check.
            shown = {row["id"] for row in catalog["games"] + catalog.get("undated_games", [])}
            due = []
            for key, state in merged_states.items():
                for code, product in official_store.nintendo_products(state) if key in shown else ():
                    if nintendo_apps.page_due(app_state(key), product["nsuid"], today):
                        last = (nintendo_apps.page(app_state(key), product["nsuid"]) or {}).get("attempted_at") or ""
                        due.append(((bool(last), last, key, code), key, code, product["nsuid"]))
            for _, key, code, nsuid in sorted(due, key=lambda item: item[0]):
                page_read = nintendo_app_client.page(nsuid, code)
                if page_read["status"] == "budget_exhausted":
                    break  # Not checked this run: still due.
                page_reads.append(page_read)
                app_states[key] = nintendo_apps.merge_page(app_state(key), games[key][0], nsuid, page_read, checked_at)
        # The Hong Kong eShop's prices for the matched products of the games whose
        # prices are read now (price_until), a few requests in all.
        price_read = None
        if nintendo_price_client is not None:
            nsuids = {product["nsuid"] for key, state in merged_states.items()
                      if price_until[key] is not None and today <= price_until[key]
                      for _, product in official_store.nintendo_products(state)
                      if nintendo_apps.sold(app_state(key), product["nsuid"]) is not False}
            price_read = nintendo_price_client.fetch(sorted(nsuids)) if nsuids else {"status": "ok", "prices": {}}
            price_read["request_count"] = nintendo_price_client.request_count
            for key, state in merged_states.items():
                for code, _ in official_store.nintendo_products(state):
                    state = official_store.merge_price(state, code, price_read, checked_at)
                merged_states[key] = state
        # The Taiwan eShop's prices for the same products, also those Hong Kong does
        # not sell (the owner, 2026-12-22: NS/NS2 prices in Taiwan dollars).
        taiwan_price_read = None
        if nintendo_taiwan_price_client is not None:
            nsuids = {product["nsuid"] for key, state in merged_states.items()
                      if price_until[key] is not None and today <= price_until[key]
                      for _, product in official_store.nintendo_products(state)}
            taiwan_price_read = (nintendo_taiwan_price_client.fetch(sorted(nsuids)) if nsuids
                                 else {"status": "ok", "prices": {}})
            taiwan_price_read["request_count"] = nintendo_taiwan_price_client.request_count
            for key, state in merged_states.items():
                for code, _ in official_store.nintendo_products(state):
                    state = official_store.merge_price(state, code, taiwan_price_read, checked_at, "taiwan_price")
                merged_states[key] = state
        # Each matched product's Hong Kong eShop page, for its languages when due
        # (not while Nintendo Taiwan lists them completely), for the games the
        # site shows: products never read first, then upcoming games, the oldest
        # read first.
        if nintendo_page_client is not None:
            shown = {row["id"]: row["releases"] for row in catalog["games"] + catalog.get("undated_games", [])}
            due = []
            for key, state in merged_states.items():
                if key not in shown:
                    continue
                for code, product in official_store.nintendo_products(state):
                    if official_store.full_taiwan_list(official_store.current_taiwan_languages(state, code, checked_at)):
                        continue
                    if nintendo_apps.sold(app_state(key), product["nsuid"]) is False:
                        continue  # Hong Kong does not sell it: its page is gone.
                    day = next((date.fromisoformat(r["date"]) for r in shown[key] if r["platform"] == code), None)
                    if official_store.languages_due(state[code], day, today):
                        last = (state[code].get("languages") or {}).get("checked_at") or ""
                        due.append(((bool(last), day is not None and day < today, last, key, code), key, code, product))
            outcomes = {}
            for _, key, code, product in sorted(due, key=lambda item: item[0]):
                for page in nintendo_official.description_candidates(games[key][0], [(code, product)]):
                    found = nintendo_page_client.read_languages(page["url"], page["titles"], code)
                    outcomes[found["status"]] = outcomes.get(found["status"], 0) + 1
                    merged_states[key] = official_store.merge_languages(merged_states[key], code, found, checked_at)
            language_read = {"due_count": len(due), "request_count": nintendo_page_client.request_count,
                             "outcomes": outcomes}
        for key, (raw, row, _) in games.items():
            base = states.get(key, row.get(official_store.FIELD))
            if merged_states[key] is not None and merged_states[key] != base:
                states[key] = merged_states[key]
        listing = reads[TW_LIST_URL]
        # The receipt's counts are the listed games'.
        listed_matches = {key: found for key, found in matched.items() if key in days_by_game}
        listed_ns = sum(1 for found in listed_matches.values()
                        if TW_LIST_URL in (found.get("NS") or {}).get("sources", []))
        switch = ({"status": listing.get("status"), "entries": listing.get("entries")},
                  sum(1 for days in days_by_game.values() if "NS" in days), listed_ns)
        nintendo = (reads, days_by_game, listed_matches, price_read)
        nintendo_taiwan_price = taiwan_price_read
    if nintendo_code_client is not None:
        # The versions with no Taiwan, Hong Kong or Japan shop after today's reads
        # (Nintendo Taiwan's and Hong Kong's lists, the Japan eShop), of a game IGDB
        # links no Nintendo page to: the US eShop pages their names lead to
        # (nintendo_codes.guesses; the owner, 2026-12-08, Wish Upon A Llama), after
        # the pages IGDB links, upcoming games first, the soonest first.
        due = []
        for public in catalog["games"]:
            raw = raw_by_key.get(public["id"])
            versions = [code for code in nintendo_japan.PLATFORMS if any(p["code"] == code for p in public["platforms"])]
            guessed = nintendo_codes.guesses(raw, versions) if raw is not None else {}
            if not guessed:
                continue
            key, row = public["id"], master["games"][public["id"]]
            japan = japan_states.get(key, row.get(nintendo_japan.FIELD))
            shops = {code for code, _ in official_store.nintendo_products(states.get(key, row.get(official_store.FIELD)))}
            shops |= {code for code in versions if (nintendo_japan.current(japan, code, checked_at)[0] or {}).get("nsuid")}
            wanted = {url: code for url, code in guessed.items() if code not in shops}
            # Each version's day on the game page, also one before the calendar.
            days = {code: next((date.fromisoformat(r["date"]) for r in public["releases"] + (public.get("earlier_releases") or [])
                                if r["platform"] == code), None) for code in versions}
            state = code_states.get(key, row.get(nintendo_codes.FIELD))
            links = [url for url in nintendo_codes.due_links(raw, state, today, wanted, days) if url in wanted]
            if links:
                due.append((_code_order(public, raw, today), key, raw, state, links, guessed, wanted, days))
        for _, key, raw, state, links, guessed, wanted, days in sorted(due, key=lambda item: item[0]):
            found = {}
            for url in links:
                read = nintendo_code_client.read(url)
                if read["status"] == "budget_exhausted":
                    break  # Not read this run: still due.
                # Only the game's own version counts (nintendo_codes.accept_guess).
                found[url] = nintendo_codes.accept_guess(read, raw, wanted[url], days.get(wanted[url]), today)
                code_reads.append(found[url])
                guess_reads.append(found[url])
            merged = nintendo_codes.merge(state, raw, found, checked_at, guessed)
            if merged != state:
                code_states[key] = merged
        code_report = (code_report + sum(len(item[4]) for item in due), code_reads,
                       nintendo_code_client.request_count, guess_reads)
    if states or japan_states or code_states or app_states:
        master, catalog, status = build(states, japan_states, code_states, app_states)
    japan_price, changed = None, False
    if nintendo_japan_price_client is not None:
        # The Japan eShop's prices, in yen, for the NS/NS2 versions whose shop it is
        # (sold in neither Taiwan nor Hong Kong; the owner, 2026-12-06: 「用日圓」), while
        # the game's prices are read: the products the documents just built link.
        shops = {}
        for public in catalog["games"]:
            key = public["id"]
            # A game IGDB did not return today is kept exactly as it was.
            if key not in raw_by_key or price_until.get(key) is None or today > price_until[key]:
                continue
            for code, url in (public.get("platform_urls") or {}).items():
                if code in nintendo_japan.PLATFORMS and (nsuid := nintendo_japan.shop_nsuid(url)):
                    shops.setdefault(key, []).append(code)
        nsuids = sorted({nintendo_japan.shop_nsuid(public["platform_urls"][code]) for public in catalog["games"]
                         for code in shops.get(public["id"], [])})
        japan_price = nintendo_japan_price_client.fetch(nsuids) if nsuids else {"status": "ok", "prices": {}}
        for key, codes in shops.items():
            state = japan_states.get(key, master["games"][key].get(nintendo_japan.FIELD))
            merged = state
            for code in codes:
                merged = nintendo_japan.merge_price(merged, code, japan_price, checked_at)
            if merged != state:
                japan_states[key], changed = merged, True
    launch_reads = None
    if nintendo_launch_clients is not None:
        # When the versions out now went on sale (nintendo_launch): from Taiwan's and Hong
        # Kong's price reads above, then, for a version neither measured, Japan's and the
        # United States'.
        starts = {country: (read or {}).get("starts") or {} for country, read in
                  (("TW", nintendo_taiwan_price), ("HK", nintendo[3] if nintendo is not None else None))}
        versions, disagreements, asks = [], [], {country: set() for country in nintendo_launch.ASKED}
        for public in catalog["games"]:
            key = public["id"]
            if key not in raw_by_key:
                continue  # Not returned by IGDB today: kept exactly as it was.
            row = master["games"][key]
            days = page_days(public, nintendo_launch.PLATFORMS)
            shared = {code: product["nsuid"] for code, product in official_store.nintendo_products(row.get(official_store.FIELD))}
            american = nintendo_codes.version_nsuids(row.get(nintendo_codes.FIELD))
            for code, day in days.items():
                if not nintendo_launch.wanted(row.get(nintendo_launch.FIELD), code, day, today):
                    continue
                japanese = (nintendo_japan.current(row.get(nintendo_japan.FIELD), code, checked_at)[0] or {}).get("nsuid")
                products = {"TW": shared.get(code), "HK": shared.get(code), "JP": japanese, "US": american.get(code)}
                seen = nintendo_launch.look(row.get(nintendo_launch.FIELD), code, day, nintendo_watched and
                                            nintendo_watch.opened(nintendo_watched, key, code, products), checked_at)
                versions.append((key, code, day, products, seen))
                if not any(nintendo_launch.merge(None, raw_by_key[key], code, day,
                                                 {country: (products[country], starts[country].get(products[country]))},
                                                 checked_at) for country in starts):
                    for country, nsuids in asks.items():
                        # A version whose hour was seen is asked for only in the eShop that showed it.
                        if seen is None or seen["country"] == country:
                            nsuids.update({products[country]} - {None})
        launch_reads = {}
        for country, client_ in nintendo_launch_clients.items():
            read = client_.fetch(sorted(asks[country])) if asks[country] else {"status": "ok", "prices": {}}
            starts[country] = read.get("starts") or {}
            launch_reads[country] = {"status": read["status"], "requested": len(asks[country]),
                                     "request_count": client_.request_count}
        for key, code, day, products, seen in versions:
            found = {country: (products[country], read.get(products[country])) for country, read in starts.items()}
            if (differ := nintendo_launch.disagreement(seen, day, found)) is not None:
                disagreements.append({"id": key, "platform": code, **differ})
            state = launch_states.get(key, master["games"][key].get(nintendo_launch.FIELD))
            merged = nintendo_launch.merge(state, raw_by_key[key], code, day, found, checked_at, seen)
            if merged != state:
                launch_states[key], changed = merged, True
    if changed:
        master, catalog, status = build(states, japan_states, code_states, app_states)
    if japan_price is not None:
        status["nintendo_japan_prices"] = {
            "status": japan_price["status"], "request_count": nintendo_japan_price_client.request_count,
            "requested": len(nsuids), "priced": sum(1 for value in japan_price["prices"].values() if value)}
    # The day's exchange rates for the prices in Hong Kong dollars or yen (exchange_rates):
    # read now, or the last ones kept.
    fetched_rates = exchange_rate_client.fetch() if exchange_rate_client is not None else None
    rates = exchange_rates.merge((previous or {}).get(exchange_rates.FIELD), fetched_rates, checked_at)
    master[exchange_rates.FIELD] = rates
    catalog[exchange_rates.FIELD] = exchange_rates.public(rates)
    if fetched_rates is not None:
        status["exchange_rates"] = {"status": fetched_rates["status"], "request_count": exchange_rate_client.request_count,
                                    "dates": {currency: row["date"] for currency, row in sorted(rates.items())}}
    if playstation_client is not None:
        tracked = [row[official_store.FIELD] for row in master["games"].values() if row.get(official_store.FIELD)]
        status["playstation_investigation"] = official_store.summary(tracked, {**(store_report if isinstance(store_report, dict) else {}), "games": checked},
                                                                     catalog["games"], len(due_games), checked_at)
    if switch is not None:
        status["nintendo_taiwan"] = official_store.switch_summary(*switch, catalog["games"], checked_at)
    if nintendo is not None:
        status["nintendo_official"] = official_store.nintendo_summary(*nintendo, catalog["games"], checked_at,
                                                                      language_read=language_read,
                                                                      taiwan_price_read=nintendo_taiwan_price)
    if japan_report is not None:
        status["nintendo_japan"] = nintendo_japan.summary(*japan_report[:2], catalog["games"], japan_report[2])
    if app_due is not None:
        # How the published NS/NS2 versions' Taiwan and Hong Kong products were matched,
        # and how many are found, still looked for, or no longer.
        versions = []
        for public in catalog["games"] + catalog.get("undated_games", []):
            codes = [p["code"] for p in public["platforms"] if p["code"] in nintendo_japan.PLATFORMS]
            products = dict(official_store.nintendo_products(master["games"][public["id"]].get(official_store.FIELD)))
            days = page_days(public, codes)
            versions += [(code, products.get(code), nintendo_apps.searching(days[code], today)) for code in codes]
        status["nintendo_apps"] = nintendo_apps.summary(app_due, app_reads, page_reads,
                                                        nintendo_app_client.request_count, versions, sale_report)
    if code_report is not None:
        status["nintendo_codes"] = nintendo_codes.summary(
            code_report[0], code_report[1], [master["games"][row["id"]].get(nintendo_codes.FIELD) for row in catalog["games"]],
            code_report[2], code_report[3])
    status["popscore_fetch"] = popscore_report
    if name_client is not None:
        status["name_enrichment"] = enrich_documents(master, catalog, name_client)
    status["description_enrichment"] = enrich_descriptions(
        master, catalog, official_client=official_description_client,
        language_registry=language_registry, release_registry=release_registry, name_registry=name_registry)
    # Where the published NS/NS2 versions' languages come from, and how many have none.
    status["nintendo_languages"] = official_store.switch_language_summary(
        catalog["games"] + catalog.get("undated_games", []))
    # How many NS/NS2 versions count down to Nintendo Japan's 00:00, and how many as before.
    status["release_times"] = release_time_summary(catalog["games"])
    # When the versions really went on sale, against the day and time the site gives them.
    if launch_reads is not None:
        status["nintendo_launch_times"] = {**nintendo_launch.summary(catalog["games"], launch_reads),
                                           "disagreements": disagreements}
    # IGDB's release-date statuses: which of them the launch days leave out (launch_records).
    status["igdb_date_statuses"] = igdb_status_summary(
        master["games"], [row["id"] for row in catalog["games"] + catalog.get("undated_games", [])])
    # How many console versions have no shop page yet, and how many use a US one.
    status["store_pages"] = store_page_summary(catalog["games"] + catalog.get("undated_games", []), today)
    # The console pages looked for off the list: the games looked for, those
    # listed by their console pages' days, and the versions without a day.
    status["store_page_candidates"] = store_candidate_summary(
        master["games"], (previous or {}).get("games"), len(candidate_keys), candidate_checks, start,
        start + timedelta(days=365))
    # Optional enrichment must never turn old retained evidence into new data.
    for id_ in retained_ids:
        key = "igdb:" + str(id_)
        if master["games"][key] != previous["games"][key]:
            raise CollectionError("retained_candidate_changed")
    return master, catalog, status


def watch_list(master, catalog, today, checked_at):
    """The versions the hourly looks of the next nights ask for (nintendo_watch.plan)."""
    rows = []
    for public in catalog["games"]:
        row = master["games"][public["id"]]
        shared = {code: product["nsuid"] for code, product in official_store.nintendo_products(row.get(official_store.FIELD))}
        for release in public["releases"] + (public.get("earlier_releases") or []):
            code = release["platform"]
            if code in nintendo_watch.PLATFORMS and code not in public["platform_on_sale"]:
                japanese = (nintendo_japan.current(row.get(nintendo_japan.FIELD), code, checked_at)[0] or {}).get("nsuid")
                rows.append((public["id"], code, date.fromisoformat(release["date"]), shared.get(code), japanese))
    return nintendo_watch.plan(rows, today, checked_at)


def write_json_atomic(path: Path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(text)
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--existing", default="input/nintendo_master.json")
    parser.add_argument("--chinese-names", default="data/chinese_names.json")
    parser.add_argument("--taiwan-releases", default="data/nintendo_release_dates.json")
    parser.add_argument("--nintendo-languages", default="data/nintendo_languages.json")
    parser.add_argument("--playstation-releases", default="data/playstation_release_dates.json")
    parser.add_argument("--playstation-languages", default="data/playstation_languages.json")
    parser.add_argument("--watch-list", help="the hourly looks' list: the last one is read, the next one written (nintendo_watch)")
    parser.add_argument("--watch-seen", help="what the hourly looks saw")
    parser.add_argument("--today", type=date.fromisoformat, default=None)
    args = parser.parse_args(argv)
    out = Path(args.output_dir)
    try:
        previous = load_existing(args.existing)
        name_registry = load_registry(args.chinese_names)
        release_registry = load_release_registry(args.taiwan_releases, args.playstation_releases)
        language_registry = load_language_registry(args.nintendo_languages, args.playstation_languages)
        client = IGDBClient(os.environ.get("TWITCH_CLIENT_ID", ""), os.environ.get("TWITCH_CLIENT_SECRET", ""))
        start = args.today or datetime.now(ZoneInfo("Asia/Taipei")).date()
        now = datetime.now(timezone.utc)
        watched = nintendo_watch.valid_seen(nintendo_watch.read(args.watch_seen), now) if args.watch_seen else None
        # One page cache: a product page read for its languages is not requested again for its description.
        pages = {}
        official_descriptions = OfficialDescriptionClient(cache=pages)
        product_pages = OfficialDescriptionClient(max_requests=PRODUCT_PAGE_REQUESTS, cache=pages)
        japan_client = NintendoJapanClient()
        code_client = NintendoCodeClient()
        app_client = NintendoAppClient()
        try:
            master, catalog, status = collect(client, start=start, previous=previous,
                                             name_registry=name_registry, name_client=SteamNameClient(),
                                             release_registry=release_registry, language_registry=language_registry,
                                             playstation_client=PlayStationStoreClient(),
                                             official_description_client=official_descriptions,
                                             nintendo_taiwan_client=NintendoTaiwanClient(),
                                             nintendo_schedule_client=NintendoScheduleClient(),
                                             nintendo_price_client=NintendoPriceClient(),
                                             nintendo_page_client=product_pages,
                                             nintendo_japan_client=japan_client,
                                             nintendo_search_client=NintendoTaiwanSearchClient(),
                                             nintendo_code_client=code_client,
                                             nintendo_japan_price_client=NintendoPriceClient(country="JP"),
                                             nintendo_taiwan_price_client=NintendoPriceClient(country="TW"),
                                             nintendo_launch_clients={country: NintendoPriceClient(country=country)
                                                                      for country in nintendo_launch.ASKED},
                                             exchange_rate_client=ExchangeRateClient(),
                                             nintendo_app_client=app_client,
                                             nintendo_watched=watched,
                                             requested_ids=tuple(popularity.REQUESTED_GAMES))
        finally:
            official_descriptions.close()
            product_pages.close()
            japan_client.close()
            code_client.close()
            app_client.close()
        if watched is not None and args.watch_list:
            status["nintendo_watch"] = nintendo_watch.report(
                nintendo_watch.valid_list(nintendo_watch.read(args.watch_list)), watched, start)
            nintendo_watch.write(args.watch_list, watch_list(master, catalog, start, status["generated_at"]))
        # All public/ledger gates passed; any retained lookup gap remains explicit.
        write_json_atomic(out / "nintendo_master.json", master)
        write_json_atomic(out / "nintendo_upcoming.json", catalog)
        write_json_atomic(out / "nintendo_refresh_status.json", status)
        print(json.dumps({key: status[key] for key in ("status", "generated_at", "candidate_count", "public_count", "popularity_counts")}, ensure_ascii=False))
        return 0
    except Exception as exc:
        failure = {"schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                   "complete": False, "status": "failed", "reason": exc.reason if isinstance(exc, CollectionError) else "collection_error"}
        if isinstance(exc, CollectionError) and exc.http_status is not None:
            failure["http_status"] = exc.http_status
        if isinstance(exc, GameLookupError):
            failure["game_lookup"] = exc.lookup_details
        try:
            write_json_atomic(out / "nintendo_refresh_status.json", failure)
        except OSError:
            pass
        print(json.dumps(failure, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
