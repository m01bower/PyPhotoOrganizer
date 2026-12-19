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
6. The photo's own dates agree (CC-066): when two or more of its own date
   fields from different places (EXIF, IPTC, XMP, a sidecar, the file name)
   say the same date, it is the suggestion and waits at least at Quick
   review (Level 2, score at least level_2_min), even before the digital
   era, so the operator accepts them all at once; their doubts (a camera
   date before the digital era, a lone date, midnight) are answered. The
   date is the exact one when they agree exactly, else the day all that have
   a day agree on (not the 1st), else the month. A day is never made up. A
   modern date beside them on an older print is the copy date (a limit).
   Dates that disagree, 1 January 1999-2012 with nothing else from the camera,
   and a conflict from any other source stay where they were.
7. Doubts lower the score (CC-081). The dates written inside the file (EXIF,
   IPTC, XMP, video, GPS; a camera date before the digital era included)
   that disagree by more than a month cost points (each by its strength)
   and keep the photo out of Quick review; ten years or more apart is a
   conflict (Problems). A modern date in the file beside an older typed date
   in the file is the copy date (a limit), so a scan or software date never
   wins over them. The notes file (sidecar) disagreeing with every date in
   the file keeps the photo out of Quick review; a year or more apart is a
   conflict. A copy date, an app's date from the file's modified date, a
   UTC clock and a copy beside the original never count as disagreeing.
8. A date a person set in this app and saved in the file with it (CC-081),
   when the file's own date fields still hold it, is the photo's date at
   once (Level 1 at any precision, no questions).
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from datetime import timedelta

from core.dates._evidence import PRECISION_RANK, Cand, iso, span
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
    agreed: bool = False            # rule 6 found the photo's own dates agreeing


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


def _gap_days(a: Cand, b: Cand, own: bool = False) -> float:
    """Days between two dates' spans; 0 when they overlap (agree). own: each as the file wrote it, before
    rule 6 widened the agreed date to its month."""
    a_start, a_end = a.own[1:] if own and a.own else (a.start, a.end)
    b_start, b_end = b.own[1:] if own and b.own else (b.start, b.end)
    if a_start < b_end and b_start < a_end:
        return 0.0
    gap = b_start - a_end if b_start >= a_end else a_start - b_end
    return gap / timedelta(days=1) + 1e-9


def _standalone(c: Cand, w: ScoreWeights) -> int:
    value = float(w["standalone"][c.key]) if c.key else 0.0  # type: ignore[index]
    if c.family == "folder" and c.reliability is not None:
        value += w["folder_reliability_swing"] * (2 * c.reliability - 1)
    return _round(value * c.factor)


def _prepare(cands: list[Cand], w: ScoreWeights) -> None:
    """Roles that depend on the whole pool: people-given old dates, app names, file dates."""
    era = w["digital_era_year"]
    old_typed = [c for c in cands if c.role == "candidate" and c.writer == "typed" and c.embedded
                 and c.start.year < era]
    old_in_file = any(c.family in IN_FILE for c in old_typed)
    for c in cands:
        if c.role != "candidate" or c.start.year < era:
            continue
        if (old_typed and c.writer in ("camera", "tool")) or (old_in_file and c.family in IN_FILE):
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


IN_FILE = ("camera", "iptc", "xmp", "video", "gps")
"""Where dates are written inside the photo file itself."""
BIG_GAP_DAYS = 3652
"""Dates inside one file ten years or more apart: a conflict (Problems)."""
NOTES_FAR_DAYS = 365
"""The notes file a year or more from every date in the photo: a conflict (Problems)."""
OWN = ("camera", "iptc", "xmp", "sidecar", "filename")
"""Where a photo's own dates are written: inside the file, beside it, and in its name."""
FAMILY_WORDS = {"camera": "EXIF", "iptc": "IPTC", "xmp": "XMP", "sidecar": "the sidecar", "filename": "the file name"}
_NOT_OWN_DATE = {"unset_clock", "sidecar_date_from_modified", "app_renamed"}


def _claims(cands: list[Cand]) -> list[Cand]:
    """The dates inside the file that say when the photo was taken (a camera date set aside only for being
    before the digital era still says so)."""
    return [c for c in cands if c.family in IN_FILE and not c.flags & _NOT_OWN_DATE
            and (c.role == "candidate" or "before_digital_era" in c.flags)]


def _notes(cands: list[Cand]) -> list[Cand]:
    """The notes file's (sidecar's) own dates: not a copy beside the original, a UTC clock or a date an app
    copied from the file's modified date."""
    return [c for c in cands if c.family == "sidecar" and c.role == "candidate" and c.key != "sibling_exif"
            and "UTC" not in c.label and not c.flags & _NOT_OWN_DATE]


def _years(days: float) -> str:
    n = int(days // 365.25)
    return f"{n} year{'s' if n != 1 else ''}" if n >= 1 else f"{int(days)} days"


def _own(c: Cand) -> str:
    return c.own[0] if c.own else c.value


def _doubts(cands: list[Cand], base: Cand, w: ScoreWeights) -> tuple[float, list[str]]:
    """Rule 7: (points taken away, notes) for the file's own dates that disagree. Marks conflicts."""
    claims = _claims(cands)
    notes: list[str] = []
    lost = 0.0
    pairs = [(a, b, _gap_days(a, b, True)) for i, a in enumerate(claims) for b in claims[i + 1:]]
    pairs += [(base, c, _gap_days(base, c, True)) for c in claims if c is not base]
    widest = max(pairs, key=lambda p: p[2], default=None)
    if widest is not None and widest[2] > FREE_DISAGREE_DAYS:
        a, b, gap = widest
        for c in claims:
            if c.role == "candidate" or c.points is not None:
                continue                                  # a candidate is weighed by rule 3
            g = _gap_days(base, c, True)
            if g > FREE_DISAGREE_DAYS:
                scale = min(1.0, (g - FREE_DISAGREE_DAYS) / (FULL_DISAGREE_DAYS - FREE_DISAGREE_DAYS))
                c.points = -w["disagree_max"] * w["standalone"]["typed_before_digital"] / 100 * scale
                lost += c.points
        far = max((a, b), key=lambda c: _gap_days(base, c, True) if c is not base else -1)
        words = f"the dates in the file are {_years(gap)} apart ({_own(a)[:10]} and {_own(b)[:10]})"
        if gap >= BIG_GAP_DAYS:
            far.is_conflict = True
            far.note = words
        notes.append(words)
    for s in _notes(cands):
        if not claims:
            break
        gap, near = min(((_gap_days(s, c, True), c) for c in claims), key=lambda x: x[0])
        if gap <= 0:
            continue
        words = f"the notes file says {s.value[:10]}, the photo says {_own(near)[:10]}"
        if gap >= NOTES_FAR_DAYS:
            s.is_conflict = True
            s.note = words
        notes.append(words)
    return lost, notes


def _person(cands: list[Cand], person: Cand) -> Result:
    """Rule 8: a person's date saved in the file is the photo's date: Level 1, no questions."""
    for c in cands:
        c.points, c.is_conflict = None, False
    person.standalone = 100
    person.points = 100.0
    if "unknown_no_idea" in person.flags:            # Date unknown, no idea at all: settled with no date
        return Result(cands, 100, 1, None, None, 0, {}, None)
    suggested = {"value": person.value, "precision": person.precision, "source": "operator"}
    return Result(cands, 100, 1, person.precision, suggested, 0, {}, person)


def _agreement(cands: list[Cand], w: ScoreWeights) -> tuple[Cand, list[Cand]] | None:
    """Rule 6: the photo's own dates agree. Returns (the date they agree on, the dates that agree), or None.

    A camera date ignored only for being before the digital era counts; a 1 January 1999-2012 date with
    nothing else from the camera, a sidecar copied from the file's modified date, an app's import name and a
    UTC clock (a timestamp name, Google Takeout) do not. Dates are grouped by year and month; any other own
    date of month precision or finer disagrees, unless it is a modern date beside an older group (the copy
    date, made a limit here)."""
    era = w["digital_era_year"]
    own = [c for c in cands if c.family in OWN and "UTC" not in c.label and not c.flags & _NOT_OWN_DATE
           and (c.role == "candidate" or "before_digital_era" in c.flags)]
    if not own:
        return None
    groups: dict[tuple[int, int], list[Cand]] = {}
    for c in own:
        if c.precision != "year":
            groups.setdefault((c.start.year, c.start.month), []).append(c)
    if not groups:
        return None
    (year, month), group = max(groups.items(), key=lambda kv: (len({c.family for c in kv[1]}), len(kv[1])))
    copies: list[Cand] = []
    for c in own:
        if c in group or (c.precision == "year" and c.start.year == year):
            continue
        if year < era <= c.start.year:
            copies.append(c)
            continue
        return None                                   # a real disagreement: review decides
    members = group + [c for c in own if c.precision == "year" and c.start.year == year]
    if len({c.family for c in members}) < 2:
        return None
    dayed = [c for c in group if c.precision in ("day", "time")]
    days = {c.start.date() for c in dayed}
    if len({(c.value, c.precision) for c in members}) == 1:
        precision = members[0].precision              # they agree exactly
    elif dayed and len(days) == 1 and next(iter(days)).day != 1:
        times = {c.value for c in dayed if c.precision == "time"}
        precision = "time" if len(times) == 1 else "day"   # the time too, when every time given agrees
    else:
        precision = "month"                           # the day differs, is blank or is the 1st
    pool = ([c for c in dayed if c.precision == precision] or dayed) if precision in ("day", "time") else group
    base = max(pool, key=lambda c: (PRECISION_RANK[c.precision], c.role == "candidate", c.standalone or 0))
    for c in copies:
        c.role, c.note = "limit", "a modern date on an older print: the copy date"
    for c in members:
        if c.role != "candidate":
            c.role, c.note = "candidate", "agrees with the other dates of the photo"
    if PRECISION_RANK[base.precision] > PRECISION_RANK[precision]:
        base.own = (base.value, base.start, base.end)
        base.precision, base.value = precision, iso(base.start, precision)
        base.start, base.end = span(base.start, precision)
    families = []
    for c in sorted(members, key=lambda c: OWN.index(c.family)):
        if FAMILY_WORDS[c.family] not in families:
            families.append(FAMILY_WORDS[c.family])
    where = "in the file" if "the file name" not in families else "in the file and its name"
    words = f"{len(families)} dates {where} agree ({', '.join(families[:-1])} and {families[-1]})"
    base.note = words
    return base, members


def score(cands: list[Cand], w: ScoreWeights, folder_ratio: tuple[int, int] = (0, 0)) -> Result:
    """Score a photo's pooled dates. folder_ratio: (matching, dated) of its folder, for outliers.
    Rule 6 never touches a photo the other rules accept (Level 1), and never moves one to a worse level."""
    person = next((c for c in cands if c.family == "operator" and c.role == "candidate"), None)
    if person is not None:
        return _person(cands, person)
    plain = _score(copy.deepcopy(cands), w, folder_ratio, False)
    agreed = _score(copy.deepcopy(cands) if plain.level == 1 else cands, w, folder_ratio, True)
    if plain.level == 1:
        # the photo's own dates agree only on a month (a typed 1st): the day is not known, so not Level 1
        coarser = agreed.agreed and agreed.precision is not None and plain.precision is not None \
            and PRECISION_RANK[agreed.precision] < PRECISION_RANK[plain.precision]
        return agreed if coarser else plain
    return agreed if agreed.level <= plain.level else plain


def _score(cands: list[Cand], w: ScoreWeights, folder_ratio: tuple[int, int], own_agree: bool) -> Result:
    _prepare(cands, w)
    for c in cands:
        c.standalone = _standalone(c, w) if c.key else None
        c.points, c.is_conflict = None, False
    agreed = _agreement(cands, w) if own_agree else None
    settled = {id(c) for c in agreed[1]} if agreed else set()
    live = [c for c in cands if c.role == "candidate"]
    limits = sorted((c for c in cands if c.role == "limit"), key=lambda c: c.start)
    issues: dict[str, str] = {}
    for c in cands:
        if id(c) in settled:                          # the dates agree: their doubts are answered
            continue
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

    base = agreed[0] if agreed else \
        max(live, key=lambda c: (c.standalone or 0, PRECISION_RANK[c.precision], not c.from_copy))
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

    lost, doubts = _doubts(cands, base, w)
    total += lost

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
    if agreed and not conflicts:
        final = max(final, w["level_2_min"])            # at least Quick review
    if doubts and not conflicts:
        final = min(final, w["level_2_min"] - 1)        # a doubt never waits in Quick review
    if conflicts:
        issues["dates_disagree"] = "; ".join(c.note or c.label for c in cands if c.is_conflict)
    elif doubts:
        issues["dates_disagree"] = "; ".join(doubts)
    if base.precision in ("year", "month"):
        issues["partial_date"] = f"only the {base.precision} is known"
    before = base.start.year < w["needs_person_before"]
    if before:
        issues["before_1900"] = f"a date before {w['needs_person_before']} always needs a person"
    suggested = {"value": base.value, "precision": base.precision, "source": base.family}
    if base.utc_offset and base.utc_offset != "Z":
        suggested["utc_offset"] = base.utc_offset
    return Result(cands, final, level_for(final, base.precision, conflicts > 0, w, before), base.precision,
                  suggested, conflicts, issues, base, agreed is not None)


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
