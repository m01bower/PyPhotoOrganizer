"""Check my library (CC-079): one job that checks the library in up to five parts, and the Fix it actions.

What: the check_archive job (Check the archive, CC-004 item 25, is its first part) runs the parts
ticked, in this order, each resumable:
- files        Files are safe: every vault file is there and matches its fingerprint (_check.py).
- in_files     Your changes are in the files: changes waiting to be written; accepted dates and
               titles that were never sent to the files (before CC-068 an accepted suggestion that
               did not change the date queued no write); and, where the disk is connected, what
               each file holds against the library (date, tags, title).
- live_photos  Live Photos are paired: short videos whose photo was never imported, and Live Photos
               with one half in the delete vault or gone (images.run_check_live_photo_pairs, CC-084).
- complete     Nothing missing, nothing extra: every photo has its file; no file in a vault folder
               that the library does not know.
- counts       Counts agree: each count the sidebar shows against what opening it shows (the
               library lines, the review lists with review's own counts, every album and every
               folder of a folder-tree album).
A disk that is not connected (its folder is not there) or that this computer has no location for
is one finding, said once; nothing on it is reported missing.
Why: the operator asks one question, "is my library all right?", and gets a plain answer.
Outcome: read only. The result keeps the totals of Check the archive and adds `checks` (one line
per part) and `findings` (what was found, each with a Fix it where the app can mend it).
fix() runs a finding's Fix it: it writes through the owners' own calls (the file writer's queue
and write job, the albums' refresh), never directly.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import JobId
from core.dates import _check
from core.shared import automount, date_queue, exiftool, features, runtime, storage
from core.shared.jobs import ACTIVE_STATES, JobHandle

JOB_TYPE = _check.JOB_TYPE
CHECKS = ("files", "in_files", "live_photos", "complete", "counts")
NAMES = {"files": "Files are safe", "in_files": "Your changes are in the files",
         "live_photos": "Live Photos are paired", "complete": "Nothing missing, nothing extra",
         "counts": "Counts agree"}
KEEP_IDS = 50_000                     # photo IDs kept per finding (for Fix it and Show the photos)
EXAMPLES = 5
READ_BATCH = 50
VAULT_KINDS = ("archive", "video")
SKIP_FOLDERS = {"_Work", "_Import"}
JUNK = {"thumbs.db", "desktop.ini", ".ds_store", "icon\r"}
READ_ONLY_VIDEO = (".avi", ".mkv", ".webm", ".mts", ".m2ts", ".wmv", ".asf")


# -- starting ---------------------------------------------------------------------------------

def check_checks(checks: Any) -> list[str]:
    if checks is None:
        return list(CHECKS)
    if not isinstance(checks, list) or not checks or any(c not in CHECKS for c in checks):
        raise invalid("checks", f"choose some of {', '.join(CHECKS)}")
    return [c for c in CHECKS if c in checks]


def start(ctx: RequestContext, checks: Any = None) -> JobId:
    chosen = check_checks(checks)
    marks = ",".join("?" * len(ACTIVE_STATES))
    if runtime.db().query_one(f"SELECT 1 FROM Jobs WHERE type = ? AND state IN ({marks})", (JOB_TYPE, *ACTIVE_STATES)):
        raise ServiceError(ErrorCode.CONFLICT, "Check my library is already running")
    return runtime.jobs().submit(ctx, JOB_TYPE, {"checks": chosen})


# -- disks ------------------------------------------------------------------------------------

def disks(db: Any) -> dict[int, dict[str, Any]]:
    """Every storage root: ok (its folder is there), away (not connected) or unknown (no location here)."""
    out: dict[int, dict[str, Any]] = {}
    for r in db.query("SELECT id, kind, name FROM StorageRoots"):
        d: dict[str, Any] = {"name": r["name"], "kind": r["kind"], "path": None}
        try:
            d["path"] = storage.root_location(db, r["id"])
            d["state"] = "ok" if automount.ensure(d["path"]) else "away"   # a drive not open yet is opened (CC-102)
        except ServiceError:
            d["state"] = "unknown"
        except OSError:
            d["state"] = "away"
        out[int(r["id"])] = d
    return out


def _disk_findings(state: dict[str, Any], dk: dict[int, dict[str, Any]], check: str) -> list[str]:
    """Say once each disk holding photos that cannot be reached; returns their names."""
    db = runtime.db()
    names = []
    for rid, d in dk.items():
        if d["state"] == "ok":
            continue
        n = db.query_one("SELECT COUNT(DISTINCT u.photo_id) FROM UniquePhotos u WHERE u.root_id = ? AND NOT EXISTS "
                         "(SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash)", (rid,))[0]
        if not n:
            continue
        names.append(d["name"])
        if d["state"] == "away":
            _add(state, check, f"disk:{rid}", "disk_not_connected",
                 f"The disk with your {d['name']} folder isn't connected",
                 f"{n:,} photo{'' if n == 1 else 's'} on it could not be checked. Nothing on it is reported missing.",
                 n, [], [], None, "Plug in the disk that holds your " + d["name"] + " folder, then check again.")
        else:
            _add(state, check, f"disk:{rid}", "disk_unknown",
                 f"This computer doesn't know where your {d['name']} folder is",
                 f"{n:,} photo{'' if n == 1 else 's'} in it could not be checked.", n, [], [], None,
                 "Open Settings, Archive and disks, and show the app where the folder is. Then check again.")
    return names


# -- findings ---------------------------------------------------------------------------------

def _add(state: dict[str, Any], check: str, fid: str, kind: str, title: str, detail: str, count: int,
         ids: list[int], examples: list[str], fix: str | None, what_to_do: str | None) -> None:
    if any(f["finding_id"] == fid for f in state["findings"]):
        return
    state["findings"].append({"finding_id": fid, "check": check, "kind": kind, "title": title, "detail": detail,
                              "count": count, "photo_ids": ids[:KEEP_IDS], "examples": examples[:EXAMPLES],
                              "fix": fix, "what_to_do": what_to_do})


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


# -- part 1: files are safe ---------------------------------------------------------------------

def _files(job: JobHandle, state: dict[str, Any], dk: dict[int, Any]) -> bool:
    done = state.setdefault("files", _check.new_state())
    if not _check.files_part(job, done, dk, lambda: job.save_checkpoint(state)):
        return False
    away = _disk_findings(state, dk, "files")
    missing = [f for f in done["failed"] if f["code"] == str(ErrorCode.NOT_FOUND)]
    changed = [f for f in done["failed"] if f["code"] == str(ErrorCode.CONFLICT)]
    unread = [f for f in done["failed"] if f["code"] == str(ErrorCode.PRECONDITION_FAILED)]
    if missing:
        _missing_finding(state, "files", [f["id"] for f in missing], [f["reason"].rsplit(" is missing", 1)[0] for f in missing])
    if changed:
        _add(state, "files", "files:changed", "changed_files",
             f"{_plural(len(changed), 'file')} changed since it was filed" if len(changed) == 1 else
             f"{_plural(len(changed), 'file')} changed since they were filed",
             "Another program, or a disk fault, changed the file. The library still shows the photo as it was filed.",
             len(changed), [f["id"] for f in changed], [f["reason"].split(" is not the file", 1)[0] for f in changed],
             None, "If you did not change it yourself, copy the photo back from your backup to the same place.")
    if unread:
        _add(state, "files", "files:unreadable", "unreadable_files", f"{_plural(len(unread), 'file')} could not be read",
             "The disk answered with an error when the file was read.", len(unread), [f["id"] for f in unread],
             [f["reason"] for f in unread], None, "Check the disk for faults, then check again.")
    good = max(0, done["checked"] - done["unreachable"] - len(done["failed"]))
    if away and not good:
        _line(state, "files", "Not checked: " + _away_words(away), "found")
    else:
        _line(state, "files", f"{_plural(good, 'file')} checked and safe" + ("; " + _away_words(away) if away else ""))
    return True


def _missing_finding(state: dict[str, Any], check: str, ids: list[int], where: list[str]) -> None:
    _add(state, check, "missing_files", "missing_files",
         f"{_plural(len(ids), 'photo')} {'is' if len(ids) == 1 else 'are'} missing {'its' if len(ids) == 1 else 'their'} file",
         "The library knows the photo, but its file is not in the vault folder where it was filed.",
         len(ids), ids, where, None,
         "Find the file (perhaps it was moved by another program) and put it back where it was filed, "
         "or copy it back from your backup. Then check again.")


def _away_words(names: list[str]) -> str:
    folders = " and ".join(names) if len(names) < 3 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"the files in {folders} could not be reached (see below)"


def _line(state: dict[str, Any], check: str, summary: str, outcome: str | None = None) -> None:
    found = any(f["check"] == check for f in state["findings"])
    state["lines"][check] = {"check": check, "name": NAMES[check], "outcome": outcome or ("found" if found else "all_good"),
                             "summary": summary}


# -- part 2: your changes are in the files -----------------------------------------------------

def _settled_decided(db: Any) -> set[int]:
    """Photos whose date the operator decided and that wait no more (vault left out)."""
    return {r[0] for r in db.query(
        "SELECT s.photo_id FROM UnreliableDates s WHERE s.photo_id IS NOT NULL AND s.review_status != 'Pending' AND "
        + date_queue.newest("s") + " AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = s.photo_id "
        "AND COALESCE(d.is_restored, 0) = 0) UNION SELECT u.photo_id FROM UniquePhotos u WHERE u.date_source = 'operator' "
        "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = u.photo_id AND COALESCE(d.is_restored, 0) = 0)")}


def _last_written(db: Any, kind: str) -> dict[int, str]:
    out: dict[int, str] = {}
    for r in db.query("SELECT target_id, changed_timestamp, new_value FROM ChangeLog WHERE target_type = 'photo' "
                      "AND field = 'written_to_file' AND new_value LIKE ?", (f'%"{kind}"%',)):
        try:
            if kind not in json.loads(r["new_value"]).get("kinds", []):
                continue
            pid = int(r["target_id"])
        except (ValueError, TypeError, AttributeError):
            continue
        out[pid] = max(out.get(pid, ""), r["changed_timestamp"])
    return out


def _last_changed(db: Any, fields: tuple[str, ...]) -> dict[int, str]:
    marks = ",".join("?" * len(fields))
    out: dict[int, str] = {}
    for r in db.query(f"SELECT target_id, MAX(changed_timestamp) AS t FROM ChangeLog WHERE target_type = 'photo' "
                      f"AND field IN ({marks}) GROUP BY target_id", fields):
        try:
            out[int(r["target_id"])] = r["t"]
        except (TypeError, ValueError):
            continue
    return out


def _pending(db: Any, field: str) -> set[int]:
    return {r[0] for r in db.query("SELECT photo_id FROM PendingFileWrites WHERE field = ?", (field,))}


def _made_old(db: Any) -> list[Any]:
    """Photos whose newest date decision was the app's own at a start: 1900, given by a person, became Date unknown,
    Old photo (CC-082). The date stayed as it was, so there is nothing the file was not asked to hold."""
    import core.review.service as review
    from core.contracts.context import RequestContext
    return review.run_find_made_old(RequestContext.new("job"))


def dates_not_sent(db: Any) -> list[int]:
    """Accepted dates the file was never asked to hold: decided after the photo's last date write, not waiting."""
    decided = _last_changed(db, ("date_decision",))
    renamed = {p["photo_id"] for p in _made_old(db)}
    written, waiting = _last_written(db, "date"), _pending(db, "date")
    dated = {r[0] for r in db.query("SELECT photo_id FROM PhotoFields WHERE taken_local IS NOT NULL AND taken_local != ''")}
    out = []
    for pid in sorted(_settled_decided(db) & dated):
        when = decided.get(pid)
        if when is None or pid in waiting or written.get(pid, "") >= when:
            continue
        if pid in renamed:          # 1900 as before, now said to be "date unknown": the file holds that date already
            continue
        out.append(pid)
    return out


def titles_not_sent(db: Any) -> list[int]:
    """Titles and captions typed in the app the file was never asked to hold."""
    changed = _last_changed(db, ("title", "caption"))
    written, waiting = _last_written(db, "title_caption"), _pending(db, "title_caption")
    return sorted(pid for pid, when in changed.items() if pid not in waiting and written.get(pid, "") < when
                  and db.query_one("SELECT 1 FROM PhotoFields WHERE photo_id = ?", (pid,)) is not None
                  and db.query_one("SELECT 1 FROM DeletedFiles WHERE photo_id = ? AND COALESCE(is_restored, 0) = 0",
                                   (pid,)) is None)


_WAITING_WORDS = {"date": "dates", "tags": "tags", "albums": "album tags", "rating": "stars", "colour_label": "colour labels",
                  "title_caption": "titles", "gps": "places", "orientation": "turns", "edits": "edits",
                  "favourite": "favourites", "original_folder": "where each photo came from", "photo_id": "photo numbers"}


def _write_fix(db: Any) -> tuple[str | None, str | None]:
    if features.is_on(db, "write_into_files"):
        return "Write them into the files", None
    return None, "Turn on \"Write changes into files\" in Settings, Features. Then use Write changes to files."


def _in_files(job: JobHandle, state: dict[str, Any], dk: dict[int, Any]) -> bool:
    import core.filewriter.service as filewriter
    db, ctx = runtime.db(), job.ctx
    part = state.setdefault("in_files", {"db_done": False, "after": 0, "read": 0, "differ": {}})
    if not part["db_done"]:
        fix, what = _write_fix(db)
        waiting = filewriter.get_pending_writes_summary(ctx)
        if waiting["photos"]:
            kinds = [_WAITING_WORDS.get(k, k.replace("_", " ")) for k in waiting["by_kind"]]
            _add(state, "in_files", "in_files:waiting", "changes_waiting",
                 f"{_plural(waiting['photos'], 'photo')} {'has' if waiting['photos'] == 1 else 'have'} changes waiting "
                 "to be written into the files", "Waiting: " + ", ".join(dict.fromkeys(kinds)) + ".",
                 waiting["photos"], [], [], fix, what)
        not_sent = dates_not_sent(db)
        if not_sent:
            _add(state, "in_files", "in_files:dates", "dates_not_sent",
                 f"{_plural(len(not_sent), 'accepted date')} {'was' if len(not_sent) == 1 else 'were'} never written into the files",
                 "You accepted these dates, but the files were never asked to hold them, so other programs still show "
                 "the old dates.", len(not_sent), not_sent, [], fix, what)
        titles = titles_not_sent(db)
        if titles:
            _add(state, "in_files", "in_files:titles", "titles_not_sent",
                 f"{_plural(len(titles), 'title')} {'was' if len(titles) == 1 else 'were'} never written into the files",
                 "Other programs will not show these titles until they are written.", len(titles), titles, [], fix, what)
        part["db_done"] = True
        job.save_checkpoint(state)
    away = _disk_findings(state, dk, "in_files")
    if not exiftool.available():
        _line(state, "in_files", "Could not look inside the files: the ExifTool helper is not installed.")
        return True
    if not _read_files(job, state, part, dk):
        return False
    for kind, words in (("date", "date"), ("tags", "tags"), ("title", "title")):
        ids = part["differ"].get(kind, [])
        if ids:
            fix, what = _write_fix(db)
            _add(state, "in_files", f"in_files:file_{kind}", f"file_{kind}_differs",
                 f"{_plural(len(ids), 'file')} {'does' if len(ids) == 1 else 'do'} not hold the {words} the library has",
                 "Another program may have changed the file, or a write did not finish.", len(ids), ids, [],
                 fix and "Write the library's " + words + " into the files", what)
    ids = part["differ"].get("title_from_notes", [])
    if ids:
        one = len(ids) == 1
        _add(state, "in_files", "in_files:titles_from_notes", "titles_from_notes",
             f"{_plural(len(ids), 'title')} {'is' if one else 'are'} in the library but not in the photo "
             f"{'file' if one else 'files'}",
             "These titles were not typed in this app. At import they came from a notes file beside the photo (such as "
             ".xmp), or from another copy of it, and this app has not written them into the photo files. Nothing is "
             "wrong with the files.", len(ids), ids, [], None,
             "Nothing needs doing: the titles are kept in the library. Other programs may not show them.")
    looked = f"{_plural(part['read'], 'file')} looked inside"
    if away and not part["read"]:
        looked = "The library was checked, but not inside the files: " + _away_words(away)
    elif away:
        looked += "; " + _away_words(away)
    _line(state, "in_files", looked)
    return True


def _norm_date(text: Any) -> str:
    """'2019:06:14 10:00:00+02:00' -> '2019-06-14T10:00:00'."""
    s = str(text or "").strip()
    if len(s) < 4:
        return ""
    day, _, time = s.partition(" ")
    out = day.replace(":", "-")
    return out + ("T" + time[:8] if time[:8].count(":") == 2 else "")


def _words(paths: list[str]) -> set[str]:
    out = set()
    for p in paths:
        for i, level in enumerate(p.split("|")):
            if level and not (i == 0 and level == "Albums" and "|" in p):
                out.add(level)
    return out


def _as_list(v: Any) -> list[str]:
    if v is None:
        return []
    return [str(x) for x in v] if isinstance(v, list) else [str(v)]


def _read_files(job: JobHandle, state: dict[str, Any], part: dict[str, Any], dk: dict[int, Any]) -> bool:
    """Read the date, tags and title in each current file on a connected disk and compare them with the library."""
    db = runtime.db()
    settled = _settled_decided(db) | {r[0] for r in db.query(f"{date_queue.SETTLED_IDS}")}
    total = db.query_one("SELECT COUNT(DISTINCT photo_id) FROM UniquePhotos WHERE root_id IS NOT NULL")[0]
    while True:
        rows = db.query(_check.CURRENT, (part["after"], READ_BATCH))
        if not rows:
            return True
        wanted = []
        for r in rows:
            d = dk.get(r["root_id"])
            if d is None or d["state"] != "ok" or r["relative_path"].lower().endswith(READ_ONLY_VIDEO):
                continue
            wanted.append((r["photo_id"], d["path"] / r["relative_path"]))
        present = [(pid, p) for pid, p in wanted if p.is_file()]
        try:
            read = exiftool.read_tags([p for _, p in present])
        except ServiceError:
            read = []
        for (pid, _), tags in zip(present, read):
            if "Error" in tags:
                continue
            part["read"] += 1
            for kind in _differs(db, pid, tags, pid in settled):
                part["differ"].setdefault(kind, []).append(pid)
        part["after"] = rows[-1]["photo_id"]
        job.save_checkpoint(state)
        job.progress(part["read"], total, "Looking inside the files")
        if job.should_stop():
            return False


def _differs(db: Any, pid: int, tags: dict[str, Any], settled: bool) -> list[str]:
    out = []
    f = db.query_one("SELECT taken_local, title, media_kind FROM PhotoFields WHERE photo_id = ?", (pid,))
    if f is None:
        return out
    pending = {r[0] for r in db.query("SELECT field FROM PendingFileWrites WHERE photo_id = ?", (pid,))}
    if settled and f["taken_local"] and f["media_kind"] != "video" and "date" not in pending:
        found = [_norm_date(tags.get(k)) for k in ("EXIF:DateTimeOriginal", "XMP-exif:DateTimeOriginal",
                                                   "XMP-photoshop:DateCreated", "IPTC:DateCreated")]
        want = str(f["taken_local"])[:19]
        if not any(x and (x == want or (len(want) < 19 and x.startswith(want))) for x in found):
            out.append("date")
    rows = db.query("SELECT tag_path FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL "
                    "AND written_to_file = 1", (pid,))
    if rows:
        have = set(_as_list(tags.get("XMP-dc:Subject"))) | set(_as_list(tags.get("IPTC:Keywords")))
        # a file of another program may hold a nested tag only as "Places|Italy", with no flat word beside it
        have |= _words(_as_list(tags.get("XMP-lr:HierarchicalSubject")))
        if not _words([r[0] for r in rows]) <= have:
            out.append("tags")
    if f["title"] and "title_caption" not in pending:
        title = tags.get("XMP-dc:Title") or tags.get("IPTC:ObjectName")
        if str(title or "").strip() != str(f["title"]).strip():
            if _title_was_sent(db, pid):
                out.append("title")
            elif not any(str(v or "").strip() == str(f["title"]).strip() for k, v in tags.items()
                         if k.rpartition(":")[2] in TITLE_TAGS):
                out.append("title_from_notes")
    return out


TITLE_TAGS = ("Title", "ObjectName", "Headline", "XPTitle", "XPSubject")
"""The file's fields an import reads a title from (CC-073)."""


def _title_was_sent(db: Any, pid: int) -> bool:
    """The title was typed in the app, or written into the file before: only then the file should hold it. A title
    an import found in a notes file beside the photo, or in another copy, was never asked of the file."""
    return db.query_one("SELECT 1 FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? AND (field = 'title' "
                        "OR (field = 'written_to_file' AND new_value LIKE '%\"title_caption\"%'))",
                        (str(pid),)) is not None


# -- part 3: Live Photos are paired --------------------------------------------------------------

def _live(job: JobHandle, state: dict[str, Any], dk: dict[int, Any]) -> bool:
    import core.images.service as images
    for f in images.run_check_live_photo_pairs(job.ctx):
        _add(state, "live_photos", f["finding_id"], f["kind"], f["title"], f["detail"], f["count"], list(f["photo_ids"]),
             list(f["examples"]), f["fix"], f["what_to_do"])
    n = runtime.db().query_one("SELECT COUNT(*) FROM LivePhotos WHERE photo_id IS NOT NULL")[0]
    _line(state, "live_photos", f"{_plural(n, 'Live Photo')} checked" if n else "No Live Photos in your library")
    return True


# -- part 4: nothing missing, nothing extra -----------------------------------------------------

def _complete(job: JobHandle, state: dict[str, Any], dk: dict[int, Any]) -> bool:
    db = runtime.db()
    part = state.setdefault("complete", {"missing_done": False, "missing": [], "where": [], "extra": [], "roots_done": []})
    if not part["missing_done"]:
        if not any(f["finding_id"] == "missing_files" for f in state["findings"]) and "files" not in state["checks"]:
            after = 0
            while True:
                rows = db.query(_check.CURRENT, (after, 1000))
                if not rows:
                    break
                for r in rows:
                    d = dk.get(r["root_id"])
                    if d is not None and d["state"] == "ok" and not (d["path"] / r["relative_path"]).exists():
                        part["missing"].append(r["photo_id"])
                        part["where"].append(r["relative_path"])
                after = rows[-1]["photo_id"]
                if job.should_stop():
                    return False
        part["missing_done"] = True
        job.save_checkpoint(state)
    away = _disk_findings(state, dk, "complete")
    if part["missing"]:
        _missing_finding(state, "complete", part["missing"], part["where"])
    for rid, d in dk.items():
        if d["kind"] not in VAULT_KINDS or d["state"] != "ok" or rid in part["roots_done"]:
            continue
        known = {r[0] for r in db.query("SELECT relative_path FROM UniquePhotos WHERE root_id = ? AND relative_path IS NOT NULL",
                                        (rid,))}
        known_low = {k.lower() for k in known}
        seen = 0
        for folder, dirs, files in os.walk(d["path"]):
            rel_folder = Path(folder).relative_to(d["path"]).as_posix()
            dirs[:] = [x for x in dirs if not x.startswith(".") and not (rel_folder == "." and x in SKIP_FOLDERS)]
            for name in files:
                if name.startswith(".") or name.lower() in JUNK or name.endswith(".part"):
                    continue
                rel = name if rel_folder == "." else f"{rel_folder}/{name}"
                if rel in known or rel.lower() in known_low:
                    continue
                stem, ext = os.path.splitext(rel)
                if ext.lower() == ".xmp" and any(k.lower().startswith(stem.lower() + ".") for k in known_low
                                                 if k.lower().endswith(READ_ONLY_VIDEO)):
                    continue                          # the notes file the writer puts beside a read-only video
                part["extra"].append(f"{d['name']}/{rel}")
                seen += 1
            if job.should_stop():
                return False
        part["roots_done"].append(rid)
        job.save_checkpoint(state)
    if part["extra"]:
        n = len(part["extra"])
        _add(state, "complete", "complete:extra", "extra_files",
             f"{_plural(n, 'file')} in your vault folders {'is' if n == 1 else 'are'} not in the library",
             "They may be left from an import that was stopped, or put there by another program. The app never "
             "deletes them.", n, [], part["extra"], None,
             "Move these files out of the vault folder into a folder of their own, then import that folder. "
             "Copies the library already has are skipped.")
    if away:
        _line(state, "complete", "Not checked: " + _away_words(away), "found")
    else:
        _line(state, "complete", "Every photo has its file, and no file is unknown" if not any(
            f["check"] == "complete" for f in state["findings"]) else "Checked")
    return True


# -- part 5: counts agree -------------------------------------------------------------------------

def _shown(ctx: RequestContext, f: dict[str, Any]) -> int:
    import core.filters.service as filters
    return int(filters.list_photos(ctx, f, page_size=1)["total"])  # type: ignore[arg-type]


def _rule_filter(rule: dict[str, Any]) -> dict[str, Any]:
    import core.filters.service as filters
    return {"version": filters.FILTER_VERSION, "include_in_review": True,
            "root": {"type": "group", "negate": False, "items": [{"join": "and", "node": rule}]}}


def _counts(job: JobHandle, state: dict[str, Any], dk: dict[int, Any]) -> bool:
    import core.albums.service as albums
    import core.filters.service as filters
    import core.review.service as review
    ctx = job.ctx
    wrong: list[str] = []
    album_wrong = False
    compared = 0
    for tree in ("library", "needs_review"):
        for node in filters.list_tree_nodes(ctx, tree, None, page_size=500)["items"]:  # type: ignore[arg-type]
            try:
                opened = _shown(ctx, filters.get_node_filter(ctx, node["node_ref"]))  # type: ignore[arg-type]
            except ServiceError:
                continue
            compared += 1
            if opened != node["count"]:
                wrong.append(f"{node['label']}: the list says {node['count']:,}, opening it shows {opened:,}")
    queues = {"Level 2 dates": "quick_review", "Level 3 dates": "needs_review", "Level 4 dates": "problems",
              "Level 5 dates": "no_idea"}
    counts = review.get_review_counts(ctx)
    for node in filters.list_tree_nodes(ctx, "needs_review", None, page_size=500)["items"]:
        q = queues.get(node["label"])
        if q is not None:
            compared += 1
            if counts[q] != node["count"]:  # type: ignore[literal-required]
                wrong.append(f"{node['label']}: the sidebar says {node['count']:,}, the Needs review window "
                             f"{counts[q]:,}")  # type: ignore[literal-required]
    todo: list[int | None] = [None]
    while todo:
        parent = todo.pop()
        cursor = None
        while True:
            page = albums.list_albums(ctx, parent, True, cursor, 500)
            for a in page["items"]:
                if a["has_children"]:
                    todo.append(a["album_id"])
                compared += 1
                opened = _shown(ctx, _rule_filter({"type": "rule", "kind": "in_album", "album_ids": [a["album_id"]],
                                                   "include_sub_albums": True}))
                if opened != a["photo_count_with_sub_albums"]:
                    album_wrong = True
                    wrong.append(f"Album {' › '.join(a['path'])}: the list says {a['photo_count_with_sub_albums']:,}, "
                                 f"opening it shows {opened:,}")
                if a["membership"] == "filter" and "folder" in (a["group_by"] or []):
                    try:
                        folders = albums.list_album_folders(ctx, a["album_id"])
                    except ServiceError:
                        folders = []
                    for f in folders:
                        compared += 1
                        rule = {"type": "rule", "kind": "album_folder", "album_ids": [a["album_id"]],
                                "folder": f["folder"], "include_below": True}
                        opened = _shown(ctx, _rule_filter(rule))
                        if opened != f["total_count"]:
                            album_wrong = True
                            wrong.append(f"Folder {' › '.join([a['name'], *f['path']])}: the list says "
                                         f"{f['total_count']:,}, opening it shows {opened:,}")
                if job.should_stop():
                    return False
            cursor = page["next_cursor"]
            if not cursor:
                break
    if wrong:
        _add(state, "counts", "counts:wrong", "counts_disagree",
             f"{_plural(len(wrong), 'count')} {'does' if len(wrong) == 1 else 'do'} not match what opening it shows",
             "Your photos are not affected: only the number beside a line is wrong.", len(wrong), [], wrong,
             "Count again" if album_wrong else None,
             None if album_wrong else "Close the app and open it again, then check again. If a count is still "
             "wrong, please report it: it is a fault in the app.")
    _line(state, "counts", f"{_plural(compared, 'count')} compared")
    return True


PARTS = {"files": _files, "in_files": _in_files, "live_photos": _live, "complete": _complete, "counts": _counts}


# -- the job ------------------------------------------------------------------------------------

def _result(state: dict[str, Any]) -> dict[str, Any]:
    files = state.get("files") or {}
    lines = [state["lines"][c] for c in state["checks"] if c in state["lines"]]
    return {"changed": 0, "failed": list(files.get("failed", [])),
            **{k: files.get(k, 0) for k in _check.TOTALS},
            "checks": lines, "findings": state["findings"],
            "all_good": not state["findings"] and all(x["outcome"] != "found" for x in lines)}


def run(job: JobHandle) -> dict[str, Any]:
    checks = check_checks((job.params or {}).get("checks"))
    state: dict[str, Any] = job.checkpoint if job.checkpoint and "checks" in job.checkpoint else \
        {"checks": checks, "at": 0, "lines": {}, "findings": []}
    dk = disks(runtime.db())
    while state["at"] < len(state["checks"]):
        name = state["checks"][state["at"]]
        job.progress(state["at"], len(state["checks"]), f"Checking: {NAMES[name]}")
        if not PARTS[name](job, state, dk):
            job.save_checkpoint(state)
            return _result(state)
        state["at"] += 1
        job.save_checkpoint(state)
        if job.should_stop():
            return _result(state)
    job.progress(len(state["checks"]), len(state["checks"]), "Done")
    return _result(state)


# -- Fix it ---------------------------------------------------------------------------------------

def _finding(ctx: RequestContext, job_id: Any, finding_id: Any) -> dict[str, Any]:
    if not isinstance(finding_id, str) or not finding_id:
        raise invalid("finding_id", "a finding of the check is needed")
    job = runtime.jobs().get_job(ctx, job_id)
    if job["type"] != JOB_TYPE:
        raise invalid("job_id", "not a run of Check my library")
    for f in (job["result"] or {}).get("findings", []):
        if f.get("finding_id") == finding_id:
            return dict(f)
    raise ServiceError(ErrorCode.NOT_FOUND, "that finding is not in this check", {"finding_id": finding_id})


def _write(ctx: RequestContext, ids: list[int] | None, fields: list[str]) -> JobId | None:
    import core.filewriter.service as filewriter
    if ids:
        for i in range(0, len(ids), 10_000):
            filewriter.run_queue_writes(ctx, ids[i:i + 10_000], fields)
    try:
        return filewriter.start_write_to_files(ctx, {"kind": "pending"})
    except ServiceError as e:
        if e.code is ErrorCode.CONFLICT:                       # the write started by the queue is running
            return e.details.get("job_id") if isinstance(e.details, dict) else None
        raise


def fix(ctx: RequestContext, job_id: Any, finding_id: Any) -> dict[str, Any]:
    f = _finding(ctx, job_id, finding_id)
    db = runtime.db()
    kind = f["kind"]
    if f.get("fix") is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, f.get("what_to_do") or "The app cannot fix this itself.",
                           {"finding_id": finding_id})
    if kind in ("changes_waiting", "dates_not_sent", "titles_not_sent") or kind.startswith("file_"):
        features.require_feature(db, "write_into_files")
        ids: list[int] | None = None
        fields: list[str] = []
        if kind == "dates_not_sent":
            ids, fields = dates_not_sent(db), ["date"]          # worked out again: what is still not sent
        elif kind == "titles_not_sent":
            ids, fields = titles_not_sent(db), ["title"]
        elif kind.startswith("file_"):
            ids, fields = list(f["photo_ids"]), [{"file_date_differs": "date", "file_tags_differs": "tags_again",
                                                 "file_title_differs": "title"}[kind]]
        job = _write(ctx, ids, fields)
        n = len(ids) if ids is not None else f["count"]
        return {"finding_id": finding_id, "done": True, "job_id": job,
                "message": f"Writing {_plural(n, 'photo')} into {'its file' if n == 1 else 'their files'}. "
                           "It runs in the background; check again when it has finished."}
    if kind == "counts_disagree":
        import core.albums.service as albums
        job = albums.start_refresh_filter_albums(ctx)
        return {"finding_id": finding_id, "done": True, "job_id": job,
                "message": "Counting the albums again. Check again when it has finished."}
    raise ServiceError(ErrorCode.PRECONDITION_FAILED, f.get("what_to_do") or "The app cannot fix this itself.",
                       {"finding_id": finding_id})
