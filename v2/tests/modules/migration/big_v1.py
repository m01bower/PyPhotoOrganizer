"""A large, made-up version 2.x database and archive for migration scale tests.

What: build(folder, photos=10_000, albums=300, big_album=5_000) writes today's live schema
(tests/contracts/sample_v1_schema.sql) into folder/PhotoDB.db and fills it the way the 2.x app
does: an archive of year/month/day folders with small real JPEG, HEIC, PNG and MP4/MOV files
(EXIF dates, cameras, GPS on a share), some filed under a date that is not their EXIF date, photos
with no date (year 1000), revision chains 2 to 4 long with their prior-revision files, rows from
before relative paths, photos in the delete vault (one restored), UnreliableDates rows at every
review state, source folders with album links and sub-albums ("Parent - a - b - c", as main.py
makes them), about 300 albums with and without copy folders on disk, photos in many albums, one
album holding big_album photos, names with apostrophes, unicode and spaces, and the audit,
triage, thumbnail and cloud tables. blocked=True also fills PendingOperations and CloudUploadQueue.
Why: the migration must be proved on an archive the size of a real one, never on the operator's
own; Truth records what was written into every file so a check can compare every row.
Outcome: a Big with the database's place, its folders and the truth per file version.

2.x writes no sidecar files of its own (exif_writer and image_modifier change the photo itself),
so the few .xmp, .json, .picasa.ini and Thumbs.db files here stand for files an operator or another
tool left in the archive folders: the migration must leave them as they are.

Run alone to make one in a folder: python -m tests.modules.migration.big_v1 <folder> [--photos N]
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
import shutil
import sqlite3
import struct
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from tests.contracts.sample_v1 import SCHEMA, WATCHER_SCHEMA

CAMERAS = [("Canon", "EOS 80D"), ("NIKON CORPORATION", "NIKON D750"), ("Apple", "iPhone 12"),
           ("SONY", "ILCE-7M3"), ("samsung", "SM-G991B")]
ODD_NAMES = ["Mom's birthday {i}", "Café ünïcode {i}", "東京 タワー {i}", "two  spaces {i}", "O'Brien's (best) {i}",
             "Zoë & Øyvind {i}", "trailing space {i} "]
SOURCES = ["Canon card", "Mom's Phone", "Dad's iPhone", "Scans 1990s", "Café Trip ü", "Old Laptop"]
REVISION_REASONS = ["rotation", "date_correction", "metadata_upgrade", "exif_edit"]
EPOCH_1904 = dt.datetime(1904, 1, 1)


@dataclass
class Truth:
    """What one file version holds, as written."""
    rel: str                                   # its place under the sample folder
    kind: str                                  # photo or video
    taken: str | None                          # EXIF DateTimeOriginal as 'YYYY-MM-DD HH:MM:SS', None: no date
    gps: tuple[float, float] | None
    camera: tuple[str, str] | None
    create_datetime: str                       # the date 2.x stored (its folder)
    photo: int                                 # the chain (photo) number
    current: bool                              # the chain's last version


@dataclass
class Big:
    db: Path
    folder: Path
    truth: dict[str, Truth] = field(default_factory=dict)
    chains: list[list[str]] = field(default_factory=list)
    big_album_id: int = 0
    copies: int = 0                            # album copy files on disk

    def place(self, kind: str) -> Path:
        return self.folder / kind


# --- files -----------------------------------------------------------------------------------

def _dms(x: float) -> tuple[IFDRational, IFDRational, IFDRational]:
    x = abs(x)
    d = int(x)
    m = int(round((x - d) * 60, 6))
    s = round(((x - d) * 60 - m) * 60 * 100)
    return IFDRational(d, 1), IFDRational(m, 1), IFDRational(s, 100)


def _exif(taken: str | None, camera: tuple[str, str] | None, gps: tuple[float, float] | None) -> Image.Exif:
    e = Image.Exif()
    e[0x0112] = 1                 # Orientation: PNG keeps an EXIF block only when its first directory has a tag
    if camera:
        e[0x010F], e[0x0110] = camera
    if taken:
        ifd = e.get_ifd(0x8769)
        ifd[0x9003] = ifd[0x9004] = taken.replace("-", ":", 2)
    if gps:
        g = e.get_ifd(0x8825)
        g[1], g[2] = ("N" if gps[0] >= 0 else "S"), _dms(gps[0])
        g[3], g[4] = ("E" if gps[1] >= 0 else "W"), _dms(gps[1])
    return e


def _photo(path: Path, seed: str, taken: str | None, camera: tuple[str, str] | None,
           gps: tuple[float, float] | None) -> None:
    """A tiny image with its own pixels (so its own hash) and real EXIF, as JPEG, PNG or HEIC by extension."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pixels = random.Random(seed).randbytes(32 * 24 * 3)
    img = Image.frombytes("RGB", (32, 24), pixels)
    ext = path.suffix.lower()
    if ext == ".heic":
        import pillow_heif
        pillow_heif.register_heif_opener()
        img.save(path, "HEIF", exif=_exif(taken, camera, gps))
    elif ext == ".png":
        img.save(path, "PNG", exif=_exif(taken, camera, gps))
    else:
        img.save(path, "JPEG", quality=80, exif=_exif(taken, camera, gps))


def _video(path: Path, seed: str, taken: str | None) -> None:
    """A minimal MP4/MOV (ftyp, moov with a movie header carrying the creation time, mdat): readable, not playable."""
    def box(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", 8 + len(payload)) + kind + payload
    created = int((dt.datetime.fromisoformat(taken) - EPOCH_1904).total_seconds()) if taken else 0
    mvhd = box(b"mvhd", bytes(4) + struct.pack(">IIII", created, created, 1000, 1000)
               + struct.pack(">IH", 0x00010000, 0x0100) + bytes(10)
               + struct.pack(">9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000) + bytes(24)
               + struct.pack(">I", 2))
    brand = b"qt  " if path.suffix.lower() == ".mov" else b"isom"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(box(b"ftyp", brand + struct.pack(">I", 512) + brand + b"mp42") + box(b"moov", mvhd)
                     + box(b"mdat", hashlib.sha256(seed.encode()).digest() * 4))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ymd(value: str) -> str:
    return f"{value[:4]}/{value[5:7]}/{value[8:10]}"


# --- the build -------------------------------------------------------------------------------

def build(folder: Path, *, photos: int = 10_000, albums: int = 300, big_album: int = 5_000,
          blocked: bool = False, seed: int = 7, name: str = "PhotoDB.db") -> Big:
    """Make the database and its archive. photos: revision chains (photo IDs); file versions are about 9% more."""
    rng = random.Random(seed)
    folder.mkdir(parents=True, exist_ok=True)
    b = Big(folder / name, folder)
    for kind in ("archive", "videos", "prior", "vault", "albums", "backup", "sources"):
        b.place(kind).mkdir(exist_ok=True)
    for s in SOURCES:
        (b.place("sources") / s / "DCIM").mkdir(parents=True, exist_ok=True)

    up: list[tuple] = []          # UniquePhotos rows
    fpl: list[tuple] = []         # FileProcessingLog rows
    unreliable: list[tuple] = []
    deleted: list[tuple] = []
    upgrades: list[tuple] = []
    renames: list[tuple] = []
    sessions = [f"s{n:03d}" for n in range(1, 21)]
    f = folder
    for i in range(1, photos + 1):
        roll = rng.random()
        video = roll < 0.03
        ext = (".mov" if rng.random() < 0.3 else ".mp4") if video else \
            ".heic" if roll < 0.05 else ".png" if roll < 0.07 else rng.choice([".jpg", ".jpg", ".jpg", ".JPG", ".jpeg"])
        stem = rng.choice(ODD_NAMES).format(i=i) if rng.random() < 0.04 else (f"MOV_{i:05d}" if video else f"IMG_{i:05d}")
        file_name = stem + ext
        undated = rng.random() < 0.03
        day = dt.datetime(2001, 1, 1) + dt.timedelta(days=rng.randrange(0, 24 * 365), seconds=rng.randrange(6, 86000))
        taken = None if undated else day.strftime("%Y-%m-%d %H:%M:%S")
        wrong = not undated and rng.random() < 0.04
        stored = "1000-01-01" if undated else \
            ((day + dt.timedelta(days=rng.choice([-400, -31, -3, 2, 45, 380]))).strftime("%Y-%m-%d %H:%M:%S") if wrong
             else taken)
        camera = None if video or rng.random() < 0.15 else rng.choice(CAMERAS)
        gps = None
        if not video and rng.random() < 0.3:
            gps = (round(rng.uniform(-60, 70) * 3600) / 3600, round(rng.uniform(-170, 170) * 3600) / 3600)
        session = rng.choice(sessions)
        source = SOURCES[1] if rng.random() < 0.5 else rng.choice(SOURCES)    # one phone folder holds half
        length = rng.choice([2, 2, 2, 3, 4]) if rng.random() < 0.08 and not video else 1
        reason = rng.choice(REVISION_REASONS) if length > 1 else None
        in_vault = rng.random() < 0.01
        restored = in_vault and rng.random() < 0.1
        old_style = rng.random() < 0.02                       # before relative paths (2.x schema 4)
        chain: list[str] = []
        for v in range(length):
            last = v == length - 1
            v_taken, v_stored = taken, stored
            if last and reason == "date_correction" and not undated:
                v_taken = v_stored = (day - dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
            folder_kind = "videos" if video else "archive" if last else "prior"
            ymd = _ymd(v_stored)
            fname = file_name if last else f"{stem}_{hashlib.sha256(f'{i}-{v}'.encode()).hexdigest()[:8]}{ext}"
            rel = f"{ymd}/{fname}"
            gone = last and in_vault and not restored
            on_disk = b.place("vault" if gone else folder_kind) / rel
            if video:
                _video(on_disk, f"v{i}-{v}", v_taken)
            else:
                _photo(on_disk, f"p{i}-{v}", v_taken, camera, gps)
            h = _sha(on_disk)
            b.truth[h] = Truth(str(on_disk.relative_to(f)), "video" if video else "photo", v_taken, gps, camera,
                               v_stored, i, last)
            chain.append(h)
            storage_type = "video_archive" if video else "archive" if last else "prior_revision"
            base = b.place(folder_kind)
            src = str(f / "sources" / source / "DCIM" / file_name) if v == 0 else None
            up.append((h, "partial-" + h[:12], 16384, on_disk.stat().st_size, str(base / rel), src,
                       chain[-2] if v else None, reason if v else None,
                       f"2022-0{v + 1}-01T10:00:00" if v else None, v_stored, v_stored[:4], v_stored[5:7],
                       v_stored[8:10], "content-" + h[:16], None if old_style and last else rel,
                       None if old_style and last else storage_type,
                       "fallback" if undated else "os_metadata" if wrong else "exif",
                       0 if undated or wrong else 1, 20 if undated else 50))
            if v == 0:
                fpl.append((session, src, str(base / rel), h, "partial-" + h[:12], "copy", "success",
                            "2019-07-01T09:01:00"))
            else:
                upgrades.append(("2022-02-02T10:00:00", session, chain[-2], h, str(base / rel),
                                 str(b.place("prior") / b.truth[chain[-2]].rel.split("/", 1)[1])))
            if gone or (last and restored):
                deleted.append((h, str(base / rel), str(b.place("vault") / rel), "2023-03-03T10:00:00", "blurry",
                                session, on_disk.stat().st_size, v_stored, int(restored),
                                "2023-04-04T10:00:00" if restored else None, rel, rel, storage_type))
        b.chains.append(chain)
        cur = chain[-1]
        arch = str(b.place("videos" if video else "archive") / _ymd(b.truth[cur].create_datetime) / file_name)
        rel_cur = f"{_ymd(b.truth[cur].create_datetime)}/{file_name}"
        if undated:
            unreliable.append((cur, src_of(f, source, file_name), arch, arch, "1000-01-01", "fallback", "year_1000",
                               None, None, 0, rel_cur))
        elif (wrong and rng.random() < 0.3) or rng.random() < 0.03:     # most misfiled photos 2.x never noticed
            state = rng.random()
            corrected = (day.strftime("%Y-%m-%d") if state < 0.6 else None)
            unreliable.append((cur, src_of(f, source, file_name), arch, arch, b.truth[cur].create_datetime[:10],
                               "os_metadata" if wrong else "exif", "suspicious" if not wrong else "no_exif", corrected,
                               "2021-05-05T10:00:00" if corrected else None, int(bool(corrected) and state < 0.3),
                               rel_cur))
        if rng.random() < 0.01:
            renames.append((cur, f"DSC_{i:05d}{ext}", file_name, "2018-01-01T10:00:00"))

    conn = sqlite3.connect(b.db)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    c = conn.cursor()
    c.execute("INSERT INTO DatabaseMetadata (id, database_name, description, archive_location, video_archive_location, "
              "prior_revision_archive_location, separate_video_archive, created_date, schema_version, total_photos, "
              "delete_vault_location, backup_location, thumbnail_cache_dir, filename_template, enable_file_rename) "
              "VALUES (1, 'Family photos', 'made for the scale tests', ?, ?, ?, 1, '2015-03-01T10:00:00', 9, ?, ?, ?, ?, "
              "'{original_name}', 0)",
              (str(f / "archive"), str(f / "videos"), str(f / "prior"), len(up), str(f / "vault"), str(f / "backup"),
               str(f / "thumbs")))
    c.executemany("INSERT INTO UniquePhotos (file_hash, partial_hash, partial_hash_bytes, file_size, file_name, "
                  "source_path, revised_photo, revision_reason, revision_timestamp, create_datetime, create_year, "
                  "create_month, create_day, content_hash, relative_path, storage_type, date_source, date_reliable, "
                  "metadata_quality_score) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", up)
    c.executemany("INSERT INTO ImportSession (session_id, start_timestamp, end_timestamp, status, source_directories, "
                  "destination_directory, total_files_scanned) VALUES (?, '2019-07-01T09:00:00', "
                  "'2019-07-01T10:00:00', 'completed', ?, ?, 0)",
                  [(s, str(f / "sources"), str(f / "archive")) for s in sessions])
    c.executemany("INSERT INTO FileProcessingLog (session_id, source_path, destination_path, file_hash, partial_hash, "
                  "operation, status, process_timestamp) VALUES (?,?,?,?,?,?,?,?)", fpl)
    c.executemany("INSERT INTO UnreliableDates (file_hash, source_path, archive_path, original_archive_path, "
                  "original_date, date_source, flag_reason, corrected_date, correction_timestamp, "
                  "needs_reorganization, relative_archive_path) VALUES (?,?,?,?,?,?,?,?,?,?,?)", unreliable)
    c.executemany("INSERT INTO DeletedFiles (file_hash, original_archive_path, delete_vault_path, deletion_timestamp, "
                  "deletion_reason, deleted_by_session, file_size, creation_date, is_restored, restore_timestamp, "
                  "relative_archive_path, relative_vault_path, archive_storage_type) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  deleted)
    c.executemany("INSERT INTO MetadataUpgradeHistory (upgrade_timestamp, session_id, original_file_hash, "
                  "incoming_file_hash, archive_path, prior_revision_path) VALUES (?,?,?,?,?,?)", upgrades)
    c.executemany("INSERT INTO FileRenameHistory (file_hash, original_filename, renamed_filename, rename_timestamp) "
                  "VALUES (?,?,?,?)", renames)
    current = [ch[-1] for ch in b.chains]
    c.executemany("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, unmarked_timestamp) "
                  "VALUES (?,?,?,?)", [(h, rng.choice(["favorite", "delete", "review"]), "2021-01-01T10:00:00",
                                        None if rng.random() < 0.7 else "2021-02-01T10:00:00")
                                       for h in rng.sample(current, len(current) // 50)])
    c.executemany("INSERT INTO DuplicateMapping (original_hash, original_path, duplicate_source_path, first_seen_session, "
                  "first_seen_timestamp) VALUES (?, ?, ?, 's001', '2019-07-01T09:02:00')",
                  [(h, str(f / b.truth[h].rel), f"backup/copy {n}.jpg")
                   for n, h in enumerate(rng.sample(current, len(current) // 30))])
    c.executemany("INSERT INTO ThumbnailCache (file_hash, thumbnail_path, thumbnail_size, created_timestamp, "
                  "last_accessed_timestamp) VALUES (?, ?, 256, '2021-01-01', '2021-01-01')",
                  [(h, str(f / "thumbs" / (h + ".jpg"))) for h in current[: len(current) // 10]])
    c.executemany("INSERT INTO CloudSyncStatus (file_hash, storage_location, cloud_provider, upload_status) "
                  "VALUES (?, 'archive', 's3', 'completed')", [(h,) for h in current[:50]])
    c.executemany("INSERT INTO FileLocations (file_hash, location_type, storage_backend, relative_path) "
                  "VALUES (?, 'archive', 'local', ?)", [(h, b.truth[h].rel.split("/", 1)[1]) for h in current[:50]])
    c.executemany("INSERT INTO SavedQueries (name, description, query_json, is_system, created_date) "
                  "VALUES (?, ?, ?, ?, '2020-01-01T10:00:00')",
                  [(name, None, json.dumps(q), system) for name, q, system in saved_searches(f)])
    c.execute("INSERT INTO QuickBackups (backup_path, backup_reason, created_timestamp) VALUES (?, 'before import', "
              "'2019-07-01T08:59:00')", (str(f / "backup/PhotoDB-1.db"),))
    c.execute("INSERT INTO AuditRetentionSettings (id) VALUES (1)")
    c.execute("INSERT INTO FavoritesArchive (id, archive_location, auto_copy_enabled) VALUES (1, ?, 0)",
              (str(f / "favourites"),))
    _albums(c, b, rng, albums, big_album, current)
    if blocked:
        c.execute("INSERT INTO PendingOperations (operation_id, operation_type, source_path, target_path, file_hash, "
                  "status, created_timestamp) VALUES ('op1', 'rotate', 'a', 'b', ?, 'pending', '2024-01-01')",
                  (current[0],))
        c.executemany("INSERT INTO CloudUploadQueue (file_hash, local_path, target_storage, target_path) "
                      "VALUES (?, ?, 'archive', ?)", [(h, str(f / b.truth[h].rel), "a") for h in current[:2]])
    conn.commit()
    conn.execute("PRAGMA journal_mode = WAL")
    conn.close()
    _strays(b, rng)
    watcher = sqlite3.connect(folder / ".autoimport_state.db")
    watcher.executescript(WATCHER_SCHEMA)
    watcher.executemany("INSERT INTO ProcessedFiles (file_path, file_size, status, result_hash, watch_directory) "
                        "VALUES (?, ?, ?, ?, ?)",
                        [(str(f / "sources" / SOURCES[n % 6] / "DCIM" / f"w{n}.jpg"), 100, "imported", h,
                          str(f / "sources")) for n, h in enumerate(current[:200])])
    watcher.execute("INSERT INTO ImportRuns (run_id, start_time, files_scanned, files_imported) "
                    "VALUES ('run-1', '2024-01-01T08:00:00', 200, 200)")
    watcher.commit()
    watcher.close()
    return b


def saved_searches(f: Path) -> list[tuple[str, dict, int]]:
    """The searches 2.x made itself (database_metadata.initialize_system_queries) and ones an operator saved from
    the query panel (photo_review/query_panel.get_current_filters): some 3.0 can convert, some it cannot."""
    return [
        ("Recent Imports (Last 7 Days)", {"import_date_from": "2024-05-01", "import_date_to": "2024-05-08"}, 1),
        ("Unreliable Dates - Pending", {"has_unreliable_date": True, "has_corrected_date": False}, 1),
        ("Needs Reorganization", {"needs_reorganization": True}, 1),
        ("Photos This Year", {"creation_date_from": "2024-01-01", "creation_date_to": "2024-12-31"}, 1),
        ("All Photos", {}, 1),
        ("Summer 2019", {"creation_date_from": "2019-06-01", "creation_date_to": "2019-08-31"}, 0),
        ("summer 2019", {"creation_date_from": "2019-07-01", "creation_date_to": "2019-07-31"}, 0),
        ("Album 003", {"folder_path": str(f / "archive" / "2012" / "05")}, 0),
        ("Mom's 2015 folder", {"folder_path": str(f / "archive" / "2015")}, 0),
        ("Dates to fix", {"has_unreliable_date": True, "has_corrected_date": False,
                          "creation_date_from": "2010-01-01"}, 0),
        ("Beach search", {"search_text": "beach"}, 0),
        ("No videos 2018", {"creation_date_from": "2018-01-01", "creation_date_to": "2018-12-31",
                            "hide_videos": True}, 0),
        ("IMG files", {"filename_pattern": "IMG_"}, 0),
        ("Old versions", {"version_filter": "all", "has_revisions": True}, 0),
        ("Trip folder", {"folder_path": str(f / "sources" / "Mom's Phone")}, 0),
    ]


def src_of(f: Path, source: str, file_name: str) -> str:
    return str(f / "sources" / source / "DCIM" / file_name)


def _albums(c: sqlite3.Cursor, b: Big, rng: random.Random, count: int, big_album: int, current: list[str]) -> None:
    """Top albums, sub-albums made by source folders (2.x links each to its top album, names 'Top - a - b - c'),
    members, and copies on disk for the albums whose folder still exists."""
    f, albums_dir = b.folder, b.place("albums")
    top_n = max(4, count * 2 // 5)
    rows: list[tuple] = []           # id, name, storage, has_copies
    for n in range(1, top_n + 1):
        name = rng.choice(["Trip to Italy", "Mom's 60th", "Café days ü", "Ski 東京", "Beach  house"]) + f" {n}" \
            if rng.random() < 0.15 else f"Album {n:03d}"
        if n == 2:
            name = "album 001"                           # differs from 'Album 001' by case only (D-23)
        rows.append((n, name, str(albums_dir / name.strip()), rng.random() < 0.7))
    b.big_album_id = 1
    rows[0] = (1, "Album 001", str(albums_dir / "Album 001"), True)
    links = []                       # source id, parent album, sub album, relative subdir
    sources = [(n + 1, str(f / "sources" / s)) for n, s in enumerate(SOURCES)]
    parents = [r for r in rows[2:7]]
    next_id = top_n + 1
    made: dict[tuple[int, str], int] = {}
    while next_id <= count:
        parent = parents[(next_id - top_n) % len(parents)]
        src = sources[parents.index(parent)]
        depth = 1 + (next_id % 3)
        parts = [f"d{(next_id // 3 + k) % 7}" if k else f"sub {next_id}" for k in range(depth)]
        rel = "/".join(parts)
        if (src[0], rel) in made:
            next_id += 1
            continue
        name = f"{parent[1]} - " + " - ".join(parts)
        rows.append((next_id, name, str(Path(parent[2]) / rel), parent[3] and rng.random() < 0.8))
        links.append((src[0], parent[0], next_id, rel))
        made[(src[0], rel)] = next_id
        next_id += 1
    c.executemany("INSERT INTO Albums (id, album_name, album_description, storage_location, created_timestamp, "
                  "photo_count, sync_deletions) VALUES (?, ?, NULL, ?, '2019-08-01T10:00:00', 0, ?)",
                  [(r[0], r[1], r[2], r[0] % 2) for r in rows])
    c.executemany("INSERT INTO SourceDirectories (id, path, order_index, added_date, album_id, enable_sub_albums) "
                  "VALUES (?, ?, ?, '2019-06-01T10:00:00', ?, ?)",
                  [(s[0], s[1], s[0], parents[s[0] - 1][0] if s[0] <= len(parents) else None,
                    1 if s[0] <= len(parents) else 0) for s in sources])
    c.executemany("INSERT INTO SourceDirectorySubAlbums (source_directory_id, parent_album_id, sub_album_id, "
                  "relative_subdir_path, created_timestamp) VALUES (?, ?, ?, ?, '2019-07-01T09:00:00')", links)
    # members: the big album, a few photos in very many albums, and a handful per album
    members: dict[int, set[str]] = {r[0]: set() for r in rows}
    members[1] = set(rng.sample(current, min(big_album, len(current))))
    popular = rng.sample(current, 20)
    for h in popular:
        for aid in rng.sample(list(members), min(len(members), rng.randrange(40, 80))):
            members[aid].add(h)
    for aid in members:
        if aid != 1:
            members[aid] |= set(rng.sample(current, rng.randrange(5, 40)))
    revised = [ch[0] for ch in b.chains if len(ch) > 1][:30]     # added before the photo was revised
    for n, h in enumerate(revised):
        members[rows[3 + n % (len(rows) - 3)][0]].add(h)
    by_id = {r[0]: r for r in rows}
    album_rows = []
    for aid, hashes in members.items():
        _, _, storage, copies = by_id[aid]
        for k, h in enumerate(sorted(hashes)):
            src = f / b.truth[h].rel
            copy_name = Path(b.truth[h].rel).name
            dest = Path(storage) / copy_name
            if copies:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
                b.copies += 1
            relative = None if rng.random() < 0.1 else copy_name
            album_rows.append((aid, h, str(dest), "2019-08-01T10:00:00", k, relative))
    c.executemany("INSERT INTO AlbumPhotos (album_id, file_hash, album_file_path, added_timestamp, display_order, "
                  "relative_album_path) VALUES (?,?,?,?,?,?)", album_rows)
    c.executemany("UPDATE Albums SET photo_count = ? WHERE id = ?", [(len(v), k) for k, v in members.items()])


def _strays(b: Big, rng: random.Random) -> None:
    """Files other tools left in the archive folders; never ours to touch."""
    currents = [b.folder / b.truth[ch[-1]].rel for ch in b.chains]
    for p in rng.sample(currents, max(3, len(currents) // 200)):
        if p.parent.parent.parent.parent.name == "archive":
            p.with_suffix(".xmp").write_text("<x:xmpmeta xmlns:x='adobe:ns:meta/'/>", encoding="utf-8")
            (p.parent / ".picasa.ini").write_text(f"[{p.name}]\nstar=yes\n", encoding="utf-8")
            p.with_name(p.name + ".json").write_text('{"title": "x"}', encoding="utf-8")
            (p.parent / "Thumbs.db").write_bytes(b"\0" * 64)


if __name__ == "__main__":
    import argparse
    import time
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--photos", type=int, default=10_000)
    ap.add_argument("--albums", type=int, default=300)
    ap.add_argument("--big-album", type=int, default=5_000)
    a = ap.parse_args()
    t = time.time()
    out = build(Path(a.folder), photos=a.photos, albums=a.albums, big_album=a.big_album)
    print(f"{len(out.truth)} file versions, {len(out.chains)} photos, {out.copies} album copies "
          f"in {time.time() - t:.1f}s")
