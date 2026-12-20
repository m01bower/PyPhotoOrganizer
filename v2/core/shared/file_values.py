"""What a person decided about a photo's details, and what the photo's own file held at import.

What: decision() says, per detail, whether a person (or a merge) changed it, changed it and undid that, or never
touched it; as_read() gives every tag the kept file held when it was imported; own_marks() the stars and label the
import settled on.
Why: an empty value in the library means two things: "a person took it off" or "the library never knew it". Only
the first may remove anything from a file, and only the second may be filled from the file (CC-089).
Outcome: plain reads of ChangeLog, MetadataEvidence and MetadataResolutions, used by the merge (the start-up
catch-up), the file writer and the ratings' Undo. Nothing here writes.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Literal

Decision = Literal["untouched", "undone", "decided"]
COLOURS = ("Red", "Yellow", "Green", "Blue", "Purple")


def decision(conn: sqlite3.Connection, pid: int, *fields: str, undoing: int = -1) -> Decision:
    """What the change history says about a photo's detail (any of these ChangeLog fields).

    decided: a change stands. undone: every change was undone, so the value is the photo's own again.
    untouched: nobody ever changed it. undoing: a change about to be undone, counted as undone."""
    marks = ",".join("?" * len(fields))
    rows = conn.execute(
        f"SELECT c.id = ? OR EXISTS (SELECT 1 FROM ChangeLog u WHERE u.undoes_change_id = c.id) FROM ChangeLog c "
        f"WHERE c.target_type = 'photo' AND c.target_id = ? AND c.field IN ({marks}) AND c.undoes_change_id IS NULL",
        (undoing, str(pid), *fields)).fetchall()
    if not rows:
        return "untouched"
    return "undone" if all(r[0] for r in rows) else "decided"


def history_purged(conn: sqlite3.Connection, pid: int) -> bool:
    """Purge audit history reached this photo's time in the library: an absent change may be a purged one, so
    "untouched" is not known."""
    cutoff = None
    for r in conn.execute("SELECT params FROM Jobs WHERE type = 'purge_audit' AND state = 'succeeded'"):
        day = json.loads(r[0] or "{}").get("cutoff")
        cutoff = max(cutoff, day) if cutoff and day else (day or cutoff)
    if cutoff is None:
        return False
    row = conn.execute("SELECT created_timestamp FROM PhotoIds WHERE photo_id = ?", (pid,)).fetchone()
    return row is not None and row[0] < cutoff


def as_read(conn: sqlite3.Connection, pid: int) -> dict[tuple[str, str], str]:
    """Every tag of the photo's kept file as it was read at import: (group, name) -> value. Its evidence is found
    by its import row (an import records it before the photo has a number). Empty when nothing was read."""
    out: dict[tuple[str, str], str] = {}
    for r in conn.execute("SELECT tag_group, tag_name, value FROM MetadataEvidence WHERE origin = 'file' AND value IS "
                          "NOT NULL AND staging_id = (SELECT MAX(s.id) FROM ImportStaging s WHERE s.photo_id = ? AND "
                          "s.is_kept = 1) ORDER BY id", (pid,)):
        out.setdefault((r[0] or "", r[1]), r[2])
    return out


def first(tags: dict[tuple[str, str], str], *names: str) -> str | None:
    """The first of these tag names that holds something, in any group."""
    for n in names:
        for (_, name), value in tags.items():
            if name == n and str(value).strip():
                return str(value).strip()
    return None


def label_of(raw: Any) -> str | None:
    """The colour label as the app names it; other programs' own words for one are not a colour."""
    word = str(raw or "").strip().capitalize()
    return word if word in COLOURS else None


def own_marks(conn: sqlite3.Connection, pid: int) -> dict[str, Any]:
    """The photo's own stars (0 none) and colour label: what its file, sidecars and copies held as the import
    settled them."""
    tags = as_read(conn, pid)
    rating, label = first(tags, "Rating"), first(tags, "Label")
    for r in conn.execute("SELECT field, value_taken FROM MetadataResolutions WHERE photo_id = ? "
                          "AND field IN ('rating', 'other:Label') ORDER BY id", (pid,)):
        value = json.loads(r[1]) if r[1] is not None else None
        if r[0] == "rating":
            rating = value
        else:
            label = value
    try:
        stars = min(max(int(float(rating or 0)), 0), 5)
    except ValueError:
        stars = 0
    return {"rating": stars, "colour_label": label_of(label)}
