"""At engine start: sidecars recorded as files are absorbed, and none is left in the archive (CC-058).

What: absorb() takes every Sidecars row recorded by place (CC-006: no bytes in the database, a file at
root_id + relative_path, beside its photo in the archive or at its source) and
1. reads it once, from its archive copy while that is there, else from the original source_path when
   that disk is connected, and keeps what the database keeps of any sidecar (core.shared.sidecars.absorb:
   its metadata parts, never its pictures, and a note of what was not kept). A file that is gone
   everywhere keeps its read fields (MetadataEvidence) and a note; that is logged, never an error;
2. makes the photos' iPhone edits their own "From iPhone" edits (edits.run_apply_iphone_edits: never over
   edits made in this app; when both changed the same kind the photo goes to Needs review);
3. moves each such sidecar file found in the archive (an archive or video disk, the import staging area
   included) to the delete vault under "Sidecars no longer kept/", never deleting it, and clears the
   row's place.
Why: the archive holds images only; a library made while CC-006 copied large sidecars into it must
end up as if they had been absorbed at import.
Outcome: logged counts. Safe to run again (rows done are not picked up again; an interrupted run carries
on), and a failure never stops the engine.

Ownership: imports writes Sidecars rows of version_kind original (and, here, any row's absorbed bytes).
"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import core.edits.service as edits
from core.contracts.context import RequestContext
from core.contracts.errors import ServiceError
from core.shared import runtime, sidecars, storage

_log = logging.getLogger(__name__)

VAULT_FOLDER = "Sidecars no longer kept"
ARCHIVE_KINDS = ("archive", "video")
_BATCH = 500


def _rows(db: Any) -> list[sqlite3.Row]:
    """Rows still recorded by place only, and rows whose place is on an archive disk."""
    marks = ",".join("?" * len(ARCHIVE_KINDS))
    return db.query(
        f"SELECT s.id, s.kind, s.source_path, s.sha256, s.size, s.root_id, s.relative_path, s.content, s.dropped, "
        f"COALESCE(s.photo_id, (SELECT st.photo_id FROM ImportStaging st WHERE st.id = s.staging_id)) AS pid, "
        f"r.kind AS root_kind FROM Sidecars s LEFT JOIN StorageRoots r ON r.id = s.root_id "
        f"WHERE (s.content IS NULL AND s.dropped IS NULL) "
        f"OR (s.relative_path IS NOT NULL AND r.kind IN ({marks})) ORDER BY s.id", ARCHIVE_KINDS)


def _place(db: Any, row: sqlite3.Row) -> Path | None:
    if row["root_id"] is None or not row["relative_path"]:
        return None
    try:
        return storage.resolve(db, row["root_id"], row["relative_path"])
    except ServiceError:
        return None                                   # that disk is not known on this computer


def _read(db: Any, row: sqlite3.Row) -> tuple[sidecars.Absorbed | None, str]:
    """The sidecar absorbed from where it still is (the same bytes as recorded), and from where."""
    for where, path in (("archive", _place(db, row)), ("original", Path(row["source_path"]))):
        try:
            if path is None or not path.is_file():
                continue
            a = sidecars.absorb(path, row["kind"])
        except OSError:
            continue
        if a.sha256 == row["sha256"]:
            return a, where
    return None, "gone"


def _vault_place(db: Any, vault_id: int, rel: str) -> str:
    candidate = storage.join_relative(VAULT_FOLDER, rel)
    stem, dot, ext = candidate.rpartition(".")
    n = 0
    while storage.resolve(db, vault_id, candidate).exists():
        n += 1
        candidate = f"{stem}-{n}.{ext}" if dot else f"{storage.join_relative(VAULT_FOLDER, rel)}-{n}"
    return candidate


def _move(src: Path, dst: Path, sha: str) -> None:
    """Move a file, checked: across disks it is copied, read back and only then removed."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dst)
        return
    except OSError:
        pass
    shutil.copyfile(src, dst)
    if sidecars.file_sha256(dst)[0] != sha:
        dst.unlink(missing_ok=True)
        raise OSError("the copy in the delete vault did not match")
    src.unlink()


def absorb(ctx: RequestContext) -> dict[str, int]:
    """Absorb every sidecar still recorded by place; returns the counts logged."""
    db = runtime.db()
    rows = _rows(db)
    counts = {"archive": 0, "original": 0, "gone": 0, "moved": 0, "left": 0, "changed": 0, "asked": 0}
    if not rows:
        return counts
    updates: list[tuple[Any, ...]] = []
    for r in rows:
        if r["content"] is not None or r["dropped"] is not None:
            continue                                   # absorbed already; only its archive file to move
        a, where = _read(db, r)
        counts[where] += 1
        if a is None:
            _log.info("sidecar %s: the file is gone (or changed) everywhere; its read fields stay", r["source_path"])
            updates.append((None, f"the file, {sidecars.amount(r['size'])}, not kept (it was no longer there)",
                            r["id"]))
        else:
            updates.append((a.content, a.dropped, r["id"]))
    db.write_batches(updates, lambda c, b: c.executemany("UPDATE Sidecars SET content = ?, dropped = ? WHERE id = ?",
                                                         b), size=_BATCH)
    photos = sorted({r["pid"] for r in rows if r["pid"] is not None and r["kind"] in ("aae", "myb",
                                                                                         "iphone_render")})
    for start in range(0, len(photos), _BATCH):
        try:
            out = edits.run_apply_iphone_edits(ctx, photos[start:start + _BATCH])
            counts["changed"] += len(out["changed"])
            counts["asked"] += len(out["asked"])
        except ServiceError as exc:
            _log.warning("the iPhone edits could not be made: %s", exc.message)
    cleared = _clear_places(ctx, db, rows, counts)
    db.write_batches(cleared, lambda c, b: c.executemany(
        "UPDATE Sidecars SET root_id = NULL, relative_path = NULL WHERE id = ?", b), size=_BATCH)
    _log.info("Sidecars are absorbed, not kept as files (CC-058): %d read from the archive copy, %d from the "
              "original, %d gone everywhere (read fields kept); %d files moved from the archive to the delete "
              "vault, %d left (the vault could not be used); iPhone edits on %d photos, %d sent to Needs review",
              counts["archive"], counts["original"], counts["gone"], counts["moved"], counts["left"],
              counts["changed"], counts["asked"])
    return counts


def _clear_places(ctx: RequestContext, db: Any, rows: list[sqlite3.Row], counts: dict[str, int]
                  ) -> list[tuple[int]]:
    """Move the archive copies to the delete vault; the rows whose place can go (a file left in the archive
    because the vault could not be used keeps its place, so the next start tries again)."""
    vault_id: int | None = None
    cleared: list[tuple[int]] = []
    for r in rows:
        path = _place(db, r) if r["root_kind"] in ARCHIVE_KINDS else None
        if path is not None and path.is_file():
            try:
                if vault_id is None:
                    import core.storage.service as storage_roots
                    vault_id = int(storage_roots.get_root_in_use(ctx, "delete_vault")["root"]["root_id"])
                dst = storage.resolve(db, vault_id, _vault_place(db, vault_id, r["relative_path"]))
                _move(path, dst, r["sha256"])
                counts["moved"] += 1
                _log.info("sidecar moved out of the archive to the delete vault: %s", dst)
            except (ServiceError, OSError) as exc:
                counts["left"] += 1
                _log.warning("sidecar %s stays in the archive for now: %s", path,
                             exc.message if isinstance(exc, ServiceError) else exc)
                continue
        if r["root_kind"] in ARCHIVE_KINDS:            # a place at the source stays: the original is there
            cleared.append((r["id"],))
    return cleared


def absorb_at_start() -> None:
    """absorb() at engine start; a failure is logged, never stops the engine."""
    if runtime.uses_standin("imports"):
        return
    try:
        absorb(RequestContext.new("job"))
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("absorbing the sidecars kept as files failed")
