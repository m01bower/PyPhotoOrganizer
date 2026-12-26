"""The photo read API: list_photos with keyset paging, group headings, whole-group IDs, one photo's details,
and the filter window's live count and sentence."""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any, get_args

import core.images.service as images
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import DateSource, Page, PhotoDetail, PhotoId, PhotoSummary
from core.filters import _query as q
from core.filters._foldertree import album_tree_groups, folder_tree_groups
from core.filters._check import check_filter, check_levels, check_sort
from core.filters.service import Filter, FilterPreview, PhotoGroup, PhotoGroups, LeftOutForReview, SortKey
from core.shared import damage, date_queue, date_unknown, live, runtime

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
MISSING = {"year": "No date", "month": "No date", "day": "No date", "holiday": "No holiday",
           "country": "No location", "region": "No location", "city": "No location",
           "original_folder": "No original folder", "folder": "No original folder", "camera": "No camera", "import_session": "No import session",
           "album": "No album", "tag": "No tags", "rating": "Not rated", "colour_label": "No colour label",
           "date_level": "No level", "issue": "No issues", "review_status": "Not in review",
           "duplicate_group": "No duplicates", "camera_batch": "No camera", "time_cluster": "No date"}
ISSUE_NAMES = {"no_date": "No date", "partial_date": "Partial date", "dates_disagree": "Dates disagree",
               "sidecar_conflict": "Notes files disagree", "likely_duplicate": "Likely duplicate",
               "similar_stack": "Similar-photo stack", "before_1900": "Before 1900",
               "places_disagree": "Places disagree", "midnight": "Midnight time", "lone_date": "Lone date",
               "batch_stamped_time": "Batch-stamped time", "stale_sidecar": "Stale notes file",
               "sidecar_date_from_modified": "Notes-file date from file modified time",
               "unset_clock": "Date/time never set", "impossible_date": "Impossible date", "outlier": "Outlier",
               "metadata_conflict": "Metadata conflict", "underwater_check": "Underwater check",
               "iphone_edits": "iPhone edits to check", "small_picture": "Small picture",
               "damaged_file": "Damaged file"}
DATE_SOURCES = frozenset(get_args(DateSource))
TAKEN_NULL, TAKEN = "taken_null", "taken"
UNKNOWN_FIRST = (f"(CASE WHEN {q.T} = '{date_unknown.ERA_YEAR}' THEN (CASE {q.DATE_SOURCE} "
                 f"WHEN '{date_unknown.SOURCE['before_1900']}' THEN 0 "
                 f"WHEN '{date_unknown.SOURCE['before_1950']}' THEN 1 ELSE 2 END) ELSE 2 END)")
"""Among photos dated 1900 (year only): Before 1900 · date unknown first, then Old photos · date unknown, then a
real 1900 (CC-082). A real date before 1900 sorts before them all."""


def precision_of(value: str) -> str:
    return {4: "year", 7: "month", 10: "day"}.get(len(value), "time")


# --- Summaries -------------------------------------------------------------------------------

STACK = ("(SELECT m.group_id FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
         "WHERE m.photo_id = p.photo_id AND g.kind = 'similar' AND g.status = 'open' "
         "AND IFNULL(m.decision, '') != 'separate' ORDER BY g.id LIMIT 1)")
"""The photo's open stack of similar photos (CC-004); a photo set apart from its stack is not in it."""
_SUMMARY = (f"SELECT p.photo_id, p.media_kind, p.taken_local, p.taken_utc_offset, {q.RATING} AS rating, "
            f"{q.LABEL} AS label, {q.FAVOURITE} AS favourite, {q.RED_X} AS red_x, {q.SUMMARY_REVIEW_STATUS} AS review, "
            f"{q.DATE_LEVEL} AS date_level, {q.ARCHIVED} AS archived, {q.FILE_NAME} AS file_name, "
            f"{q.FILE_HASH} AS file_hash, {q.DATE_SOURCE} AS date_source, "
            "(SELECT i.thumbnail_version FROM PhotoIds i WHERE i.photo_id = p.photo_id) AS thumbnail_version, "
            f"p.photo_id IN ({q.open_issues()}) AS has_issue, "
            "EXISTS (SELECT 1 FROM PhotoEdits e WHERE e.photo_id = p.photo_id AND e.state = 'active') AS is_edited, "
            "EXISTS (SELECT 1 FROM ChangeLog c WHERE c.target_type = 'photo' AND c.target_id = CAST(p.photo_id AS TEXT) "
            "AND c.field IN ('orientation', 'applied_rotation')) AS turned, "
            f"{STACK} AS stack_id, p.title AS title, p.caption AS caption, "
            f"{damage.file_damage_sql('p.photo_id')} AS damage "
            "FROM PhotoFields p WHERE p.photo_id IN ({ids})")


def summaries(ctx: RequestContext, ids: list[int]) -> list[PhotoSummary]:
    """Grid cells for the photos, in the order given."""
    rows: dict[int, Any] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        for r in runtime.db().query(_SUMMARY.format(ids=", ".join("?" * len(chunk))), chunk):
            rows[r["photo_id"]] = r
    return live.decorate(runtime.db().connection(), [_summary(rows[i], _edited(ctx, rows[i])) for i in ids if i in rows])


EDITED_BATCH = 500
_EDITED = ("SELECT p.photo_id, p.media_kind, "
           "EXISTS (SELECT 1 FROM PhotoEdits e WHERE e.photo_id = p.photo_id AND e.state = 'active') AS is_edited, "
           "EXISTS (SELECT 1 FROM ChangeLog c WHERE c.target_type = 'photo' AND c.target_id = CAST(p.photo_id AS TEXT) "
           "AND c.field IN ('orientation', 'applied_rotation')) AS turned "
           "FROM PhotoFields p WHERE p.photo_id IN (SELECT value FROM json_each(?))")


def list_edited(ctx: RequestContext, photo_ids: Any) -> list[PhotoId]:
    """The photos among photo_ids that have edits (CC-053), whatever their stage: the same test as is_edited."""
    if not isinstance(photo_ids, list) or any(not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", "a list of photo IDs is needed")
    if len(photo_ids) > EDITED_BATCH:
        raise invalid("photo_ids", f"at most {EDITED_BATCH} photos at a time")
    ids = list(dict.fromkeys(photo_ids))
    rows = {r["photo_id"]: r for r in runtime.db().query(_EDITED, (json.dumps(ids),))}
    return [i for i in ids if i in rows and _edited(ctx, rows[i])]


def _edited(ctx: RequestContext, r: Any) -> bool:
    """Has edits (CC-040): an active instruction, or an edit state that is not "" (images.run_get_edit_state,
    CC-029), so a photo only turned or flipped counts. Only a photo that was ever turned in the app is asked
    (its file is read), so a camera's own orientation flag is never an edit; a file that cannot be read now
    counts as not edited."""
    if r["is_edited"]:
        return True
    if not r["turned"] or r["media_kind"] == "video":
        return False
    try:
        return images.run_get_edit_state(ctx, r["photo_id"]) != ""
    except ServiceError:
        return False


def _summary(r: Any, edited: bool) -> PhotoSummary:
    taken = None
    unknown = date_unknown.kind_of(r["date_source"])
    if r["taken_local"]:
        source = r["date_source"] if r["date_source"] in DATE_SOURCES else "operator" if unknown else "camera"
        taken = {"value": r["taken_local"], "precision": precision_of(r["taken_local"]), "source": source}
        if r["taken_utc_offset"]:
            taken["utc_offset"] = r["taken_utc_offset"]
    return {"photo_id": r["photo_id"], "file_name": r["file_name"], "media_kind": r["media_kind"],  # type: ignore[typeddict-item]
            "taken": taken, "rating": r["rating"], "colour_label": r["label"], "favourite": bool(r["favourite"]),
            "red_x": bool(r["red_x"]), "review_status": r["review"], "date_level": r["date_level"],
            "stage": "archived" if r["archived"] else "queued", "thumbnail_version": r["thumbnail_version"] or 1,
            "file_hash": r["file_hash"], "has_issue": bool(r["has_issue"]), "is_edited": edited,
            "stack_id": r["stack_id"], "title": r["title"], "caption": r["caption"], "date_unknown": unknown,
            "damaged": r["damage"] is not None}


def find_next_issue(ctx: RequestContext, after_photo_id: Any) -> PhotoSummary | None:
    """The first photo after after_photo_id, in photo ID order, with an issue; archived or waiting, not in the vault."""
    after = after_photo_id if isinstance(after_photo_id, int) and not isinstance(after_photo_id, bool) else 0
    row = runtime.db().query_one(
        f"SELECT p.photo_id FROM PhotoFields p WHERE p.photo_id IN ({q.open_issues('i.photo_id > ?')}) "
        f"AND {q.SHOWN} ORDER BY p.photo_id LIMIT 1", (after,))
    return summaries(ctx, [row[0]])[0] if row else None


# --- Sorting and keyset paging ---------------------------------------------------------------

def _atoms(sort: list[SortKey]) -> list[tuple[str, bool]]:
    """Sort keys as non-NULL SQL expressions with their direction; date taken puts undated photos last."""
    keys = list(sort)
    if not any(k["field"] == "date_taken" for k in keys):
        keys.append({"field": "date_taken", "descending": False})
    atoms: list[tuple[str, bool]] = []
    for k in keys:
        d = bool(k.get("descending", False))
        f = k["field"]
        if f == "date_taken":
            atoms += [(TAKEN_NULL, False), (TAKEN, d), (UNKNOWN_FIRST, d)]
        else:
            atoms.append(({"date_added": "p.photo_id", "file_name": f"lower({q.FILE_NAME})", "rating": q.RATING,
                           "colour_label": q.colour_order(), "date_score": f"IFNULL({q.DATE_SCORE}, 0)",
                           "file_size": q.FILE_SIZE,
                           "original_folder": f"lower(IFNULL({q.ORIGINAL_FOLDER}, ''))"}[f], d))
    return atoms + [("p.photo_id", False)]


def _phases(sort: list[SortKey]) -> list[tuple[str, list[tuple[str, bool]]]]:
    """(extra condition, atoms) per phase. Sorting by date first runs dated photos then undated ones, so the
    default order walks the taken-date index instead of sorting the whole library."""
    atoms = _atoms(sort)
    if atoms[0][0] == TAKEN_NULL:
        rest = atoms[2:]
        return [(f"{q.T} IS NOT NULL", [(q.T, atoms[1][1])] + rest), (f"{q.T} IS NULL", rest)]
    return [("1", [("(p.taken_local IS NULL)" if a == TAKEN_NULL else f"IFNULL({q.T}, '')" if a == TAKEN else a, d)
                   for a, d in atoms])]


def _after(atoms: list[tuple[str, bool]], values: list[Any]) -> q.Sql:
    exprs = [a for a, _ in atoms]
    if len({d for _, d in atoms}) == 1:
        op = "<" if atoms[0][1] else ">"
        return f"(({', '.join(exprs)}) {op} ({', '.join('?' * len(exprs))}))", list(values)
    parts, params = [], []
    for i, (expr, desc) in enumerate(atoms):
        eq = [f"{e} = ?" for e in exprs[:i]]
        parts.append("(" + " AND ".join(eq + [f"{expr} {'<' if desc else '>'} ?"]) + ")")
        params += list(values[:i]) + [values[i]]
    return "(" + " OR ".join(parts) + ")", params


def count(where: q.Sql) -> int:
    return int(runtime.db().query_one(f"SELECT COUNT(*) FROM PhotoFields p WHERE {where[0]}", where[1])[0])


def count_filter(f: Filter) -> int:
    return count(q.Compiler(counting=True).filter(f))


def page_ids(where_for: Callable[[q.Compiler], q.Sql], sort: list[SortKey], cursor: str | None,
             page_size: int | None) -> Page[int]:
    """One page of photo IDs, in sort order, with a keyset cursor. where_for gives the condition for a compiler:
    it is compiled once to fetch the page and, on the first page, once more to count every match."""
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    phases = _phases(sort)
    where = where_for(q.Compiler())
    if pos is None:
        phase, values, total = 0, None, count(where_for(q.Compiler(counting=True)))
    else:
        phase, values, total = pos.get("ph"), pos.get("k"), pos.get("t")
        if not isinstance(phase, int) or not 0 <= phase < len(phases) or not isinstance(values, list) \
                or len(values) != len(phases[phase][1]) or not isinstance(total, int):
            raise ServiceError(ErrorCode.INVALID_INPUT, "the page cursor is not valid", {"field": "cursor"})
    found: list[tuple[int, int, list[Any]]] = []
    while phase < len(phases) and len(found) <= size:
        extra, atoms = phases[phase]
        sql, params = f"{where[0]} AND {extra}", list(where[1])
        if values is not None:
            cond, ps = _after(atoms, values)
            sql, params = f"{sql} AND {cond}", params + ps
        select = ", ".join(f"{a} AS k{i}" for i, (a, _) in enumerate(atoms))
        order = ", ".join(f"k{i} {'DESC' if d else 'ASC'}" for i, (_, d) in enumerate(atoms))
        rows = runtime.db().query(f"SELECT p.photo_id, {select} FROM PhotoFields p WHERE {sql} ORDER BY {order} "
                                  f"LIMIT ?", params + [size + 1 - len(found)])
        found += [(r[0], phase, list(r)[1:]) for r in rows]
        phase, values = phase + 1, None
    nxt = ""
    if len(found) > size:
        _, last_phase, last_values = found[size - 1]
        nxt = encode_cursor({"ph": last_phase, "k": last_values, "t": total})
    return {"items": [pid for pid, _, _ in found[:size]], "next_cursor": nxt, "total": total}


# --- Listing ---------------------------------------------------------------------------------

def list_photos(ctx: RequestContext, f: Filter | None, group_by: list[str] | None, group_keys: list[str] | None,
                sort: list[SortKey] | None, cursor: str | None, page_size: int | None) -> Page[PhotoSummary]:
    keys = check_sort(sort)
    check_page_size(page_size)
    flt = check_filter(f)
    levels: list[str] = []
    if group_keys is not None:
        levels = check_levels(group_by)
        if not isinstance(group_keys, list) or not group_keys or len(group_keys) > len(levels) \
                or any(not isinstance(k, str) for k in group_keys):
            raise invalid("group_keys", "give one key per grouping level, at most")
    elif group_by:
        check_levels(group_by)

    def where(comp: q.Compiler) -> q.Sql:
        return q.join_sql([comp.filter(flt)] + [q.level(n, comp).has(k) for n, k in zip(levels, group_keys or [])],
                       "AND")
    page = page_ids(where, keys, cursor, page_size)
    return {"items": summaries(ctx, page["items"]), "next_cursor": page["next_cursor"], "total": page["total"]}


def list_group_photo_ids(f: Filter | None, group_by: list[str], groups: list[list[str]], cursor: str | None,
                         page_size: int | None) -> Page[PhotoId]:
    levels = check_levels(group_by)
    if not isinstance(groups, list) or not groups or any(
            not isinstance(g, list) or not g or len(g) > len(levels) or any(not isinstance(k, str) for k in g)
            for g in groups):
        raise invalid("groups", "choose at least one group, one key per level at most")
    check_page_size(page_size)
    flt = check_filter(f)

    def where(comp: q.Compiler) -> q.Sql:
        compiled = comp.filter(flt)        # first: a folder-tree album's rule decides the folder level (CC-067)
        made = {n: q.level(n, comp) for n in levels}
        chosen = q.join_sql([q.join_sql([made[n].has(k) for n, k in zip(levels, g)], "AND") for g in groups], "OR")
        return q.join_sql([compiled, chosen], "AND")
    return page_ids(where, [], cursor, page_size)


# --- Group headings --------------------------------------------------------------------------

class Labels:
    """Turns group keys into headings, reading names once per call."""

    def __init__(self, comp: q.Compiler):
        self.comp = comp
        self._holidays: dict[int, Any] | None = None
        self._sessions: dict[str, str] = {}
        self._colours: dict[str, str] | None = None

    def __call__(self, level: str, key: str) -> str:
        if key == "none":
            return MISSING[level]
        if key in date_unknown.GROUP_LABELS:
            return date_unknown.GROUP_LABELS[key]
        if level in ("year", "month", "day", "time_cluster"):
            return date_label(key)
        if level == "camera_batch":
            return f"{date_label(key[:10])}, {key[11:]}"
        if level == "holiday":
            return self.holiday(key)
        if level == "album":
            a = self.comp.albums().get(int(key))
            return a["album_name"] if a else key
        if level == "tag":
            return key.replace("|", " > ")
        if level == "rating":
            return f"★{key}"
        if level == "colour_label":
            if self._colours is None:
                row = runtime.db().query_one("SELECT colour_label_names FROM DatabaseMetadata WHERE id = 1")
                self._colours = json.loads(row[0]) if row and row[0] else {}
            return self._colours.get(key) or key
        if level == "date_level":
            return f"Level {key}"
        if level == "issue":
            return ISSUE_NAMES.get(key, key)
        if level == "import_session":
            return self.session(key)
        if level == "duplicate_group":
            return f"Duplicate group {key}"
        return key

    def holiday(self, key: str) -> str:
        if self._holidays is None:
            self._holidays = {r["id"]: r for r in runtime.db().query("SELECT id, name, name_template FROM Holidays")}
        hid, _, year = key.partition("-")
        h = self._holidays.get(int(hid)) if hid.isdigit() else None
        return h["name_template"].replace("{name}", h["name"]).replace("{year}", year) if h else key

    def session(self, sid: str) -> str:
        if sid not in self._sessions:
            self._sessions[sid] = session_label(sid)
        return self._sessions[sid]


def session_label(sid: str) -> str:
    r = runtime.db().query_one("SELECT start_timestamp, source_device, source_directories FROM ImportSession "
                               "WHERE session_id = ?", (sid,))
    if r is None:
        return sid
    where = r["source_device"]
    if not where and r["source_directories"]:
        try:
            dirs = json.loads(r["source_directories"])
            where = str(dirs[0]).replace("\\", "/").rstrip("/").split("/")[-1] if dirs else None
        except (ValueError, TypeError):
            where = None
    try:                                      # the day on this computer's clock, not London's
        day = datetime.fromisoformat(r["start_timestamp"].replace("Z", "+00:00")).astimezone().date().isoformat()
    except ValueError:
        day = r["start_timestamp"][:10]
    return f"{day} {where}" if where else day


def date_label(key: str) -> str:
    if len(key) == 4:
        return key
    month = MONTHS[int(key[5:7]) - 1]
    if len(key) == 7:
        return f"{month} {key[:4]}"
    return f"{int(key[8:10])} {month} {key[:4]}"


def group_label(level: str, key: str, labels: Labels) -> str:
    """Month and day headings for photos dated only to a year or month say what is not known."""
    label = labels(level, key)
    if key != "none" and level in ("month", "day") and len(key) == 4:
        return f"{key}, month not known"
    if key != "none" and level == "day" and len(key) == 7:
        return f"{label}, day not known"
    return label


def list_photo_groups(ctx: RequestContext, f: Filter | None, group_by: list[str], newest_first: bool,
                      cursor: str | None, page_size: int | None) -> PhotoGroups:
    levels = check_levels(group_by)
    size = check_page_size(page_size)
    if "holiday" in levels:
        from core.filters._holidays import ensure_calendar
        ensure_calendar(ctx)
    comp = q.Compiler(counting=True)
    where = comp.filter(check_filter(f))
    if levels == ["folder"]:
        return _folder_tree(comp, where, cursor, size)
    made = [q.level(n, comp) for n in levels]
    counts: list[dict[tuple[str, ...], int]] = []
    for depth in range(1, len(levels) + 1):
        joins, params, cols = [], [], []
        for i, lv in enumerate(made[:depth]):
            if lv.multi:
                sql, ps = lv.join(f"g{i}")
                joins.append(sql)
                params += ps
            cols.append(f"{lv.value(f'g{i}')} AS k{i}")
        names = ", ".join(f"k{i}" for i in range(depth))
        rows = runtime.db().query(
            f"SELECT {', '.join(cols)}, COUNT(DISTINCT p.photo_id) FROM PhotoFields p {' '.join(joins)} "
            f"WHERE {where[0]} GROUP BY {names}", params + where[1])
        counts.append({tuple(r[:depth]): r[depth] for r in rows})
    labels = Labels(comp)
    places = _day_places(made, levels, where)
    out: list[PhotoGroup] = []

    def walk(prefix: tuple[str, ...]) -> None:
        depth = len(prefix)
        if depth == len(levels):
            return
        name = levels[depth]
        keys = [k[-1] for k in counts[depth] if k[:-1] == prefix]
        shown = {k: group_label(name, k, labels) for k in keys}
        real = [k for k in keys if k != "none"]
        if name in q.DATE_LEVELS:
            real.sort(reverse=newest_first)
        else:
            real.sort(key=lambda k: (shown[k].casefold(), k))
        for k in real + (["none"] if "none" in keys else []):
            group: PhotoGroup = {"keys": [*prefix, k], "label": shown[k], "level": depth + 1,
                                 "count": counts[depth][(*prefix, k)]}
            if name == "day":
                group["place"] = places.get(k)
            out.append(group)
            walk((*prefix, k))

    walk(())
    pos = decode_cursor(cursor)
    start = 0
    if pos is not None:
        after = pos.get("after")
        index = next((i for i, g in enumerate(out) if g["keys"] == after), None)
        if index is None:
            raise ServiceError(ErrorCode.INVALID_INPUT, "the groups have changed; start from the first page",
                               {"field": "cursor"})
        start = index + 1
    chunk = out[start:start + size]
    nxt = encode_cursor({"after": chunk[-1]["keys"]}) if start + size < len(out) else ""
    return {"groups": {"items": chunk, "next_cursor": nxt, "total": len(out)}, "photo_count": count(where)}


def _folder_tree(comp: q.Compiler, where: tuple[str, list], cursor: str | None, size: int) -> PhotoGroups:
    """The folder-tree headings (CC-064), from each original folder's photo count; inside a folder-tree album
    (an album_folder rule, CC-067) the album's own tree."""
    if comp.tree_album is not None:
        rows = runtime.db().query(
            f"SELECT {comp.place(comp.tree_album)} AS k, COUNT(DISTINCT p.photo_id) FROM PhotoFields p "
            f"WHERE {where[0]} GROUP BY k", where[1])
        name = (comp.albums().get(comp.tree_album) or {}).get("album_name", "")
        out = album_tree_groups({r[0]: r[1] for r in rows if r[0] is not None}, name,
                                sum(r[1] for r in rows if r[0] is None), MISSING["folder"])
        return _groups_page(out, cursor, size, count(where))
    rows = runtime.db().query(
        f"SELECT {q.ORIGINAL_FOLDER} AS k, COUNT(DISTINCT p.photo_id) FROM PhotoFields p WHERE {where[0]} GROUP BY k",
        where[1])
    out = folder_tree_groups({r[0]: r[1] for r in rows if r[0]}, sum(r[1] for r in rows if not r[0]),
                             MISSING["folder"])
    return _groups_page(out, cursor, size, count(where))


def _groups_page(out: list[Any], cursor: str | None, size: int, photo_count: int) -> PhotoGroups:
    pos = decode_cursor(cursor)
    start = 0
    if pos is not None:
        index = next((i for i, g in enumerate(out) if g["keys"] == pos.get("after")), None)
        if index is None:
            raise ServiceError(ErrorCode.INVALID_INPUT, "the groups have changed; start from the first page",
                               {"field": "cursor"})
        start = index + 1
    chunk = out[start:start + size]
    nxt = encode_cursor({"after": chunk[-1]["keys"]}) if start + size < len(out) else ""
    return {"groups": {"items": chunk, "next_cursor": nxt, "total": len(out)}, "photo_count": photo_count}


def _day_places(made: list, levels: list[str], where: tuple[str, list]) -> dict[str, str]:
    """Each day's most common city (CC-009), for day headings such as "Friday 14 June 2019 Venice"."""
    if "day" not in levels or {"city", "region", "country"} & set(levels):
        return {}                          # under a place heading the day needs no place
    day = made[levels.index("day")].value("d")
    city = "(SELECT g.city FROM PhotoGPS g WHERE g.photo_id = p.photo_id AND g.status = 'approved')"
    rows = runtime.db().query(f"SELECT {day} AS k, {city} AS c, COUNT(DISTINCT p.photo_id) AS n FROM PhotoFields p "
                              f"WHERE {where[0]} GROUP BY k, c HAVING c IS NOT NULL AND c != '' "
                              "ORDER BY k, n DESC, c", where[1])
    out: dict[str, str] = {}
    for k, c, _ in rows:
        out.setdefault(k, c)
    return out


# --- One photo -------------------------------------------------------------------------------

def get_photo(ctx: RequestContext, photo_id: PhotoId) -> PhotoDetail:
    db = runtime.db()
    if not isinstance(photo_id, int) or isinstance(photo_id, bool):
        raise not_found("photo", photo_id)
    shown = db.query_one(f"SELECT 1 FROM PhotoFields p WHERE p.photo_id = ? AND {q.SHOWN}", (photo_id,))
    if shown is None:
        raise not_found("photo", photo_id)
    summary = summaries(ctx, [photo_id])[0]
    f = db.query_one("SELECT * FROM PhotoFields WHERE photo_id = ?", (photo_id,))
    extra = db.query_one(f"SELECT {q.DATE_SCORE} AS score, {q.SESSION} AS session, {q.CAMERA} AS camera "
                         "FROM PhotoFields p WHERE p.photo_id = ?", (photo_id,))
    version = db.query_one("SELECT MAX(rules_version) FROM DateEvidence WHERE photo_id = ?", (photo_id,))[0]
    dates = [{"value": r["date_value"], "precision": r["precision"], "family": r["family"],
              "label": r["source_label"] or r["family"].capitalize(), "role": r["role"], "points": r["points"],
              "is_conflict": bool(r["is_conflict"]), "note": r["note"]}
             for r in db.query("SELECT * FROM DateEvidence WHERE photo_id = ? AND rules_version = ? ORDER BY id",
                               (photo_id, version))]
    g = db.query_one("SELECT * FROM PhotoGPS WHERE photo_id = ? AND status = 'approved'", (photo_id,))
    place = None if g is None else {"latitude": g["latitude"], "longitude": g["longitude"],
                                    "precision": g["precision"], "method": g["method"], "country": g["country"],
                                    "region": g["region"], "city": g["city"]}
    folders = db.query("SELECT folder_path, is_original FROM PhotoFolders WHERE photo_id = ? ORDER BY id",
                       (photo_id,))
    copies = [{"original_folder": r["source_path"].replace("\\", "/").rsplit("/", 1)[0] if "/" in
               r["source_path"].replace("\\", "/") else "",
               "original_filename": r["original_filename"], "session_id": r["session_id"], "kept": bool(r["is_kept"])}
              for r in db.query("SELECT source_path, original_filename, session_id, is_kept FROM ImportStaging "
                                "WHERE photo_id = ? AND status NOT IN ('Unpaired', 'Skipped', 'Filtered') "
                                "ORDER BY id", (photo_id,))]
    return {"summary": summary, "dates_found": dates, "date_score": extra["score"],  # type: ignore[typeddict-item]
            "tags": [r[0] for r in db.query("SELECT tag_path FROM PhotoTags WHERE photo_id = ? "
                                            "AND removed_timestamp IS NULL ORDER BY tag_path", (photo_id,))],
            "albums": photo_albums(photo_id), "place": place,
            "original_folder": next((r["folder_path"] for r in folders if r["is_original"]), None),
            "also_found_in": [r["folder_path"] for r in folders if not r["is_original"]],
            "session_id": extra["session"], "camera": extra["camera"], "lens": f["lens"], "width": f["width"],
            "height": f["height"], "title": f["title"], "caption": f["caption"],
            "edits": [r[0] for r in db.query("SELECT kind FROM PhotoEdits WHERE photo_id = ? AND state = 'active' "
                                             "ORDER BY position", (photo_id,))],
            "copies": copies,
            "damage": db.query_one(f"SELECT {damage.file_damage_sql('?')}", (photo_id,))[0],
            "issues": [r[0] for r in db.query(
                "SELECT i.issue FROM PhotoIssues i WHERE i.photo_id = ? AND "
                f"{date_queue.open_issue('i.issue', 'i.photo_id')} ORDER BY i.issue", (photo_id,))]}


def photo_albums(photo_id: PhotoId) -> list[int]:
    """Every album the photo is in: hand-picked memberships and smart albums whose rules find it."""
    comp = q.Compiler()
    out = []
    for album_id in sorted(comp.albums()):
        sql, params = comp.album_own(album_id)
        if runtime.db().query_one(f"SELECT 1 FROM PhotoFields p WHERE p.photo_id = ? AND {sql}",
                                  [photo_id] + params):
            out.append(album_id)
    return out


# --- Live count and sentence -----------------------------------------------------------------

def preview_filter(f: Filter) -> FilterPreview:
    flt = check_filter(f)
    return {"count": count_filter(flt), "description": describe(flt)}


def review_counts(f: Filter | None) -> LeftOutForReview:
    flt = check_filter(f)
    if flt.get("include_in_review"):
        return {"in_review": 0, "waiting": 0}
    c = q.Compiler(counting=True)
    where, params = c.filter({**flt, "include_in_review": True})
    held = q.archived(counting=True)
    row = runtime.db().query_one(f"SELECT COUNT(*), SUM({held}) FROM PhotoFields p WHERE {where} "
                                 f"AND NOT ({q.base(False, counting=True)})", params)
    in_review = int(row[1] or 0)
    return {"in_review": in_review, "waiting": int(row[0]) - in_review}


def _either(values: list[Any]) -> str:
    values = [str(v) for v in values]
    return values[0] if len(values) == 1 else ", ".join(values[:-1]) + " or " + values[-1]


def _range_text(rg: dict[str, Any], unit: str) -> str:
    lo, hi = rg.get("min"), rg.get("max")
    if hi is None:
        return f"{lo} {unit} or more"
    if lo is None:
        return f"{hi} {unit} or less"
    return f"{lo} {unit}" if lo == hi else f"{lo} to {hi} {unit}"


def describe_rule(r: dict[str, Any]) -> str:  # noqa: C901 - one sentence per rule kind
    k, neg = r["kind"], bool(r.get("negate"))
    no = "not " if neg else ""
    taken = "Not taken" if neg else "Taken"
    if k == "date_window":
        parts = []
        for rg in r["ranges"]:
            s, e = rg.get("start"), rg.get("end")
            parts.append(f"{s} to {e}" if s and e else f"from {s}" if s else f"until {e}")
        return f"{taken} {' or '.join(parts)}"
    if k == "duration":
        length = f"{r['hours']} hours" if r.get("hours") is not None else f"{r['days']} days"
        return f"{taken} within {length} from {r['start']}"
    if k == "holidays":
        years = f" in {_either(r['years'])}" if r.get("years") else ""
        names = {h["id"]: h["name"] for h in runtime.db().query("SELECT id, name FROM Holidays")}
        return f"{taken} at {_either([names.get(i, f'holiday {i}') for i in r['holiday_ids']])}{years}"
    if k == "years":
        return f"{taken} in {_either(r['years'])}"
    if k == "gps_area":
        a = r["area"]
        if a["shape"] == "place":
            return f"{no}in {a['place_name']}".capitalize() if neg else f"In {a['place_name']}"
        if a["shape"] == "radius":
            return f"{no}within {a['radius_m']:g} m of {a['latitude']:.5f}, {a['longitude']:.5f}"
        return f"{no}inside the map area"
    if k == "original_folder":
        what = r["folder"] if r.get("folder") else _either(r["words"])
        return f"{no}from original folder {what}"
    if k == "rating":
        return no + " or ".join(_range_text(rg, "stars") for rg in r["number_ranges"])
    if k == "date_score":
        return f"{no}how sure the date is: " + " or ".join(_range_text(rg, "%") for rg in r["number_ranges"])
    if k == "colour_label":
        return f"{no}labelled {_either(['no colour' if c == 'none' else c for c in r['labels']])}"
    if k == "favourite":
        return "Not favourite" if neg else "Favourite"
    if k == "red_x":
        return "No red X" if neg else "Red X"
    if k == "has_place":
        return "No place yet" if neg else "Has a place"
    if k == "date_level":
        return f"{no}date level {_either(r['levels'])}"
    if k == "review_status":
        return f"{no}review status {_either(r['statuses'])}"
    if k in ("issue", "date_flag"):
        return f"{no}with {'issue' if k == 'issue' else 'date flag'} {_either([ISSUE_NAMES[i].lower() for i in r['issues']])}"
    if k == "library":
        names = {row[0]: row[1] for row in runtime.db().query("SELECT id, name FROM StorageRoots")}
        return f"{no}from library {_either([names.get(i, f'{i} (removed)') for i in r['root_ids']])}"
    if k == "date_conflict":
        return "Dates agree" if neg else "Dates disagree"
    if k == "folder_reliability":
        return f"{no}in a folder whose name matches its photos " + " or ".join(_range_text(rg, "%") for rg in r["number_ranges"])
    if k == "folder_photos":
        return f"{no}in a folder with " + " or ".join(_range_text(rg, "dated photos") for rg in r["number_ranges"])
    if k == "accepted_by":
        return f"{no}date accepted by {_either(r['words'])}"
    if k == "status_keyword":
        return f"{no}with the old app's status tag {_either(r['words'])}"
    if k == "in_album":
        if not r["album_ids"]:
            return f"{no}in no album"
        names = {a["id"]: a["album_name"] for a in runtime.db().query("SELECT id, album_name FROM Albums")}
        return f"{no}in album {_either([names.get(i, f'{i} (deleted)') for i in r['album_ids']])}"
    if k == "album_folder":
        row = runtime.db().query_one("SELECT album_name FROM Albums WHERE id = ?", (r["album_ids"][0],))
        path = " › ".join([row[0] if row else f"album {r['album_ids'][0]}", *[x for x in r.get("folder", "").split("/") if x]])
        return f"{no}in the folder {path}" + (" or a folder inside it" if r.get("include_below") else "")
    if k == "tag":
        return f"{no}tagged {_either([t.split('|')[-1] for t in r['tag_paths']])}"
    if k == "camera":
        return f"{no}taken with {_either(r['cameras'])}"
    if k == "import_session":
        return f"{no}imported in {_either([session_label(s) for s in r['session_ids']])}"
    if k == "owner":
        names = {row[0]: row[1] for row in runtime.db().query("SELECT person_id, name FROM People")}
        whose = _either([names.get(i, f"person {i}") for i in r["person_ids"]])
        return f"{no}owned by {whose}"
    if k == "photo_ids":
        return f"{no}one of {len(r['photo_ids'])} chosen photos"
    return f"{no}with words {r['text']!r} " + ("anywhere" if r.get("everywhere") else "in the title, caption or tags")


def _describe_group(g: dict[str, Any], top: bool) -> str:
    parts = []
    for i, item in enumerate(g["items"]):
        n = item["node"]
        text = _describe_group(n, False) if n["type"] == "group" else describe_rule(n)
        parts.append(text if i == 0 else f"{item['join']} {text[0].lower() + text[1:]}")
    joined = ", ".join(parts) if len(parts) > 2 else " ".join(parts) if parts else "All photos"
    if not top and len(parts) > 1:
        joined = f"({joined})"
    return f"not {joined}" if g.get("negate") else joined


def describe(f: Filter) -> str:
    text = _describe_group(f["root"], True)  # type: ignore[arg-type]
    text = text[0].upper() + text[1:]
    return text + (", including photos still in review" if f.get("include_in_review") else "")
