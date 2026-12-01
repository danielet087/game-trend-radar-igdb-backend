"""Load the complete candidate ledger from the database."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from nintendo_backend.persistence import decode_master


def load(output: Path, *, storage=None):
    from scripts.state_store import digest, read_ledger
    if storage is None:
        from radar_core.storage import primary as storage
    # The database must contain the ledger: the frontend copy while it exists,
    # then the database-only source. Missing data is never a first run that
    # would start an empty ledger.
    stage, raw = read_ledger(storage)
    print(f"NINTENDO_STATE load stage={stage} bytes={len(raw)} sha256={digest(raw)}")
    decode_master(json.loads(raw.decode("utf-8")))
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_bytes(raw)
    temporary.replace(output)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("input/nintendo_master.json"))
    args = parser.parse_args(argv)
    try:
        load(args.output)
    except Exception:
        print("Candidate state could not be verified; no fallback or collection was performed.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
