import json
import subprocess

import pytest

from scripts.load_state import load
from scripts.primary_publication import publish_primary
from scripts.publish import FRONTEND, PublishError, _serialize
from scripts.guard import decide
from scripts.state_store import STATE_PATH, STATE_SOURCE
from test_publish import bundle, NOW, CHECKED

SOURCE = FRONTEND + "@main"


def test_database_failure_never_overwrites_previous_input(tmp_path):
    output = tmp_path / "master.json"
    output.write_text("old input")
    class Broken:
        def read_files(self, *args):
            raise RuntimeError("database unavailable")
    with pytest.raises(RuntimeError):
        load(output, storage=Broken())
    assert output.read_text() == "old input"


def test_load_preserves_complete_encoded_ledger(tmp_path):
    from nintendo_backend.persistence import encode_master
    raw = (json.dumps(encode_master(bundle()["nintendo_master.json"]), ensure_ascii=False) + "\n").encode()
    class Store:
        def read_files(self, repository, paths):
            return {}, {"data/nintendo_master.json": raw}
    output = tmp_path / "input/master.json"
    load(output, storage=Store())
    assert output.read_bytes() == raw


@pytest.fixture
def primary_db(monkeypatch):
    """The frontend source in a database with Git projection off, as in production."""
    from radar_core.storage import data_home, documents, primary, primary_store
    from radar_core.storage.sql import SqliteClient
    database = SqliteClient()
    documents.initialize(database)
    initial = {path: raw.encode() for path, raw in _serialize(bundle()).items()}
    initial["data/another-collector.json"] = b'{"authoritative":"database"}\n'
    initial[data_home.FLAG] = data_home.document(site="database", git_projection=False)
    primary_store.bootstrap_primary(database, SOURCE, initial, "a" * 40)
    # The backend bootstrap copies the frontend ledger into its database-only source.
    primary_store.bootstrap_primary(database, STATE_SOURCE, {STATE_PATH: initial[STATE_PATH]}, "b" * 40)
    monkeypatch.setattr(primary, "client", lambda: database)
    yield database, primary_store
    database.close()


def publish_now(value=None):
    return publish_primary(value or bundle(), now=NOW, slot=CHECKED, trigger_source="manual", run_id="1234")


def test_publication_commits_to_the_database_without_git(primary_db, monkeypatch):
    db, store = primary_db
    def no_git(*args, **kwargs):
        raise AssertionError("no Git")
    monkeypatch.setattr(subprocess, "run", no_git)
    monkeypatch.setattr(subprocess, "Popen", no_git)
    result = publish_now()
    head, files = store.read_files(db, SOURCE)
    status = json.loads(files["data/nintendo_refresh_status.json"])
    assert status["status"] == "persisted" and status["complete"] is True
    assert status["storage_backend"] == "turso" and "frontend_commit" not in status
    assert status["backend_mirror"] == result["backend_mirror"] == "not_required"
    assert status["authoritative_source"] == result["authoritative_source"] == SOURCE
    assert result["frontend_commit"] == head["manifest_digest"]
    assert result["publication_receipt"]["attempts"] == 1
    # Files other collectors own are left exactly as the database holds them.
    assert json.loads(files["data/another-collector.json"]) == {"authoritative": "database"}
    assert store.projection_pending(db, SOURCE) == []
    operations = db.execute("SELECT * FROM radar_operations WHERE source_id=?", (SOURCE,))
    assert len(operations) == 1
    assert set(json.loads(operations[0]["change_manifest_json"])) == {
        "data/nintendo_refresh_status.json"}
    assert decide(now=NOW, receipt=status)["should_collect"] is False


def test_cas_retry_preserves_another_collectors_newer_data(primary_db, monkeypatch):
    db, store = primary_db
    original = store.publish_patch
    raced = []
    def race(client, source, **options):
        if not raced:
            raced.append(True)
            original(client, source, base_generation=options["base_generation"],
                     changed={"data/another-collector.json": b'{"concurrent":true}\n'}, operation_id="other",
                     projection_required=False)
        return original(client, source, **options)
    monkeypatch.setattr(store, "publish_patch", race)
    result = publish_now()
    _, files = store.read_files(db, SOURCE)
    assert json.loads(files["data/another-collector.json"]) == {"concurrent": True}
    assert json.loads(files["data/nintendo_refresh_status.json"])["status"] == "persisted"
    assert result["publication_receipt"]["attempts"] == 2


def test_stale_collection_cannot_replace_newer_primary_state(primary_db):
    db, store = primary_db
    head, files = store.read_files(db, SOURCE)
    status = json.loads(files["data/nintendo_refresh_status.json"])
    status["generated_at"] = "2026-10-04T16:05:00Z"
    store.publish_patch(db, SOURCE, base_generation=head["generation"],
                        changed={"data/nintendo_refresh_status.json": json.dumps(status).encode()},
                        operation_id="newer", projection_required=False)
    with pytest.raises(PublishError, match="newer_database_collection"):
        publish_now()


@pytest.mark.parametrize("changes", [{"storage_backend": "git"}, {"state_persisted": False},
    {"run_id": ""}, {"committed_at": "2026-10-05T00:00:00Z"}, {"complete": False}])
def test_unverified_persisted_receipt_cannot_skip_collection(changes):
    state = {"schema_version": 1, "status": "persisted", "complete": True,
             "storage_backend": "turso", "state_persisted": True, "run_id": "1234",
             "generated_at": CHECKED, "committed_at": CHECKED, "target_slot": CHECKED, **changes}
    with pytest.raises(ValueError):
        decide(now=NOW, receipt=state)
