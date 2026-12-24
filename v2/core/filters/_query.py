"""The filter engine: a Filter tree becomes parameterised SQL over PhotoFields (alias p).

Every rule compiles to an expression that is 0 or 1, never NULL, so "is not"
is a plain NOT: an undated photo fails every date rule and passes it negated.

Which photos exist:
- archived: a UniquePhotos row has the photo ID;
- waiting for approval: an ImportStaging row with status Queued has it;
- in the delete vault: a DeletedFiles row not restored has it; never listed;
- a Live Photo's motion clip (LivePhotos, CC-075) is never listed: its still stands for both.
A photo is "still in review" when it is waiting for approval or an
UnreliableDates row of it is Pending; such photos are left out unless the
filter's include_in_review is on.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from typing import Any

from core.filters import _plainwords
from core.filters._check import COLOURS, moment
from core.filters._foldertree import folder_rules
from core.filters.service import Filter
from core.shared import date_queue, date_unknown, live, runtime

Sql = tuple[str, list[Any]]

T = "p.taken_local"


def among(select: str) -> str:
    """p is among the photo IDs a query gives (NULL IDs left out, so the answer is never NULL)."""
    return f"p.photo_id IN ({select} AND photo_id IS NOT NULL)"


ARCHIVED = "EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.photo_id = p.photo_id)"
WAITING = "EXISTS (SELECT 1 FROM ImportStaging s WHERE s.photo_id = p.photo_id AND s.status = 'Queued')"
PENDING = ("EXISTS (SELECT 1 FROM UnreliableDates ud WHERE ud.photo_id = p.photo_id "
           f"AND ud.review_status = 'Pending' AND {date_queue.newest('ud')})")
IN_VAULT = ("EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.photo_id = p.photo_id "
            "AND IFNULL(d.is_restored, 0) = 0)")
LATEST_REVIEW = ("(SELECT ud.review_status FROM UnreliableDates ud WHERE ud.photo_id = p.photo_id "
                 "ORDER BY ud.id DESC LIMIT 1)")
# The review status rule and grouping: a photo still waiting for import approval has no review yet (its date
# is decided in the import), so the Needs review lines count what the Needs review window can show: the
# archive's review rows (core.shared.date_queue, CC-068).
REVIEW_STATUS = f"CASE WHEN {PENDING} THEN 'Pending' ELSE {LATEST_REVIEW} END"
# A grid cell's review status: a photo waiting for import approval shows as Pending (its stage says where).
SUMMARY_REVIEW_STATUS = (f"CASE WHEN {PENDING} THEN 'Pending' ELSE COALESCE({LATEST_REVIEW}, "
                         f"CASE WHEN {WAITING} AND NOT {ARCHIVED} THEN 'Pending' END) END")
# The same conditions as sets, for counting: building each set once beats a lookup per photo when every
# photo is visited, while the lookups win when a page stops after a few hundred photos.
_SETS = {ARCHIVED: among("SELECT photo_id FROM UniquePhotos WHERE 1"),
         WAITING: among("SELECT photo_id FROM ImportStaging WHERE status = 'Queued'"),
         PENDING: f"p.photo_id IN ({date_queue.PENDING_IDS})",
         IN_VAULT: among("SELECT photo_id FROM DeletedFiles WHERE IFNULL(is_restored, 0) = 0")}


# A Live Photo's motion clip is never a photo of its own (CC-075): its still stands for both.
NOT_MOTION = live.not_paired_clip("p.photo_id")


def _shown(form: dict[str, str]) -> str:
    return f"({form[ARCHIVED]} OR {form[WAITING]}) AND NOT {form[IN_VAULT]} AND {NOT_MOTION}"


def _not_in_review(form: dict[str, str]) -> str:
    return f"{form[ARCHIVED]} AND NOT {form[PENDING]} AND NOT {form[IN_VAULT]} AND {NOT_MOTION}"


_LOOKUPS = {k: k for k in _SETS}
SHOWN = _shown(_LOOKUPS)


def base(include_in_review: bool, counting: bool = False) -> str:
    """Which photos a filter may see: every photo not in the vault, or only those not still in review."""
    form = _SETS if counting else _LOOKUPS
    return _shown(form) if include_in_review else _not_in_review(form)


def archived(counting: bool = False) -> str:
    """The photo is in the archive (one that is not waits for approval)."""
    return _SETS[ARCHIVED] if counting else ARCHIVED


def current(column: str) -> str:
    """A column (or expression over u) of the photo's current revision: the newest UniquePhotos row of its chain."""
    expr = column if "(" in column else f"u.{column}"
    return f"(SELECT {expr} FROM UniquePhotos u WHERE u.photo_id = p.photo_id ORDER BY u.rowid DESC LIMIT 1)"


def _waiting(column: str) -> str:
    """A column of the kept copy waiting for approval."""
    return (f"(SELECT s.{column} FROM ImportStaging s WHERE s.photo_id = p.photo_id AND s.status = 'Queued' "
            "ORDER BY s.id DESC LIMIT 1)")


_WAITING_SOURCE = (
    f"(CASE WHEN {ARCHIVED} THEN NULL ELSE (SELECT CASE WHEN e.family != 'operator' THEN e.family "
    + " ".join(f"WHEN e.source_label = '{date_unknown.LABELS[k]}' THEN '{s}'" for k, s in date_unknown.SOURCE.items())
    + f" ELSE 'operator' END FROM DateEvidence e WHERE e.photo_id = p.photo_id AND e.role != 'ignored' AND "
    f"(e.family = 'operator' OR e.date_value = {T}) ORDER BY {date_unknown.given_row('e')} DESC, "
    "e.family = 'operator' DESC, e.points DESC LIMIT 1) END)")
DATE_SOURCE = f"COALESCE({current('date_source')}, {_WAITING_SOURCE})"
"""Where the photo's date came from: its archive record, or while it waits for approval its evidence (a date a
person gave it there, or a Date unknown answer, first: CC-088)."""


def _basename(expr: str) -> str:
    x = f"replace({expr}, '\\', '/')"
    return f"substr({x}, length(rtrim({x}, replace({x}, '/', ''))) + 1)"


# While a photo waits for a date decision its level is the review queue's (core.shared.date_queue, CC-068).
DATE_LEVEL = f"COALESCE({date_queue.waiting_level('p.photo_id')}, {current('date_level')}, {_waiting('date_level')})"
DATE_SCORE = f"COALESCE({current('date_score')}, {_waiting('date_score')})"
RATING = "IFNULL((SELECT m.rating FROM PhotoMarks m WHERE m.photo_id = p.photo_id), 0)"
LABEL = "(SELECT m.color_label FROM PhotoMarks m WHERE m.photo_id = p.photo_id)"
CAMERA = "COALESCE(NULLIF(p.camera_model, ''), NULLIF(p.camera_make, ''))"
SESSION = f"COALESCE({current('import_session_id')}, {_waiting('session_id')})"
ORIGINAL_FOLDER = "(SELECT f.folder_path FROM PhotoFolders f WHERE f.photo_id = p.photo_id AND f.is_original = 1)"
FILE_NAME = (f"COALESCE({_basename(current('COALESCE(u.relative_path, u.file_name)'))}, "
             f"{_waiting('original_filename')}, '')")
FILE_SIZE = f"COALESCE({current('file_size')}, {_waiting('file_size')}, 0)"
FILE_HASH = f"COALESCE({current('file_hash')}, {_waiting('file_hash')}, '')"
SPAN_START = (f"CASE length({T}) WHEN 4 THEN {T} || '-01-01T00:00:00' WHEN 7 THEN {T} || '-01T00:00:00' "
              f"WHEN 10 THEN {T} || 'T00:00:00' ELSE substr({T}, 1, 19) END")
SPAN_END = (f"CASE length({T}) WHEN 4 THEN {T} || '-12-31T23:59:59' "
            f"WHEN 7 THEN date({T} || '-01', '+1 month', '-1 day') || 'T23:59:59' "
            f"WHEN 10 THEN {T} || 'T23:59:59' ELSE substr({T}, 1, 19) END")


def open_issues(kinds: str = "") -> str:
    """The photo IDs with an open issue (a date question only until the photo's date is settled, CC-068),
    optionally only the kinds of an SQL condition on i.issue."""
    return (f"SELECT i.photo_id AS photo_id FROM PhotoIssues i WHERE {date_queue.open_issue('i.issue', 'i.photo_id')}"
            + (f" AND {kinds}" if kinds else ""))


def flag(action: str) -> str:
    return among(f"SELECT photo_id FROM TriageActions WHERE action_type = '{action}' AND unmarked_timestamp IS NULL")


FAVOURITE, RED_X = flag("favorite"), flag("delete")


def _marks(n: int) -> str:
    return ", ".join("?" * n)


def _like(word: str) -> str:
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def under(column: str, path: str, sep: str) -> Sql:
    """column is path or below it (path + sep + ...), as an index range, case kept."""
    return (f"({column} = ? OR ({column} >= ? AND {column} < ?))",
            [path, path + sep, path + chr(ord(sep) + 1)])


def _text(value: str) -> str:
    """A string as an SQL literal (for expressions that also serve as a grouping level, which takes no parameters)."""
    return "'" + value.replace("'", "''") + "'"


def album_place(album_id: int, tops: list[str]) -> str:
    """A photo's folder in a folder-tree album (CC-067), below the album's top folder ('' the top itself):
    where Move to folder put it (AlbumFolderPlaces), else where its original folder is below a top; NULL when
    neither. Same rule as core.filters._foldertree.relative."""
    whens = []
    for t in tops:
        whens.append(f"WHEN casefold(o) = casefold({_text(t)}) THEN ''")
        whens.append(f"WHEN casefold(substr(o, 1, {len(t) + 1})) = casefold({_text(t + '/')}) THEN substr(o, {len(t) + 2})")
    found = (f"(SELECT CASE {' '.join(whens)} END FROM (SELECT rtrim(replace(f.folder_path, '\\', '/'), '/') AS o "
             "FROM PhotoFolders f WHERE f.photo_id = p.photo_id AND f.is_original = 1))") if whens else "NULL"
    return (f"COALESCE((SELECT afp.folder FROM AlbumFolderPlaces afp WHERE afp.album_id = {int(album_id)} "
            f"AND afp.photo_id = p.photo_id), {found})")


def clean_folder(folder: str) -> str:
    folder = folder.strip().replace("\\", "/")
    return folder.rstrip("/") or "/"


# --- Date windows (Spec 7 decision 8) --------------------------------------------------------

def _ymd(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"


def _month_index(y: int, m: int) -> int:
    return y * 12 + m - 1


def _ym(i: int) -> str:
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def window(start: datetime | None, end: datetime | None) -> Sql:
    """Photos whose whole taken period lies in [start, end): a time inside it; a day, month or year only when
    the window covers all of it. None leaves that end open."""
    branches: list[str] = []
    params: list[Any] = []

    def add(cond: str, lo: str | None, hi: str | None, hi_op: str = "<=") -> None:
        if lo is not None and hi is not None and lo > hi:
            return
        parts = [cond]
        if lo is not None:
            parts.append(f"{T} >= ?")
            params.append(lo)
        if hi is not None:
            parts.append(f"{T} {hi_op} ?")
            params.append(hi)
        branches.append("(" + " AND ".join(parts) + ")")

    fmt = "%Y-%m-%dT%H:%M:%S"
    add(f"length({T}) > 10", start.strftime(fmt) if start else None, end.strftime(fmt) if end else None, "<")
    if start is not None:
        midnight = start.time() == datetime.min.time()
        day_lo = _ymd(start.date() if midnight else start.date() + timedelta(days=1))
        first = midnight and start.day == 1
        month_lo = _ym(_month_index(start.year, start.month) + (0 if first else 1))
        year_lo = f"{start.year + (0 if first and start.month == 1 else 1):04d}"
    else:
        day_lo = month_lo = year_lo = None
    if end is not None:
        day_hi = _ymd((end - timedelta(days=1)).date())
        month_hi = _ym(_month_index(end.year, end.month) - 1)
        year_hi = f"{end.year - 1:04d}"
    else:
        day_hi = month_hi = year_hi = None
    add(f"length({T}) = 10", day_lo, day_hi)
    add(f"length({T}) = 7", month_lo, month_hi)
    add(f"length({T}) = 4", year_lo, year_hi)
    if not branches:
        return "0", []
    return f"({T} IS NOT NULL AND ({' OR '.join(branches)}))", params


# --- The compiler ----------------------------------------------------------------------------

class Compiler:
    """Compiles filter trees for one call, caching the album tree and saved filters it reads.

    counting: the SQL is for counting every match (see base), not for fetching one page.
    """

    def __init__(self, counting: bool = False) -> None:
        self.db = runtime.db()
        self.counting = counting
        self._albums: dict[int, dict[str, Any]] | None = None
        self._stack: list[int] = []
        self.tree_album: int | None = None  # the album of the first album_folder rule: the folder level follows it

    # albums -----------------------------------------------------------------------------------
    def albums(self) -> dict[int, dict[str, Any]]:
        if self._albums is None:
            rows = self.db.query("SELECT id, album_name, parent_id, membership, rules_json, is_folder_tree FROM Albums")
            self._albums = {r["id"]: dict(r) for r in rows}
            for a in self._albums.values():
                a["children"] = []
            for a in self._albums.values():
                parent = self._albums.get(a["parent_id"])
                if parent is not None:
                    parent["children"].append(a["id"])
        return self._albums

    def subtree(self, album_id: int) -> list[int]:
        albums, out, todo = self.albums(), [], [album_id]
        while todo:
            a = todo.pop()
            if a in albums and a not in out:
                out.append(a)
                todo.extend(albums[a]["children"])
        return out

    def album_own(self, album_id: int) -> Sql:
        """The photos an album holds itself (not its sub-albums)."""
        a = self.albums().get(album_id)
        if a is None or album_id in self._stack:      # an album working itself out leaves itself out
            return "0", []
        if a["membership"] != "filter":
            return (f"({among('SELECT photo_id FROM AlbumMembers WHERE album_id = ?')} "
                    f"OR {among('SELECT photo_id FROM AlbumPhotos WHERE album_id = ?')})", [album_id, album_id])
        f = stored_filter(a["rules_json"])            # a smart album's own rules (CC-018)
        if not f["root"].get("items"):                # no rules yet: every photo, as All photos shows (D-47)
            return base(True, self.counting), []
        self._stack.append(album_id)
        try:
            parts = [self.group(f["root"])]  # type: ignore[arg-type]
            if a["is_folder_tree"]:
                # A folder-tree album also holds the photos put in one of its folders by hand (CC-069): their
                # place in the album (AlbumFolderPlaces) makes them members, as a file put in a folder.
                parts = [join_sql([parts[0], (among("SELECT photo_id FROM AlbumFolderPlaces WHERE album_id = ?"),
                                              [album_id])], "OR")]
            if not f.get("include_in_review"):
                parts.append((base(False, self.counting), []))
            return join_sql(parts, "AND")
        finally:
            self._stack.pop()

    def place(self, album_id: int) -> str:
        """The album_place expression of one album (its tops from its own rules)."""
        a = self.albums().get(album_id)
        tops = folder_rules(stored_filter(a["rules_json"])) if a and a["rules_json"] else []
        return album_place(album_id, tops)

    def album_folder(self, r: dict[str, Any]) -> Sql:
        """album_folder (CC-067): photos whose folder in the album is this one (and below it, with include_below)."""
        album_id = r["album_ids"][0]
        if self.tree_album is None:
            self.tree_album = album_id
        rel = self.place(album_id)
        folder = "/".join(x.strip() for x in r.get("folder", "").replace("\\", "/").split("/") if x.strip())
        below = bool(r.get("include_below", False))
        if not folder:
            where: Sql = (f"({rel} IS NOT NULL)", []) if below else (f"({rel} = '')", [])
        elif not below:
            where = f"(casefold({rel}) = casefold(?))", [folder]
        else:
            where = (f"(casefold({rel}) = casefold(?) OR casefold(substr({rel}, 1, ?)) = casefold(?))",
                     [folder, len(folder) + 1, folder + "/"])
        # Only the album's own photos (CC-069): a folder shows exactly what its count says, whatever else the
        # filter holds (the album's rules, or nothing else in the Photos sidebar).
        return join_sql([self.album_own(album_id), where], "AND")

    def in_album(self, album_id: int, include_sub: bool) -> Sql:
        ids = self.subtree(album_id) if include_sub else ([album_id] if album_id in self.albums() else [])
        return join_sql([self.album_own(a) for a in ids], "OR") if ids else ("0", [])

    def in_any_album(self) -> Sql:
        parts: list[Sql] = [(among("SELECT photo_id FROM AlbumMembers WHERE 1"), []),
                            (among("SELECT photo_id FROM AlbumPhotos WHERE 1"), [])]
        parts += [self.album_own(a) for a, row in self.albums().items() if row["membership"] == "filter"]
        return join_sql(parts, "OR")

    # the tree ---------------------------------------------------------------------------------
    def filter(self, f: Filter) -> Sql:
        """The whole filter, including which photos it may see."""
        return join_sql([(base(bool(f.get("include_in_review")), self.counting), []),
                      self.group(f["root"])], "AND")  # type: ignore[arg-type]

    def group(self, g: dict[str, Any]) -> Sql:
        runs: list[list[Sql]] = []
        for i, item in enumerate(g.get("items", [])):
            if i == 0 or item["join"] == "or":
                runs.append([])
            runs[-1].append(self.node(item["node"]))
        sql, params = join_sql([join_sql(run, "AND") for run in runs], "OR") if runs else ("1", [])
        return (f"(NOT {sql})", params) if g.get("negate") else (sql, params)

    def node(self, n: dict[str, Any]) -> Sql:
        sql, params = self.group(n) if n["type"] == "group" else self.rule(n)
        return (f"(NOT {sql})", params) if n["type"] == "rule" and n.get("negate") else (sql, params)

    def rule(self, r: dict[str, Any]) -> Sql:  # noqa: C901 - one branch per rule kind
        k = r["kind"]
        if k == "date_window":
            return join_sql([window(moment(rg["start"], "") if rg.get("start") else None,
                                 moment(rg["end"], "", end=True) + timedelta(seconds=1) if rg.get("end") else None)
                          for rg in r["ranges"]], "OR")
        if k == "duration":
            s = moment(r["start"], "")
            length = timedelta(hours=r["hours"]) if r.get("hours") is not None else timedelta(days=r["days"])
            return window(s, s + length + timedelta(seconds=1))
        if k == "holidays":
            sql = ("EXISTS (SELECT 1 FROM HolidayDates hd JOIN Holidays h ON h.id = hd.holiday_id "
                   f"WHERE h.enabled = 1 AND hd.holiday_id IN ({_marks(len(r['holiday_ids']))})")
            params: list[Any] = list(r["holiday_ids"])
            if r.get("years"):
                sql += f" AND hd.year IN ({_marks(len(r['years']))})"
                params += r["years"]
            sql += f" AND hd.start_datetime <= {SPAN_START} AND {SPAN_END} <= hd.end_datetime)"
            return f"({T} IS NOT NULL AND {sql})", params
        if k == "years":
            ys = sorted(set(r["years"]))
            return (f"({T} IS NOT NULL AND (" + " OR ".join(f"({T} >= ? AND {T} < ?)" for _ in ys) + "))",
                    [v for y in ys for v in (f"{y:04d}", f"{y + 1:04d}")])
        if k == "gps_area":
            return self._area(r["area"])
        if k == "original_folder":
            if r.get("folder"):
                cond, params = under("f.folder_path", clean_folder(r["folder"]), "/")
            else:
                words = [w.strip() for w in r["words"] if w.strip()]
                cond = "(" + " OR ".join("casefold(f.folder_path) LIKE casefold(?) ESCAPE '\\'" for _ in words) + ")"
                params = [_like(w) for w in words]
            return among(f"SELECT photo_id FROM PhotoFolders f WHERE {cond}"), params
        if k == "album_folder":
            return self.album_folder(r)
        if k == "rating":
            allowed = [v for v in range(6) if any((rg.get("min") is None or v >= rg["min"])
                                                  and (rg.get("max") is None or v <= rg["max"])
                                                  for rg in r["number_ranges"])]
            return _marked("rating", allowed, 0)
        if k == "colour_label":
            return _marked("color_label", list(r["labels"]), "none")
        if k == "date_score":
            expr, parts, params = DATE_SCORE, [], []
            for rg in r["number_ranges"]:
                lo, hi = rg.get("min"), rg.get("max")
                cond = [f"{expr} IS NOT NULL"] + ([f"{expr} >= ?"] if lo is not None else []) + \
                       ([f"{expr} <= ?"] if hi is not None else [])
                parts.append("(" + " AND ".join(cond) + ")")
                params += [v for v in (lo, hi) if v is not None]
            return "(" + " OR ".join(parts) + ")", params
        if k == "favourite":
            return FAVOURITE, []
        if k == "red_x":
            return RED_X, []
        if k == "has_place":     # CC-096: only an approved place counts; suggestions are not places
            return among("SELECT photo_id FROM PhotoGPS WHERE status = 'approved'"), []
        if k == "date_level":
            return f"(IFNULL({DATE_LEVEL}, 0) IN ({_marks(len(r['levels']))}))", list(r["levels"])
        if k == "review_status":
            return f"(IFNULL({REVIEW_STATUS}, '') IN ({_marks(len(r['statuses']))}))", list(r["statuses"])
        if k == "issue":
            return among(open_issues(f"i.issue IN ({_marks(len(r['issues']))})")), list(r["issues"])
        if k == "in_album":
            if not r["album_ids"]:
                sql, params = self.in_any_album()
                return f"(NOT {sql})", params
            below = bool(r.get("include_sub_albums", False))
            return join_sql([self.in_album(a, below) for a in r["album_ids"]], "OR")
        if k == "tag":
            parts, params = [], []
            for path in r["tag_paths"]:
                if r.get("include_below", True):
                    cond, ps = under("tg.tag_path", path, "|")
                else:
                    cond, ps = "tg.tag_path = ?", [path]
                parts.append(cond)
                params += ps
            return among(f"SELECT photo_id FROM PhotoTags tg WHERE tg.removed_timestamp IS NULL "
                         f"AND ({' OR '.join(parts)})"), params
        if k == "camera":
            return f"(IFNULL({CAMERA}, '') COLLATE NOCASE IN ({_marks(len(r['cameras']))}))", list(r["cameras"])
        if k == "import_session":
            ms = _marks(len(r["session_ids"]))
            archived = among(f"SELECT photo_id FROM UniquePhotos WHERE import_session_id IN ({ms})")
            waiting = among(f"SELECT photo_id FROM ImportStaging WHERE status = 'Queued' AND session_id IN ({ms})")
            return f"({archived} OR {waiting})", list(r["session_ids"]) * 2
        if k == "owner":
            return among(f"SELECT photo_id FROM PhotoIds WHERE owner_id IN ({_marks(len(r['person_ids']))})"), \
                list(r["person_ids"])
        if k == "photo_ids":    # one JSON parameter, however many photos an album's check sends
            return "(p.photo_id IN (SELECT value FROM json_each(?)))", [json.dumps(r["photo_ids"])]
        if k == "text":
            parts, params = [], []
            for w in r["text"].split():
                parts.append("(casefold(IFNULL(p.title, '')) LIKE casefold(?) ESCAPE '\\' "
                             "OR casefold(IFNULL(p.caption, '')) LIKE casefold(?) ESCAPE '\\' "
                             "OR EXISTS (SELECT 1 FROM PhotoTags tx WHERE tx.photo_id = p.photo_id "
                             "AND tx.removed_timestamp IS NULL AND casefold(tx.tag_path) LIKE casefold(?) ESCAPE '\\'))")
                params += [_like(w)] * 3
                if r.get("everywhere"):
                    sql, more = self._elsewhere(w)
                    parts[-1] = f"({parts[-1]} OR {sql})"
                    params += more
            return "(" + " AND ".join(parts) + ")", params
        if k in DATE_QUALITY_SQL:
            return DATE_QUALITY_SQL[k](r)
        raise AssertionError(f"rule kind {k} has no SQL")  # check_filter refuses unknown kinds first

    def _elsewhere(self, word: str) -> Sql:
        """The word in the photo's file name, camera, place, album or folder names: the few names are looked through
        first, then their photos (a search runs at every pause in the typing)."""
        db, low = runtime.db(), word.casefold()
        ids = [r[0] for r in db.query("SELECT id, album_name FROM Albums") if low in r[1].casefold()]
        in_albums, params = self.rule({"type": "rule", "kind": "in_album", "album_ids": ids,
                                       "include_sub_albums": True}) if ids else ("0", [])
        names = [r[0] for r in db.query(f"SELECT DISTINCT {CAMERA} FROM PhotoFields p WHERE {CAMERA} IS NOT NULL")]
        paths = [r[0] for r in db.query("SELECT DISTINCT folder_path FROM PhotoFolders")]
        folders = [p for p, own in zip(paths, _plainwords.below_common([p.split("/") for p in paths]))
                   if low in "/".join(own).casefold()]
        places = " OR ".join(f"casefold(g.{c}) LIKE casefold(?) ESCAPE '\\'" for c in ("country", "region", "city"))
        return (f"({FILE_NAME} LIKE ? ESCAPE '\\' OR "
                + among("SELECT photo_id FROM ImportStaging WHERE original_filename LIKE ? ESCAPE '\\'")    # as it came
                + f" OR {CAMERA} IN (SELECT value FROM json_each(?)) OR {in_albums} OR "
                + among(f"SELECT photo_id FROM PhotoGPS g WHERE g.status = 'approved' AND ({places})") + " OR "
                + among("SELECT photo_id FROM PhotoFolders WHERE folder_path IN (SELECT value FROM json_each(?))") + ")",
                [_like(word), _like(word), json.dumps([n for n in names if low in n.casefold()]), *params, *[_like(word)] * 3,
                 json.dumps(folders)])

    def _area(self, a: dict[str, Any]) -> Sql:
        conds, params = ["g.status = 'approved'"], []
        if a.get("include_estimated") is False:
            conds.append("g.precision IN ('exact', 'operator')")
        if a["shape"] == "place":
            conds.append(f"g.{a['place_level']} = ? COLLATE NOCASE")
            params.append(a["place_name"].strip())
        else:
            conds.append("NOT (g.latitude = 0 AND g.longitude = 0)")
            if a["shape"] == "box":
                s, w, n, e = a["south"], a["west"], a["north"], a["east"]
            else:   # a box around the circle first, so the index on the coordinates is used
                lat, lon, rad = a["latitude"], a["longitude"], a["radius_m"]
                dlat = rad / 111_320 + 1e-6
                dlon = rad / (111_320 * max(0.01, abs(math.cos(math.radians(lat))))) + 1e-6
                s, n = max(-90.0, lat - dlat), min(90.0, lat + dlat)
                w, e = (lon - dlon, lon + dlon) if dlon < 180 else (-180.0, 180.0)
                w, e = (w + 360 if w < -180 else w), (e - 360 if e > 180 else e)
            conds.append("g.latitude BETWEEN ? AND ?")
            conds.append("g.longitude BETWEEN ? AND ?" if w <= e else "(g.longitude >= ? OR g.longitude <= ?)")
            params += [s, n, w, e]
            if a["shape"] == "radius":
                conds.append("6371000 * 2 * asin(sqrt(power(sin((radians(g.latitude) - radians(?)) / 2), 2) + "
                             "cos(radians(?)) * cos(radians(g.latitude)) * "
                             "power(sin((radians(g.longitude) - radians(?)) / 2), 2))) <= ?")
                params += [lat, lat, lon, rad]
        return among(f"SELECT photo_id FROM PhotoGPS g WHERE {' AND '.join(conds)}"), params


def _in_ranges(expr: str, ranges: list[dict[str, Any]]) -> Sql:
    """expr (never NULL here) within any of the number ranges, ends included."""
    parts, params = [], []
    for rg in ranges:
        lo, hi = rg.get("min"), rg.get("max")
        cond = ([f"{expr} >= ?"] if lo is not None else []) + ([f"{expr} <= ?"] if hi is not None else [])
        parts.append("(" + (" AND ".join(cond) or "1") + ")")
        params += [v for v in (lo, hi) if v is not None]
    return "(" + " OR ".join(parts) + ")", params


# --- CC-011: the Library line and the Date quality lines (Spec 3's review filters) -------------
# Each answers from the evidence the import and the date scorer keep: ImportStaging (which source
# a copy came from), PhotoIssues and DateEvidence (conflicts and flags), FolderReliability, and
# the date source of the photo's current revision or its review row.

def _library(r: dict[str, Any]) -> Sql:
    return among(f"SELECT photo_id FROM ImportStaging WHERE source_root_id IN ({_marks(len(r['root_ids']))})"), \
        list(r["root_ids"])


def _date_conflict(_r: dict[str, Any]) -> Sql:
    issue = among("SELECT photo_id FROM PhotoIssues WHERE issue = 'dates_disagree'")
    evidence = among("SELECT photo_id FROM DateEvidence WHERE is_conflict = 1 AND role <> 'ignored'")
    return f"(IFNULL({DATE_LEVEL}, 0) = 4 OR {issue} OR {evidence})", []


def _date_flag(r: dict[str, Any]) -> Sql:
    # The evidence, settled photos included: what the scorer noticed, not a question still open (CC-068).
    return among(f"SELECT photo_id FROM PhotoIssues WHERE issue IN ({_marks(len(r['issues']))})"), list(r["issues"])


def _folder_reliability(r: dict[str, Any]) -> Sql:
    cond, params = _in_ranges("CAST(round(fr.reliability * 100) AS INTEGER)", r["number_ranges"])
    return among("SELECT pf.photo_id FROM PhotoFolders pf JOIN FolderReliability fr ON fr.folder_path = pf.folder_path "
                 f"WHERE pf.is_original = 1 AND {cond}"), params


def _folder_photos(r: dict[str, Any]) -> Sql:
    cond, params = _in_ranges("c.n", r["number_ranges"])
    dated = ("SELECT f2.folder_path AS folder, COUNT(*) AS n FROM PhotoFolders f2 "
             "JOIN PhotoFields d ON d.photo_id = f2.photo_id "
             "WHERE f2.is_original = 1 AND d.taken_local IS NOT NULL GROUP BY f2.folder_path")
    return among(f"SELECT pf.photo_id FROM PhotoFolders pf JOIN ({dated}) c ON c.folder = pf.folder_path "
                 f"WHERE pf.is_original = 1 AND {cond}"), params


def _accepted_by(r: dict[str, Any]) -> Sql:
    words = [w.strip().lower() for w in r["words"]]
    ms = _marks(len(words))
    archived = f"lower(IFNULL({current('date_source')}, '')) IN ({ms})"
    reviewed = among(f"SELECT photo_id FROM UnreliableDates WHERE lower(IFNULL(date_source, '')) IN ({ms}) "
                     f"OR lower(IFNULL(flag_reason, '')) IN ({ms})")
    return f"({archived} OR {reviewed})", words * 3


def _status_keyword(r: dict[str, Any]) -> Sql:
    words = [w.strip().casefold() for w in r["words"]]
    ms = _marks(len(words))
    return among(f"SELECT photo_id FROM PhotoTags WHERE removed_timestamp IS NULL "
                 f"AND (casefold(tag) IN ({ms}) OR casefold(tag_path) IN ({ms}))"), words * 2


DATE_QUALITY_SQL = {"library": _library, "date_conflict": _date_conflict, "date_flag": _date_flag,
                    "folder_reliability": _folder_reliability, "folder_photos": _folder_photos,
                    "accepted_by": _accepted_by, "status_keyword": _status_keyword}


def _marked(column: str, allowed: list[Any], unset: Any) -> Sql:
    """A PhotoMarks value among allowed; a photo with no PhotoMarks row has the unset value."""
    values = [v for v in allowed if v != unset]
    if unset not in allowed:
        return among(f"SELECT photo_id FROM PhotoMarks WHERE {column} IN ({_marks(len(values))})"), values
    is_set = "rating <> 0" if column == "rating" else f"{column} IS NOT NULL"
    others = f" AND {column} NOT IN ({_marks(len(values))})" if values else ""
    return f"(NOT {among(f'SELECT photo_id FROM PhotoMarks WHERE {is_set}{others}')})", values


def join_sql(parts: list[Sql], word: str) -> Sql:
    if len(parts) == 1:
        return parts[0]
    return "(" + f" {word} ".join(sql for sql, _ in parts) + ")", [v for _, ps in parts for v in ps]


def stored_filter(text: str) -> Filter:
    """The Filter kept in SavedQueries.query_json (which also holds the filter's group_by and sort)."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        data = {}
    if not isinstance(data, dict) or not isinstance(data.get("root"), dict):
        data = {}
    return {"version": int(data.get("version", 1)), "include_in_review": bool(data.get("include_in_review", False)),
            "root": data.get("root") or {"type": "group", "negate": False, "items": []}}


# --- Grouping levels -------------------------------------------------------------------------

class Level:
    """One grouping level: a single value per photo (expr), or several (a FROM and WHERE to join)."""

    def __init__(self, expr: str | None = None, src: str | None = None, on: str | None = None,
                 key: str | None = None, params: list[Any] | None = None):
        self.expr, self.src, self.on, self.key, self.params = expr, src, on, key, params or []

    @property
    def multi(self) -> bool:
        return self.expr is None

    def join(self, alias: str) -> Sql:
        return f"LEFT JOIN {self.src.format(a=alias)} ON {self.on.format(a=alias)}", list(self.params)  # type: ignore[union-attr]

    def value(self, alias: str) -> str:
        return f"IFNULL({self.expr if self.expr else self.key.format(a=alias)}, 'none')"  # type: ignore[union-attr]

    def has(self, key: str) -> Sql:
        """The photo is in this level's group key ('none': it has no value)."""
        if not self.multi:
            return f"(IFNULL({self.expr}, 'none') = ?)", [key]
        inner = f"SELECT 1 FROM {self.src.format(a='gx')} WHERE {self.on.format(a='gx')}"  # type: ignore[union-attr]
        if key == "none":
            return f"(NOT EXISTS ({inner}))", list(self.params)
        return f"EXISTS ({inner} AND {self.key.format(a='gx')} = ?)", [*self.params, key]  # type: ignore[union-attr]


DATE_LEVELS = frozenset({"year", "month", "day", "time_cluster", "camera_batch"})


def level(name: str, compiler: Compiler) -> Level:
    gps = "(SELECT g.{c} FROM PhotoGPS g WHERE g.photo_id = p.photo_id AND g.status = 'approved')"
    single = {
        # a date a person decided is not known has its own group, first (eras) or last (CC-082)
        "year": date_unknown.group_key_sql(T, DATE_SOURCE, f"substr({T}, 1, 4)"),
        "month": date_unknown.group_key_sql(T, DATE_SOURCE,
                                            f"CASE WHEN length({T}) = 4 THEN {T} ELSE substr({T}, 1, 7) END"),
        "day": date_unknown.group_key_sql(T, DATE_SOURCE,
                                          f"CASE WHEN length({T}) <= 7 THEN {T} ELSE substr({T}, 1, 10) END"),
        "time_cluster": f"CASE WHEN length({T}) >= 10 THEN substr({T}, 1, 10) END",
        "camera_batch": f"CASE WHEN length({T}) >= 10 AND {CAMERA} IS NOT NULL THEN substr({T}, 1, 10) || ' ' || {CAMERA} END",
        "country": gps.format(c="country"), "region": gps.format(c="region"), "city": gps.format(c="city"),
        "original_folder": ORIGINAL_FOLDER, "folder": ORIGINAL_FOLDER, "camera": CAMERA, "import_session": SESSION,
        "rating": f"CAST(NULLIF({RATING}, 0) AS TEXT)", "colour_label": LABEL,
        "date_level": f"CAST({DATE_LEVEL} AS TEXT)", "review_status": REVIEW_STATUS,
    }
    if name == "folder" and compiler.tree_album is not None:   # inside a folder-tree album (CC-067)
        return Level(expr=f"('/' || {compiler.place(compiler.tree_album)})")
    if name in single:
        return Level(expr=f"NULLIF({single[name]}, '')")
    if name == "tag":
        return Level(src="PhotoTags {a}", on="{a}.photo_id = p.photo_id AND {a}.removed_timestamp IS NULL",
                     key="{a}.tag_path")
    if name == "issue":
        return Level(src="PhotoIssues {a}",
                     on="{a}.photo_id = p.photo_id AND " + date_queue.open_issue("{a}.issue", "{a}.photo_id"),
                     key="{a}.issue")
    if name == "holiday":
        return Level(src="HolidayDates {a}",
                     on=f"{T} IS NOT NULL AND {{a}}.holiday_id IN (SELECT id FROM Holidays WHERE enabled = 1) "
                        f"AND {{a}}.start_datetime <= {SPAN_START} AND {SPAN_END} <= {{a}}.end_datetime",
                     key="CAST({a}.holiday_id AS TEXT) || '-' || CAST({a}.year AS TEXT)")
    if name == "duplicate_group":
        return Level(src="SimilarGroupMembers {a}",
                     on="{a}.photo_id = p.photo_id AND {a}.group_id IN (SELECT id FROM SimilarGroups "
                        "WHERE kind = 'duplicate' AND status = 'open')", key="CAST({a}.group_id AS TEXT)")
    if name == "album":
        parts = ["SELECT photo_id, album_id FROM AlbumMembers",
                 "SELECT photo_id, album_id FROM AlbumPhotos WHERE photo_id IS NOT NULL"]
        params: list[Any] = []
        for album_id, row in sorted(compiler.albums().items()):
            if row["membership"] == "filter":
                cond, ps = compiler.album_own(album_id)
                parts.append(f"SELECT p.photo_id, {int(album_id)} FROM PhotoFields p WHERE {cond}")
                params += ps
        return Level(src="(" + " UNION ".join(parts) + ") {a}", on="{a}.photo_id = p.photo_id",
                     key="CAST({a}.album_id AS TEXT)", params=params)
    raise AssertionError(f"group level {name} has no SQL")


def colour_order() -> str:
    return "CASE " + LABEL + " " + " ".join(f"WHEN '{c}' THEN {i}" for i, c in enumerate(COLOURS)) + " ELSE 9 END"
