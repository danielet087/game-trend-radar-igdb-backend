"""The ledger follows the frontend copy while it exists, then the database-only source."""
from copy import deepcopy
import json

import pytest

from nintendo_backend.persistence import decode_master
from scripts import state_store
from scripts.load_state import load
from scripts.publish import PublishError, _serialize
from scripts.state_store import STATE_PATH, STATE_SOURCE
from test_partial_publication import OLDER, partial_bundle, seed_prior
from test_primary_state import SOURCE, primary_db, publish_now  # noqa: F401  (fixture)
from test_publish import bundle


def files(db, store, source):
    return store.read_files(db, source)[1]


def retire(db, store):
    """What the backend retire step leaves behind: no frontend ledger."""
    head, _ = store.read_files(db, SOURCE)
    store.publish_patch(db, SOURCE, base_generation=head["generation"], changed={}, deleted=[STATE_PATH],
                        operation_id="retire-ledger", projection_required=False)


def seed_state(db, store, master):
    """Put a ledger with the given master into the database-only source, encoded as the publisher does."""
    value = bundle()
    value["nintendo_master.json"] = master
    raw = _serialize(value)[STATE_PATH].encode()
    head, _ = store.read_files(db, STATE_SOURCE)
    store.publish_patch(db, STATE_SOURCE, base_generation=head["generation"], changed={STATE_PATH: raw},
                        operation_id="seed-" + str(head["generation"]), projection_required=False)
    return raw


def older_master():
    master = deepcopy(bundle()["nintendo_master.json"])
    master["generated_at"] = OLDER
    return master


def test_frontend_stage_publishes_as_before_and_mirrors_the_same_bytes(primary_db):
    db, store = primary_db
    seed_state(db, store, older_master())  # the mirror lags until this run copies it
    result = publish_now()
    frontend = files(db, store, SOURCE)
    assert result["ledger_stage"] == "frontend" and result["ledger"]["status"] == "written"
    assert files(db, store, STATE_SOURCE) == {STATE_PATH: frontend[STATE_PATH]}
    assert store.projection_pending(db, STATE_SOURCE) == []


def test_a_failed_mirror_only_warns(primary_db, monkeypatch, capsys):
    db, store = primary_db
    def broken(*args, **kwargs):
        from radar_core.storage.sql import StorageError
        raise StorageError("LEASE_BUSY", "busy")
    monkeypatch.setattr(state_store, "write_ledger", broken)
    result = publish_now()
    assert result["status"] == "published" and result["ledger"] == {"status": "mirror_failed", "code": "LEASE_BUSY"}
    assert "::warning::IGDB ledger mirror" in capsys.readouterr().out


def test_database_stage_writes_the_ledger_first_and_keeps_it_out_of_the_frontend(primary_db, tmp_path):
    db, store = primary_db
    retire(db, store)
    seed_state(db, store, older_master())
    result = publish_now()
    frontend = files(db, store, SOURCE)
    state = files(db, store, STATE_SOURCE)
    expected = _serialize(bundle())[STATE_PATH].encode()
    assert result["ledger_stage"] == "database" and result["ledger"]["status"] == "written"
    assert STATE_PATH not in frontend and state == {STATE_PATH: expected}
    assert json.loads(frontend["data/nintendo_refresh_status.json"])["status"] == "persisted"
    # The next run resumes from the database-only copy.
    output = tmp_path / "input/master.json"
    load(output)
    assert output.read_bytes() == expected


def test_database_stage_never_replaces_a_newer_ledger(primary_db):
    db, store = primary_db
    retire(db, store)
    newer = deepcopy(bundle()["nintendo_master.json"])
    newer["generated_at"] = "2026-10-04T16:05:00Z"
    raw = seed_state(db, store, newer)
    before = files(db, store, SOURCE)
    with pytest.raises(PublishError, match="newer_database_ledger_exists"):
        publish_now()
    assert files(db, store, STATE_SOURCE) == {STATE_PATH: raw}
    assert files(db, store, SOURCE) == before


def test_database_stage_checks_retained_rows_against_the_database_ledger(primary_db):
    db, store = primary_db
    prior, current = partial_bundle()
    seed_prior(db, store, prior)
    retire(db, store)
    seed_state(db, store, prior["nintendo_master.json"])
    result = publish_now(current)
    assert result["status"] == "published_partial" and result["ledger_stage"] == "database"
    master = decode_master(json.loads(files(db, store, STATE_SOURCE)[STATE_PATH]))
    assert master["games"]["igdb:415392"] == prior["nintendo_master.json"]["games"]["igdb:415392"]


@pytest.mark.parametrize("change", ["forged_retained", "previously_public"])
def test_database_stage_rejects_changed_retained_rows_before_publishing(primary_db, change):
    db, store = primary_db
    prior, current = partial_bundle()
    if change == "forged_retained":
        current["nintendo_master.json"]["games"]["igdb:415392"]["cover_image"] = "https://images.igdb.com/new.jpg"
    else:
        prior["nintendo_upcoming.json"]["games"].append({"id": "igdb:415392"})
    seed_prior(db, store, prior)
    retire(db, store)
    state_raw = seed_state(db, store, prior["nintendo_master.json"])
    before = files(db, store, SOURCE)
    with pytest.raises(PublishError, match="retained_candidate_changed_in_database"):
        publish_now(current)
    # Rejected before the ledger was written.
    assert files(db, store, SOURCE) == before
    assert files(db, store, STATE_SOURCE) == {STATE_PATH: state_raw}


@pytest.mark.parametrize("read_stage", ["frontend", "database"])
def test_a_stage_change_during_the_run_stops_before_publishing(primary_db, monkeypatch, read_stage):
    db, store = primary_db
    if read_stage == "frontend":
        retire(db, store)  # retired after this run read its stage
    monkeypatch.setattr(state_store, "stage", lambda storage=None: read_stage)
    before = files(db, store, SOURCE)
    with pytest.raises(PublishError, match="ledger_stage_changed"):
        publish_now()
    assert files(db, store, SOURCE) == before


def test_load_reads_the_frontend_copy_then_the_database_copy_and_never_nothing(primary_db, tmp_path, monkeypatch):
    db, store = primary_db
    output = tmp_path / "master.json"
    frontend = files(db, store, SOURCE)[STATE_PATH]
    load(output)
    assert output.read_bytes() == frontend
    retire(db, store)
    newer = deepcopy(bundle()["nintendo_master.json"])
    newer["generated_at"] = "2026-10-04T16:05:00Z"
    raw = seed_state(db, store, newer)
    load(output)
    assert output.read_bytes() == raw
    head, _ = store.read_files(db, STATE_SOURCE)
    store.publish_patch(db, STATE_SOURCE, base_generation=head["generation"], changed={}, deleted=[STATE_PATH],
                        operation_id="lost-ledger", projection_required=False)
    with pytest.raises(KeyError):
        load(output)
    assert output.read_bytes() == raw


def test_write_ledger_retries_a_concurrent_write_and_rechecks(primary_db, monkeypatch):
    db, store = primary_db
    from radar_core.storage import primary
    seen, raced, original = [], [], primary.write_files
    def race(*args, **kwargs):
        if not raced:
            raced.append(True)
            head, _ = store.read_files(db, STATE_SOURCE)
            store.publish_patch(db, STATE_SOURCE, base_generation=head["generation"],
                                changed={STATE_PATH: b'{"concurrent": true}\n'}, operation_id="concurrent",
                                projection_required=False)
        return original(*args, **kwargs)
    monkeypatch.setattr(primary, "write_files", race)
    result = state_store.write_ledger(b'{"mine": true}\n', check=lambda prior: seen.append(prior))
    assert result["status"] == "written"
    assert seen[-1] == b'{"concurrent": true}\n' and len(seen) == 2
    assert files(db, store, STATE_SOURCE) == {STATE_PATH: b'{"mine": true}\n'}
