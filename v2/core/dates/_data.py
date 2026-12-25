"""Reading a photo's evidence and writing its score (C3's tables only).

What: loads every copy of a photo (ImportStaging rows with the same photo ID,
from any import) with its MetadataEvidence; works out each folder's date and
reliability; scores the photo; writes DateEvidence, the ImportStaging date
columns, C3's PhotoIssues kinds and FolderReliability.
Why: the import step and the rescore job score the same way from the same raw
evidence; nothing here re-reads a file.
Outcome: Loader.score(photo_id) -> Scored, and write_scored(conn, ...).

Tables written (BUILDERS.md): DateEvidence, FolderReliability, ImportStaging
date columns and step 'scored', PhotoIssues rows of the kinds in OWN_ISSUES,
UniquePhotos date_score/date_level/date_precision (rescore only).
"""
from __future__ import annotations

import copy
import json
import sqlite3
import threading
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError
from core.dates import _evidence as ev
from core.dates._score import Result, score
from core.dates._weights import RULES_VERSION
from core.dates.service import ScoreWeights
from core.db.connection import Database, utc_now
from core.shared import date_unknown, features

OWN_ISSUES = ("no_date", "partial_date", "dates_disagree", "before_1900", "midnight", "lone_date",
              "batch_stamped_time", "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier")
"""The PhotoIssues kinds C3 adds and clears; other kinds belong to other modules."""

DATE_TAGS = ("DateTimeOriginal", "CreateDate", "OffsetTimeOriginal", "SubSecTimeOriginal", "Make", "Model", "Software", "FileSource",
             "DateCreated", "TimeCreated", "GPSDateStamp", "GPSTimeStamp", "CreationDate", "MediaCreateDate",
             "TrackCreateDate", "ContentCreateDate", "PhotoTakenTimeTimestamp", "SiblingFile", *date_unknown.MARKER_TAGS)
"""The only tags the scorer reads."""

def _burst(shots: list[tuple[str, str, str]]) -> bool:
    """A burst keeps its time (owner's decision 24 Dec 2026, CC-098): every shot on one day, from one camera,
    each with its own sub-second time (SubSecTimeOriginal) - a camera firing many frames in one second, not a tool
    stamping one time on many files (a tool does not write a different sub-second on each)."""
    days = {d for d, _, _ in shots}
    cameras = {c for _, c, _ in shots}
    subs = [s for _, _, s in shots]
    return len(days) == 1 and len(cameras) == 1 and "" not in cameras and all(subs) and len(set(subs)) == len(subs)


SKIPPED_STATUSES = ("Unpaired", "Skipped", "Filtered")
STAMPED_MIN_FILES = 12
SCORED_STEPS = ("scored", "chosen", "merged", "filed")
FOLDER_EXPR = "replace(source_path, '\\', '/')"
"""A staged file's path with forward slashes: the expression idx_staging_folder indexes (schema 4)."""
FOLDER_CACHE_SIZE = 4096
_FOLDERS: dict[tuple[Any, ...], tuple[tuple[Any, ...], ev.FolderInfo]] = {}
"""Folders read before: (folder, stop_at, era, today, holidays) -> (stamp, info). See Loader.folder."""
_FOLDERS_LOCK = threading.Lock()


@dataclass
class Scored:
    photo_id: int
    result: Result
    own_scores: dict[int, int]          # staging_id -> the copy's own score
    from_copy: dict[int, bool]          # staging_id -> its suggested date came only from another copy
    folder: str                         # the representative copy's original folder
    group_keys: dict[int, str | None]


def _in(n: int) -> str:
    return ",".join("?" * n)


def _source_roots(text: str | None) -> list[str]:
    if not text:
        return []
    try:
        value = json.loads(text)
    except ValueError:
        value = text
    items = value if isinstance(value, list) else [value]
    return [unicodedata.normalize("NFC", str(x).replace("\\", "/")).rstrip("/") for x in items
            if isinstance(x, str)]


class Loader:
    """Reads evidence for a run (one step call, one job); caches folders across photos."""

    def __init__(self, db: Database, weights: ScoreWeights, today: date | None = None):
        self.db = db
        self.w = weights
        self.today = today or date.today()
        self.era = weights["digital_era_year"]
        self.holidays = self._holidays()
        self.folders: dict[str, ev.FolderInfo] = {}
        self._roots: dict[str, list[str]] = {}

    def _holidays(self) -> dict[str, dict[int, date]]:
        if not features.is_on(self.db, "holidays"):
            return {}
        out: dict[str, dict[int, date]] = defaultdict(dict)
        for r in self.db.query("SELECT h.name, d.year, d.start_datetime FROM Holidays h "
                               "JOIN HolidayDates d ON d.holiday_id = h.id WHERE h.enabled = 1"):
            try:
                out[r[0].strip().lower()][int(r[1])] = date.fromisoformat(r[2][:10])
            except ValueError:
                continue
        return dict(out)

    # -- copies ------------------------------------------------------------
    def copies(self, rows: list[sqlite3.Row]) -> list[ev.Copy]:
        ids = [r["id"] for r in rows]
        tags: dict[int, dict[tuple[str, str], str]] = defaultdict(dict)
        side: dict[int, list[tuple[str, str, str]]] = defaultdict(list)
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            for e in self.db.query(
                    f"SELECT staging_id, origin, tag_group, tag_name, value FROM MetadataEvidence "
                    f"WHERE staging_id IN ({_in(len(chunk))}) AND origin IN ('file', 'sidecar') "
                    f"AND tag_name IN ({_in(len(DATE_TAGS))}) AND value IS NOT NULL ORDER BY id",
                    [*chunk, *DATE_TAGS]):
                if e["origin"] == "file":
                    tags[e["staging_id"]].setdefault((e["tag_group"] or "", e["tag_name"]), e["value"])
                else:
                    side[e["staging_id"]].append((e["tag_group"] or "", e["tag_name"], e["value"]))
        first = self._first_imported(rows)
        return [ev.Copy(staging_id=r["id"], source_path=r["source_path"], filename=r["original_filename"],
                        media_kind=r["media_kind"], os_created=r["os_created"], os_modified=r["os_modified"],
                        tags=tags[r["id"]], sidecar_tags=side[r["id"]], first_imported=first.get(r["id"]))
                for r in rows]

    def _first_imported(self, rows: list[sqlite3.Row]) -> dict[int, date]:
        """Each copy's photo's first import day: the earliest import session of any copy of that photo (a copy
        without a photo yet: its own session). Missing while that first import is still running (today is used)."""
        out: dict[int, date] = {}
        pids = sorted({r["photo_id"] for r in rows if r["photo_id"] is not None})
        by_photo: dict[int, str] = {}
        for i in range(0, len(pids), 500):
            chunk = pids[i:i + 500]
            for q in self.db.query(
                    "SELECT s.photo_id, MIN(i.start_timestamp) FROM ImportStaging s JOIN ImportSession i "
                    f"ON i.session_id = s.session_id WHERE s.photo_id IN ({_in(len(chunk))}) GROUP BY s.photo_id", chunk):
                if q[1]:
                    by_photo[q[0]] = q[1]
        sessions = {r["session_id"] for r in rows if r["photo_id"] is None}
        by_session = {q[0]: q[1] for q in self.db.query(
            f"SELECT session_id, start_timestamp FROM ImportSession WHERE session_id IN ({_in(len(sessions))})",
            sorted(sessions))} if sessions else {}
        for r in rows:
            stamp = by_photo.get(r["photo_id"]) if r["photo_id"] is not None else by_session.get(r["session_id"])
            try:
                day = date.fromisoformat(str(stamp)[:10]) if stamp else None
            except ValueError:
                day = None
            if day is not None and day < self.today:      # a first import still running counts as today
                out[r["id"]] = day
        return out

    def photo_rows(self, photo_ids: list[int]) -> dict[int, list[sqlite3.Row]]:
        out: dict[int, list[sqlite3.Row]] = defaultdict(list)
        for i in range(0, len(photo_ids), 500):
            chunk = photo_ids[i:i + 500]
            for r in self.db.query(
                    f"SELECT * FROM ImportStaging WHERE photo_id IN ({_in(len(chunk))}) AND step != 'failed' "
                    f"AND status NOT IN ({_in(len(SKIPPED_STATUSES))}) ORDER BY id", [*chunk, *SKIPPED_STATUSES]):
                out[r["photo_id"]].append(r)
        return out

    # -- folders -----------------------------------------------------------
    def _stop_at(self, folder: str, session_id: str) -> int:
        if session_id not in self._roots:
            row = self.db.query_one("SELECT source_directories FROM ImportSession WHERE session_id = ?",
                                    (session_id,))
            self._roots[session_id] = _source_roots(row[0] if row else None)
        for root in self._roots[session_id]:
            if folder == root or folder.startswith(root + "/"):
                return len([p for p in root.split("/") if p])
        return 0

    def folder(self, folder: str, session_id: str) -> ev.FolderInfo:
        """A folder's date, reliability, shared file dates and stamped times, from every file read in it.

        Kept between runs (_FOLDERS) while the folder's files and the evidence read are unchanged, so an
        import's step calls over a big folder read it once, not once per call."""
        if folder in self.folders:
            return self.folders[folder]
        stop_at = self._stop_at(folder, session_id)
        key = (folder, stop_at, self.era, self.today, repr(sorted(self.holidays.items())))
        stamp = self._stamp(folder)
        with _FOLDERS_LOCK:
            kept = _FOLDERS.get(key)
        if kept is not None and kept[0] == stamp:
            info = copy.deepcopy(kept[1])
        else:
            info = self._read_folder(folder, stop_at)
            with _FOLDERS_LOCK:
                if len(_FOLDERS) >= FOLDER_CACHE_SIZE:
                    _FOLDERS.clear()
                _FOLDERS[key] = (stamp, copy.deepcopy(info))
        self.folders[folder] = info
        return info

    def _folder_rows(self, folder: str, columns: str) -> list[sqlite3.Row]:
        """ImportStaging rows in the folder or below it, by the folder index (idx_staging_folder)."""
        return self.db.query(
            f"SELECT {columns} FROM ImportStaging WHERE {FOLDER_EXPR} >= ? AND {FOLDER_EXPR} < ? "
            f"AND status NOT IN ({_in(len(SKIPPED_STATUSES))})", [folder + "/", folder + "0", *SKIPPED_STATUSES])

    def _stamp(self, folder: str) -> tuple[Any, ...]:
        """What a folder's reading depends on: its files (how many, the newest, their photos and steps) and the
        newest evidence read anywhere (a file read again adds new rows)."""
        row = self._folder_rows(folder, "COUNT(*), MAX(id), TOTAL(photo_id), TOTAL(length(status))")[0]
        newest = self.db.query_one("SELECT MAX(id) FROM MetadataEvidence")[0]
        return (*tuple(row), newest)

    def _read_folder(self, folder: str, stop_at: int) -> ev.FolderInfo:
        fd = ev.folder_date(folder, self.today, self.holidays, stop_at)
        rows = [r for r in self._folder_rows(folder, "*") if ev.normalise_folder(r["source_path"]) == folder]
        info = ev.FolderInfo(folder=folder, date=fd, files=len(rows), import_day=self.today)
        copies = self.copies(rows)
        days: Counter[str] = Counter()
        times: dict[str, set[str]] = defaultdict(set)
        shots: dict[str, list[tuple[str, str, str]]] = defaultdict(list)   # time -> (day, camera, sub-second)
        for cp in copies:
            for c in ev.os_dates(cp, info, False):
                days[c.value] += 1
            p = ev.parse(ev.tag(cp.tags, ev.EXIF_GROUPS, "DateTimeOriginal"))
            if p and p.precision == "time" and (p.dt.hour, p.dt.minute, p.dt.second) != (0, 0, 0):
                times[p.dt.strftime("%H:%M:%S")].add(p.dt.strftime("%Y-%m-%d") + str(cp.staging_id))
                camera = " ".join(str(ev.tag(cp.tags, ev.EXIF_GROUPS, t) or "") for t in ("Make", "Model")).strip()
                shots[p.dt.strftime("%H:%M:%S")].append((p.dt.strftime("%Y-%m-%d"), camera,
                                                         str(ev.tag(cp.tags, ev.EXIF_GROUPS, "SubSecTimeOriginal") or "")))
        info.os_copy_days = {d for d, n in days.items() if n >= 2 and n * 2 >= len(rows)}
        # Spec 3: the same clock time on many files (12 or more in one folder, the operator's rule of 19 Dec)
        # means a tool set it, on one day or on many (CC-094: no longer only across 2 or more days).
        info.stamped_times = {t for t, s in times.items() if len(s) >= STAMPED_MIN_FILES and not _burst(shots[t])}
        seen: set[Any] = set()
        for r, cp in zip(rows, copies):
            key = r["photo_id"] or f"s{r['id']}"
            own = ev.strong_own_date(ev.extract(cp, ev.FolderInfo(folder, None, stamped_times=info.stamped_times),
                                                self.era, self.today))
            if own is None or key in seen:
                continue
            seen.add(key)
            info.dated += 1
            if fd and own.start < fd.end and fd.start < own.end:
                info.matching += 1
        return info

    # -- scoring -----------------------------------------------------------
    def _given(self, photo_id: int, rows: list[sqlite3.Row]) -> ev.Cand | None:
        """The date a person gave while the photo waits for approval (CC-088): scoring it again (new weights, another
        copy found by a later import) never loses it."""
        if not any(r["status"] == "Queued" and r["is_kept"] for r in rows):
            return None
        g = date_unknown.given(self.db.connection(), photo_id)
        return None if g is None else ev.given_date(*g)

    def score(self, photo_id: int, rows: list[sqlite3.Row]) -> Scored:
        """Score one photo from all its copies (Spec 3: the same value in several copies counts once)."""
        if not rows:
            raise ServiceError(ErrorCode.NOT_FOUND, f"photo {photo_id} has no stored evidence to score",
                               {"kind": "photo", "id": photo_id})
        copies = self.copies(rows)
        infos = {cp.staging_id: self.folder(ev.normalise_folder(cp.source_path), r["session_id"])
                 for cp, r in zip(copies, rows)}

        def ratio(sid: int) -> tuple[int, int]:
            return infos[sid].matching, infos[sid].dated

        own: dict[int, list[ev.Cand]] = {}
        own_scores: dict[int, int] = {}
        for cp in copies:
            own[cp.staging_id] = ev.extract(cp, infos[cp.staging_id], self.era, self.today)
            own_scores[cp.staging_id] = score(ev.extract(cp, infos[cp.staging_id], self.era, self.today),
                                              self.w, ratio(cp.staging_id)).score
        rep = max(copies, key=lambda cp: (own_scores[cp.staging_id], -cp.staging_id)).staging_id
        rep_ids = {c.ident for c in own[rep]}
        pool: dict[tuple[str, str, str, str], ev.Cand] = {}
        given = self._given(photo_id, rows)
        if given is not None:                            # first: it stands whatever the files say
            pool[given.ident] = given
        for sid in [rep] + [cp.staging_id for cp in copies if cp.staging_id != rep]:
            for c in own[sid]:
                if c.ident not in pool:
                    c.from_copy = c.ident not in rep_ids
                    pool[c.ident] = c
        result = score(list(pool.values()), self.w, ratio(rep))
        base = result.base
        from_copy = {sid: base is not None and base.staging_id is not None and base.ident not in {c.ident for c in cands}
                     for sid, cands in own.items()}
        return Scored(photo_id, result, own_scores, from_copy, infos[rep].folder,
                      {r["id"]: r["group_key"] for r in rows})


# -- writing -------------------------------------------------------------------


def write_scored(conn: sqlite3.Connection, s: Scored, advance: set[int] | None = None) -> tuple[set[str], set[str]]:
    """Replace the photo's DateEvidence and C3 issues, and set every copy's date columns.

    advance: staging IDs whose step moves to 'scored'. Returns (old issues, new issues).
    """
    r = s.result
    conn.execute("DELETE FROM DateEvidence WHERE photo_id = ?", (s.photo_id,))
    rows = sorted(r.rows, key=lambda c: (c is not r.base, {"candidate": 0, "limit": 1, "ignored": 2}[c.role]))
    for c in rows:
        conn.execute(
            "INSERT INTO DateEvidence (photo_id, group_key, staging_id, source_path, family, source_label, writer, "
            "date_value, precision, role, from_copy, standalone_value, points, is_conflict, note, rules_version) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (s.photo_id, s.group_keys.get(c.staging_id or -1), c.staging_id, c.source_path, c.family, c.label,
             c.writer, c.value, c.precision, c.role, int(c.from_copy), c.standalone,
             None if c.points is None else round(c.points, 2), int(c.is_conflict), c.note, RULES_VERSION))
    sug = r.suggested
    for sid, own in s.own_scores.items():
        conn.execute(
            "UPDATE ImportStaging SET own_date_score = ?, suggested_date = ?, date_precision = ?, date_is_limit = ?, "
            "date_from_copy = ?, date_score = ?, date_level = ?, conflicts = ?"
            + (", step = 'scored'" if advance and sid in advance else "") + " WHERE id = ?",
            (own, sug["value"] if sug else None, r.precision, int(bool(sug and sug.get("is_limit"))),
             int(s.from_copy.get(sid, False)), r.score, r.level, r.conflicts, sid))
    old = {row[0] for row in conn.execute(
        f"SELECT issue FROM PhotoIssues WHERE photo_id = ? AND issue IN ({_in(len(OWN_ISSUES))})",
        (s.photo_id, *OWN_ISSUES))}
    new = set(r.issues)
    for kind in old - new:
        conn.execute("DELETE FROM PhotoIssues WHERE photo_id = ? AND issue = ?", (s.photo_id, kind))
    now = utc_now()
    for kind in new:
        conn.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) VALUES (?,?,?,?) "
                     "ON CONFLICT (photo_id, issue) DO UPDATE SET detail = excluded.detail",
                     (s.photo_id, kind, r.issues[kind][:500], now))
    return old, new


def write_folders(conn: sqlite3.Connection, infos: list[ev.FolderInfo]) -> None:
    """FolderReliability: one row per dated folder, recalculated in place."""
    now = utc_now()
    for f in infos:
        if f.date is None:
            continue
        conn.execute(
            "INSERT INTO FolderReliability (folder_path, matching_refs, dated_refs, reliability, rules_version, "
            "computed_timestamp) VALUES (?,?,?,?,?,?) ON CONFLICT (folder_path) DO UPDATE SET "
            "matching_refs = excluded.matching_refs, dated_refs = excluded.dated_refs, "
            "reliability = excluded.reliability, rules_version = excluded.rules_version, "
            "computed_timestamp = excluded.computed_timestamp",
            (f.folder, f.matching, f.dated, round(f.reliability, 4), RULES_VERSION, now))
