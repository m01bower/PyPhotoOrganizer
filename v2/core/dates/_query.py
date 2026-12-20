"""Reads for the evidence panel and the scoring settings (Spec 3, Step 9).

What: the evidence panel's date section, saved profiles, camera batches whose
clock was wrong, and how often each level's suggestion was accepted.
Why: the operator decides from the evidence; one correction fixes a batch;
the accuracy shows where the auto-accept line can safely move.
Outcome: plain data built from DateEvidence, FolderReliability, ImportStaging,
UniquePhotos and UnreliableDates; nothing re-reads a file.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page, PhotoId, SessionId
from core.dates import _evidence as ev
from core.dates import _weights
from core.dates._data import Loader
from core.dates._run import CHECKPOINT_EVERY, check_session, open_photo_ids
from core.dates.service import (ClockShiftBatch, DateEvidence, DateEvidenceRow, FolderReliabilityInfo,
                                LevelAccuracy, ScoreProfile, ScoreWeights)
from core.shared import date_unknown, runtime

CLOCK_BATCH_MIN = 3
"""A batch is 'many photos': at least this many from one camera in one folder, off by the same amount."""


# -- evidence panel ------------------------------------------------------------


def _folder_info(folder: str | None) -> FolderReliabilityInfo | None:
    if not folder:
        return None
    row = runtime.db().query_one("SELECT * FROM FolderReliability WHERE folder_path = ?", (folder,))
    if row is None:
        return None
    m, d = row["matching_refs"], row["dated_refs"]
    summary = (f"This folder matches {round(100 * m / d)}% of its {d} photos" if d
               else "No photo in this folder has a reliable date of its own")
    return {"folder": folder, "matching": m, "dated": d, "reliability": round(row["reliability"], 3),
            "summary": summary}


def get_date_evidence(photo_id: PhotoId) -> DateEvidence:
    db = runtime.db()
    if db.query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)) is None:
        raise not_found("photo", photo_id)
    rows = db.query("SELECT * FROM DateEvidence WHERE photo_id = ? ORDER BY id", (photo_id,))
    found: list[DateEvidenceRow] = [{
        "evidence_id": r["id"], "value": r["date_value"], "precision": r["precision"], "family": r["family"],
        "label": r["source_label"] or r["family"], "role": r["role"], "points": r["points"],
        "is_conflict": bool(r["is_conflict"]), "note": r["note"], "writer": r["writer"],
        "standalone_value": r["standalone_value"], "from_copy": bool(r["from_copy"])} for r in rows]
    st = db.query_one("SELECT * FROM ImportStaging WHERE photo_id = ? AND date_score IS NOT NULL "
                      "ORDER BY is_kept DESC, id DESC LIMIT 1", (photo_id,))
    up = db.query_one("SELECT u.date_score, u.date_level, u.date_precision, u.date_source, u.create_datetime, "
                      "f.taken_local, f.taken_utc_offset FROM UniquePhotos u LEFT JOIN PhotoFields f "
                      "ON f.photo_id = u.photo_id WHERE u.photo_id = ? ORDER BY u.date_score DESC LIMIT 1",
                      (photo_id,))
    score, level = (up["date_score"], up["date_level"]) if up else (st["date_score"], st["date_level"]) if st \
        else (None, None)
    reasons: list[str] = []
    suggested: Any = None
    if up is not None and up["date_source"] == "operator":
        value = up["taken_local"] or up["create_datetime"]
        if value:
            suggested = {"value": value, "precision": up["date_precision"] or "day", "source": "operator",
                         "utc_offset": up["taken_utc_offset"]}
        reasons.append(f"You confirmed this date: {score}")
    elif up is None and (given := date_unknown.given(db.connection(), photo_id)) is not None:
        if st is not None and st["suggested_date"]:         # decided while waiting for approval (CC-088)
            suggested = {"value": given[0], "precision": given[1], "source": "operator"}
        reasons.append(f"You decided this date: {score}")
    elif st is not None and st["suggested_date"]:
        base = next((r for r in found if r["role"] == "candidate" and r["points"] is not None), None)
        limit = bool(st["date_is_limit"])
        source = "os" if base is None else base["family"]
        if limit:
            source = next((r["family"] for r in found if r["role"] == "limit"), "os")
        suggested = {"value": st["suggested_date"], "precision": st["date_precision"] or "day", "source": source}
        if limit:
            suggested["is_limit"] = True
            reasons.append(f"Only a limit: the photo was taken before {st['suggested_date']}: {st['date_score']}")
    elif up is not None and (up["taken_local"] or up["create_datetime"]):
        # filed with no import staging left (an older import, or migrated): the archive's own date
        base = next((r for r in found if r["role"] == "candidate" and r["points"] is not None), None)
        suggested = {"value": up["taken_local"] or up["create_datetime"], "precision": up["date_precision"] or "day",
                     "source": base["family"] if base else (up["date_source"] or "os"),
                     "utc_offset": up["taken_utc_offset"]}
    first = True
    for r in found:
        if r["points"] is None:
            continue
        note = f" ({r['note']})" if r["note"] else ""
        if first and r["role"] == "candidate":
            reasons.append(f"{r['label']}: {r['standalone_value']}{note}")
            first = False
        elif r["points"]:
            reasons.append(f"{r['label']}{note}: {r['points']:+.0f}")
    if not found and st is not None and not suggested:
        reasons.append("No date found: 0")
    folder = db.query_one("SELECT folder_path FROM PhotoFolders WHERE photo_id = ? AND is_original = 1",
                          (photo_id,))
    folder_text = folder[0] if folder else (ev.normalise_folder(st["source_path"]) if st else None)
    return {"photo_id": photo_id, "suggested": suggested, "date_score": score, "date_level": level,
            "conflicts": sum(1 for r in found if r["is_conflict"]), "reasons": reasons, "dates_found": found,
            "folder": _folder_info(folder_text), "rules_version": _weights.RULES_VERSION}


# -- profiles --------------------------------------------------------------------


def _page(items: list[Any], cursor: str | None, page_size: int | None, key: str) -> Page[Any]:
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    start = 0
    if pos:
        after = pos.get("after")
        start = next((i + 1 for i, it in enumerate(items) if it[key] == after), len(items))
    page = items[start:start + size]
    nxt = encode_cursor({"after": page[-1][key]}) if start + size < len(items) and page else ""
    return {"items": page, "next_cursor": nxt, "total": len(items)}


def profiles() -> list[ScoreProfile]:
    std: ScoreProfile = {"name": _weights.STANDARD_NAME, "weights": _weights.defaults(), "is_standard": True}
    saved = sorted(_weights.stored_profiles(), key=lambda p: p["name"].lower())
    return [std] + [{"name": p["name"], "weights": p["weights"], "is_standard": False} for p in saved]


def list_profiles(cursor: str | None, page_size: int | None) -> Page[ScoreProfile]:
    return _page(profiles(), cursor, page_size, "name")


def create_profile(ctx: RequestContext, name: str, weights: ScoreWeights | None) -> ScoreProfile:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a profile needs a name")
    name = name.strip()
    if len(name) > 60:
        raise invalid("name", "a name can have at most 60 characters")
    w = _weights.check(weights) if weights is not None else _weights.current()

    def write(conn: Any) -> ScoreProfile:
        old = _weights.stored_profiles(conn)
        if name.lower() == _weights.STANDARD_NAME.lower() or any(p["name"].lower() == name.lower() for p in old):
            raise ServiceError(ErrorCode.CONFLICT, f"a profile called {name} already exists", {"name": name})
        _weights.save_profiles(ctx, conn, old, old + [{"name": name, "weights": w}])
        return {"name": name, "weights": w, "is_standard": False}
    return runtime.db().write(write)


def delete_profile(ctx: RequestContext, name: str) -> ScoreProfile:
    wanted = name.strip().lower() if isinstance(name, str) else ""
    if wanted == _weights.STANDARD_NAME.lower():
        raise ServiceError(ErrorCode.CONFLICT, "the standard profile cannot be deleted", {"name": name})

    def write(conn: Any) -> ScoreProfile:
        old = _weights.stored_profiles(conn)
        gone = next((p for p in old if p["name"].lower() == wanted), None)
        if gone is None:
            raise not_found("score profile", name)
        _weights.save_profiles(ctx, conn, old, [p for p in old if p is not gone])
        return {"name": gone["name"], "weights": gone["weights"], "is_standard": False}
    return runtime.db().write(write)


# -- clock-shift batches ------------------------------------------------------------


def _shift(cands: list[ev.Cand], folder: ev.FolderInfo) -> tuple[dict[str, int], str] | None:
    """The correction that puts this photo's camera clock right, and what it was checked against."""
    cam = next((c for c in cands if c.family == "camera" and c.role == "candidate" and c.precision == "time"), None)
    if cam is None:
        return None
    local = datetime.fromisoformat(cam.value)
    gps = next((c for c in cands if c.family == "gps" and c.role == "candidate" and c.precision == "time"), None)
    if gps is not None:
        off = ev.offset_delta(cam.utc_offset)
        delta = local - (off or timedelta(0)) - datetime.fromisoformat(gps.value)
        years = round(delta / timedelta(days=365.25))
        slack = timedelta(days=1) if off is not None else timedelta(days=1) + ev.UTC_SLACK
        if years and abs(delta - timedelta(days=365.25) * years) <= slack:
            return {"years": -years}, "gps"
        hours = round(delta / timedelta(hours=1))
        if off is not None and hours and abs(delta - timedelta(hours=hours)) <= timedelta(minutes=2):
            return {"hours": -hours}, "gps"
        return None
    fd = folder.date
    if fd is None or folder.dated < 5 or folder.matching / folder.dated < 0.9 or fd.key == "folder_year_range":
        return None
    years = int(fd.value[:4]) - local.year
    if not years:
        return None
    try:
        moved = local.replace(year=local.year + years)
    except ValueError:      # 29 February
        return None
    return ({"years": years}, "folder") if fd.start <= moved < fd.end else None


def _camera(cp: ev.Copy) -> str | None:
    make, model = ev.tag(cp.tags, {"IFD0"}, "Make"), ev.tag(cp.tags, {"IFD0"}, "Model")
    if not model:
        return None
    return model if make and model.lower().startswith(make.lower()) or not make else f"{make} {model}"


def clock_batches(session_id: SessionId | None, cursor: str | None, page_size: int | None) -> Page[ClockShiftBatch]:
    check_page_size(page_size)
    db = runtime.db()
    if session_id is not None:
        check_session(session_id)
    ids = open_photo_ids(db, session_id)
    loader = Loader(db, _weights.current())
    found: dict[tuple[str, str, str, str], list[int]] = {}
    for i in range(0, len(ids), CHECKPOINT_EVERY):
        rows = loader.photo_rows(ids[i:i + CHECKPOINT_EVERY])
        for pid, prow in rows.items():
            for cp, r in zip(loader.copies(prow), prow):
                camera = _camera(cp)
                if camera is None:
                    continue
                info = loader.folder(ev.normalise_folder(cp.source_path), r["session_id"])
                shift = _shift(ev.extract(cp, info, loader.era, loader.today), info)
                if shift:
                    key = (camera, info.folder, json.dumps(shift[0], sort_keys=True), shift[1])
                    found.setdefault(key, [])
                    if pid not in found[key]:
                        found[key].append(pid)
                    break
    batches: list[ClockShiftBatch] = []
    for (camera, folder, shift, ref), pids in found.items():
        if len(pids) < CLOCK_BATCH_MIN:
            continue
        bid = hashlib.sha1(f"{camera}|{folder}|{shift}|{ref}".encode()).hexdigest()[:16]
        batches.append({"batch_id": bid, "camera": camera, "folder": folder, "shift": json.loads(shift),
                        "reference": ref, "photo_count": len(pids), "sample_photo_ids": sorted(pids)[:6]})  # type: ignore[typeddict-item]
    batches.sort(key=lambda b: (-b["photo_count"], b["batch_id"]))
    return _page(batches, cursor, page_size, "batch_id")


# -- learning from review ------------------------------------------------------------


def review_accuracy() -> list[LevelAccuracy]:
    """Per level: decided suggestions and those accepted unchanged (Level 1 from the spot-check)."""
    rows = runtime.db().query(
        "SELECT date_level, COUNT(*) AS decided, "
        "SUM(CASE WHEN review_status IN ('Approved', 'Archived') AND corrected_date IS NULL THEN 1 ELSE 0 END) AS ok "
        "FROM UnreliableDates WHERE review_status != 'Pending' AND date_level IS NOT NULL "
        "AND (date_level != 1 OR flag_reason = 'spot_check') GROUP BY date_level")
    by = {r["date_level"]: (r["decided"], r["ok"] or 0) for r in rows}
    out: list[LevelAccuracy] = []
    for level in range(1, 6):
        d, a = by.get(level, (0, 0))
        out.append({"level": level, "decided": d, "accepted_unchanged": a, "rate": round(a / d, 3) if d else None})
    return out
