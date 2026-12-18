"""The stand-ins' sample library, written into a real version 2 database.

What: load_sample_library(db, root_dir) writes the 48 photos of core.shared.fakes,
their albums, saved filters, tags, marks, review state and vault, plus the
sample data each stand-in keeps itself (storage roots, past imports, copy and
similar groups, date evidence, waiting photos, places, check-outs, album
export, audit entries, pending writes, underwater state), following
core/db/schema.sql. Small real image files are made under root_dir with
tests/photo_factory.py, so real modules can open, hash and write them.
Why: contract tests run against the stand-ins and against the real modules;
the real runs must start from the same library, with the same IDs and values,
for the same assertions to hold.
Outcome: install() gives each test its own copy of a database built once per
test session (copy_template), so real runs stay fast.

Values are read from the stand-ins themselves after fakes.reset(), so a
stand-in's sample data and this database cannot drift apart unnoticed. Where a
stand-in keeps something the schema cannot hold, NOT_STORED says what.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pillow_heif
from PIL import Image

from core.contracts.context import RequestContext
from core.db.connection import Database, open_database
from core.shared import fakes
from core.shared.storage import machine_id
from tests.photo_factory import make_photo, make_video

MAP_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "maps" / "nerja.pmtiles"
"""A few map tiles around Nerja (zoom 6 to 9, OpenStreetMap data), the map source of every real run."""

READ_ONLY_FILES = {6}
"""Archive files that cannot be written, as the filewriter stand-in's READ_ONLY (a write fails)."""

STAMP = "2026-12-01T12:00:00Z"          # created/added time of rows that have no time of their own
SIZE = (160, 120)                        # the sample files are 1/25 of the stand-ins' 4000 x 3000
CAMERAS = {"Canon EOS 80D": ("Canon", "EOS 80D"), "iPhone 13": ("Apple", "iPhone 13"),
           "Pixel 7": ("Google", "Pixel 7")}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
SIZE_OF = {8: (80, 60), 28: (120, 80)}   # merge stand-in: photo 8 is 2000 x 1500, photo 28 is 3000 x 2000
COPY_FILES = {38: (200, 150)}            # staging id -> size: photo 1's Phone copy has a file (set_kept_copy)
UPGRADE_ROOT, UPGRADE_SIZE = 12, (240, 180)  # merge upgrade candidates: real better copies on the phone root

# Storage roots on this machine: root ID -> folder under root_dir. Roots 2 (Archive disk B),
# 3 (Video disk) and 13 (Old laptop) have no location here, as in the stand-ins.
LOCATIONS = {1: "archive-a", 4: "prior", 5: "vault", 11: "sources/canon-card", 12: "sources/phone",
             14: "lightroom-out", 15: "frame-sd-card", 16: "backup"}
SOURCE_KIND = {11: "card", 12: "phone", 13: "folder"}
SOURCE_PREFIX = {11: "D:/Cards/2019 Tuscany", 12: "Phone"}
"""Where each source root sat when it was imported: staging paths below it are relative to the root (CC-002)."""
EXPORT_ROOT, FRAME_ROOT, BACKUP_ROOT = 14, 15, 16

# SimilarGroups IDs (D-18: same-picture duplicates and similar photos share the table).
# 1-4 and 10 are the merge stand-in's own IDs; the others are given here.
SIMILAR_IDS = {1: 10, 2: 11, 3: 12}      # similar stand-in group -> SimilarGroups.id
COPIES_SIMILAR_IDS = {1: 20, 2: 21}      # copies stand-in import group -> SimilarGroups.id
WAITING_SIMILAR_ID = 22                  # archive stand-in: 9101 and 9102 are similar shots

NOT_STORED = [
    "imports: a source's kind (card, phone, folder) has no column; the root's name is kept, kind is lost",
    "imports: ImportSession has no source root column; source_directories holds [root_id] and source_device the name",
    "imports: kept files' folders (e.g. D:/Cards/2019 Tuscany/DCIM/100CANON) differ from fakes' folder; "
    "PhotoFolders keeps fakes' folder as the original",
    "vault: deleted photos keep their UniquePhotos row (DeletedFiles needs it) with the archive path as history",
    "imports: a filtered file's filter_reason is in FileProcessingLog (no ImportStaging column)",
    "imports: sidecar sha256 is the real hash of placeholder content, not the stand-in's made-up hash",
    "copies: photo 2's second copy has no file of its own",
    "merge: sharpness has no column; photo 8's copyright is a MetadataEvidence row of its kept copy",
    "merge: copies 101 and 104 are not stored (photos 1 and 19 keep their imports copies); 102 and 103 are new "
    "ImportStaging rows of photo 1; 103 can no longer be read because its original was deleted",
        "merge: photos 21 and 22 get 3 and 5 stars (merge stand-in) where fakes has none",
    "merge: in each duplicate group the second photo takes the first's taken date and position (copies share "
    "one moment and place); photos 8, 25 and 28 take the merge stand-in's original folder; photo 25's extra "
    "tag 'Boats' is not stored",
    "storage: used bytes and disk sizes come from the disk, not the stand-in's figures",
    "storage: the photos' file_hash is the real SHA-256 of the sample file, not fakes' made-up hash",
    "places: map area 'world' is built in (no row); 'tuscany' is MapAreas row 1 with made-up bounds",
    "places: scans 33-36 have a place but no position; their place is XMP-photoshop City, State and Country "
    "evidence (place words to suggest)",
    "albumexport: the Google sign-in state is not stored",
    "albums: album tags (origin album) are not written for album 2's members",
    "review: photo 20 is Pending in UnreliableDates (review stand-in) though fakes has no review status",
    "audit: the import log of session 2019-06-20_101500 is FileProcessingLog; 'recent' entries are 3 days ago at noon",
    "similar: a stand-in group's closeness is the Hamming distance of the stand-in's hashes to the pick",
    "filters/dates/review/archive: other session IDs (2019-06-20T18:00:00_card, 2026-11-30_001) do not exist",
    "underwater: the dive key is 'dive-1' or 'dive-2'; the depth model download state lives on the machine (D-38)",
    "filewriter: photo 48's pending tag write is a removed tag 'Trips|Italy' not yet written",
]

_STANDINS = ("storage", "imports", "copies", "dates", "merge", "archive", "vault", "filewriter", "filters",
             "review", "places", "similar", "underwater", "checkout", "albumexport", "audit")


def _standin(name: str) -> Any:
    return importlib.import_module(f"core.{name}.standin")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _signed(value: int) -> int:
    return value - (1 << 64) if value >= 1 << 63 else value


def _j(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def _ymd(taken: str | None) -> tuple[str | None, str | None, str | None]:
    if not taken:
        return None, None, None
    parts = taken[:10].split("-")
    return parts[0], parts[1] if len(parts) > 1 else None, parts[2] if len(parts) > 2 else None


def archive_folder(photo: fakes.FakePhoto, old_layout: bool = False) -> str:
    """Standard layout YYYY/MM/DD with 00 for unknown parts (0000/00/00 undated); today's
    month-name layout (2019/06-June/14) for the Tuscany photos the storage stand-in keeps there."""
    y, m, d = _ymd(photo.taken)
    if old_layout:
        return f"{y}/{m}-{MONTHS[int(m) - 1]}/{d}"          # type: ignore[arg-type]
    return f"{y or '0000'}/{m or '00'}/{d or '00'}"


pillow_heif.register_heif_opener()


# Read once per test run, so a library built just before midnight UTC and one built just after match.
_TODAY = datetime.now(timezone.utc).date()


class _Loader:
    def __init__(self, conn: sqlite3.Connection, root_dir: Path):
        self.c = conn
        self.root = root_dir
        self.ctx = RequestContext.new("test")
        self.hash: dict[int, str] = {}         # photo_id -> file_hash
        self.rel: dict[int, str] = {}          # photo_id -> relative path on archive disk A
        self.size: dict[int, int] = {}

    def ins(self, table: str, **cols: Any) -> int:
        names = ", ".join(cols)
        marks = ", ".join("?" for _ in cols)
        cur = self.c.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(cols.values()))
        return int(cur.lastrowid or 0)

    def folder(self, root_id: int) -> Path:
        return self.root / LOCATIONS[root_id]

    # -- files -----------------------------------------------------------------------------
    def make_file(self, root_id: int, rel: str, p: fakes.FakePhoto, *, tags: bool = True, rating: int | None = None,
                  size: tuple[int, int] = SIZE) -> Path:
        path = self.folder(root_id) / rel
        if p.media_kind == "video":
            return make_video(path)
        taken = p.taken.replace("T", " ") if p.taken and p.precision == "time" else None
        made = make_photo(path, taken=taken, camera=CAMERAS.get(p.camera or ""), size=size, gps=p.latlon,
                          seed=f"photo-{p.photo_id}", tags=sorted(p.tags) if tags and p.tags else None,
                          rating=rating or None)
        if p.photo_id in READ_ONLY_FILES:
            made.chmod(0o444)
        return made

    # -- the library -----------------------------------------------------------------------
    def run(self) -> None:
        self.people()
        self.storage()
        self.imports_sessions()
        self.saved_filters_and_holidays()
        self.photos()
        self.albums()
        self.imports_files()
        self.groups()
        self.dates()
        self.review()
        self.waiting()
        self.vault()
        self.places()
        self.underwater()
        self.checkout()
        self.audit()
        self.merge_details()
        self.holiday_dates()

    def people(self) -> None:
        for pid, person in sorted(fakes.library().people.items()):
            self.c.execute("INSERT INTO People (person_id, name, is_operator, created_timestamp) VALUES (?, ?, ?, ?) "
                           "ON CONFLICT (person_id) DO UPDATE SET name = excluded.name, "
                           "created_timestamp = excluded.created_timestamp",
                           (pid, person["name"], int(person["is_operator"]), person["created"]))

    def storage(self) -> None:
        roots = _standin("storage")._roots
        for rid, r in sorted(roots.items()):
            self.ins("StorageRoots", id=rid, kind=r["kind"], name=r["name"], position=r["position"],
                     fill_limit_pct=r["fill_limit_pct"], status=r["status"], volume_label=r["volume_label"],
                     created_timestamp=STAMP)
        for rid, src in sorted(_standin("imports")._state["sources"].items()):
            self.ins("StorageRoots", id=rid, kind="source", name=src["name"], created_timestamp=STAMP)
        self.ins("StorageRoots", id=EXPORT_ROOT, kind="export", name="Lightroom out", created_timestamp=STAMP)
        self.ins("StorageRoots", id=FRAME_ROOT, kind="album", name="Frame SD card", created_timestamp=STAMP)
        self.ins("StorageRoots", id=BACKUP_ROOT, kind="backup", name="Backup disk", created_timestamp=STAMP)
        for rid in LOCATIONS:
            self.folder(rid).mkdir(parents=True, exist_ok=True)
        _locate(self.c, self.root)

    def imports_sessions(self) -> None:
        im = _standin("imports")
        files = im._state["files"].values()
        for order, (rid, src) in enumerate(sorted(im._state["sources"].items()), 1):
            self.ins("SourceDirectories", root_id=rid, order_index=order, added_date=STAMP,
                     last_scanned=src["last_imported"], enabled=1, owner_id=src["owner_id"])
        for sid, s in im._state["sessions"].items():
            mine = [f for f in files if f["session_id"] == sid]
            self.ins("ImportSession", session_id=sid, start_timestamp=s["started"], end_timestamp=s["finished"],
                     status=s["state"], source_directories=_j([s["source_root_id"]]), operation_mode=s["originals"],
                     total_files_scanned=len(mine), total_files_processed=len(mine),
                     total_unique_files=sum(f["is_kept"] for f in mine),
                     total_duplicates=sum(f["status"] == "NotKept" for f in mine),
                     total_filtered=sum(f["status"] == "Filtered" for f in mine),
                     total_errors=sum(bool(f["problem"]) for f in mine), source_device=s["source_name"],
                     review_before_archive=int(s["review_before_archive"]), originals_mode=s["originals"],
                     import_speed=s["speed"], skip_videos=int(s["skip_videos"]),
                     originals_deleted=s["originals_deleted"])
        ar = _standin("archive")
        for sid, s in ar._sessions.items():
            self.ins("ImportSession", session_id=sid, start_timestamp=s["started"], status="finished",
                     source_device=s["source_name"], review_before_archive=1, originals_mode="copy",
                     import_speed="normal", skip_videos=0)
        audit = _standin("audit")
        self.ins("ImportSession", session_id=audit.SESSION, start_timestamp="2019-06-20T10:15:00Z",
                 end_timestamp="2019-06-20T10:30:00Z", status="finished", originals_mode="copy",
                 total_files_scanned=24, total_unique_files=19, total_duplicates=2, total_filtered=1,
                 total_errors=1)
        # new files waiting in the connected sources, for a real import to find
        card, phone = self.folder(11), self.folder(12)
        for n in range(1, 9):
            folder = card if n <= 4 else phone
            make_photo(folder / f"IMG_{9000 + n}.JPG", taken=f"2024-08-0{n} 10:00:00", size=SIZE,
                       seed=f"new-{n}", camera=("Canon", "EOS 80D") if n <= 4 else ("Apple", "iPhone 13"))
        make_video(card / "MVI_9100.MP4")
        (card / "Thumbs.db").write_bytes(b"\x00" * 64)

    @staticmethod
    def _source_relative(root_id: int, folder: str, name: str) -> str:
        prefix = SOURCE_PREFIX.get(root_id)
        if prefix and (folder == prefix or folder.startswith(prefix + "/")):
            folder = folder[len(prefix):].strip("/")
        else:
            folder = "/".join(folder.split("/")[1:])     # drop the drive or device name
        return f"{folder}/{name}" if folder else name

    def _source_file(self, root_id: int, rel: str, f: dict) -> int:
        """Make the file and return its real size (Move checks it before deleting an original)."""
        path = self.folder(root_id) / rel
        if f["status"] == "Filtered":                   # an icon: small, square, no camera
            make_photo(path, taken=None, camera=None, size=(32, 32), seed=f"source-{rel}")
        else:
            make_photo(path, taken="2022-05-03 11:00:00", camera=("Apple", "iPhone 13"), size=SIZE, seed=f"source-{rel}")
        return path.stat().st_size

    def saved_filters_and_holidays(self) -> None:
        fl = _standin("filters")
        for fid, sf in sorted(fakes.library().saved_filters.items()):
            # the sample's own filters and the rest of the shipped system filters the stand-in adds (core.filters._system)
            query = {**fl._query(sf), "group_by": sf.get("group_by", []), "sort": sf.get("sort", [])}
            self.ins("SavedQueries", id=fid, name=sf["name"], description=sf.get("description"),
                     query_json=_j(query), is_system=int(sf["is_system"]), created_date=STAMP)
        for hid, h in sorted(fl._state["holidays"].items()):
            self.ins("Holidays", id=hid, name=h["name"], source=h["source"], library_key=h["library_key"],
                     country=h["country"], category=h["category"], religion=h["religion"],
                     days_before=h["days_before"], days_after=h["days_after"], start_time=h["start_time"],
                     name_template=h["name_template"], default_keywords=_j(h["default_keywords"]),
                     enabled=int(h["enabled"]), month=h["month"], day=h["day"], since_year=h["since_year"])

    def holiday_dates(self) -> None:
        """Every holiday's dates in each year a photo is dated in and the year after (a window such as New Year's
        starts the year before), as the real module stores them; windows as the stand-in computes them."""
        fl = _standin("filters")
        dated = {int(r[0]) for r in self.c.execute("SELECT DISTINCT substr(taken_local, 1, 4) FROM PhotoFields "
                                                   "WHERE taken_local IS NOT NULL")}
        years = sorted(dated | {y + 1 for y in dated})
        for hid, h in sorted(fl._state["holidays"].items()):
            for year in years:
                window = fl._holiday_window(h, year)
                if window:
                    self.ins("HolidayDates", holiday_id=hid, year=year, start_datetime=window[0],
                             end_datetime=window[1])

    def photos(self) -> None:
        lib = fakes.library()
        meta = _standin("merge")._st["meta"]
        pending = _standin("filewriter")._pending
        old_layout = _standin("storage")._state["old_layout"]
        hashes = _standin("similar")._state["hashes"]
        sessions = {f["photo_id"]: f["session_id"] for f in _standin("imports")._state["files"].values()
                    if f["is_kept"] and f["photo_id"]}
        dates = _standin("dates")
        for pid, p in sorted(lib.photos.items()):
            m = meta.get(pid, {})
            rating = int(m["rating"]) if m.get("rating") else p.rating
            waits = pending.get(pid, {}).get("kinds", set())
            rel = f"{archive_folder(p, pid in old_layout)}/{p.file_name}"
            path = self.make_file(1, rel, p, tags="tags" not in waits,
                                  rating=None if "rating" in waits else rating, size=SIZE_OF.get(pid, SIZE))
            self.hash[pid], self.rel[pid], self.size[pid] = _sha(path), rel, path.stat().st_size
            ev = dates.get_date_evidence(self.ctx, pid)
            self._photo_rows(p, path, rel, session=sessions.get(pid), perceptual=hashes.get(pid),
                             date_source=ev["suggested"]["source"] if ev["suggested"] else None,
                             caption=m.get("caption"), lens=m.get("lens"))
            self._marks(p, rating, pending.get(pid))
            if pid in _standin("filewriter").READ_ONLY:
                path.chmod(0o444)
        for pid, w in sorted(pending.items()):
            for kind in sorted(w["kinds"] & {"date", "orientation"}):
                self.ins("PendingFileWrites", photo_id=pid, field=kind, queued_timestamp=w["queued"])
                if kind == "orientation":
                    self.c.execute("UPDATE PhotoFields SET orientation = 6 WHERE photo_id = ?", (pid,))

    def _photo_rows(self, p: fakes.FakePhoto, path: Path, rel: str, *, session: str | None,
                    perceptual: int | None, date_source: str | None, caption: str | None = None,
                    lens: str | None = None, root_id: int = 1) -> None:
        pid, file_hash = p.photo_id, _sha(path)
        y, mo, d = _ymd(p.taken)
        self.ins("PhotoIds", photo_id=pid, first_hash=file_hash, thumbnail_version=p.thumbnail_version,
                 owner_id=p.owner_id, created_timestamp=STAMP)
        self.ins("UniquePhotos", file_hash=file_hash, file_size=path.stat().st_size, file_name=p.file_name,
                 source_path=f"{p.folder}/{p.file_name}", create_datetime=p.taken, create_year=y,
                 create_month=mo, create_day=d, relative_path=rel, storage_type=p.media_kind,
                 date_source=date_source, date_reliable=int(p.date_level == 1),
                 metadata_quality_score=p.date_score or 0, photo_id=pid, root_id=root_id,
                 date_score=p.date_score, date_level=p.date_level, date_precision=p.precision,
                 perceptual_hash=_signed(perceptual) if perceptual is not None else None,
                 import_session_id=session)
        self._fields(p, path, caption=caption, lens=lens)
        self.ins("PhotoFolders", photo_id=pid, folder_path=p.folder, is_original=1, import_session_id=session,
                 added_timestamp=STAMP)

    def _fields(self, p: fakes.FakePhoto, path: Path, caption: str | None = None, lens: str | None = None) -> None:
        make, model = CAMERAS.get(p.camera or "", (None, None))
        width = height = None
        if p.media_kind == "photo":
            with Image.open(path) as img:
                width, height = img.size
        self.ins("PhotoFields", photo_id=p.photo_id, media_kind=p.media_kind, caption=caption, camera_make=make,
                 camera_model=model, lens=lens, width=width, height=height,
                 duration_seconds=1.0 if p.media_kind == "video" else None, taken_local=p.taken)

    def _marks(self, p: fakes.FakePhoto, rating: int, pending: dict[str, Any] | None) -> None:
        pid, file_hash = p.photo_id, self.hash[p.photo_id]
        waits = pending["kinds"] if pending else set()
        when = pending["queued"] if pending else STAMP
        if rating or p.colour_label or "rating" in waits:
            self.ins("PhotoMarks", photo_id=pid, rating=rating, color_label=p.colour_label, origin="operator",
                     changed_timestamp=when, written_to_file=int("rating" not in waits))
        for tag in sorted(p.tags):
            self.ins("PhotoTags", photo_id=pid, tag=tag.split("|")[-1], tag_path=tag, origin="operator",
                     added_timestamp=when, written_to_file=int("tags" not in waits))
        if "tags" in waits and not p.tags:       # a removed tag waiting to be written (photo 48)
            self.ins("PhotoTags", photo_id=pid, tag="Italy", tag_path="Trips|Italy", origin="operator",
                     added_timestamp=STAMP, removed_timestamp=when, written_to_file=0)
        for flag, action in (("favourite", "favorite"), ("red_x", "delete")):
            if getattr(p, flag):
                self.ins("TriageActions", file_hash=file_hash, action_type=action, marked_timestamp=STAMP,
                         photo_id=pid, origin="operator")

    def albums(self) -> None:
        lib = fakes.library()
        export = _standin("albumexport")._state["exports"]
        for aid, a in sorted(lib.albums.items()):
            shape = fakes.album_shape(a)
            e = export.get(aid)
            self.ins("Albums", id=aid, album_name=a["name"], storage_root_id=FRAME_ROOT if e else None,
                     created_timestamp=STAMP, photo_count=shape["photo_count"], sync_deletions=int(e["sync_deletions"]) if e else 1,
                     sort_order=aid, parent_id=a["parent_id"], membership=shape["membership"],
                     rules_json=_j(a["rules"]) if a.get("rules") else None,
                     shared_with=_j(shape["shared_with"]), group_by=_j(shape["group_by"]),
                     write_tags=int(shape["write_tags"]), is_protected=int(shape["is_protected"]),
                     is_pinned=int(shape["is_pinned"]), export_enabled=int(bool(e and e["enabled"])),
                     export_shape=e["shape"] if e else shape["export_shape"],
                     target_type=e["target_type"] if e else None, target_ref=str(FRAME_ROOT) if e else None,
                     copy_name_mode=e["copy_name_mode"] if e else "archive",
                     copy_name_template=e["copy_name_template"] if e else None,
                     last_refresh=e["last_refresh"] if e else None, last_rebuild=e["last_rebuild"] if e else None)
            for pos, pid in enumerate(lib.album_members.get(aid, []), 1):
                if e is None:
                    self.ins("AlbumMembers", album_id=aid, photo_id=pid, position=pos, added_timestamp=STAMP)
                    continue
                copied = pid in e["copies"]
                if copied:
                    shutil.copyfile(self.folder(1) / self.rel[pid], self.folder(FRAME_ROOT) / lib.photos[pid].file_name)
                self.ins("AlbumPhotos", album_id=aid, file_hash=self.hash[pid], added_timestamp=STAMP,
                         display_order=pos, relative_album_path=lib.photos[pid].file_name if copied else None,
                         photo_id=pid, copied_version=self.hash[pid] if copied else None)
                if copied:   # albumexport: the copies an album made are its FileLocations rows
                    self.ins("FileLocations", file_hash=self.hash[pid], storage_backend=e["target_type"],
                             location_type=f"album_export:{aid}:{e['target_type']}:{FRAME_ROOT}:",
                             relative_path=lib.photos[pid].file_name, cloud_bucket=str(FRAME_ROOT),
                             verified_at=e["last_refresh"])

    def imports_files(self) -> None:
        im = _standin("imports")
        lib = fakes.library()
        steps = {"Archived": "filed", "NotKept": "chosen", "Filtered": "filtered", "Unpaired": "found",
                 "Skipped": "found", "Staged": "read", "Queued": "merged"}
        moved = {sid for sid, s in im._state["sessions"].items() if s["originals_deleted"]}
        for fid, f in sorted(im._state["files"].items()):
            pid = f["photo_id"]
            if f["is_kept"]:
                file_hash = self.hash[pid]
            elif pid and f["already_in_archive"]:
                file_hash = self.hash[pid]          # the same file as the archived photo
            elif pid or f["status"] == "Staged":
                file_hash = hashlib.sha256(f"sample copy {fid}".encode()).hexdigest()
            else:
                file_hash = None
            gone = int(f["session_id"] in moved and f["status"] == "Archived")
            root_id = im._state["sessions"][f["session_id"]]["source_root_id"]
            rel = self._source_relative(root_id, f["original_folder"], f["file_name"])
            size = f["file_size"]
            if root_id in LOCATIONS and not gone and (f["status"] == "Filtered" or f["problem"]):
                size = self._source_file(root_id, rel, f)   # still on the card: Try again and Import anyway read it
            elif fid in COPY_FILES and root_id in LOCATIONS:  # a copy the operator can keep instead (merge)
                made = self.make_file(root_id, rel, lib.photos[pid], size=COPY_FILES[fid])
                size, file_hash = made.stat().st_size, _sha(made)
            self.ins("ImportStaging", id=fid, session_id=f["session_id"],
                     source_path=f"{f['original_folder']}/{f['file_name']}", original_filename=f["file_name"],
                     source_root_id=root_id, source_relative_path=rel,
                     media_kind=f["media_kind"], file_size=size, file_hash=file_hash,
                     group_key=self.hash[pid] if pid else None, photo_id=pid, is_kept=int(f["is_kept"]),
                     keep_reason=f["keep_reason"], own_date_score=f["own_date_score"],
                     date_score=lib.photos[pid].date_score if f["is_kept"] else None,
                     date_level=lib.photos[pid].date_level if f["is_kept"] else None,
                     move_verified=gone, original_deleted=gone, status=f["status"],
                     status_timestamp=f["status_time"], step="failed" if f["problem"] else steps[f["status"]],
                     problem=f["problem"])
            if f["filter_reason"]:
                self.ins("FileProcessingLog", session_id=f["session_id"],
                         source_path=f"{f['original_folder']}/{f['file_name']}", operation="filtered",
                         status="filtered", file_size=f["file_size"], process_timestamp=f["status_time"],
                         filter_reason=f["filter_reason"])
            if pid and not f["is_kept"]:
                self.c.execute("INSERT OR IGNORE INTO PhotoFolders (photo_id, folder_path, import_session_id, "
                               "added_timestamp) VALUES (?, ?, ?, ?)",
                               (pid, f["original_folder"], f["session_id"], f["status_time"]))
        merge_sidecars = _standin("merge")._st["sidecars"]
        for pid in sorted(lib.photos):
            for sc in im._sidecars(pid):
                self._sidecar(sc["sidecar_id"], pid, im._kept_file(pid), sc["kind"], sc["file_name"],
                              sc["link_strength"], sc["size"], sc["read"])
            kept = im._kept_file(pid)          # None for photo 37, archived before any sample import
            folder = kept["original_folder"] if kept else lib.photos[pid].folder
            for line in im._evidence(pid):
                self.ins("MetadataEvidence", id=line["evidence_id"], session_id=line["session_id"],
                         staging_id=line["file_id"], photo_id=pid,
                         source_path=f"{folder}/{line['file_name']}", file_hash=self.hash[pid],
                         origin=line["origin"], sidecar_id=line["sidecar_id"], tag_group=line["tag_group"],
                         tag_name=line["tag_name"], value=line["value"], binary_length=line["binary_length"],
                         binary_sha256=line["binary_sha256"], read_timestamp=line["read"])
            for clue in im._clues(pid):
                self.ins("EventClues", staging_id=clue["file_id"], photo_id=pid,
                         source_path=f"{lib.photos[pid].folder}/{lib.photos[pid].file_name}",
                         file_hash=self.hash[pid], clue_type=clue["clue_type"], value=clue["value"],
                         origin=clue["origin"])
        for pid, sc in sorted(merge_sidecars.items()):     # photo 26's sidecar that disagrees with the photo
            self._sidecar(sc["sidecar_id"], pid, im._kept_file(pid), "xmp", sc["file_name"], "probable", 2_048,
                          "2022-05-10T18:30:00Z")

    def _sidecar(self, sidecar_id: int, pid: int, kept: dict[str, Any] | None, kind: str, name: str,
                 strength: str, size: int, read: str) -> None:
        body = f"sample sidecar {sidecar_id}\n".encode()
        content = (body * (size // len(body) + 1))[:size]
        folder = kept["original_folder"] if kept else fakes.library().photos[pid].folder
        self.ins("Sidecars", id=sidecar_id, session_id=kept["session_id"] if kept else None,
                 staging_id=kept["file_id"] if kept else None, photo_id=pid, source_path=f"{folder}/{name}",
                 kind=kind, link_strength=strength, content=content, sha256=hashlib.sha256(content).hexdigest(),
                 size=size, read_timestamp=read)

    def groups(self) -> None:
        mg = _standin("merge")._st
        sim = _standin("similar")._state
        issues: dict[int, set[str]] = {}
        for gid, g in sorted(mg["groups"].items()):
            if g["kind"] == "duplicate":
                self._group(gid, "duplicate", None, None, g["status"], {pid: (0, None) for pid in g["members"]})
                for pid in g["members"]:
                    issues.setdefault(pid, set()).add("likely_duplicate")
        for sgid, g in sorted(sim["groups"].items()):
            pick = sim["hashes"][g["pick"]]
            members = {pid: (bin(sim["hashes"][pid] ^ pick).count("1"), d) for pid, d in g["members"].items()}
            self._group(SIMILAR_IDS[sgid], "similar", None, g["pick"], g["status"], members)
            if g["status"] == "open":
                for pid in members:
                    issues.setdefault(pid, set()).add("similar_stack")
        for g in _standin("copies")._state["similar"]:
            members = {m["photo_id"]: (m["closeness_bits"], m["decision"]) for m in g["members"]}
            self._group(COPIES_SIMILAR_IDS[g["group_id"]], "similar", g["session_id"], g["suggested_photo_id"],
                        g["status"], members)
        for pid in mg["sidecars"]:
            issues.setdefault(pid, set()).add("sidecar_conflict")
        for pid, rows in sorted(mg["resolutions"].items()):
            for r in rows:
                self.ins("MetadataResolutions", photo_id=pid, field=r["field"], value_taken=_j(r["value"]),
                         source_kind=r["source_kind"], source_file_hash=self.hash[pid], rule=r["rule"],
                         decided_timestamp=r["decided"])
        for pid, kinds in sorted(issues.items()):
            for kind in sorted(kinds):
                self.ins("PhotoIssues", photo_id=pid, issue=kind, created_timestamp=STAMP)

    def merge_details(self) -> None:
        """The merge stand-in's own sample details, where fakes and the other stand-ins differ."""
        mg = _standin("merge")._st
        lib = fakes.library()
        bits = {"exact": 0, "normal": 4, "loose": 20}       # core.merge's steps: exact <= 2, normal <= 6 bits
        for gid, g in sorted(mg["groups"].items()):
            if g["kind"] != "duplicate":
                continue
            self.c.execute("UPDATE SimilarGroupMembers SET closeness_bits = ? WHERE group_id = ?", (bits[g["step"]], gid))
            a, b = g["members"]
            self.c.execute("UPDATE PhotoFields SET taken_local = (SELECT taken_local FROM PhotoFields WHERE photo_id = ?) "
                           "WHERE photo_id = ?", (a, b))
            pos = self.c.execute("SELECT latitude, longitude, country, region, city FROM PhotoGPS "
                                 "WHERE photo_id = ? AND status = 'approved'", (a,)).fetchone()
            if pos is not None:
                self.c.execute("UPDATE PhotoGPS SET latitude = ?, longitude = ?, country = ?, region = ?, city = ? "
                               "WHERE photo_id = ? AND status = 'approved'", (*tuple(pos), b))
        for pid, m in sorted(mg["meta"].items()):
            p = lib.photos[pid]
            if m["folder"] != p.folder:
                self.c.execute("UPDATE PhotoFolders SET folder_path = ? WHERE photo_id = ? AND is_original = 1",
                               (m["folder"], pid))
            kept = self.c.execute("SELECT id, session_id, source_path FROM ImportStaging WHERE photo_id = ? "
                                  "AND is_kept = 1", (pid,)).fetchone()
            if m.get("copyright") and kept is not None:
                self.ins("MetadataEvidence", session_id=kept[1], staging_id=kept[0], photo_id=pid, source_path=kept[2],
                         file_hash=self.hash[pid], origin="file", tag_group="IFD0", tag_name="Copyright",
                         value=m["copyright"], read_timestamp=STAMP)
        for pid, sc in sorted(mg["sidecars"].items()):
            kept = self.c.execute("SELECT session_id FROM ImportStaging WHERE photo_id = ? AND is_kept = 1",
                                  (pid,)).fetchone()
            for name, value in sorted(sc["meta"].items()):
                if value is not None:
                    tag = {"caption": "Description", "title": "Title", "rating": "Rating"}[name]
                    self.ins("MetadataEvidence", session_id=kept[0], photo_id=pid, origin="sidecar",
                             sidecar_id=sc["sidecar_id"], source_path=sc["file_name"], tag_group="XMP-dc",
                             tag_name=tag, value=str(value), read_timestamp="2022-05-10T18:30:00Z")
        for c in mg["copies"].get(1, []):
            if c["kept"]:
                continue                                   # photo 1 keeps its imports copy
            self.ins("ImportStaging", session_id="2024-03-02T12:00:00-laptop",
                     source_path=f"{c['original_folder']}/{c['original_filename']}", original_deleted=int(not c["available"]),
                     original_filename=c["original_filename"], media_kind="photo", file_size=c["file_bytes"],
                     file_hash=hashlib.sha256(f"merge copy {c['copy_id']}".encode()).hexdigest(),
                     group_key=self.hash[1], photo_id=1, own_date_score=c["own_date_score"], status="NotKept",
                     status_timestamp=STAMP, step="merged")
        lib = fakes.library()
        for cid, u in sorted(mg["upgrades"].items()):
            rel = f"upgrades/{cid}/{u['incoming_file_name']}"     # the better copy, still on the phone (CC-007)
            made = self.make_file(UPGRADE_ROOT, rel, lib.photos[u["photo_id"]], size=UPGRADE_SIZE)
            self.ins("ImportStaging", session_id="2024-03-02T12:00:00-laptop",
                     source_path=f"{u['incoming_folder']}/{u['incoming_file_name']}",
                     source_root_id=UPGRADE_ROOT, source_relative_path=rel,
                     original_filename=u["incoming_file_name"], media_kind="photo", file_size=made.stat().st_size,
                     file_hash=_sha(made),
                     group_key=self.hash[u["photo_id"]], photo_id=u["photo_id"], own_date_score=u["incoming_score"],
                     status="NotKept", status_timestamp=STAMP, step="merged")

    def _group(self, gid: int, kind: str, session: str | None, pick: int | None, status: str,
               members: dict[int, tuple[int, str | None]]) -> None:
        self.ins("SimilarGroups", id=gid, kind=kind, session_id=session, pick_photo_id=pick, status=status,
                 created_timestamp=STAMP, settled_timestamp=None if status == "open" else STAMP)
        for pid, (bits, decision) in sorted(members.items()):
            self.ins("SimilarGroupMembers", group_id=gid, photo_id=pid, closeness_bits=bits, decision=decision)

    def dates(self) -> None:
        dates = _standin("dates")
        for folder, (matching, dated) in sorted(dates.FOLDER_RELIABILITY.items()):
            self.ins("FolderReliability", folder_path=folder, matching_refs=matching, dated_refs=dated,
                     reliability=(matching + 1) / (dated + 2), rules_version=dates.RULES_VERSION,
                     computed_timestamp=STAMP)
        for pid in sorted(fakes.library().photos):
            ev = dates.get_date_evidence(self.ctx, pid)
            for r in ev["dates_found"]:
                self.ins("DateEvidence", id=r["evidence_id"], photo_id=pid, family=r["family"],
                         source_label=r["label"], writer=r["writer"], date_value=r["value"],
                         precision=r["precision"], role=r["role"], from_copy=int(r["from_copy"]),
                         standalone_value=r["standalone_value"], points=r["points"], is_conflict=int(r["is_conflict"]),
                         note=r["note"], rules_version=ev["rules_version"])

    def review(self) -> None:
        lib = fakes.library()
        entries = _standin("review")._st["entries"]
        spot = _standin("review")._st["spot"]
        for pid, e in sorted(entries.items()):
            p = lib.photos[pid]
            reason = ("spot_check" if pid in spot else "before_1900" if e["before_1900"]
                      else f"date_level_{e['level']}")
            s = e["suggested"] or {}
            self.ins("UnreliableDates", file_hash=self.hash[pid], source_path=f"{p.folder}/{p.file_name}",
                     original_archive_path=self.rel[pid], relative_archive_path=self.rel[pid],
                     original_date=p.taken, flag_reason=reason, photo_id=pid, root_id=1, date_score=e["score"],
                     date_level=e["level"], suggested_date=s.get("value"), suggested_precision=s.get("precision"),
                     suggested_is_limit=int(bool(s.get("is_limit"))), review_status=e["status"])
            kinds = set(e["flags"])
            if e["status"] == "Pending":
                kinds |= {"no_date"} if p.taken is None else {"partial_date"} if p.precision in ("year", "month") else set()
            if e["before_1900"]:
                kinds.add("before_1900")
            for kind in sorted(kinds):
                self.c.execute("INSERT OR IGNORE INTO PhotoIssues (photo_id, issue, created_timestamp) VALUES (?, ?, ?)",
                               (pid, kind, STAMP))

    def waiting(self) -> None:
        ar = _standin("archive")
        issue_of = {"dates disagree": "dates_disagree", "partial date": "partial_date", "no date": "no_date"}
        similar: dict[str, list[int]] = {}
        for pid, w in sorted(ar._waiting.items()):
            p, sid = w["photo"], w["session_id"]
            rel = f"_waiting/{sid}/{p.file_name}"
            path = self.make_file(1, rel, p)
            self.hash[pid] = _sha(path)
            self.ins("PhotoIds", photo_id=pid, first_hash=self.hash[pid], created_timestamp=STAMP)
            self._fields(p, path)
            self.ins("ImportStaging", session_id=sid, source_path=f"{p.folder}/{p.file_name}",
                     original_filename=p.file_name, media_kind=p.media_kind, file_size=path.stat().st_size,
                     file_hash=self.hash[pid], group_key=self.hash[pid], photo_id=pid, is_kept=1,
                     keep_reason="only_copy", suggested_date=p.taken, date_precision=p.precision,
                     date_score=p.date_score, date_level=p.date_level, staging_root_id=1,
                     staging_relative_path=rel, status="Queued", status_timestamp=ar._sessions[sid]["started"],
                     step="merged")
            if w["reason"]:
                self.ins("PhotoIssues", photo_id=pid, issue=issue_of[w["reason"]], created_timestamp=STAMP)
            if w["similar"]:
                similar.setdefault(sid, []).append(pid)
        for sid, pids in similar.items():
            self._group(WAITING_SIMILAR_ID, "similar", sid, pids[0], "open", {pid: (0, None) for pid in pids})

    def vault(self) -> None:
        lib = fakes.library()
        for pid, rec in sorted(_standin("vault")._records.items(), key=lambda kv: kv[1]["deleted_id"]):
            p = lib.vault[pid]
            rel = f"{archive_folder(p)}/{p.file_name}"
            vault_rel = f"{rec['deleted_id']:04d}_{p.file_name}"
            path = self.make_file(5, vault_rel, p)
            self._photo_rows(p, path, rel, session=None, perceptual=None, date_source="camera")
            file_hash = _sha(path)
            if rec["purged"]:
                path.unlink()
            self.ins("DeletedFiles", id=rec["deleted_id"], file_hash=file_hash,
                     deletion_timestamp=rec["deleted"] + "Z", deletion_reason=rec["reason"],
                     file_size=rec["file_size"], creation_date=p.taken, relative_archive_path=rel,
                     relative_vault_path=vault_rel, archive_storage_type=p.media_kind, photo_id=pid,
                     archive_root_id=1, vault_root_id=5,
                     purged_timestamp=rec["purged"] + "Z" if rec["purged"] else None)

    def places(self) -> None:
        st = _standin("places")._state
        for place_id, sp in sorted(st["saved_places"].items()):
            self.ins("SavedPlaces", id=place_id, name=sp["name"], latitude=sp["latitude"],
                     longitude=sp["longitude"], radius_m=sp["radius_m"])
        for sid, s in sorted(st["suggestions"].items()):
            self.ins("PhotoGPS", id=sid, photo_id=s["photo_id"], latitude=s["latitude"], longitude=s["longitude"],
                     precision=s["precision"], status=s["status"], method=s["method"],
                     based_on_photo_id=s["based_on"][0] if s["based_on"] else None, reliability=s["reliability"],
                     reason=s["reason"], country=s["country"], region=s["region"], city=s["city"],
                     created_timestamp=STAMP)
        for pid, pos in sorted(st["positions"].items()):
            self.ins("PhotoGPS", photo_id=pid, latitude=pos["latitude"], longitude=pos["longitude"],
                     precision=pos["precision"], status="approved", method=pos["method"],
                     saved_place_id=pos["saved_place_id"], reliability="high", country=pos["country"],
                     region=pos["region"], city=pos["city"], created_timestamp=STAMP)
        for pid, p in sorted(fakes.library().photos.items()):     # a place but no position: place words to suggest
            kept = self.c.execute("SELECT id, session_id, source_path FROM ImportStaging WHERE photo_id = ? "
                                  "AND is_kept = 1", (pid,)).fetchone()
            if p.place and pid not in st["positions"] and kept is not None:
                for tag, value in zip(("Country", "State", "City"), p.place):
                    self.ins("MetadataEvidence", session_id=kept[1], staging_id=kept[0], photo_id=pid,
                             source_path=kept[2], file_hash=self.hash[pid], origin="file", tag_group="XMP-photoshop",
                             tag_name=tag, value=value, read_timestamp=STAMP)
        tuscany = st["areas"]["tuscany"]
        self.ins("MapAreas", id=1, name=tuscany["name"], north=44.5, south=42.2, east=12.4, west=9.7,
                 detail="auto" if tuscany["automatic"] else "manual", status="ready",
                 size_bytes=tuscany["size_bytes"], added_timestamp=STAMP)

    def underwater(self) -> None:
        for pid, s in sorted(_standin("underwater")._state.items()):
            self.ins("UnderwaterState", photo_id=pid, recognised=int(s["recognised"]), measured=_j(s["measured"]),
                     touched_by_operator=int(s["touched"]), needs_check=int(s["needs_check"]),
                     check_reason=s["reason"], dive_key="dive-1" if pid <= 25 else "dive-2",
                     updated_timestamp=STAMP)
            if s["needs_check"]:
                self.ins("PhotoIssues", photo_id=pid, issue="underwater_check", detail=s["reason"],
                         created_timestamp=STAMP)

    def checkout(self) -> None:
        st = _standin("checkout")._state
        lib = fakes.library()
        for e in st["log"]:
            pid = e["photo_id"]
            name = lib.photos[pid].file_name
            shutil.copyfile(self.folder(1) / self.rel[pid], self.folder(EXPORT_ROOT) / name)
            self.ins("ExportLog", id=e["export_id"], timestamp=e["exported"], photo_id=pid, file_hash=self.hash[pid],
                     destination_root_id=EXPORT_ROOT, destination_path=name, export_mode=e["mode"],
                     sidecar_format=e["sidecar_format"], exported_checksum=self.hash[pid])
        for cid, co in sorted(st["check_outs"].items()):
            pid = co["photo_id"]
            log = next(e["export_id"] for e in st["log"] if e["photo_id"] == pid)
            self.ins("CheckOuts", id=cid, photo_id=pid, file_hash=self.hash[pid], export_log_id=log,
                     root_id=EXPORT_ROOT, relative_path=lib.photos[pid].file_name, export_mode=co["mode"],
                     checksum_out=self.hash[pid], checked_out_timestamp=co["checked_out"],
                     checked_in_timestamp=co["checked_in"], status=co["status"])
            if co["checked_in"]:               # what came back: L5 keeps it in the check-in's audit entry
                self.ins("ChangeLog", id=90_000 + cid, changed_timestamp=co["checked_in"], user_id=1, source="test",
                         request_id=f"sample-check-in-{cid}", target_type="photo", target_id=str(pid),
                         field="check_in", new_value=_j({"check_out_id": cid, "status": co["status"],
                                                         "outcome": co["outcome"], "changes": co["changes"],
                                                         "pixels_changed": False,
                                                         "returned_checksum": self.hash[pid]}))

    def audit(self) -> None:
        audit = _standin("audit")
        recent = f"{(_TODAY - timedelta(days=3)).isoformat()}T12:00:00Z"
        for ch in audit._changes:
            when = ch["when"] if ch["when"].startswith(("2019", "2020", "2021")) else recent
            self.ins("ChangeLog", id=ch["change_id"], changed_timestamp=when, user_id=ch["user_id"],
                     source=ch["source"], request_id=ch["request_id"], target_type=ch["target_type"],
                     target_id=ch["target_id"], field=ch["field"],
                     old_value=None if ch["old_value"] is None else _j(ch["old_value"]),
                     new_value=None if ch["new_value"] is None else _j(ch["new_value"]))
        ops = {"duplicate": "duplicate", "filtered": "filtered", "skipped": "skipped", "error": "error"}
        for row in audit._log:
            dup = row["duplicate_of_photo_id"]
            self.ins("FileProcessingLog", id=10_000 + row["log_id"], session_id=row["session_id"],
                     source_path=f"{row['folder']}/{row['file_name']}", operation=ops[row["outcome"]],
                     status="error" if row["outcome"] == "error" else "done",
                     process_timestamp=row["when"], duplicate_of_hash=self.hash[dup] if dup else None,
                     error_message=row["reason"] if row["outcome"] == "error" else None,
                     filter_reason=row["reason"] if row["outcome"] == "filtered" else None,
                     filter_details=row["reason"] if row["outcome"] in ("duplicate", "skipped") else None)


def _locate(conn: sqlite3.Connection, root_dir: Path) -> None:
    """Point the located roots at root_dir on this machine."""
    conn.execute("DELETE FROM RootLocations")
    for rid, sub in sorted(LOCATIONS.items()):
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path, verified_timestamp) VALUES (?, ?, ?, ?)",
                     (rid, machine_id(), str(root_dir / sub), STAMP))


def load_sample_library(db: Database, root_dir: Path) -> None:
    """Write the stand-ins' sample library into an empty version 2 database, with its files under root_dir.

    Resets the stand-ins' sample data (fakes.reset()) and reads it from them, so IDs and values match.
    """
    for name in _STANDINS:
        _standin(name)                         # each stand-in registers its own reset hook on import
    fakes.reset()
    root_dir = Path(root_dir)
    db.write(lambda conn: _Loader(conn, root_dir).run())


# -- one build per test session -----------------------------------------------------------------

DB_NAME, FILES_NAME = "library.db", "library"


def build_template(folder: Path) -> Path:
    """Build the sample library once into folder (database and files); returns the folder."""
    from core.db import create_database
    db = create_database(folder / DB_NAME)
    try:
        load_sample_library(db, folder / FILES_NAME)
        db.connection().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        db.close()
    return folder


def install(template: Path, dest: Path, db_name: str = "impl.db") -> Database:
    """A test's own copy of the template: database file and sample files, located on this machine."""
    shutil.copyfile(template / DB_NAME, dest / db_name)
    shutil.copytree(template / FILES_NAME, dest / FILES_NAME, symlinks=True)
    db = open_database(dest / db_name)
    db.write(lambda conn: _locate(conn, dest / FILES_NAME))
    _map_source()
    return db


def _map_source() -> None:
    """places: this machine's map areas are cut from a small local map file, never downloaded in tests."""
    from core.places import _files
    _files.maps_folder().mkdir(parents=True, exist_ok=True)
    (_files.maps_folder() / "source.txt").write_text(str(MAP_FIXTURE) + "\n", encoding="utf-8")


def table_rows(db: Database) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of every table (RootLocations without machine and path), for comparing two builds."""
    out: dict[str, list[tuple[Any, ...]]] = {}
    for (name,) in db.query("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                            "ORDER BY name"):
        cols = "root_id" if name == "RootLocations" else "*"
        out[name] = [tuple(r) for r in db.query(f"SELECT {cols} FROM {name} ORDER BY 1")]
    out["DatabaseMetadata"] = [r[:4] + r[6:] for r in out["DatabaseMetadata"]]   # created and last used dates
    return out


def files_under(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


__all__ = ["NOT_STORED", "build_template", "install", "load_sample_library", "table_rows", "files_under",
           "archive_folder", "LOCATIONS"]
