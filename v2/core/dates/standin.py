"""C3 stand-in: date scoring served from the shared sample library.

Follows every rule in service.py (level order, weights validation, profiles,
only unapproved photos rescored) but keeps weights and profiles in memory and
builds evidence from the sample photos instead of reading DateEvidence.
"""
from __future__ import annotations

import copy

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Failure, JobId, Page, PhotoId, SessionId
from core.dates.service import (ClockShiftBatch, DateEvidence, DateEvidenceRow, LevelAccuracy, ScoreProfile,
                                ScoreWeights, ScoreWeightsSaved, WeightsPreview)
from core.shared import fakes, runtime
from core.contracts.shapes import StepProgress  # CC-001

RULES_VERSION = 3                   # as core.dates._weights.RULES_VERSION
SESSION_ID = "2026-11-30_001"

STANDARD: ScoreWeights = {
    "standalone": {
        "person_confirmed": 100, "camera_exif": 90, "tool_exif": 90, "video_local_utc": 90, "video_alone": 80,
        "sibling_exif": 85,
        "gps": 80, "iptc": 75, "xmp": 70, "sidecar": 70, "partial_exif": 50, "filename_full": 50,
        "folder_day": 50, "folder_year_month": 45, "filename_year_month": 40, "typed_before_digital": 40,
        "folder_year": 35, "folder_year_range": 25, "sidecar_from_modified": 30, "os_copy_date": 10,
        "os_alone": 30,
    },
    "agree_max": 15, "disagree_max": 15, "copy_agree": 3, "filename_folder_agree": 5,
    "folder_reliability_swing": 5, "weak_agree_max": 15, "folder_disagree_max": 20, "after_disk_penalty": 20,
    "names_cap": 60, "auto_accept": 90, "level_2_min": 70, "level_3_min": 30, "digital_era_year": 1995,
    "needs_person_before": 1900,
}

FOLDER_RELIABILITY = {
    "D:/Cards/2019 Tuscany": (30, 31), "Phone/DCIM/100APPLE": (13, 14), "E:/Scans/Lake house 1987": (5, 6),
    "F:/Old laptop/Pictures": (0, 0),
}

_state: dict = {}


def _reset() -> None:
    _state.clear()
    _state.update(weights=copy.deepcopy(STANDARD), profiles=[])


_reset()
fakes.on_reset(_reset)


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def _check_weights(weights: ScoreWeights) -> ScoreWeights:
    if not isinstance(weights, dict) or set(weights) != set(STANDARD):
        raise invalid("weights", "every weight must be given, and no others")
    st = weights["standalone"]
    if not isinstance(st, dict) or set(st) != set(STANDARD["standalone"]):
        raise invalid("weights.standalone", "every source must be given, and no others")
    for k, v in st.items():
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 100:
            raise invalid(f"weights.standalone.{k}", "must be 0 to 100")
    for k, v in weights.items():
        if k == "standalone":
            continue
        if not isinstance(v, int) or isinstance(v, bool):
            raise invalid(f"weights.{k}", "must be a whole number")
        if k in ("digital_era_year", "needs_person_before"):
            if not 1800 <= v <= 2100:
                raise invalid(f"weights.{k}", "must be a year from 1800 to 2100")
        elif not 0 <= v <= 100:
            raise invalid(f"weights.{k}", "must be 0 to 100")
    if not weights["auto_accept"] > weights["level_2_min"] > weights["level_3_min"]:
        raise invalid("weights", "level edges must be in order: auto_accept > level_2_min > level_3_min")
    return copy.deepcopy(weights)


def level_for(score: int, precision: str | None, conflict: bool, w: ScoreWeights) -> int:
    if conflict:
        return 4
    if score >= w["auto_accept"] and precision in ("day", "time"):
        return 1
    if score >= w["level_2_min"]:
        return 2
    if score >= w["level_3_min"]:
        return 3
    return 5


def _confirmed(p: fakes.FakePhoto) -> bool:
    return p.date_score == 100 or p.review_status in ("Approved", "Corrected", "NoDate", "Archived")


def _folder_info(folder: str) -> dict:
    matching, dated = FOLDER_RELIABILITY.get(folder, (0, 0))
    r = (matching + 1) / (dated + 2)
    return {"folder": folder, "matching": matching, "dated": dated, "reliability": round(r, 3),
            "summary": f"This folder matches {round(100 * matching / dated) if dated else 0}% of its {dated} photos"
            if dated else "No photo in this folder has a reliable date of its own"}


def get_date_evidence(ctx: RequestContext, photo_id: PhotoId) -> DateEvidence:
    p = fakes.get_photo(photo_id)
    rows: list[DateEvidenceRow] = []

    def row(value: str, precision: str, family: str, label: str, role: str = "candidate",
            value_alone: int | None = None, points: float | None = None, writer: str | None = None,
            note: str | None = None, conflict: bool = False) -> None:
        rows.append({"evidence_id": photo_id * 10 + len(rows) + 1, "value": value, "precision": precision,  # type: ignore[typeddict-item]
                     "family": family, "label": label, "role": role, "points": points,  # type: ignore[typeddict-item]
                     "is_conflict": conflict, "note": note, "writer": writer,  # type: ignore[typeddict-item]
                     "standalone_value": value_alone, "from_copy": False})
    reasons: list[str] = []
    if p.date_score == 100 and p.taken:
        row(p.taken, p.precision or "day", "operator", "Date given by you", value_alone=100, points=None)
        reasons.append("You confirmed this date: 100")
    if p.taken and p.camera:
        row(p.taken, p.precision or "time", "camera", "EXIF (complete camera)", value_alone=90, writer="camera")
        reasons.append("Complete camera date: 90")
        if p.media_kind == "photo" and p.date_score != 100:
            row(p.taken[:10], "day", "filename", "Date in the file name", value_alone=50, points=5.0, writer="tool")
            reasons.append("File name agrees on the day: +5")
    elif p.taken:
        row(p.taken, p.precision or "year", "folder", "Folder name", value_alone=45 if p.precision == "month" else 35,
            writer="typed")
        reasons.append("Folder name only: " + str(p.date_score))
    else:
        row("2009-03-01", "day", "os", "File modified date", role="limit", value_alone=10,
            note="the date the file was copied, so the photo is older")
        reasons.append("Only a copy date: the photo was taken before 1 March 2009")
    suggested = None
    if p.taken:
        suggested = {"value": p.taken, "precision": p.precision or "day", "source": rows[0]["family"]}
    elif rows and rows[-1]["role"] == "limit":
        suggested = {"value": "2009-03-01", "precision": "day", "source": "os", "is_limit": True}
    return {"photo_id": photo_id, "suggested": suggested, "date_score": p.date_score,  # type: ignore[typeddict-item]
            "date_level": p.date_level, "conflicts": sum(1 for r in rows if r["is_conflict"]), "reasons": reasons,
            "dates_found": rows, "folder": _folder_info(p.folder), "rules_version": RULES_VERSION}  # type: ignore[typeddict-item]


def get_score_weights(ctx: RequestContext) -> ScoreWeights:
    return copy.deepcopy(_state["weights"])


def _summary_with(p: fakes.FakePhoto) -> dict:
    return fakes.summary(p)  # type: ignore[return-value]


def preview_score_weights(ctx: RequestContext, weights: ScoreWeights) -> WeightsPreview:
    new = _check_weights(weights)
    moves: dict[tuple, int] = {}
    examples = []
    rescored = 0
    level1_delta = 0
    for p in fakes.library().photos.values():
        if _confirmed(p) or p.date_score is None:
            continue
        rescored += 1
        conflict = p.date_level == 4
        new_level = level_for(p.date_score, p.precision, conflict, new)
        if new_level != p.date_level:
            moves[(p.date_level, new_level)] = moves.get((p.date_level, new_level), 0) + 1
            level1_delta += (new_level == 1) - (p.date_level == 1)
            if len(examples) < 12:
                examples.append({"photo": _summary_with(p), "old_score": p.date_score, "new_score": p.date_score,
                                 "old_level": p.date_level, "new_level": new_level})
    return {"photos_rescored": rescored,  # type: ignore[typeddict-item]
            "moves": [{"from_level": a, "to_level": b, "count": n} for (a, b), n in sorted(moves.items(),
                                                                                       key=lambda kv: str(kv[0]))],
            "more_auto_accepted": level1_delta, "examples": examples}


def _rescore_handler(handle) -> dict:  # type: ignore[no-untyped-def]
    w = _state["weights"]
    ids = handle.params.get("photo_ids")
    changed, skipped, failed = 0, 0, []
    with fakes.lock():
        lib = fakes.library()
        targets = ids if ids is not None else sorted(lib.photos)
        for pid in targets:
            p = lib.photos.get(pid)
            if p is None:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
                continue
            if _confirmed(p) or p.date_score is None:
                skipped += 1
                continue
            level = level_for(p.date_score, p.precision, p.date_level == 4, w)
            if level != p.date_level:
                p.date_level = level
                changed += 1
    handle.progress(len(targets), len(targets))
    return {"changed": changed, "failed": failed, "skipped": skipped, "rules_version": RULES_VERSION}


def _submit_rescore(ctx: RequestContext, params: dict) -> JobId:
    runtime.jobs().register("rescore", _rescore_handler)
    return runtime.jobs().submit(ctx, "rescore", params)


def set_score_weights(ctx: RequestContext, weights: ScoreWeights) -> ScoreWeightsSaved:
    new = _check_weights(weights)
    if new == _state["weights"]:
        return {"weights": copy.deepcopy(new), "rescore_job_id": None}
    _state["weights"] = new
    return {"weights": copy.deepcopy(new), "rescore_job_id": _submit_rescore(ctx, {"photo_ids": None})}


def _profiles() -> list[ScoreProfile]:
    std: ScoreProfile = {"name": "Standard", "weights": copy.deepcopy(STANDARD), "is_standard": True}
    return [std] + sorted(copy.deepcopy(_state["profiles"]), key=lambda pr: pr["name"].lower())


def list_score_profiles(ctx: RequestContext, cursor: str | None = None,
                        page_size: int | None = None) -> Page[ScoreProfile]:
    return _page(_profiles(), cursor, page_size)


def create_score_profile(ctx: RequestContext, name: str, weights: ScoreWeights | None = None) -> ScoreProfile:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a profile needs a name")
    name = name.strip()
    if len(name) > 60:
        raise invalid("name", "a name can have at most 60 characters")
    w = _check_weights(weights) if weights is not None else copy.deepcopy(_state["weights"])
    if any(pr["name"].lower() == name.lower() for pr in _profiles()):
        raise ServiceError(ErrorCode.CONFLICT, f"a profile called {name} already exists", {"name": name})
    profile: ScoreProfile = {"name": name, "weights": w, "is_standard": False}
    _state["profiles"].append(profile)
    return copy.deepcopy(profile)


def delete_score_profile(ctx: RequestContext, name: str) -> ScoreProfile:
    if isinstance(name, str) and name.strip().lower() == "standard":
        raise ServiceError(ErrorCode.CONFLICT, "the standard profile cannot be deleted")
    for i, pr in enumerate(_state["profiles"]):
        if isinstance(name, str) and pr["name"].lower() == name.strip().lower():
            return _state["profiles"].pop(i)
    raise not_found("score profile", name)


def start_rescore(ctx: RequestContext, session_id: SessionId | None = None,
                  photo_ids: list[PhotoId] | None = None) -> JobId:
    if session_id is not None and photo_ids is not None:
        raise invalid("session_id", "give a session or photos, not both")
    if photo_ids is not None and not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if session_id is not None and session_id != SESSION_ID:
        raise not_found("import session", session_id)
    return _submit_rescore(ctx, {"photo_ids": list(dict.fromkeys(photo_ids)) if photo_ids else None,
                                 "session_id": session_id})


def find_clock_shift_batches(ctx: RequestContext, session_id: SessionId | None = None,
                             cursor: str | None = None, page_size: int | None = None) -> Page[ClockShiftBatch]:
    if session_id is not None and session_id != SESSION_ID:
        raise not_found("import session", session_id)
    lib = fakes.library()
    venice = [p.photo_id for p in lib.photos.values() if p.camera == "iPhone 13" and not _confirmed(p)]
    batches: list[ClockShiftBatch] = []
    if venice:
        batches.append({"batch_id": "iphone13-100apple-p1h", "camera": "iPhone 13", "folder": "Phone/DCIM/100APPLE",
                        "shift": {"hours": 1}, "reference": "gps", "photo_count": len(venice),
                        "sample_photo_ids": venice[:6]})
    return _page(batches, cursor, page_size)


def get_review_accuracy(ctx: RequestContext) -> list[LevelAccuracy]:
    sample = {1: (38, 37), 2: (120, 104), 3: (210, 121), 4: (17, 6), 5: (0, 0)}
    return [{"level": lv, "decided": d, "accepted_unchanged": a, "rate": round(a / d, 3) if d else None}
            for lv, (d, a) in sample.items()]


# --- Engine-only functions (CC-001): stand-ins do nothing and report nothing left. ---


def run_score_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]


def _check_archive_handler(handle) -> dict:  # type: ignore[no-untyped-def]
    """Every sample file reads back as it was filed; one change waits to be written (CC-079)."""
    total = len(fakes.library().photos)
    handle.progress(total, total)
    checks = handle.params.get("checks") or list(_LIBRARY_CHECKS)
    lines = [{"check": c, "name": _LIBRARY_NAMES[c], "outcome": "not_available" if c == "live_photos" else
              ("found" if c == "in_files" else "all_good"),
              "summary": "Not available yet" if c == "live_photos" else "Checked"} for c in checks]
    findings = [{"finding_id": "in_files:waiting", "check": "in_files", "kind": "changes_waiting",
                 "title": "1 photo has changes waiting to be written into the files", "detail": "Waiting: tags.",
                 "count": 1, "photo_ids": [], "examples": [], "fix": "Write them into the files",
                 "what_to_do": None}] if "in_files" in checks else []
    return {"changed": 0, "failed": [], "checked": total, "missing": 0, "changed_files": 0, "unreachable": 0,
            "checks": lines, "findings": findings, "all_good": not findings}


_LIBRARY_CHECKS = ("files", "in_files", "live_photos", "complete", "counts")
_LIBRARY_NAMES = {"files": "Files are safe", "in_files": "Your changes are in the files",
                  "live_photos": "Live Photos are paired", "complete": "Nothing missing, nothing extra",
                  "counts": "Counts agree"}


def start_check_archive(ctx: RequestContext, checks: list | None = None) -> JobId:  # type: ignore[type-arg]
    if checks is not None and (not isinstance(checks, list) or not checks
                               or any(c not in _LIBRARY_CHECKS for c in checks)):
        raise ServiceError(ErrorCode.INVALID_INPUT, "choose some of the checks", {"field": "checks"})
    running = runtime.jobs().list_jobs(ctx, job_type="check_archive", page_size=20)["items"]
    if any(j["state"] in ("queued", "running", "paused", "cancelling") for j in running):
        raise ServiceError(ErrorCode.CONFLICT, "Check my library is already running")
    runtime.jobs().register("check_archive", _check_archive_handler, resumable=True)
    return runtime.jobs().submit(ctx, "check_archive", {"checks": checks or list(_LIBRARY_CHECKS)})


def start_library_fix(ctx: RequestContext, job_id: JobId, finding_id: str) -> dict:  # type: ignore[type-arg]
    job = runtime.jobs().get_job(ctx, job_id)
    if job["type"] != "check_archive":
        raise ServiceError(ErrorCode.INVALID_INPUT, "not a run of Check my library", {"field": "job_id"})
    for f in (job["result"] or {}).get("findings", []):
        if f["finding_id"] == finding_id:
            if f["fix"] is None:
                raise ServiceError(ErrorCode.PRECONDITION_FAILED, f["what_to_do"] or "cannot be fixed here")
            return {"finding_id": finding_id, "done": True, "job_id": None, "message": "Writing 1 photo into its file."}
    raise ServiceError(ErrorCode.NOT_FOUND, "that finding is not in this check", {"finding_id": finding_id})
