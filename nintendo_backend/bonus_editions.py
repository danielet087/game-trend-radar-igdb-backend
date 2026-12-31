"""Editions that are the listed game plus extras shown on that game's page.

The owner, 2026-12-31, on Metroid Ravenous: Special Edition (the game with an
amiibo and a steel case, a second card on the same day): 「把這種特別版合併原本的
遊戲頁」. IGDB calls such an edition a main game and links no parent, so its name
decides: the listed game's name with a boxed edition's words behind it, on the
same day for a platform both have. An edition named otherwise (Deluxe, Complete,
Definitive, …) may play differently, so it joins its game only once reviewed.
"""
from __future__ import annotations

import re

# Reviewed by hand: {edition: its game}. 428721 is Thief: The Dark Project
# Remastered - Digital Deluxe Edition, the same game with an art diary, the
# soundtrack and a novel preview (Epic Games Store, 2026-12-31).
REVIEWED = {428721: 405156}
# A boxed edition of an older game that is not on the list, so no page to join.
# 427207 is 1000xResist: Deluxe Edition; the owner had it taken off, 2026-12-31.
NOT_LISTED = {427207}
_BOXED = re.compile(r"(?:special|collector'?s|limited|day one|launch|steelbook) edition", re.I)


def _name(row):
    return " ".join(str(row.get("name_en") or "").replace("’", "'").split()).casefold()


def _days(row):
    return {(release["platform"], release["date"]) for release in row.get("releases") or []}


def _platforms(row):
    return {platform["code"] for platform in row.get("platforms") or []}


def find(public):
    """{edition's id: its game's id} among the public rows. The game keeps its own
    days, prices and languages; an edition with a platform the game lacks, or
    that fits two games, stays a game of its own."""
    rows = {row["igdb_id"]: row for row in public}
    named = {}
    for row in public:
        named.setdefault(_name(row), []).append(row)
    found = {}
    for id_, row in rows.items():
        base = rows.get(REVIEWED.get(id_))
        if base is None:
            match = re.fullmatch(r"(.+?)\s*[:\-–—(]*\s*(" + _BOXED.pattern + r")\)?", _name(row), re.I)
            games = named.get(match.group(1), []) if match else []
            base = games[0] if len(games) == 1 and _days(row) & _days(games[0]) else None
        if base is not None and base["igdb_id"] != id_ and _platforms(row) <= _platforms(base):
            found[id_] = base["igdb_id"]
    return found


def merge(public):
    """The public rows without those editions; each game names its own (bonus_editions)."""
    found = find(public)
    rows = {row["igdb_id"]: row for row in public}
    for id_, base in sorted(found.items()):
        rows[base].setdefault("bonus_editions", []).append({"igdb_id": id_, "name_en": rows[id_]["name_en"]})
    return [row for row in public if row["igdb_id"] not in found]
