"""C11 stand-in: Needs review served from the shared sample library.

Follows every rule in service.py (statuses, decisions counted only when they
change something, per-photo failures, one Undo per decision, related photos
and clues never applied). Review state lives in this module; decided dates are
written through to the sample photos so every grid shows them. The evidence
comes from core.dates.service.
"""
from __future__ import annotations

import calendar
import copy
import re
from collections import Counter
from datetime import date as _date, datetime, timedelta
from typing import Literal

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, feature_off, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, JobId, Page, PhotoId
import core.dates.service as dates
from core.dates.service import TimeShift
from core.db.connection import utc_now
from core.review.service import (ClueKind, DateAnswer, DateClue, DateReview, GroupBy, MadeOld, RelatedGroup, ReviewCounts,
                                 ReviewFilter, ReviewGroup, ReviewPhoto, ReviewSort, TimeShiftPreview)
from core.shared import fakes, features, runtime

MAX_IDS = 10_000
SESSION_ID = "2026-11-30_001"
QUEUE_LEVEL = {"quick_review": 2, "needs_review": 3, "problems": 4, "no_idea": 5}
QUEUES = (*QUEUE_LEVEL, "before_1900", "spot_check")
GROUP_BYS = ("folder", "camera_batch", "tag_or_album", "import_session", "duplicate_group", "time")
SORTS = ("lowest_score", "most_reliable_folder")
FLAGS = ("midnight", "lone_date", "batch_stamped_time", "stale_sidecar", "sidecar_date_from_modified",
         "unset_clock", "impossible_date", "outlier")
CLUE_KINDS = ("tag_or_album", "gps_nearby", "folder", "copies", "prior_revision")
FILTER_KEYS = set(ReviewFilter.__annotations__)
SHIFT_PARTS = ("years", "months", "days", "hours", "minutes", "seconds")
ALLOWED_PARTS = {"year": {"years"}, "month": {"years", "months"}, "day": {"years", "months", "days"},
                 "time": set(SHIFT_PARTS)}
PARTIAL_CONFIRMED_SCORE = 89   # D-29: confirmed, but below Level 1

RELIABILITY = {"D:/Cards/2019 Tuscany": 0.97, "Phone/DCIM/100APPLE": 0.875, "E:/Scans/Lake house 1987": 0.75,
               "F:/Old laptop/Pictures": 0.5}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")

_st: dict = {}


def _entry(p: fakes.FakePhoto, status: str, **kw) -> dict:  # type: ignore[no-untyped-def]
    e = {"status": status, "level": p.date_level, "score": p.date_score, "flags": [], "before_1900": False,
         "suggested": {"value": p.taken, "precision": p.precision, "is_limit": False} if p.taken else None}
    e.update(kw)
    return e


def _reset() -> None:
    lib = fakes.library()
    entries = {pid: _entry(p, "Pending") for pid, p in lib.photos.items() if p.review_status == "Pending"}
    entries[43]["suggested"] = {"value": "2009-03-01", "precision": "day", "is_limit": True}
    entries[43]["flags"] = ["lone_date"]
    entries[42].update(suggested={"value": "1898", "precision": "year", "is_limit": False}, before_1900=True)
    entries[20] = _entry(lib.photos[20], "Pending", level=4, score=88, flags=["unset_clock"])
    for pid in (5, 25):
        entries[pid] = _entry(lib.photos[pid], "Approved")
    _st.clear()
    _st.update(entries=entries, spot={5, 25}, rate=200, undo=[], decisions={})


_reset()
fakes.on_reset(_reset)


# -- helpers -----------------------------------------------------------------
def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def _check_ids(photo_ids: list[PhotoId]) -> list[PhotoId]:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    return list(dict.fromkeys(photo_ids))


def _fail(pid: int, code: ErrorCode, reason: str) -> Failure:
    return Failure(id=pid, code=str(code), reason=reason)


def _summary(p: fakes.FakePhoto) -> dict:
    s = dict(fakes.summary(p))
    e = _st["entries"].get(p.photo_id)
    if e:
        s["review_status"], s["date_level"] = e["status"], e["level"]
    return s


def _taken(value: str | None, precision: str | None, source: str = "camera", is_limit: bool = False) -> dict | None:
    if not value:
        return None
    t = {"value": value, "precision": precision or "day", "source": source}
    if is_limit:
        t["is_limit"] = True
    return t


def _will_get(e: dict | None) -> dict | None:
    s = e and e["suggested"]
    return _taken(s["value"], s["precision"], "folder", s["is_limit"]) if s else None


def _pretty(value: str, precision: str) -> str:
    if precision == "year":
        return value[:4]
    if precision == "month":
        return f"{MONTHS[int(value[5:7]) - 1]} {value[:4]}"
    return f"{int(value[8:10])} {MONTHS[int(value[5:7]) - 1]} {value[:4]}"


def _question(s: dict | None) -> str:
    if not s:
        return "When was it taken? Enter a day, a month or a year, or No date"
    if s["is_limit"]:
        return f"It was taken before {_pretty(s['value'], s['precision'])}. Is one of these clues right?"
    return f"Is {_pretty(s['value'], s['precision'])} right?"


def _in_queue(pid: int, e: dict, queue: str) -> bool:
    if queue == "spot_check":
        return pid in _st["spot"]
    if e["status"] != "Pending":
        return False
    if queue == "before_1900":
        return e["before_1900"]
    return e["level"] == QUEUE_LEVEL[queue]


def _check_filter(f: ReviewFilter | None) -> dict:
    if f is None:
        return {}
    if not isinstance(f, dict) or set(f) - FILTER_KEYS:
        raise invalid("filter", f"unknown filter keys: {sorted(set(f) - FILTER_KEYS) if isinstance(f, dict) else f}")
    if "queue" in f and f["queue"] not in QUEUES:
        raise invalid("filter.queue", "unknown queue")
    if any(lv not in (1, 2, 3, 4, 5) for lv in f.get("levels", [])):
        raise invalid("filter.levels", "levels are 1 to 5")
    if any(fl not in FLAGS for fl in f.get("flags", [])):
        raise invalid("filter.flags", "unknown flag")
    for k in ("score_min", "score_max"):
        if k in f and not (isinstance(f[k], int) and 0 <= f[k] <= 100):
            raise invalid(f"filter.{k}", "must be 0 to 100")
    if "filter_id" in f and f["filter_id"] not in fakes.library().saved_filters:
        raise not_found("saved filter", f["filter_id"])
    return dict(f)


def _matches(pid: int, e: dict, f: dict) -> bool:
    p = fakes.library().photos.get(pid)
    if p is None:
        return False
    queue = f.get("queue")
    if queue:
        if not _in_queue(pid, e, queue):
            return False
    elif e["status"] not in f.get("review_statuses", ["Pending"]):
        return False
    score = e["score"] if e["score"] is not None else 0
    checks = [
        not f.get("levels") or e["level"] in f["levels"],
        score >= f.get("score_min", 0) and score <= f.get("score_max", 100),
        "conflict" not in f or (e["level"] == 4) == f["conflict"],
        not f.get("flags") or bool(set(f["flags"]) & set(e["flags"])),
        RELIABILITY.get(p.folder, 0.5) >= f.get("folder_reliability_min", 0.0),
        "related_min" not in f or _related_count(p) >= f["related_min"],
        "camera" not in f or p.camera == f["camera"],
        "source_root_id" not in f or f["source_root_id"] == 1,
        "session_id" not in f or f["session_id"] == SESSION_ID,
        "accepted_by" not in f or False,
        not f.get("status_keywords") or any(k.lower() in t.lower().split("|") for k in f["status_keywords"]
                                            for t in p.tags),
    ]
    return all(checks)


def _related_count(p: fakes.FakePhoto) -> int:
    return sum(1 for o in fakes.library().photos.values() if o.folder == p.folder and o.taken)


def _candidates(f: dict) -> list[int]:
    return [pid for pid, e in _st["entries"].items() if _matches(pid, e, f)]


def _group_key(p: fakes.FakePhoto, e: dict, group_by: str) -> tuple[str, str]:
    if group_by == "folder":
        return p.folder, p.folder.rstrip("/").split("/")[-1]
    if group_by == "camera_batch":
        cam = p.camera or "Unknown camera"
        day = (p.taken or "")[:10] or "no date"
        return f"{cam}|{day}", f"{cam}, {day}"
    if group_by == "tag_or_album":
        tag = sorted(p.tags)[0] if p.tags else ""
        return tag, tag.replace("|", " › ") if tag else "No tag or album"
    if group_by == "import_session":
        return SESSION_ID, f"Import {SESSION_ID}"
    if group_by == "duplicate_group":
        return str(p.photo_id), "Not in a duplicate group"
    day = (p.taken or (e["suggested"] or {}).get("value") or "")[:10]
    return day, day or "No date"


def _order(pids: list[int], sort: str) -> list[int]:
    lib, ents = fakes.library(), _st["entries"]
    if sort == "most_reliable_folder":
        return sorted(pids, key=lambda i: (-RELIABILITY.get(lib.photos[i].folder, 0.5), i))
    return sorted(pids, key=lambda i: (ents[i]["score"] if ents[i]["score"] is not None else -1, i))


# -- counts, groups, photos ----------------------------------------------------
def get_review_counts(ctx: RequestContext) -> ReviewCounts:
    counts = {q: 0 for q in QUEUES}
    anywhere = set()
    for pid, e in _st["entries"].items():
        for q in QUEUES:
            if _in_queue(pid, e, q):
                counts[q] += 1
                anywhere.add(pid)
    return {**counts, "total": len(anywhere)}  # type: ignore[typeddict-item]


def list_review_groups(ctx: RequestContext, filter: ReviewFilter | None = None, group_by: GroupBy = "folder",
                       sort: ReviewSort = "lowest_score", cursor: str | None = None,
                       page_size: int | None = None) -> Page[ReviewGroup]:
    if group_by not in GROUP_BYS:
        raise invalid("group_by", "unknown grouping")
    if sort not in SORTS:
        raise invalid("sort", "unknown sort")
    f = _check_filter(filter)
    lib, ents = fakes.library(), _st["entries"]
    groups: dict[str, dict] = {}
    for pid in _candidates(f):
        key, heading = _group_key(lib.photos[pid], ents[pid], group_by)
        groups.setdefault(key, {"heading": heading, "pids": []})["pids"].append(pid)
    rows = []
    for key, g in groups.items():
        sugg = Counter((ents[i]["suggested"]["value"], ents[i]["suggested"]["precision"], ents[i]["suggested"]["is_limit"])
                       for i in g["pids"] if ents[i]["suggested"]).most_common(1)
        s = {"value": sugg[0][0][0], "precision": sugg[0][0][1], "is_limit": sugg[0][0][2]} if sugg else None
        scores = [ents[i]["score"] for i in g["pids"] if ents[i]["score"] is not None]
        folders = {lib.photos[i].folder for i in g["pids"]}
        rows.append({"group_id": encode_cursor({"g": group_by, "k": key}), "group_by": group_by,
                     "heading": g["heading"], "photo_count": len(g["pids"]), "suggested": _will_get({"suggested": s}),
                     "question": _question(s), "lowest_score": min(scores) if scores else None,
                     "folder_reliability": RELIABILITY.get(folders.pop(), 0.5) if len(folders) == 1 else None,
                     "shift": None})
    if sort == "most_reliable_folder":
        rows.sort(key=lambda r: (-(r["folder_reliability"] or 0), r["heading"]))
    else:
        rows.sort(key=lambda r: (r["lowest_score"] if r["lowest_score"] is not None else -1, r["heading"]))
    return _page(rows, cursor, page_size)


def list_review_photos(ctx: RequestContext, group_id: str | None = None, filter: ReviewFilter | None = None,
                       sort: ReviewSort = "lowest_score", cursor: str | None = None,
                       page_size: int | None = None) -> Page[ReviewPhoto]:
    if sort not in SORTS:
        raise invalid("sort", "unknown sort")
    f = _check_filter(filter)
    lib, ents = fakes.library(), _st["entries"]
    pids = _candidates(f)
    if group_id is not None:
        g = decode_cursor(group_id) if group_id else None
        if not g or g.get("g") not in GROUP_BYS or "k" not in g:
            raise invalid("group_id", "not a review group")
        pids = [i for i in pids if _group_key(lib.photos[i], ents[i], g["g"])[0] == g["k"]]
        if not pids:
            raise not_found("review group", group_id)
    rows = []
    for pid in _order(pids, sort):
        p, e = lib.photos[pid], ents[pid]
        rows.append({"photo": _summary(p), "current": _taken(p.taken, p.precision), "will_get": _will_get(e),
                     "date_score": e["score"], "date_level": e["level"], "flags": list(e["flags"])})
    return _page(rows, cursor, page_size)


def get_date_review(ctx: RequestContext, photo_id: PhotoId) -> DateReview:
    p = fakes.get_photo(photo_id)
    e = _st["entries"].get(photo_id)
    evidence = dates.get_date_evidence(ctx, photo_id)
    s = e["suggested"] if e else ({"value": p.taken, "precision": p.precision, "is_limit": False} if p.taken else None)
    if e is None or e["status"] not in ("Pending",) and photo_id not in _st["spot"]:
        issue, question, why = "none", "Nothing to decide", "The date is settled."
    elif photo_id in _st["spot"]:
        issue, question, why = "spot_check", _question(s), "A random check of a date the app accepted on its own."
    elif e["before_1900"]:
        issue, question, why = "before_1900", "Is this year right?", "Dates before 1900 always need a person."
    elif e["level"] == 4:
        issue, question, why = "dates_disagree", "Which date is right?", "The dates found disagree."
    elif s is None:
        issue, question, why = "nothing_says_when", _question(None), "Nothing in or around the file gives a date."
    elif s["is_limit"] or not p.taken:
        issue, question, why = "clues_only", _question(s), "The photo has no date of its own, only clues."
    else:
        issue, question, why = "quick_look", "Is this right?", "The date is weak or only a month or year."
    answers = []
    for r in evidence["dates_found"]:
        if r["role"] == "candidate":
            answers.append({"evidence_id": r["evidence_id"], "label": r["label"],
                            "date": {"value": r["value"], "precision": r["precision"], "source": r["family"]},
                            "is_suggestion": bool(s and r["value"] == s["value"])})
    if s and not s["is_limit"] and not any(a["is_suggestion"] for a in answers):
        answers.insert(0, {"evidence_id": None, "label": "Suggested", "is_suggestion": True,
                           "date": _taken(s["value"], s["precision"], "folder")})
    dec = _st["decisions"].get(photo_id)
    sidecars = [{"file_name": p.file_name.rsplit(".", 1)[0] + ".aae", "kind": "aae", "strength": "locked",
                 "stale": False}] if p.camera == "iPhone 13" else []
    return {"photo": _summary(p), "issue": issue, "question": question, "why": why,  # type: ignore[typeddict-item]
            "suggested": _will_get({"suggested": s}), "answers": answers,
            "date_score": e["score"] if e else p.date_score, "date_level": e["level"] if e else p.date_level,
            "review_status": e["status"] if e else p.review_status, "flags": list(e["flags"]) if e else [],
            "in_spot_check": photo_id in _st["spot"], "sidecars": sidecars, "evidence": evidence,
            "last_decision": {k: dec[k] for k in ("kind", "user_id", "decided", "replaced")} if dec else None}


# -- decisions -----------------------------------------------------------------
def _photo(pid: int) -> fakes.FakePhoto | None:
    """The photo in the library, or waiting for approval (CC-088)."""
    w = fakes.waiting.get(pid)
    return fakes.library().photos.get(pid) or (w["photo"] if w else None)


def _snapshot(pid: int) -> tuple:
    p = _photo(pid)
    w = fakes.waiting.get(pid)
    return (pid, (p.taken, p.precision, p.date_score, p.date_level, p.review_status),
            copy.deepcopy(_st["entries"].get(pid)), pid in _st["spot"], copy.deepcopy(_st["decisions"].get(pid)),
            {"reason": w["reason"]} if w else None)


def _decide_waiting(pid: int, value: str | None, precision: str | None) -> bool:
    """A decision about a photo waiting for approval: its date is settled and it goes on waiting (CC-088)."""
    w = fakes.waiting[pid]
    p = w["photo"]
    if (p.taken, p.precision, p.date_score) == (value, precision, 100):
        return False
    p.taken, p.precision, p.date_score, p.date_level, p.review_status = value, precision, 100, 1, None
    w["reason"] = None
    return True


def _check_answer(d: DateAnswer) -> DateAnswer:
    if not isinstance(d, dict) or d.get("precision") not in ("year", "month", "day") or not isinstance(d.get("value"), str):
        raise invalid("date", "give a value at year, month or day precision")
    pattern = {"year": r"\d{4}", "month": r"\d{4}-\d{2}", "day": r"\d{4}-\d{2}-\d{2}"}[d["precision"]]
    v = d["value"].strip()
    if not re.fullmatch(pattern, v):
        raise invalid("date", f"{v} is not a {d['precision']}")
    y, m, dd = int(v[:4]), int(v[5:7]) if len(v) > 4 else 1, int(v[8:10]) if len(v) > 7 else 1
    try:
        when = _date(y, m, dd)
    except ValueError:
        raise invalid("date", f"{v} is not a real date") from None
    if y < 1000:
        raise invalid("date", "the year must be 1000 or later")
    if when > _date.today():
        raise invalid("date", "the date is in the future")
    return {"value": v, "precision": d["precision"]}


def _apply_date(ctx: RequestContext, pid: int, value: str, precision: str, status: str, kind: str,
                fix: tuple, undo: list) -> bool:
    lib = fakes.library()
    if pid not in lib.photos:
        snap = _snapshot(pid)
        if not _decide_waiting(pid, value, precision):
            return False
        undo.append(snap)
        _st["decisions"][pid] = {"kind": kind, "user_id": ctx.user_id, "decided": utc_now(), "replaced": "Pending",
                                 "fix": fix}
        return True
    p = lib.photos[pid]
    e = _st["entries"].get(pid)
    score, level = (100, 1) if precision in ("day", "time") else (PARTIAL_CONFIRMED_SCORE, 2)   # D-29
    if (p.taken, p.precision, p.date_score) == (value, precision, score) and e and e["status"] == status \
            and pid not in _st["spot"]:
        return False
    undo.append(_snapshot(pid))
    replaced = f"{p.taken} ({e['status'] if e else 'accepted at import'})" if p.taken else "no date"
    p.taken, p.precision, p.date_score, p.date_level, p.review_status = value, precision, score, level, status
    if e is None:
        e = _st["entries"][pid] = _entry(p, status)
    e.update(status=status, level=level, score=score, before_1900=False)
    _st["spot"].discard(pid)
    _st["decisions"][pid] = {"kind": kind, "user_id": ctx.user_id, "decided": utc_now(), "replaced": replaced,
                             "fix": fix}
    return True


def set_taken_date(ctx: RequestContext, photo_ids: list[PhotoId], date: DateAnswer | None = None,
                   use_suggestion: bool = False, evidence_id: int | None = None) -> BatchResult:
    ids = _check_ids(photo_ids)
    if sum((date is not None, bool(use_suggestion), evidence_id is not None)) != 1:
        raise invalid("date", "give exactly one of: a date, use_suggestion, or evidence_id")
    answer = _check_answer(date) if date is not None else None
    lib = fakes.library()
    chosen = None
    if evidence_id is not None:
        if len(ids) != 1:
            raise invalid("evidence_id", "a date found can only be chosen for one photo")
        if ids[0] in lib.photos:
            rows = dates.get_date_evidence(ctx, ids[0])["dates_found"]
            row = next((r for r in rows if r["evidence_id"] == evidence_id), None)
            if row is None:
                raise not_found("date found", evidence_id)
            if row["role"] != "candidate":
                raise invalid("evidence_id", "that date is only a limit or was ignored")
            chosen = row
    changed, failed, undo = 0, [], []
    with fakes.lock():
        for pid in ids:
            if _photo(pid) is None:
                failed.append(_fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
                continue
            if answer:
                v, prec, status, kind = answer["value"], answer["precision"], "Corrected", "date"
            elif chosen:
                v, prec, status, kind = chosen["value"], chosen["precision"], "Approved", "evidence"
            else:
                e = _st["entries"].get(pid)
                own = _photo(pid)
                s = e["suggested"] if e else ({"value": own.taken, "precision": own.precision,
                                               "is_limit": False} if own.taken else None)
                if not s:
                    failed.append(_fail(pid, ErrorCode.CONFLICT, "there is no suggested date"))
                    continue
                if s["is_limit"]:
                    failed.append(_fail(pid, ErrorCode.CONFLICT, "the suggestion is only a 'before' limit"))
                    continue
                v, prec, status, kind = s["value"], s["precision"], "Approved", "suggestion"
            if _apply_date(ctx, pid, v, prec, status, kind, ("date", {"value": v, "precision": prec}), undo):
                changed += 1
        if undo:
            _st["undo"].append({"user_id": ctx.user_id, "entries": undo})
    return {"changed": changed, "failed": failed}


def set_no_date(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    ids = _check_ids(photo_ids)
    lib = fakes.library()
    changed, failed, undo = 0, [], []
    with fakes.lock():
        for pid in ids:
            p = lib.photos.get(pid)
            if p is None and pid in fakes.waiting:
                failed.append(_fail(pid, ErrorCode.CONFLICT,
                                    "the photo is waiting for approval: choose Date unknown, No idea at all"))
                continue
            if p is None:
                failed.append(_fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
                continue
            e = _st["entries"].get(pid)
            if p.taken and (p.date_score == 100 or pid in _st["decisions"]):
                failed.append(_fail(pid, ErrorCode.CONFLICT, "the photo has a date you confirmed"))
                continue
            if e and e["status"] == "NoDate":
                continue
            undo.append(_snapshot(pid))
            p.taken, p.precision, p.review_status = None, None, "NoDate"
            if e is None:
                e = _st["entries"][pid] = _entry(p, "NoDate")
            e.update(status="NoDate", before_1900=False)
            _st["spot"].discard(pid)
            _st["decisions"][pid] = {"kind": "no_date", "user_id": ctx.user_id, "decided": utc_now(),
                                     "replaced": "Pending", "fix": ("no_date", None)}
            changed += 1
        if undo:
            _st["undo"].append({"user_id": ctx.user_id, "entries": undo})
    return {"changed": changed, "failed": failed}


def set_date_unknown(ctx: RequestContext, photo_ids: list[PhotoId], about: str) -> BatchResult:
    ids = _check_ids(photo_ids)
    if about not in ("before_1900", "before_1950", "no_idea"):
        raise invalid("about", "before_1900, before_1950 or no_idea")
    lib = fakes.library()
    changed, failed, undo = 0, [], []
    with fakes.lock():
        for pid in ids:
            p = _photo(pid)
            if p is None:
                failed.append(_fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
                continue
            undo.append(_snapshot(pid))
            value = None if about == "no_idea" else (p.taken if (p.taken or "")[:4] == "1900" else "1900")
            precision = None if value is None else (p.precision if value == p.taken else "year")
            status = "NoDate" if value is None else "Corrected"
            p.taken, p.precision, p.date_score, p.date_level, p.review_status = value, precision, 100, 1, status
            p.date_unknown = about
            if pid in fakes.waiting:
                p.review_status, fakes.waiting[pid]["reason"] = None, None
            e = _st["entries"].get(pid)
            if e is not None:
                e.update(status=status, before_1900=False)
            _st["spot"].discard(pid)
            _st["decisions"][pid] = {"kind": "date_unknown", "user_id": ctx.user_id, "decided": utc_now(),
                                     "replaced": "Pending", "fix": ("date_unknown", about)}
            changed += 1
        if undo:
            _st["undo"].append({"user_id": ctx.user_id, "entries": undo})
    return {"changed": changed, "failed": failed}


def _check_shift(shift: TimeShift) -> dict:
    if not isinstance(shift, dict) or set(shift) - set(SHIFT_PARTS):
        raise invalid("shift", "parts are years, months, days, hours, minutes and seconds")
    for k, v in shift.items():
        if not isinstance(v, int) or isinstance(v, bool):
            raise invalid(f"shift.{k}", "must be a whole number")
    if not any(shift.values()):
        raise invalid("shift", "the shift moves nothing")
    return {k: v for k, v in shift.items() if v}


def shift_value(value: str, precision: str, shift: dict) -> str:
    """Move a date by a shift at its own precision. ValueError when the shift is finer than the date."""
    if set(shift) - ALLOWED_PARTS[precision]:
        raise ValueError(f"the date is only a {precision}")
    y, m = int(value[:4]), int(value[5:7]) if len(value) > 4 else 1
    d = int(value[8:10]) if len(value) > 7 else 1
    hh, mm, ss = (int(value[11:13]), int(value[14:16]), int(value[17:19])) if precision == "time" else (0, 0, 0)
    total = y * 12 + (m - 1) + shift.get("years", 0) * 12 + shift.get("months", 0)
    y, m = divmod(total, 12)
    m += 1
    d = min(d, calendar.monthrange(y, m)[1])
    dt = datetime(y, m, d, hh, mm, ss) + timedelta(days=shift.get("days", 0), hours=shift.get("hours", 0),
                                                   minutes=shift.get("minutes", 0), seconds=shift.get("seconds", 0))
    return {"year": f"{dt:%Y}", "month": f"{dt:%Y-%m}", "day": f"{dt:%Y-%m-%d}",
            "time": f"{dt:%Y-%m-%dT%H:%M:%S}"}[precision]


def _plan_shift(ids: list[int], shift: dict) -> tuple[list[tuple[int, str]], list[Failure]]:
    ok, failed = [], []
    for pid in ids:
        p = fakes.library().photos.get(pid)
        if p is None:
            failed.append(_fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
        elif not p.taken:
            failed.append(_fail(pid, ErrorCode.CONFLICT, "the photo has no date to shift"))
        else:
            try:
                ok.append((pid, shift_value(p.taken, p.precision or "day", shift)))
            except ValueError as exc:
                failed.append(_fail(pid, ErrorCode.CONFLICT, str(exc)))
    return ok, failed


def preview_time_shift(ctx: RequestContext, photo_ids: list[PhotoId], shift: TimeShift,
                       cursor: str | None = None, page_size: int | None = None) -> TimeShiftPreview:
    ids = _check_ids(photo_ids)
    ok, failed = _plan_shift(ids, _check_shift(shift))
    lib = fakes.library()
    rows = [{"photo_id": pid, "old": _taken(lib.photos[pid].taken, lib.photos[pid].precision),
             "new": _taken(new, lib.photos[pid].precision, "operator")} for pid, new in ok]
    return {"rows": _page(rows, cursor, page_size), "count": len(rows), "failed": failed}


def _time_shift_handler(handle) -> dict:  # type: ignore[no-untyped-def]
    ids, shift = handle.params["photo_ids"], handle.params["shift"]
    with fakes.lock():
        ok, failed = _plan_shift(ids, shift)
        undo: list = []
        changed = sum(_apply_date(handle.ctx, pid, new, fakes.library().photos[pid].precision or "day", "Corrected",
                                  "time_shift", ("shift", shift), undo) for pid, new in ok)
        if undo:
            _st["undo"].append({"user_id": handle.ctx.user_id, "entries": undo})
    handle.progress(len(ids), len(ids))
    return {"changed": changed, "failed": failed}


def start_time_shift(ctx: RequestContext, photo_ids: list[PhotoId], shift: TimeShift) -> JobId:
    ids = _check_ids(photo_ids)
    s = _check_shift(shift)
    runtime.jobs().register("time_shift", _time_shift_handler)
    return runtime.jobs().submit(ctx, "time_shift", {"photo_ids": ids, "shift": s})


def find_related_photos(ctx: RequestContext, photo_id: PhotoId, cursor: str | None = None,
                        page_size: int | None = None) -> Page[RelatedGroup]:
    p = fakes.get_photo(photo_id)
    dec = _st["decisions"].get(photo_id)
    if not dec or dec["fix"][0] not in ("date", "shift"):
        raise ServiceError(ErrorCode.CONFLICT, "the photo has no date decision yet", {"photo_id": photo_id})
    lib, ents = fakes.library(), _st["entries"]
    groups: list[RelatedGroup] = []
    kind, fix = dec["fix"]
    if kind == "date":
        same = [i for i, o in lib.photos.items() if i != photo_id and o.folder == p.folder and not o.taken
                and ents.get(i, {}).get("status", "Pending") == "Pending"][:1000]
        if same:
            groups.append({"kind": "same_original_folder", "photo_ids": same, "date": dict(fix), "shift": None,  # type: ignore[typeddict-item]
                           "heading": f"{len(same)} other undated photos from {p.folder.rstrip('/').split('/')[-1]}"})
    else:
        day = (p.taken or "")[:10]
        same = [i for i, o in lib.photos.items() if i != photo_id and p.camera and o.camera == p.camera
                and (o.taken or "")[:10] == day and _st["decisions"].get(i) is None][:1000]
        if same:
            groups.append({"kind": "same_camera_same_day", "photo_ids": same, "date": None, "shift": dict(fix),  # type: ignore[typeddict-item]
                           "heading": f"{len(same)} other photos from the {p.camera} that day"})
    return _page(groups, cursor, page_size)


def find_date_clues(ctx: RequestContext, photo_id: PhotoId, kind: ClueKind, cursor: str | None = None,
                    page_size: int | None = None) -> Page[DateClue]:
    if kind not in CLUE_KINDS:
        raise invalid("kind", "unknown kind of clue")
    p = fakes.get_photo(photo_id)
    lib = fakes.library()
    others = [o for i, o in sorted(lib.photos.items()) if i != photo_id and o.taken]
    clues: list[DateClue] = []
    if kind == "gps_nearby":
        if not features.is_on(runtime.db(), "map_places"):
            raise feature_off("map_places")
        if p.latlon:
            for o in others:
                if o.latlon and abs(o.latlon[0] - p.latlon[0]) < 0.05 and abs(o.latlon[1] - p.latlon[1]) < 0.05:
                    clues.append({"kind": kind, "label": f"Taken nearby: {o.file_name}", "photo_id": o.photo_id,
                                  "date": _taken(o.taken, o.precision), "warning": None})
    elif kind == "tag_or_album":
        for tag in sorted(p.tags):
            tagged = [o for o in others if tag in o.tags]
            if tagged:
                years = {o.taken[:4] for o in tagged}
                first = min(tagged, key=lambda o: o.taken)
                clues.append({"kind": kind, "label": f"Tagged {tag.replace('|', ' › ')}", "photo_id": first.photo_id,
                              "date": _taken(first.taken, first.precision),
                              "warning": f"This tag is on photos from {len(years)} different years"
                              if len(years) > 1 else None})
    elif kind == "folder":
        for o in others:
            if o.folder == p.folder:
                clues.append({"kind": kind, "label": f"Same folder: {o.file_name}", "photo_id": o.photo_id,
                              "date": _taken(o.taken, o.precision), "warning": None})
    return _page(clues, cursor, page_size)


# -- spot-check, statuses, undo ------------------------------------------------
def get_spot_check_rate(ctx: RequestContext) -> int:
    return _st["rate"]


def set_spot_check_rate(ctx: RequestContext, rate: int) -> int:
    if not isinstance(rate, int) or isinstance(rate, bool) or not 0 <= rate <= 100_000:
        raise invalid("rate", "must be 0 (off) or 1 in 1 to 100,000")
    _st["rate"] = rate
    return rate


def remove_from_spot_check(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> BatchResult:
    ids = sorted(_st["spot"]) if photo_ids is None else _check_ids(photo_ids)
    changed, failed, undo = 0, [], []
    with fakes.lock():
        for pid in ids:
            if pid not in fakes.library().photos:
                failed.append(_fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
            elif pid in _st["spot"]:
                undo.append(_snapshot(pid))
                _st["spot"].discard(pid)
                changed += 1
        if undo:
            _st["undo"].append({"user_id": ctx.user_id, "entries": undo})
    return {"changed": changed, "failed": failed}


def run_set_review_status(ctx: RequestContext, photo_ids: list[PhotoId],
                          status: Literal["Reorganized", "Archived"]) -> BatchResult:
    if status not in ("Reorganized", "Archived"):
        raise invalid("status", "only Reorganized or Archived")
    ids = _check_ids(photo_ids)
    changed, failed = 0, []
    with fakes.lock():
        for pid in ids:
            p = fakes.library().photos.get(pid)
            e = _st["entries"].get(pid)
            if p is None:
                failed.append(_fail(pid, ErrorCode.NOT_FOUND, "photo not found"))
            elif e is None or e["status"] == "Pending":
                failed.append(_fail(pid, ErrorCode.CONFLICT, "the photo's review is not decided"))
            elif e["status"] != status:
                e["status"] = p.review_status = status
                changed += 1
    return {"changed": changed, "failed": failed}


def list_made_old(ctx: RequestContext) -> list[MadeOld]:
    return []          # the made-up library starts with no 1900 date given by hand


def run_find_made_old(ctx: RequestContext) -> list[MadeOld]:
    return []


def undo_last_decision(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> BatchResult:
    with fakes.lock():
        stack = _st["undo"]
        for step in stack:      # a decision made while its photo waited ends with the waiting (CC-088)
            step["entries"] = [e for e in step["entries"] if e[5] is None or e[0] in fakes.waiting]
        stack[:] = [step for step in stack if step["entries"]]
        idx = next((i for i in range(len(stack) - 1, -1, -1) if stack[i]["user_id"] == ctx.user_id), None)
        if idx is None:
            raise ServiceError(ErrorCode.CONFLICT, "there is nothing to undo")
        if photo_ids is not None and not {e[0] for e in stack[idx]["entries"]} & set(photo_ids):
            raise ServiceError(ErrorCode.CONFLICT, "that change can no longer be undone; nothing was changed")
        last = stack.pop(idx)
        lib = fakes.library()
        for pid, fields, entry, in_spot, dec, waited in last["entries"]:
            p = lib.photos.get(pid) or _photo(pid)
            if waited is not None:
                fakes.waiting[pid].update(waited)
            if p is not None:
                p.date_unknown = None
                p.taken, p.precision, p.date_score, p.date_level, p.review_status = fields
            if entry is None:
                _st["entries"].pop(pid, None)
            else:
                _st["entries"][pid] = entry
            (_st["spot"].add if in_spot else _st["spot"].discard)(pid)
            if dec is None:
                _st["decisions"].pop(pid, None)
            else:
                _st["decisions"][pid] = dec
        return {"changed": len(last["entries"]), "failed": []}
