"""Edits made on an iPhone become the photo's own instructions, "From iPhone" (CC-058).

What: run_apply_iphone_edits reads each photo's newest iPhone edit (Apple's .AAE beside it, or the
Adjustments.plist kept from a Mylio .myb; when neither can be read, the iPhone's edited copy compared
with the photo) and makes it the photo's iPhone edits: the turn (the orientation flag), the straighten
and the crop (PhotoEdits rows with params "source": "iphone"). Looks that cannot be drawn the same way
are only named, for the Details panel ("Edited on iPhone: Vivid"). Running it again with the same
record changes nothing. A newer record replaces only the iPhone's edits; edits made in this app are
never touched. When the iPhone changed a kind the operator also edited here (crop and crop, turn and
turn), nothing changes: the photo goes to Needs review (PhotoIssues 'iphone_edits') with a plain
question, and set_iphone_edits_choice settles it.
Why: the archive keeps the iPhone's original; its edits are instructions, so the archive photo looks as
it does on the phone while the file stays untouched.
Outcome: IPhoneEdits holds what the iPhone's edits became (record hash, turns, noted looks), so a
later import of the same original (byte-identical, found as a duplicate) updates them only when the
record changed.

Writes PhotoEdits and PhotoFields.orientation (through _store, audited, one Undo step per call),
IPhoneEdits, and PhotoIssues rows of kind 'iphone_edits' (this module's own issue kind).
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import sqlite3
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import BatchResult, Failure, PhotoId
from core.db.connection import utc_now
from core.edits import _draw, _iphone, _rules, _store
from core.shared import runtime, sidecars, storage

_log = logging.getLogger(__name__)

SOURCE = "iphone"
ISSUE = "iphone_edits"
STEP = "from-iphone:"
"""Request ID prefix of the change that applies an iPhone's edits (one Undo step like any other)."""
RENDER_LIMIT = 64 * 1024 * 1024
KIND_WORDS = {"crop": "crop", "straighten": "straightening", "turn": "turn"}
RECORD_PARTS = ("adjustments.plist", ".aae")


@dataclass
class Reading:
    """What one photo's iPhone sidecars say."""
    key: str                         # the record's (or edited copy's) SHA-256
    edit: _iphone.IPhoneEdit


def is_iphone(edit: dict[str, Any]) -> bool:
    return edit.get("params", {}).get("source") == SOURCE


# -- reading -----------------------------------------------------------------------------------

def _rows(conn: sqlite3.Connection, pid: int) -> list[sqlite3.Row]:
    """The photo's iPhone sidecars from its newest imported file that has any."""
    rows = conn.execute(
        "SELECT s.id, s.staging_id, s.kind, s.source_path, s.content, s.sha256, s.root_id, s.relative_path "
        "FROM Sidecars s WHERE s.version_kind = 'original' AND s.link_strength != 'none' "
        "AND s.kind IN ('aae', 'myb', 'iphone_render') "
        "AND (s.photo_id = ? OR s.staging_id IN (SELECT id FROM ImportStaging WHERE photo_id = ?)) "
        "ORDER BY s.staging_id DESC, s.id", (pid, pid)).fetchall()
    newest = rows[0]["staging_id"] if rows else None
    return [r for r in rows if r["staging_id"] == newest]


def _record(rows: list[sqlite3.Row]) -> bytes | None:
    """Apple's edit record: an .AAE's bytes (IMG_O1234.AAE last), else the one kept from a .myb."""
    aae = sorted((r for r in rows if r["kind"] == "aae" and r["content"] is not None),
                 key=lambda r: "_o" in Path(r["source_path"].replace("\\", "/")).stem.lower())
    for r in aae:
        if _iphone.is_apple_record(bytes(r["content"])):
            return bytes(r["content"])
    for r in rows:
        if r["kind"] == "myb":
            for name, data in sidecars.kept_parts(r["content"]).items():
                if name.lower().endswith(RECORD_PARTS) and _iphone.is_apple_record(data):
                    return data
    return bytes(aae[0]["content"]) if aae else None


def _render(rows: list[sqlite3.Row]) -> tuple[Image.Image, str] | None:
    """The iPhone's edited copy, upright, and its key: IMG_E1234.* beside the original, else the
    FullSizeRender inside the .myb (both read where they were found; None when not reachable)."""
    db = runtime.db()
    for kind in ("iphone_render", "myb"):
        for r in rows:
            if r["kind"] != kind:
                continue
            try:
                path = Path(r["source_path"])          # the original's place when the recorded one is gone
                if r["root_id"] is not None and r["relative_path"]:
                    here = storage.resolve(db, r["root_id"], r["relative_path"])
                    path = here if here.is_file() else path
                data = path.read_bytes() if kind == "iphone_render" else \
                    sidecars.read_part(path, "FullSizeRender", RENDER_LIMIT)
                if data is None:
                    continue
                img = Image.open(io.BytesIO(data))
                img = ImageOps.exif_transpose(img).convert("RGB")
            except (ServiceError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                continue
            return img, r["sha256"]
    return None


def _edited_version_shown(conn: sqlite3.Connection, pid: int) -> bool:
    """The photo's file is its edited picture (CC-093): the iPhone's edits are in its pixels already."""
    return conn.execute("SELECT 1 FROM UniquePhotos u WHERE u.photo_id = ? AND u.revision_reason = 'edited_version' "
                        "AND NOT EXISTS (SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)",
                        (pid,)).fetchone() is not None


def read(conn: sqlite3.Connection, pid: int) -> Reading | None:
    """What the photo's iPhone sidecars say (decoding the record, else comparing the edited copy);
    None when it has none, or nothing in them could be read (then nothing changes, and a later run,
    with the edited copy's disk connected, tries again)."""
    rows = _rows(conn, pid)
    if not rows or _edited_version_shown(conn, pid):
        return None
    row = _store.photo(conn, pid)
    if row is None or row["media_kind"] == "video":
        return None
    flag = int(row["orientation"] or 1)
    own = _store.imported_orientation(conn, pid, flag)
    record = _record(rows)
    if record is not None:
        edit = _iphone.decode(record, own)
        if edit is not None:
            return Reading(hashlib.sha256(record).hexdigest(), edit)
    rendered = _render(rows)
    if rendered is not None:
        render, key = rendered
        try:
            _, root_id, rel = _draw._current_file(conn, pid)
            original = _draw._decode(storage.resolve(runtime.db(), root_id, rel), own)
        except ServiceError:
            original = None
        found = _iphone.compare(original, render) if original is not None else None
        if found is not None:
            return Reading(key, found)
    return None


# -- writing -----------------------------------------------------------------------------------

def _kinds_changed(old: list[dict[str, Any]], new: list[dict[str, Any]], old_turns: int, turns: int) -> set[str]:
    def by_kind(edits: list[dict[str, Any]]) -> dict[str, Any]:
        return {e["kind"]: {k: v for k, v in e["params"].items() if k != "source"} for e in edits}
    a, b = by_kind(old), by_kind(new)
    out = {k for k in ("straighten", "crop") if a.get(k) != b.get(k)}
    return out | ({"turn"} if old_turns != turns else set())


def _mine_kinds(mine: list[dict[str, Any]], user_turns: int) -> set[str]:
    kinds = {e["kind"] for e in mine if e["kind"] in ("straighten", "crop")}
    if any(_rules.squared(e) for e in mine):
        kinds |= {"straighten", "crop"}           # a squared print is level and is the crop (CC-049)
    return kinds | ({"turn"} if user_turns else set())


def question(kinds: set[str]) -> str:
    words = [KIND_WORDS[k] for k in ("crop", "straighten", "turn") if k in kinds]
    what = " and ".join(words)
    return (f"This photo was edited on the iPhone after you changed its {what} here. "
            f"Use the iPhone's {what}, or keep yours?")


def _state(conn: sqlite3.Connection, pid: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM IPhoneEdits WHERE photo_id = ?", (pid,)).fetchone()


def _save(conn: sqlite3.Connection, pid: int, key: str, turns: int, edit: _iphone.IPhoneEdit | None,
          session_id: str | None, waiting: dict[str, Any] | None = None) -> None:
    notes = json.dumps(edit.notes if edit else [])
    how = edit.how if edit else "none"
    conn.execute("INSERT INTO IPhoneEdits (photo_id, record_sha256, quarter_turns, notes, how, waiting, session_id, "
                 "updated_timestamp) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(photo_id) DO UPDATE SET "
                 "record_sha256 = excluded.record_sha256, quarter_turns = excluded.quarter_turns, "
                 "notes = excluded.notes, how = excluded.how, waiting = excluded.waiting, "
                 "session_id = excluded.session_id, updated_timestamp = excluded.updated_timestamp",
                 (pid, key, turns, notes, how, json.dumps(waiting) if waiting else None, session_id, utc_now()))
    if waiting is None:
        conn.execute("DELETE FROM PhotoIssues WHERE photo_id = ? AND issue = ?", (pid, ISSUE))
    else:
        conn.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) VALUES (?,?,?,?) "
                     "ON CONFLICT(photo_id, issue) DO UPDATE SET detail = excluded.detail",
                     (pid, ISSUE, waiting["question"], utc_now()))


def _put(step: RequestContext, conn: sqlite3.Connection, pid: int, turns: int, new: list[dict[str, Any]],
         keep: list[dict[str, Any]], old_turns: int, user_turns: int) -> set[str]:
    """Make the iPhone's edits new (measured without the operator's turns) and its turn turns, keeping
    keep (the operator's edits) after them, turned with the photo."""
    row = _store.photo(conn, pid)
    flag = None if row is None or row["orientation"] is None else int(row["orientation"])
    delta = (turns - old_turns) % 4 if flag is not None else 0
    target = [*_rules.turned(new, user_turns, None), *_rules.turned(keep, delta, None)]
    return _store.change(step, conn, pid, edits=target,
                         orientation=_store.turn(flag, delta) if flag is not None and delta else None)


def _apply_one(step: RequestContext, conn: sqlite3.Connection, pid: int, reading: Reading,
               session_id: str | None) -> tuple[str, set[str]]:
    """'same', 'changed' or 'asked', and the fields changed."""
    state = _state(conn, pid)
    if state is not None and state["record_sha256"] == reading.key and state["waiting"] is None:
        return "same", set()
    if state is not None and state["waiting"] and json.loads(state["waiting"]).get("key") == reading.key:
        return "same", set()
    row = _store.photo(conn, pid)
    flag = int(row["orientation"] or 1)
    old_turns = int(state["quarter_turns"]) if state is not None else 0
    user_turns = (_store.turns_between(_store.imported_orientation(conn, pid, flag), flag) - old_turns) % 4
    now = _store.active(conn, pid)
    mine = [e for e in now if not is_iphone(e)]
    edit = reading.edit
    new = edit.instructions()
    turns = edit.turns
    clash = _kinds_changed([e for e in now if is_iphone(e)], new, old_turns, turns) & _mine_kinds(mine, user_turns)
    if clash:
        waiting = {"key": reading.key, "turns": turns, "edits": new, "notes": edit.notes, "how": edit.how,
                   "kinds": sorted(clash), "question": question(clash)}
        _save(conn, pid, state["record_sha256"] if state is not None else reading.key, old_turns,
              _iphone.IPhoneEdit(notes=json.loads(state["notes"]), how=state["how"]) if state is not None else None,
              session_id, waiting)
        return "asked", set()
    fields = _put(step, conn, pid, turns, new, mine, old_turns, user_turns)
    _save(conn, pid, reading.key, turns, edit, session_id)
    return "changed", fields


def apply(ctx: RequestContext, photo_ids: list[int], session_id: str | None = None) -> dict[str, list[int]]:
    """run_apply_iphone_edits: {changed, asked, same} photo IDs (photos with no iPhone sidecars are in none)."""
    db = runtime.db()
    readings: dict[int, Reading] = {}
    for pid in dict.fromkeys(photo_ids):
        try:
            reading = read(db.connection(), pid)
        except Exception:  # noqa: BLE001 - one unreadable photo never stops the rest
            _log.exception("the iPhone edits of photo %s could not be read", pid)
            continue
        if reading is not None:
            readings[pid] = reading
    out: dict[str, list[int]] = {"changed": [], "asked": [], "same": []}
    changed: dict[int, set[str]] = {}

    def write(conn: sqlite3.Connection) -> None:
        for v in out.values():
            v.clear()
        changed.clear()
        step = replace(ctx, request_id=f"{STEP}{uuid.uuid4().hex[:12]}")
        for pid, reading in readings.items():
            what, fields = _apply_one(step, conn, pid, reading, session_id)
            out[what].append(pid)
            if fields:
                changed[pid] = fields
    if readings:
        db.write(write)
    from core.edits import _edits
    _edits.after_change(ctx, changed)
    return out


# -- the operator's answer ---------------------------------------------------------------------

def answer(ctx: RequestContext, photo_ids: Any, use: Any) -> BatchResult:
    """set_iphone_edits_choice: use "iphone" puts the iPhone's edits in place of the operator's of the same
    kinds; "mine" keeps the operator's and leaves the iPhone's as they were. Either way the question
    goes, and the same record never asks again."""
    ids = _rules.check_ids(photo_ids)
    if use not in ("iphone", "mine"):
        raise invalid("use", "must be iphone or mine")
    failed: list[Failure] = []
    changed: dict[int, set[str]] = {}
    count = 0

    def write(conn: sqlite3.Connection) -> None:
        nonlocal count
        failed.clear()
        changed.clear()
        count = 0
        step = _store.step_context(conn, ctx)
        for pid in ids:
            state = _state(conn, pid) if isinstance(pid, int) and not isinstance(pid, bool) else None
            if state is None or not state["waiting"]:
                failed.append({"id": pid, "code": str(ErrorCode.NOT_FOUND),
                               "reason": "this photo has no question about iPhone edits"})
                continue
            w = json.loads(state["waiting"])
            edit = _iphone.IPhoneEdit(turns=w["turns"], notes=w["notes"], how=w["how"])
            count += 1
            if use == "mine":
                _save(conn, pid, w["key"], int(state["quarter_turns"]), edit, state["session_id"])
                continue
            row = _store.photo(conn, pid)
            flag = int(row["orientation"] or 1)
            old_turns = int(state["quarter_turns"])
            user_turns = (_store.turns_between(_store.imported_orientation(conn, pid, flag), flag) - old_turns) % 4
            kinds = set(w["kinds"])
            mine = [e for e in _store.active(conn, pid) if not is_iphone(e)
                    and not (e["kind"] in kinds or ("crop" in kinds or "straighten" in kinds) and _rules.squared(e))]
            if "turn" in kinds:      # the operator's turns go: the photo turns as the iPhone has it
                old_turns, user_turns = (old_turns + user_turns) % 4, 0
            fields = _put(step, conn, pid, w["turns"], w["edits"], mine, old_turns, user_turns)
            _save(conn, pid, w["key"], w["turns"], edit, state["session_id"])
            if fields:
                changed[pid] = fields

    runtime.db().write(write)
    from core.edits import _edits
    _edits.after_change(ctx, changed)
    return {"changed": count, "failed": failed}


def info(conn: sqlite3.Connection, pid: int) -> dict[str, Any] | None:
    """For get_edits: the noted looks, how the edits were read and the open question, or None."""
    state = _state(conn, pid)
    if state is None:
        return None
    waiting = json.loads(state["waiting"]) if state["waiting"] else None
    return {"notes": json.loads(state["notes"]), "how": state["how"],
            "question": waiting["question"] if waiting else None}


def check_photo_ids(photo_ids: Any) -> list[PhotoId]:
    if not isinstance(photo_ids, list) or len(photo_ids) > _rules.MAX_IDS or any(
            not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", f"a list of at most {_rules.MAX_IDS:,} photo IDs")
    return list(dict.fromkeys(photo_ids))
