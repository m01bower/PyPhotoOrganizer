"""The migration report: row counts table by table, the file checks, and a text report for the operator.

What: notes and failures kept while the job runs (in its work folder, so a
resumed job keeps them), the final check (counts, every file looked up, a
fixed sample of 100, references whose parent today's database had already
lost), and get_migration_report.
Why: every row of today's database must be accounted for: migrated, not
copied on purpose (with the reason), or failed (with the reason), and the
operator must be able to read that (Spec 2: compare row counts, spot-check
sample files, report).
Outcome: the job's result holds the MigrationReport parts and totals; a text
file "<database> migration report <job>.txt" beside the PyPhotoOrganizer 3.0 database
lists everything. Neither holds the old database's place.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.contracts.context import RequestContext
from core.contracts.errors import not_found
from core.db.connection import utc_now
from core.migration import _plan
from core.shared import runtime, storage

if TYPE_CHECKING:
    from core.migration._run import Run

SAMPLE_SIZE = 100
FAILURES_IN_RESULT = 100


def row_key(row: dict[str, Any]) -> str:
    for col in ("id", "session_id", "file_hash"):
        if row.get(col) is not None:
            return f"{col} {row[col]}"
    return f"row {row.get('_rowid_')}"


class Notes:
    """Notes (row migrated, with something to say) and failures (row not migrated), one JSON line each."""

    def __init__(self, folder: Path):
        self.files = {"note": folder / "notes.jsonl", "fail": folder / "failures.jsonl"}

    def _append(self, kind: str, entry: dict[str, Any]) -> None:
        with self.files[kind].open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def add(self, table: str, rowid: int, text: str, key: str = "") -> None:
        self._append("note", {"table": table, "rowid": rowid, "key": key, "text": text})

    def fail(self, table: str, rowid: int, key: str, reason: str) -> None:
        self._append("fail", {"table": table, "rowid": rowid, "key": key, "text": reason})

    def read(self, kind: str) -> list[dict[str, Any]]:
        path = self.files[kind]
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]

    def forget(self, table: str, after: int) -> None:
        """Drop entries a resumed table will write again (rows past its checkpoint)."""
        for kind, path in self.files.items():
            if path.exists():
                keep = [e for e in self.read(kind) if not (e["table"] == table and e["rowid"] > after)]
                path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep), encoding="utf-8")


# --- the final check ---------------------------------------------------------------------------

MADE_HERE = {"Albums": "membership = 'filter'"}
"""Rows the migration adds beside the copied ones (smart albums made from saved searches): not counted as copied."""


def _count(conn: Any, table: str) -> int:
    where = f" WHERE NOT ({MADE_HERE[table]})" if table in MADE_HERE else ""
    return int(conn.execute(f'SELECT COUNT(*) FROM "{table}"{where}').fetchone()[0])


def _tables(r: "Run") -> list[dict[str, Any]]:
    v2 = r.db.connection()
    out = []
    for s in r.snap.sources:
        old = r.snap.count(s)
        new = 0 if s.action in _plan.NOT_COPIED else _count(v2, s.table)
        out.append({"table": s.name, "old_rows": old, "new_rows": new, "action": s.action,
                    "matches": old == 0 if s.action == "must_be_empty" else (s.action in _plan.NOT_COPIED
                                                                             or new == old)})
    return out


def _files(r: "Run") -> tuple[list[dict[str, Any]], int, list[str], int]:
    """(sample of 100, files looked up, missing files, photo versions with no storage root)."""
    rows = r.db.query("SELECT photo_id, root_id, relative_path, revised_photo IS NULL AS first, file_hash "
                      "FROM UniquePhotos ORDER BY photo_id, rowid")
    places: dict[int, Path | None] = {}

    def found(root_id: int, rel: str) -> bool:
        if root_id not in places:
            try:
                places[root_id] = storage.root_location(r.db, root_id)
            except Exception:            # a root with no place on this computer: nothing is found
                places[root_id] = None
        base = places[root_id]
        return base is not None and (base / Path(*rel.replace("\\", "/").split("/"))).is_file()

    checked, missing, unplaced = 0, [], 0
    revised = {x["revised_photo"] for x in r.db.query("SELECT revised_photo FROM UniquePhotos "
                                                        "WHERE revised_photo IS NOT NULL")}
    in_vault = {x["file_hash"]: (x["vault_root_id"], x["relative_vault_path"]) for x in r.db.query(
        "SELECT file_hash, vault_root_id, relative_vault_path FROM DeletedFiles WHERE COALESCE(is_restored, 0) = 0")}
    current: list[Any] = []
    for row in rows:
        root_id, rel = in_vault.get(row["file_hash"], (row["root_id"], row["relative_path"]))
        if root_id is None or not rel:
            unplaced += 1
            continue
        checked += 1
        if not found(root_id, rel):
            missing.append(f"root {root_id}: {rel}")
        if row["file_hash"] not in revised and row["file_hash"] not in in_vault:
            current.append(row)
    step = max(1, len(current) // SAMPLE_SIZE)
    sample = [{"photo_id": x["photo_id"], "root_id": x["root_id"], "relative_path": x["relative_path"],
               "found": found(x["root_id"], x["relative_path"])} for x in current[::step][:SAMPLE_SIZE]]
    return sample, checked, missing, unplaced


def _orphans(r: "Run") -> dict[str, int]:
    """References whose parent row is not there (today's app kept them that way), by table and parent."""
    out: dict[str, int] = {}
    for row in r.db.connection().execute("PRAGMA foreign_key_check").fetchall():
        key = f"{row[0]} -> {row[2]}"
        out[key] = out.get(key, 0) + 1
    return out


def _dropped(r: "Run") -> list[str]:
    """Columns of copied tables whose values are not copied: the listed changes, and any column version 2 lacks."""
    lines = []
    v2 = r.db.connection()
    for s in r.snap.sources:
        if s.action in _plan.NOT_COPIED:
            continue
        listed = _plan.DROPPED.get(s.table, {})
        new_cols = {c[1] for c in v2.execute(f'PRAGMA table_info("{s.table}")')}
        for col in [c[1] for c in r.snap.conn(s).execute(f'PRAGMA table_info("{s.table}")')]:
            why = listed.get(col) or (None if col in new_cols else "3.0 has no such column")
            if why:
                n = r.snap.conn(s).execute(f'SELECT COUNT("{col}") FROM "{s.table}"').fetchone()[0]
                lines.append(f"{s.table}.{col}: {n} values not copied ({why})")
    return lines


def build(r: "Run") -> dict[str, Any]:
    tables = _tables(r)
    sample, checked, missing, unplaced = _files(r)
    notes, failures = r.notes.read("note"), r.notes.read("fail")
    copied = {t["table"] for t in tables if t["action"] not in _plan.NOT_COPIED}
    totals = {"old_rows": sum(t["old_rows"] for t in tables),
              "migrated": sum(v["migrated"] for v in r.cp["tables"].values()) + (1 if "DatabaseMetadata" in copied
                                                                                   else 0),
              "not_copied": sum(t["old_rows"] for t in tables if t["table"] not in copied),
              "failed": len(failures)}
    report = {"old_database_name": r.h.params["name"], "tables": tables, "sample_files": sample}
    ok = all(t["matches"] for t in tables) and all(s["found"] for s in sample)
    report_file = _report_path(r.h.job_id)
    result = {"changed": totals["migrated"],
              "failed": [{"id": f"{f['table']}: {f['key']}", "code": "CONFLICT", "reason": f["text"]}
                         for f in failures[:FAILURES_IN_RESULT]],
              "report": report, "totals": totals, "files_checked": checked, "files_missing": len(missing),
              "photos_without_location": unplaced, "notes": len(notes), "report_file": report_file.name}
    report_file.write_text(_text(r, tables, totals, sample, checked, missing, unplaced, notes, failures, ok),
                           encoding="utf-8")
    return result


def add_archive_read(job_id: int, summary: dict[str, Any], placed: str = "") -> None:
    """Add what reading the archive's files gave (CC-014) to the end of the text report."""
    levels = ", ".join(f"level {n}: {c}" for n, c in enumerate(summary["levels"], 1))
    lines = ["", "Archive files read (only read; camera, size and dates as 3.0's import reads them):",
             f"  files read: {summary['files']}, could not be read: {summary['failed']}",
             f"  photos with a camera: {summary['with_camera']}, with a width and height: {summary['with_size']}",
             f"  dates scored by 3.0's rules: {levels}",
             f"  put in Needs review: {summary['to_review']} (as an import would: level 2 or worse, no date, "
             f"before 1900; {summary['filed_elsewhere']} because 3.0's date is not the date they are filed under)",
             f"  dates the operator corrected or accepted in 2.x, kept as they are: {summary['kept_dates']}",
             f"  camera GPS put on the map, and positions suggested for the rest: {placed}"]
    path = _report_path(job_id)
    if path.exists():
        with path.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def _report_path(job_id: int) -> Path:
    v2 = Path(runtime.db().path)
    return v2.with_name(f"{v2.stem} migration report {job_id}.txt")


def _text(r: "Run", tables: list[dict[str, Any]], totals: dict[str, int], sample: list[dict[str, Any]],
          checked: int, missing: list[str], unplaced: int, notes: list[dict[str, Any]],
          failures: list[dict[str, Any]], ok: bool) -> str:
    notes_for = {s.name: s.note for s in r.snap.sources}
    stats = r.cp["tables"]
    out = [f"Migration report: {r.h.params['name']} into {Path(runtime.db().path).name}",
           f"Job {r.h.job_id}, finished {utc_now()}", "",
           "Result: " + ("everything matches and every sampled file was found." if ok else
                         "SOMETHING NEEDS A LOOK: see the tables that do not match, the failures and the files below."),
           "", f"Rows in today's database: {totals['old_rows']}",
           f"  migrated:              {totals['migrated']}",
           f"  not copied on purpose: {totals['not_copied']} (see the tables marked rebuilt or dropped)",
           f"  failed:                {totals['failed']}", "",
           "Tables (old rows -> new rows, action, migrated / failed):"]
    for t in tables:
        s = stats.get(t["table"], {})
        detail = f"{s.get('migrated', 0)} / {s.get('failed', 0)}" if s else ""
        mark = "ok" if t["matches"] else "DOES NOT MATCH"
        why = f"  ({notes_for.get(t['table'])})" if notes_for.get(t["table"]) else ""
        out.append(f"  {t['table']:<36} {t['old_rows']:>8} -> {t['new_rows']:>8}  {t['action']:<20} {detail:<12} "
                   f"{mark}{why}")
    out += ["", "Columns not copied:"] + [f"  {line}" for line in _dropped(r)]
    out += ["", "Settings after migration: every feature except Review before archive is on; new albums get "
            "export settings; album copies are snapshots; imports go straight into the archive "
            "(auto_approve_level 5); file names are kept, nothing was renamed."]
    out += ["", f"Archive files (photos in the delete vault are looked up there): {checked} file versions looked up, "
            f"{len(missing)} missing, {unplaced} with no "
            f"storage root (cannot be found). Sample of {len(sample)}: "
            f"{sum(1 for s in sample if s['found'])} found."]
    out += [f"  missing: {m}" for m in missing]
    orphans = _orphans(r)
    if orphans:
        out += ["", "References whose parent today's database no longer has (copied as they are):"]
        out += [f"  {k}: {n}" for k, n in sorted(orphans.items())]
    searches = [n for n in notes if n["table"] == "SavedQueries"]
    notes = [n for n in notes if n["table"] != "SavedQueries"]
    out += ["", f"Saved searches ({len(searches)}): what became of each"]
    out += [f"  {n['key'].removeprefix('search ')}: {n['text']}" for n in searches]
    out += ["", f"Failures ({len(failures)}): rows NOT migrated"]
    out += [f"  {f['table']} {f['key']}: {f['text']}" for f in failures]
    out += ["", f"Notes ({len(notes)}): rows migrated, with something to know"]
    out += [f"  {n['table']} {n['key']}: {n['text']}" for n in notes]
    out += ["", "Not done by the migration: album copy folders on disk are not scanned (Spec 3: open for the "
            "migration review). The archive's files are read next; their counts follow below when done."]
    return "\n".join(out) + "\n"


# --- get_migration_report --------------------------------------------------------------------

def get(ctx: RequestContext, job_id: int | None) -> dict[str, Any]:
    db = runtime.db()
    if job_id is None:
        row = db.query_one("SELECT * FROM Jobs WHERE type = 'migration' AND user_id = ? ORDER BY id DESC LIMIT 1",
                           (ctx.user_id,))
    else:
        row = db.query_one("SELECT * FROM Jobs WHERE id = ? AND type = 'migration' AND user_id = ?",
                           (job_id, ctx.user_id))
    if row is None:
        raise not_found("migration", "latest" if job_id is None else job_id)
    params = json.loads(row["params"])
    result = json.loads(row["result"]) if row["result"] else {}
    cp = json.loads(row["checkpoint"]) if row["checkpoint"] else {}
    if "report" in result:
        rep = result["report"]
    elif "report" in cp:                # copied; the archive's files are being read
        rep = cp["report"]["report"]
    else:                               # running (or stopped): what is done so far
        rep = {"old_database_name": params["name"], "sample_files": [],
               "tables": [{"table": t, "old_rows": s["migrated"] + s["failed"], "new_rows": s["migrated"],
                           "action": s["action"], "matches": s["failed"] == 0} for t, s in cp.get("tables", {}).items()]}
    done = row["state"] == "succeeded"
    return {"job_id": row["id"], "state": row["state"], "finished": row["finished_timestamp"],
            "old_database_name": rep["old_database_name"], "tables": rep["tables"],
            "sample_files": rep["sample_files"],
            "ok": done and all(t["matches"] for t in rep["tables"]) and all(s["found"] for s in rep["sample_files"]),
            "archive_read": result.get("archive_read")}
