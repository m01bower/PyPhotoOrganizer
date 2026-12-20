"""Pairing Live Photos (CC-075): which short clip is the motion of which still.

What: pair(conn) finds the pairs not recorded yet and writes LivePhotos rows; pair_library() runs it
on the engine's database (after each import, and once at engine start for a library imported before,
pair_at_start).
Why: Apple writes a Live Photo as a still (HEIC or JPG) and a short .MOV. Both carry one content
identifier (the still in its Apple maker notes, the clip in its QuickTime keys), read at import into
MetadataEvidence (tag ContentIdentifier). The library shows them as one item.
How, carefully (two different photos are never paired):
1. By identifier: the photos and videos that share one identifier. One still and one clip: a pair.
   Several stills or several clips: only those with the same name and folder as the other side, and
   only when that leaves one of each; otherwise nothing is paired (counted as ambiguous).
2. By name and time, only for a clip still without a still: a video at most 4 s long, with the same
   original folder and the same name (IMG_1234.HEIC and IMG_1234.MOV) as exactly one still taken
   within 2 s of it, neither carrying another identifier, and that still has no other such clip.
3. A clip with an identifier whose still is in no import is kept as "Live Photo motion, photo not
   found" (photo_id NULL), and is paired as soon as the still arrives.
Outcome: rows are only added (or an orphan given its still); nothing already paired changes. Safe to
run again; the original files are never read or changed.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from core.db import utc_now

_log = logging.getLogger(__name__)

MOTION_MOST_SECONDS = 4.0          # a Live Photo's motion is about 3 s
IDENTIFIED_MOST_SECONDS = 10.0     # with Apple's identifier, a longer clip is still not a film
TIME_APART_SECONDS = 2.0

_EVIDENCE = """
SELECT DISTINCT e.value AS ident, COALESCE(e.photo_id, s.photo_id) AS pid
FROM MetadataEvidence e LEFT JOIN ImportStaging s ON s.id = e.staging_id
WHERE e.tag_name = 'ContentIdentifier' AND e.origin = 'file' AND e.value IS NOT NULL AND e.value != ''
  AND COALESCE(e.photo_id, s.photo_id) IS NOT NULL
"""


@dataclass
class Outcome:
    identifier: int = 0
    name_and_time: int = 0
    not_found: int = 0                         # clips with an identifier and no still (yet)
    ambiguous: int = 0                         # identifiers or names that could mean more than one pair
    seconds: float = 0.0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"identifier": self.identifier, "name_and_time": self.name_and_time, "not_found": self.not_found,
                "ambiguous": self.ambiguous, "seconds": round(self.seconds, 3)}


@dataclass
class _Photo:
    pid: int
    kind: str
    taken: str | None
    duration: float | None
    folder: str | None = None
    stem: str | None = None


def _stem(name: str | None) -> str | None:
    if not name:
        return None
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return (base.rsplit(".", 1)[0] if "." in base else base).casefold() or None


def _moment(taken: str | None) -> datetime | None:
    if not taken or len(taken) < 19:
        return None
    try:
        return datetime.fromisoformat(taken[:19])
    except ValueError:
        return None


def _photos(conn: sqlite3.Connection, ids: set[int]) -> dict[int, _Photo]:
    out: dict[int, _Photo] = {}
    ids_list = sorted(ids)
    for start in range(0, len(ids_list), 500):
        chunk = ids_list[start:start + 500]
        marks = ", ".join("?" * len(chunk))
        for r in conn.execute(f"SELECT photo_id, media_kind, taken_local, duration_seconds FROM PhotoFields "
                              f"WHERE photo_id IN ({marks})", chunk):
            out[r[0]] = _Photo(r[0], r[1], r[2], r[3])
        for pid, folder in conn.execute(f"SELECT photo_id, folder_path FROM PhotoFolders WHERE is_original = 1 "
                                        f"AND photo_id IN ({marks})", chunk):
            if pid in out:
                out[pid].folder = folder
        names: dict[int, str] = {}
        for pid, name in conn.execute(f"SELECT photo_id, file_name FROM UniquePhotos WHERE photo_id IN ({marks}) "
                                      "ORDER BY rowid DESC", chunk):
            names[pid] = name                   # the first revision's name: the original file name
        for pid, name in conn.execute(f"SELECT photo_id, original_filename FROM ImportStaging WHERE photo_id IN ({marks}) "
                                      "ORDER BY is_kept, id DESC", chunk):
            names[pid] = name                   # the kept copy's own name wins
        for pid, name in names.items():
            if pid in out:
                out[pid].stem = _stem(name)
    return out


def _same_place(a: _Photo, b: _Photo) -> bool:
    return a.folder is not None and a.folder == b.folder and a.stem is not None and a.stem == b.stem


def _close_in_time(a: _Photo, b: _Photo) -> bool:
    ta, tb = _moment(a.taken), _moment(b.taken)
    return ta is not None and tb is not None and abs((ta - tb).total_seconds()) <= TIME_APART_SECONDS


def pair(conn: sqlite3.Connection) -> Outcome:
    """Find and record the Live Photo pairs not recorded yet (in one transaction of the caller's)."""
    began = time.monotonic()
    out = Outcome()
    rows = list(conn.execute("SELECT motion_id, photo_id FROM LivePhotos"))
    paired_clips = {r[0] for r in rows if r[1] is not None}
    orphan_clips = {r[0] for r in rows if r[1] is None}
    paired_stills = {r[1] for r in rows if r[1] is not None}
    taken = paired_clips | paired_stills

    by_ident: dict[str, set[int]] = defaultdict(set)
    idents_of: dict[int, set[str]] = defaultdict(set)
    for ident, pid in conn.execute(_EVIDENCE):
        by_ident[ident].add(pid)
        idents_of[pid].add(ident)
    short = {r[0] for r in conn.execute("SELECT photo_id FROM PhotoFields WHERE media_kind = 'video' "
                                        "AND duration_seconds IS NOT NULL AND duration_seconds <= ?",
                                        (MOTION_MOST_SECONDS,))}
    photos = _photos(conn, set(idents_of) | short)
    now = utc_now()
    new: list[tuple[int, int | None, str | None, str]] = []    # (clip, still, identifier, how)

    def record(clip: int, still: int | None, ident: str | None, how: str) -> None:
        new.append((clip, still, ident, how))
        taken.add(clip)
        if still is not None:
            taken.add(still)

    waiting_still: dict[int, str] = {}           # clips with an identifier and no still: (3) unless step 2 finds it

    # 1. by identifier
    for ident in sorted(by_ident):
        members = [photos[p] for p in sorted(by_ident[ident]) if p in photos]
        stills = [p for p in members if p.kind == "photo" and p.pid not in taken]
        clips = [p for p in members if p.kind == "video" and p.pid not in paired_clips and p.pid not in taken
                 and (p.duration is None or p.duration <= IDENTIFIED_MOST_SECONDS)]
        if not clips:
            continue
        if not stills:
            for c in clips:                     # its still may still be found by name and time (step 2)
                waiting_still.setdefault(c.pid, ident)
            continue
        if len(stills) > 1 or len(clips) > 1:
            pairs = [(s, c) for s in stills for c in clips if _same_place(s, c)]
            if len(pairs) != 1 or len(stills) > 1 and len(clips) > 1:
                out.ambiguous += 1
                continue
            stills, clips = [pairs[0][0]], [pairs[0][1]]
        record(clips[0].pid, stills[0].pid, ident, "identifier")
        out.identifier += 1

    # 2. by name, folder and time, for short clips still alone
    candidates: dict[int, list[int]] = {}
    lonely = [photos[c] for c in sorted(short) if c in photos and c not in taken and c not in paired_clips]
    for clip in lonely:
        if clip.folder is None or clip.stem is None or _moment(clip.taken) is None:
            continue
        found = []
        for pid, kind, taken_local in conn.execute(
                "SELECT f.photo_id, p.media_kind, p.taken_local FROM PhotoFolders f JOIN PhotoFields p "
                "ON p.photo_id = f.photo_id WHERE f.folder_path = ? AND f.is_original = 1 AND p.media_kind = 'photo'",
                (clip.folder,)):
            if pid in taken:
                continue
            still = photos.get(pid) or _photos(conn, {pid}).get(pid)
            if still is None:
                continue
            photos[pid] = still
            if not _same_place(still, clip) or not _close_in_time(still, clip):
                continue
            if idents_of.get(clip.pid) and idents_of.get(pid) and not (idents_of[clip.pid] & idents_of[pid]):
                continue                        # each carries Apple's identifier, and they differ
            found.append(pid)
        if len(found) > 1:
            out.ambiguous += 1
        elif found:
            candidates[clip.pid] = found
    wanted: dict[int, list[int]] = defaultdict(list)
    for clip_id, found in candidates.items():
        wanted[found[0]].append(clip_id)
    for still, clips_for in sorted(wanted.items()):
        if len(clips_for) != 1:
            out.ambiguous += 1
            continue
        clip_id = clips_for[0]
        ident = next(iter(sorted(idents_of.get(clip_id, set()) | idents_of.get(still, set()))), None)
        if clip_id in orphan_clips:
            conn.execute("UPDATE LivePhotos SET photo_id = ?, how = 'name_and_time', paired_timestamp = ? "
                         "WHERE motion_id = ? AND photo_id IS NULL", (still, now, clip_id))
            orphan_clips.discard(clip_id)
            taken.update((clip_id, still))
        else:
            record(clip_id, still, ident, "name_and_time")
        out.name_and_time += 1

    # 3. clips with Apple's identifier and no still: "Live Photo motion, photo not found"
    for clip_id, ident in waiting_still.items():
        if clip_id not in taken and clip_id not in orphan_clips:
            record(clip_id, None, ident, "identifier")

    for clip, still, ident, how in new:
        if clip in orphan_clips:
            conn.execute("UPDATE LivePhotos SET photo_id = ?, content_identifier = COALESCE(content_identifier, ?), "
                         "how = ?, paired_timestamp = ? WHERE motion_id = ? AND photo_id IS NULL",
                         (still, ident, how, now, clip))
        else:
            conn.execute("INSERT OR IGNORE INTO LivePhotos (motion_id, photo_id, content_identifier, how, "
                         "paired_timestamp) VALUES (?, ?, ?, ?, ?)", (clip, still, ident, how, now))
    out.not_found = conn.execute("SELECT COUNT(*) FROM LivePhotos WHERE photo_id IS NULL").fetchone()[0]
    out.seconds = time.monotonic() - began
    return out


_CANDIDATES = """
SELECT 1 FROM PhotoFields f WHERE f.media_kind = 'video'
  AND f.photo_id NOT IN (SELECT motion_id FROM LivePhotos WHERE photo_id IS NOT NULL)
  AND (f.duration_seconds <= ? OR f.duration_seconds IS NULL) LIMIT 1
"""


def pair_library() -> Outcome:
    """pair() on the engine's database, in one write; nothing is written (and no write waited for) when the
    library has no short video that is not paired yet."""
    from core.shared import runtime
    db = runtime.db()
    if db.query_one(_CANDIDATES, (IDENTIFIED_MOST_SECONDS,)) is None:
        return Outcome()
    return db.write(pair)


_HERE = ("(EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.photo_id = {id} AND u.relative_path IS NOT NULL AND NOT EXISTS "
         "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)) OR EXISTS (SELECT 1 FROM ImportStaging s "
         "WHERE s.photo_id = {id} AND s.is_kept = 1 AND s.status IN ('Staged', 'Queued', 'Approved'))) "
         "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = {id} AND COALESCE(d.is_restored, 0) = 0)")
"""SQL: the photo is in the library (filed, or waiting for approval) and not in the delete vault."""


def check_pairs(db: Any) -> list[dict[str, Any]]:
    """Check my library, Live Photos are paired (CC-084): read only. See images.run_check_live_photo_pairs."""
    still, clip = _HERE.format(id="l.photo_id"), _HERE.format(id="l.motion_id")

    def rows(shown: str, where: str) -> list[Any]:
        return db.query(f"SELECT l.{shown} AS pid, (SELECT s.original_filename FROM ImportStaging s WHERE s.photo_id = "
                        f"l.{shown} ORDER BY s.is_kept DESC, s.id LIMIT 1) AS name FROM LivePhotos l WHERE {where} "
                        "ORDER BY pid")
    out = []

    def found(kind: str, got: list[Any], one: str, many: str, detail: str, todo: str) -> None:
        if got:
            n = len(got)
            out.append({"finding_id": f"live_photos:{kind}", "kind": kind, "title": one if n == 1 else f"{n:,} {many}",
                        "detail": detail, "count": n, "photo_ids": [r["pid"] for r in got],
                        "examples": [r["name"] for r in got[:5] if r["name"]], "fix": None, "what_to_do": todo})
    found("live_motion_alone", rows("motion_id", f"l.photo_id IS NULL AND {clip}"),
          "1 Live Photo video has no photo", "Live Photo videos have no photo",
          "The phone made each of these short videos together with a photo, and that photo was never imported.",
          "Import the photo from the phone or the folder it is in: the two are joined by themselves. "
          "If the photo is gone, keep the video or delete it.")
    found("live_video_missing", rows("photo_id", f"l.photo_id IS NOT NULL AND {still} AND NOT ({clip})"),
          "1 Live Photo has lost its short video", "Live Photos have lost their short video",
          "The photo is in the library; its short video is in the delete vault or gone.",
          "Look in the delete vault and bring the video back, or import it again.")
    found("live_photo_missing", rows("motion_id", f"l.photo_id IS NOT NULL AND {clip} AND NOT ({still})"),
          "1 Live Photo video has lost its photo", "Live Photo videos have lost their photo",
          "The short video is in the library; its photo is in the delete vault or gone.",
          "Look in the delete vault and bring the photo back, or import it again.")
    return out


def pair_at_start() -> None:
    """At engine start: pair what is not paired yet (a library imported before Live Photos were paired,
    once; afterwards nothing new is found and it takes milliseconds). Logged; never stops the engine."""
    try:
        got = pair_library()
        if got.identifier or got.name_and_time:
            _log.info("Live Photos paired: %s", got.as_dict())
    except Exception:  # noqa: BLE001 - start-up goes on; the next start or import pairs them
        _log.exception("could not pair Live Photos")
