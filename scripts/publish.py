"""Validate a collected IGDB console snapshot and publish it to the database.

The bundle is checked against the repository's curated registries before any
write. Publication commits the public files to the frontend source with a
compare-and-swap through radar-core's database workspace; nothing is cloned,
pushed or read from Git, so no repository token is needed.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

FRONTEND = "danielet087/game-trend-radar"
FILES = ("nintendo_master.json", "nintendo_upcoming.json", "nintendo_refresh_status.json")
CHINESE_NAME_REGISTRY = Path(__file__).resolve().parents[1] / "data" / "chinese_names.json"
TAIWAN_RELEASE_REGISTRY = Path(__file__).resolve().parents[1] / "data" / "nintendo_release_dates.json"
NINTENDO_LANGUAGE_REGISTRY = Path(__file__).resolve().parents[1] / "data" / "nintendo_languages.json"
PLAYSTATION_RELEASE_REGISTRY = Path(__file__).resolve().parents[1] / "data" / "playstation_release_dates.json"
PLAYSTATION_LANGUAGE_REGISTRY = Path(__file__).resolve().parents[1] / "data" / "playstation_languages.json"


class PublishError(Exception):
    def __init__(self, reason: str, status: int | None = None, detail: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.detail = detail


def _read_json(path: Path) -> dict:
    def reject_constant(_):
        raise ValueError("nonfinite_json")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)
    except (ValueError, OSError, UnicodeError):
        raise PublishError("invalid_output_file") from None
    if not isinstance(payload, dict):
        raise PublishError("invalid_output_file")
    return payload


def retained_unavailable_ids(bundle: dict[str, dict]) -> tuple[int, ...]:
    """Recognize only the bounded, non-public ledger retention exception."""
    master = bundle["nintendo_master.json"]
    status = bundle["nintendo_refresh_status.json"]
    if not isinstance(master, dict) or not isinstance(status, dict):
        raise PublishError("incomplete_collection")
    source = master.get("source")
    if not isinstance(source, dict):
        raise PublishError("incomplete_collection")
    if source.get("complete") is True:
        if status.get("complete") is not True or status.get("status") != "complete" or status.get("pending_count") != 0:
            raise PublishError("incomplete_collection")
        for payload in (source, status):
            if any(key in payload and payload[key] is not True for key in ("ledger_complete", "lookup_complete", "public_complete")):
                raise PublishError("inconsistent_lookup_completeness")
        if "unavailable_count" in status and (type(status["unavailable_count"]) is not int or status["unavailable_count"] != 0):
            raise PublishError("inconsistent_lookup_completeness")
        lookup = source.get("game_lookup", {})
        if isinstance(lookup, dict) and (lookup.get("unavailable_ids") or lookup.get("unavailable")):
            raise PublishError("inconsistent_lookup_completeness")
        return ()
    flags = {"ledger_complete": True, "lookup_complete": False, "public_complete": True}
    if (source.get("complete") is not False or status.get("complete") is not False
            or status.get("status") != "partial"
            or any(source.get(key) is not value or status.get(key) is not value for key, value in flags.items())):
        raise PublishError("incomplete_collection")
    lookup = source.get("game_lookup")
    ids = lookup.get("unavailable_ids") if isinstance(lookup, dict) else None
    details = lookup.get("unavailable") if isinstance(lookup, dict) else None
    if (not isinstance(ids, list) or not ids or any(type(value) is not int or value <= 0 for value in ids)
            or ids != sorted(set(ids)) or not isinstance(details, list) or len(details) != len(ids)
            or type(status.get("pending_count")) is not int or status["pending_count"] != len(ids)
            or type(status.get("unavailable_count")) is not int or status["unavailable_count"] != len(ids)):
        raise PublishError("invalid_retained_lookup_metadata")
    rows = master.get("games")
    if not isinstance(rows, dict):
        raise PublishError("invalid_retained_lookup_metadata")
    for key in ("initial_missing_count", "recovered_count", "recovery_requests", "max_recovery_requests"):
        if type(lookup.get(key)) is not int or lookup[key] < 0:
            raise PublishError("invalid_retained_lookup_metadata")
    if (lookup["initial_missing_count"] != lookup["recovered_count"] + len(ids)
            or not 2 <= lookup["recovery_requests"] <= lookup["max_recovery_requests"] <= 20):
        raise PublishError("invalid_retained_lookup_metadata")
    for id_, detail in zip(ids, details):
        row = rows.get("igdb:" + str(id_))
        if (not isinstance(detail, dict) or set(detail) != {"igdb_id", "reason", "last_checked_at", "request_attempts"}
                or type(detail.get("igdb_id")) is not int or detail["igdb_id"] != id_
                or detail.get("reason") != "missing_after_bounded_recovery"
                or type(detail.get("request_attempts")) is not int or detail["request_attempts"] != 3
                or not isinstance(row, dict) or detail.get("last_checked_at") != row.get("checked_at")):
            raise PublishError("invalid_retained_lookup_metadata")
    return tuple(ids)


def validate_bundle(bundle: dict[str, dict], *, now: datetime) -> None:
    from nintendo_backend.catalog import build_documents, validate_retained_candidate
    from nintendo_backend.chinese_names import NAME_FIELDS, load_registry, names
    from nintendo_backend.exclusivity import validate_enriched_game
    from nintendo_backend.igdb import CollectionError
    from nintendo_backend.languages import load_combined_registry as load_language_registry
    from nintendo_backend.taiwan_releases import load_combined_registry as load_release_registry
    from scripts.guard import parse_utc

    if set(bundle) != set(FILES):
        raise PublishError("incomplete_output_bundle")
    master, public, status = (bundle[name] for name in FILES)
    retained_ids = retained_unavailable_ids(bundle)
    retained_keys = {"igdb:" + str(id_) for id_ in retained_ids}
    for payload in (master, public, status):
        provenance = payload.get("source") if isinstance(payload, dict) else None
        if (not isinstance(provenance, dict) or payload.get("schema_version") != 1 or
            provenance.get("complete") is not (not bool(retained_ids)) or provenance.get("provider") != "IGDB" or
            type(provenance.get("hypes_threshold")) is not int or provenance["hypes_threshold"] != 30):
            raise PublishError("incomplete_collection")
    try:
        generated = parse_utc(master.get("generated_at"))
        start = date.fromisoformat(master["window"]["start"])
        if generated > now or start != now.astimezone(ZoneInfo("Asia/Taipei")).date() or generated.astimezone(ZoneInfo("Asia/Taipei")).date() != start:
            raise ValueError("stale_collection")
        rows = master["games"]
        if not isinstance(rows, dict) or any(not isinstance(row, dict) for row in rows.values()):
            raise ValueError("invalid_master")
        for id_ in retained_ids:
            validate_retained_candidate(rows["igdb:" + str(id_)], id_, master["generated_at"])
        if any(any(platform.get("id") == 167 for platform in row.get("raw", {}).get("platforms", [])
                   if isinstance(platform, dict)) or
               any(platform.get("code") == "PS5" for platform in row.get("platforms", [])
                   if isinstance(platform, dict)) for row in rows.values()):
            verified = master["source"].get("platform_ids_verified")
            if (not isinstance(verified, list) or len(verified) != 3
                    or any(type(value) is not int for value in verified)
                    or set(verified) != {130, 167, 508}):
                raise ValueError("unverified_ps5_platform_identity")
        # Curated official names are approved by repository data, never by a
        # publication bundle's own claim to have verified a source URL.
        name_registry = load_registry(CHINESE_NAME_REGISTRY)
        release_registry = load_release_registry(TAIWAN_RELEASE_REGISTRY, PLAYSTATION_RELEASE_REGISTRY)
        language_registry = load_language_registry(NINTENDO_LANGUAGE_REGISTRY, PLAYSTATION_LANGUAGE_REGISTRY)
        for key, row in rows.items():
            if key in retained_keys:
                continue
            evidence = row.get("name_evidence")
            if isinstance(evidence, dict) and evidence.get("provider") == "official_registry":
                approved = names(row["raw"], registry=name_registry)
                if (not isinstance(approved.get("name_evidence"), dict)
                        or approved["name_evidence"].get("provider") != "official_registry"
                        or any(row.get(field) != approved.get(field) for field in NAME_FIELDS)):
                    raise ValueError("unverified_official_name")
        rebuilt_master, rebuilt_public, rebuilt_status = build_documents(
            [row["raw"] for key, row in rows.items() if key not in retained_keys], start=start, checked_at=master["generated_at"],
            previous=master, source=master["source"], name_registry=name_registry,
            release_registry=release_registry, language_registry=language_registry,
            retained_unavailable_ids=retained_ids)
    except (ValueError, KeyError, TypeError, CollectionError):
        raise PublishError("qualification_gate_failed") from None
    if master["window"] != rebuilt_master["window"] or public.get("window") != rebuilt_master["window"]:
        raise PublishError("invalid_calendar_window")
    for key, entry in rows.items():
        if key in retained_keys:
            continue
        if not validate_enriched_game(rebuilt_master["games"][key], entry):
            raise PublishError("master_qualification_gate_failed")
    for payload in (public, status):
        if payload.get("generated_at") != master["generated_at"] or payload.get("source") != master["source"]:
            raise PublishError("inconsistent_collection_metadata")
    games = public.get("games")
    if not isinstance(games, list) or any(not isinstance(row, dict) for row in games):
        raise PublishError("invalid_public_catalog")
    ids = [row.get("id") for row in games]
    expected = {row["id"]: row for row in rebuilt_public["games"]}
    if len(set(ids)) != len(ids) or set(ids) != set(expected):
        raise PublishError("public_master_mismatch")
    for row in games:
        reference = expected[row["id"]]
        # Reuse the collector's complete eligibility rules and official evidence
        # verifier. Only the two evidence fields may differ from the raw rebuild.
        if not validate_enriched_game(reference, row):
            raise PublishError("qualification_gate_failed")
        if any(row.get(key) != rows[row["id"]].get(key) for key in ("exclusivity", "nintendo_url", "playstation_url", "platform_urls")):
            raise PublishError("inconsistent_exclusivity_evidence")
    for key in ("candidate_count", "public_count", "popularity_counts", "content_review_count", "content_excluded_count", "pending_count"):
        actual = status.get(key)
        numeric = isinstance(actual, dict) and all(type(value) is int and value >= 0 for value in actual.values()) if key == "popularity_counts" else type(actual) is int and actual >= 0
        if not numeric or actual != rebuilt_status.get(key):
            raise PublishError("public_count_mismatch")
    if "exclusivity_counts" in status:
        counts = {kind: sum(row["exclusivity"]["status"] == kind for row in games)
                  for kind in ("confirmed", "listed_only", "multi_platform", "unknown")}
        actual = status["exclusivity_counts"]
        if not isinstance(actual, dict) or any(type(value) is not int for value in actual.values()) or actual != counts:
            raise PublishError("exclusivity_count_mismatch")


def _serialize(bundle: dict[str, dict]) -> dict[str, str]:
    from nintendo_backend.persistence import encode_master
    from nintendo_backend.igdb import CollectionError
    try:
        # Preserve every raw record and history. Large ledgers use a checked,
        # deterministic compressed envelope; consumers decode before resuming.
        return {"data/" + name: json.dumps(
            encode_master(bundle[name]) if name == "nintendo_master.json" else bundle[name],
            ensure_ascii=False, allow_nan=False,
            **({"separators": (",", ":")} if name == "nintendo_master.json" else {"indent": 2})) + "\n"
                for name in FILES}
    except (ValueError, TypeError, CollectionError):
        raise PublishError("invalid_output_file") from None


def publish(bundle: dict[str, dict], *, now: datetime, slot: str, trigger_source: str, run_id: str,
            repository=None) -> dict:
    from scripts.guard import parse_utc, target_slot
    from scripts.primary_publication import publish_primary

    validate_bundle(bundle, now=now)
    normalized_slot = target_slot(now, slot, trigger_source)
    if parse_utc(normalized_slot) > parse_utc(bundle["nintendo_master.json"]["generated_at"]):
        raise PublishError("slot_after_collection")
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9]+", run_id):
        raise PublishError("invalid_run_id")
    return publish_primary(bundle, now=now, slot=normalized_slot, trigger_source=trigger_source,
                           run_id=run_id, repository=repository)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    parser.add_argument("--target-slot", default="")
    parser.add_argument("--trigger-source", choices=("manual", "cloudflare", "schedule"), default="manual")
    args = parser.parse_args(argv)
    try:
        bundle = {name: _read_json(args.output_dir / name) for name in FILES}
        now = datetime.now(timezone.utc)
        # A direct local manual publication defaults to collection start, never a future slot.
        slot = args.target_slot or bundle["nintendo_master.json"]["generated_at"]
        result = publish(bundle, now=now, slot=slot, trigger_source=args.trigger_source,
                         run_id=os.environ.get("GITHUB_RUN_ID", ""))
        (args.output_dir / "publication_summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False))
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write("### IGDB 主機月曆資料發布\n\n")
                handle.write(f"- 候選：{result['candidate_count']} 款\n- 月曆：{result['public_count']} 款\n")
                if result.get("collection_status") == "partial":
                    handle.write(f"- 查詢尚未完整：{result['unavailable_count']} 款舊候選保留原資料，後續排程重試\n")
                handle.write("- 續查狀態：Turso 主庫（已持久化）\n")
        return 0
    except PublishError as error:
        failure = {"status": "error", "reason": error.reason, "http_status": error.status}
        if error.detail:
            failure["detail"] = error.detail
        print(json.dumps(failure))
        return 1
    except Exception:
        # Exception text, URLs and credential material are never logged.
        print(json.dumps({"status": "error", "reason": "publication_failed"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
