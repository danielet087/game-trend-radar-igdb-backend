"""Editions with extras only share their game's row (the owner, 2026-12-31)."""
import pytest

from nintendo_backend.catalog import build_documents
from tests.test_catalog import CHECKED, START, game, release

NAME = "Metroid Ravenous"


def public(*rows):
    master, catalog, status = build_documents(list(rows), start=START, checked_at=CHECKED)
    assert status["public_count"] == len(catalog["games"])
    assert len(master["games"]) == len(rows)
    return {row["igdb_id"]: row.get("bonus_editions") for row in catalog["games"]}


@pytest.mark.parametrize("title", ["Metroid Ravenous: Special Edition", "Metroid Ravenous - Collector's Edition",
                                   "Metroid Ravenous Collector’s Edition", "Metroid Ravenous (Limited Edition)"])
def test_a_boxed_edition_joins_its_game(title):
    assert public(game(id=1, name=NAME), game(id=2, name=title)) == {1: [{"igdb_id": 2, "name_en": title}]}


@pytest.mark.parametrize("changes", [
    {"name": "Metroid Ravenous: Definitive Edition"},
    {"name": "Metroid Ravenous: Deluxe Edition"},
    {"name": "Metroid Ravenous 2: Special Edition"},
    {"name": "Metroid Ravenous: Special Edition", "release_dates": [release("2027-05-01")]},
    {"name": "Metroid Ravenous: Special Edition", "platforms": [{"id": 508}, {"id": 167}],
     "release_dates": [release(), release(platform=167)]},
])
def test_what_may_be_another_game_stays(changes):
    assert public(game(id=1, name=NAME), game(id=2, **changes)) == {1: None, 2: None}


def test_an_edition_without_its_game_on_the_list_stays():
    assert public(game(id=1, name=NAME, hypes=0), game(id=2, name="Metroid Ravenous: Special Edition")) == {2: None}


def test_the_reviewed_edition_joins_whatever_its_day_and_the_game_keeps_its_own():
    rows = [game(id=405156, name="Thief: The Dark Project Remastered", release_dates=[release("2026-12-24")]),
            game(id=428721, name="Thief: The Dark Project Remastered - Digital Deluxe Edition",
                 release_dates=[release("2026-12-03")])]
    _, catalog, _ = build_documents(rows, start=START, checked_at=CHECKED)
    row, = catalog["games"]
    assert row["igdb_id"] == 405156 and [item["date"] for item in row["releases"]] == ["2026-12-24"]
    assert row["bonus_editions"][0]["igdb_id"] == 428721


def test_an_edition_taken_off_stays_off():
    rows = [game(id=1, name=NAME), game(id=427207, name="1000xResist: Deluxe Edition")]
    assert public(*rows) == {1: None}
