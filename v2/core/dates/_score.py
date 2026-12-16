"""The Date Score: weigh every date found for a photo (Spec 3, Step 5, Current rules).

What: from a photo's pooled dates (every copy), choose the suggested date and
give it a score from 0 to 100, a level from 1 to 5, a precision, and each
date's points, conflicts and review flags. Pure: no database.
Why: few rules, each a formula; every number comes from the score weights.
Outcome: a Result the import step and the rescore job both write.

Rules, in order:
1. Each date is worth its standalone value (folder dates +/- the reliability
   swing; a midnight time 60%).
2. The best date is the base. A second independent source on the same day
   adds up to agree_max; a copy of the same date (IPTC equal to EXIF) adds
   copy_agree; file name and folder agreeing add filename_folder_agree; a
   folder agreeing adds up to agree_max (weak_agree_max for a weak date) x R.
3. A strong source that disagrees takes away disagree_max and is a conflict;
   a folder disagreeing costs folder_disagree_max x R^4, scaled by how far off
   (nothing within a month, full at four months); a camera date far from a
   folder that 90%+ of its photos match is an outlier (conflict).
4. A date after the file already existed on disk (or after its scan) costs
   after_disk_penalty and is a conflict.
5. Names alone never score above names_cap. Before needs_person_before the
   photo always needs a person (never Level 1).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import timedelta

from core.dates._evidence import PRECISION_RANK, Cand
from core.dates.service import ScoreWeights

NAMES = ("filename", "folder")
FULL_DISAGREE_DAYS = 120
FREE_DISAGREE_DAYS = 31


@dataclass
class Result:
    rows: list[Cand]
    score: int
    level: int
    precision: str | None
    suggested: dict | None          # TakenDate
    conflicts: int
    issues: dict[str, str] = field(default_factory=dict)   # PhotoIssues kind -> detail
    base: Cand | None = None


def level_for(score: int, precision: str | None, conflict: bool, w: ScoreWeights, before_1900: bool = False) -> int:
    """Levels in their order: conflict (4), then 1, 2, 3, 5. A month or year is never Level 1."""
    if conflict:
        return 4
    if score >= w["auto_accept"] and precision in ("day", "time") and not before_1900:
        return 1
    if score >= w["level_2_min"]:
        return 2
    if score >= w["level_3_min"]:
        return 3
    return 5


def _round(x: float) -> int:
    return int(math.floor(x + 0.5))


def _gap_days(a: Cand, b: Cand) -> float:
    """Days between two dates' spans; 0 when they overlap (agree)."""
    if a.start < b.end and b.start < a.end:
        return 0.0
    gap = b.start - a.end if b.start >= a.end else a.start - b.end
    return gap / timedelta(days=1) + 1e-9


def _standalone(c: Cand, w: ScoreWeights) -> int:
    value = float(w["standalone"][c.key]) if c.key else 0.0  # type: ignore[index]
    if c.family == "folder" and c.reliability is not None:
        value += w["folder_reliability_swing"] * (2 * c.reliability - 1)
    return _round(value * c.factor)


def _prepare(cands: list[Cand], w: ScoreWeights) -> None:
    """Roles that depend on the whole pool: people-given old dates, app names, file dates."""
    era = w["digital_era_year"]
    old_typed = any(c.role == "candidate" and c.writer == "typed" and c.embedded and c.start.year < era
                    for c in cands)
    for c in cands:
        if old_typed and c.role == "candidate" and c.writer in ("camera", "tool") and c.start.year >= era:
            c.role, c.note = "limit", "a modern date on an older print: the copy date"
    others = [c for c in cands if c.role == "candidate" and c.family != "os" and "app_renamed" not in c.flags]
    for c in cands:
        if "app_renamed" in c.flags and others:
            c.role = "ignored"
    os_rows = sorted((c for c in cands if c.family == "os"), key=lambda c: c.start)
    for c in os_rows[1:]:
        cands.remove(c)
    if os_rows:
        o = os_rows[0]
        if others or "os_copy_like" in o.flags:
            o.role, o.key = "limit", "os_copy_date"
            o.note = o.note or "the date the file was copied, so the photo is older"
        else:
            o.role, o.key, o.note = "candidate", "os_alone", "a file date that stands on its own"


def score(cands: list[Cand], w: ScoreWeights, folder_ratio: tuple[int, int] = (0, 0)) -> Result:
    """Score a photo's pooled dates. folder_ratio: (matching, dated) of its folder, for outliers."""
    _prepare(cands, w)
    for c in cands:
        c.standalone = _standalone(c, w) if c.key else None
        c.points, c.is_conflict = None, False
    live = [c for c in cands if c.role == "candidate"]
    limits = sorted((c for c in cands if c.role == "limit"), key=lambda c: c.start)
    issues: dict[str, str] = {}
    for c in cands:
        for f in c.flags & {"midnight", "lone_date", "batch_stamped_time", "sidecar_date_from_modified",
                            "unset_clock", "impossible_date"}:
            issues.setdefault(f, c.note or c.label)
    if not live:
        issues["no_date"] = "no date in the file, its name or its folder"
        if limits:
            lim = limits[0]
            s = w["standalone"]["os_copy_date"]
            return Result(cands, s, level_for(s, None, False, w), lim.precision,
                          {"value": lim.value, "precision": lim.precision, "source": lim.family, "is_limit": True},
                          0, issues)
        return Result(cands, 0, level_for(0, None, False, w), None, None, 0, issues)

    base = max(live, key=lambda c: (c.standalone or 0, PRECISION_RANK[c.precision], not c.from_copy))
    base.points = float(base.standalone or 0)
    total = base.points
    names_only = base.family in NAMES
    counted: set[str] = {base.family}
    matching, dated = folder_ratio
    for c in live:
        if c is base:
            continue
        gap = _gap_days(base, c)
        if gap == 0:
            if c.family in counted:
                c.points = 0.0
                continue
            counted.add(c.family)
            if base.family in NAMES and c.family in NAMES:
                c.points = float(w["filename_folder_agree"])
            elif c.family == "folder":
                top = w["weak_agree_max"] if (base.standalone or 0) < w["level_2_min"] else w["agree_max"]
                c.points = top * (c.reliability or 0.5)
            elif c.embedded and base.embedded:
                c.points = float(w["copy_agree"])
            elif c.family == "os":
                c.points = 0.0
            else:
                c.points = w["agree_max"] * min(1.0, (c.standalone or 0) / 50)
            if c.family not in NAMES and (c.points or 0) > 0:
                names_only = False
            total += c.points
            continue
        scale = min(1.0, max(0.0, (gap - FREE_DISAGREE_DAYS) / (FULL_DISAGREE_DAYS - FREE_DISAGREE_DAYS)))
        if c.family == "folder":
            r = c.reliability or 0.5
            c.points = -w["folder_disagree_max"] * r ** 4 * scale
            c.note = f"folder says {c.value} ({round(100 * r)}% reliable, {int(gap)} days off)"
            if base.family not in NAMES and dated >= 5 and matching / dated >= 0.9 and gap > FREE_DISAGREE_DAYS:
                c.is_conflict = True
                c.note = f"outlier: folder says {c.value} and {round(100 * matching / dated)}% of its photos agree"
                issues["outlier"] = c.note
        elif c.family == "filename":
            c.points = -w["disagree_max"] * (c.standalone or 0) / 100 * min(1.0, gap / FULL_DISAGREE_DAYS)
            c.note = f"file name date {c.value} is off"
        elif (c.standalone or 0) >= 50:
            c.points = -float(w["disagree_max"])
            c.is_conflict = True
            c.note = f"{c.label} says {c.value}"
        else:
            c.points = -w["disagree_max"] * (c.standalone or 0) / 100 * min(1.0, gap / FULL_DISAGREE_DAYS)
        total += c.points

    earliest = limits[0] if limits else None
    if earliest is not None and base.start > earliest.start + timedelta(days=1):
        earliest.points = -float(w["after_disk_penalty"])
        earliest.is_conflict = True
        earliest.note = f"file existed ({earliest.value}) before its date" if earliest.family == "os" \
            else f"{earliest.label} ({earliest.value}) is before this date"
        total += earliest.points

    if names_only and total > w["names_cap"]:
        base.note = ((base.note + "; ") if base.note else "") + f"names alone never score above {w['names_cap']}"
        base.points -= total - w["names_cap"]
        total = float(w["names_cap"])
    final = max(0, min(100, _round(total)))
    conflicts = sum(1 for c in cands if c.is_conflict)
    if conflicts:
        issues["dates_disagree"] = "; ".join(c.note or c.label for c in cands if c.is_conflict)
    if base.precision in ("year", "month"):
        issues["partial_date"] = f"only the {base.precision} is known"
    before = base.start.year < w["needs_person_before"]
    if before:
        issues["before_1900"] = f"a date before {w['needs_person_before']} always needs a person"
    suggested = {"value": base.value, "precision": base.precision, "source": base.family}
    if base.utc_offset and base.utc_offset != "Z":
        suggested["utc_offset"] = base.utc_offset
    return Result(cands, final, level_for(final, base.precision, conflicts > 0, w, before), base.precision,
                  suggested, conflicts, issues, base)


def reasons(result: Result) -> list[str]:
    """Each point added or taken away, in plain words."""
    out: list[str] = []
    if result.base is None:
        if result.suggested and result.suggested.get("is_limit"):
            out.append(f"Only a limit: the photo was taken before {result.suggested['value']}: {result.score}")
        else:
            out.append("No date found: 0")
    for c in result.rows:
        if c.points is None:
            continue
        if c is result.base:
            out.append(f"{c.label}: {c.standalone}" + (f" ({c.note})" if c.note else ""))
        elif c.points:
            out.append(f"{c.label}{' (' + c.note + ')' if c.note else ''}: {c.points:+.0f}")
    return out
