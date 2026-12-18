#!/usr/bin/env python3
"""Restore a PyPhotoOrganizer backup without the app (Python 3.8 or later, nothing else needed).

    python3 restore_without_the_app.py "<the backup folder>" "<an empty folder>" [snapshot]

Restores the main line's newest checked snapshot (the one lines/main/latest.json names, when it is
whole; otherwise the main line's newest checked one), or the snapshot named, into the empty folder:
the library database as database/library.db and every file under files/<disk>/<its folders>/<its
name>, each checked by its SHA-256 checksum. A file that is missing or damaged in the backup is
reported and the rest are still restored. It never changes anything in the backup folder.
This copy is written into every backup folder by the app (D-45).
"""
import gzip
import hashlib
import json
import os
import re
import shutil
import sys

SNAPSHOT = re.compile(r"^\d{8}T\d{6}Z-g(\d+)-[0-9a-f]{8}$")


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def sealed_json(path):
    try:
        with open(path, "rb") as f:
            data = json.loads(f.read().decode("ascii"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    body = {k: v for k, v in data.items() if k != "self"}
    return body if data.get("self") == hashlib.sha256(canonical(body)).hexdigest() else None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def checked_of(folder):
    """CHECKED.json of a snapshot folder, when it is whole and belongs to that folder."""
    m = SNAPSHOT.match(os.path.basename(folder))
    checked = sealed_json(os.path.join(folder, "CHECKED.json")) if m else None
    if checked is None or checked.get("snapshot_id") != os.path.basename(folder):
        return None
    if not isinstance(checked.get("sha256"), dict):
        return None
    return int(m.group(1)), checked


def snapshots_of(root, line):
    snaps = os.path.join(root, "lines", line, "snapshots")
    found = []
    for name in os.listdir(snaps) if os.path.isdir(snaps) else []:
        got = checked_of(os.path.join(snaps, name))
        if got:
            found.append((got[0], name, os.path.join(snaps, name), got[1]))
    found.sort(reverse=True)
    return found


def newest(root, wanted=None, line="main"):
    """As the app reads it (find_latest): the pointer when it is whole and agrees with the snapshot's
    CHECKED.json, else the line's newest checked snapshot. A snapshot named is looked for in every line."""
    if wanted is not None:
        lines = os.path.join(root, "lines")
        for each in sorted(os.listdir(lines)) if os.path.isdir(lines) else []:
            for snap in snapshots_of(root, each):
                if snap[1] == wanted:
                    return snap
        return None
    pointer = sealed_json(os.path.join(root, "lines", line, "latest.json"))
    if pointer and isinstance(pointer.get("snapshot_id"), str):
        folder = os.path.join(root, "lines", line, "snapshots", pointer["snapshot_id"])
        got = checked_of(folder)
        if got and hashlib.sha256(canonical_sealed(got[1])).hexdigest() == pointer.get("checked_sha256"):
            return got[0], pointer["snapshot_id"], folder, got[1]
    found = snapshots_of(root, line)
    return found[0] if found else None


def canonical_sealed(body):
    """The bytes of a sealed JSON file, as the app writes them."""
    body = {k: v for k, v in body.items() if k != "self"}
    return canonical(dict(body, self=hashlib.sha256(canonical(body)).hexdigest()))


RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | {"LPT%d" % i for i in range(1, 10)}


def safe(part):
    """A name Windows file systems (NTFS, FAT, exFAT) accept, as the app restores it: characters they refuse
    become _, trailing dots and spaces go, and the names Windows keeps for devices (CON, NUL, COM1, with any
    extension) get a _ in front."""
    part = re.sub(r'[<>:"|?*\x00-\x1f]', "_", part).rstrip(" .")
    if not part or part.split(".")[0].rstrip(" ").upper() in RESERVED:
        part = "_" + part
    return part


def place(src, out):
    """Copy src to out, or to "name (2).ext" and so on when out is taken; returns where it went."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    stem, ext = os.path.splitext(out)
    n = 1
    while True:
        try:
            with open(out, "xb") as f, open(src, "rb") as g:
                shutil.copyfileobj(g, f, 1 << 20)
            return out
        except FileExistsError:
            n += 1
            out = "%s (%d)%s" % (stem, n, ext)
        except OSError:
            try:
                os.unlink(out)
            except OSError:
                pass
            raise


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    root, dest = argv[1], argv[2]
    if os.path.isfile(os.path.join(root, "PyPhotoOrganizer Backup", "BACKUP.json")):
        root = os.path.join(root, "PyPhotoOrganizer Backup")
    if os.path.exists(dest) and os.listdir(dest):
        print("The folder to restore into must be empty.")
        return 2
    snap = newest(root, argv[3] if len(argv) > 3 else None)
    if snap is None:
        print("No fully checked snapshot was found%s." % (" with that name" if len(argv) > 3 else " in the main line"))
        return 1
    _, name, folder, checked = snap
    try:
        with open(os.path.join(folder, "files.json.gz"), "rb") as f:
            raw = f.read()
    except OSError:
        raw = b""
    if hashlib.sha256(raw).hexdigest() != checked["sha256"].get("files.json.gz"):
        print("The snapshot's file list is damaged; try an older snapshot by naming it.")
        return 1
    try:
        manifest = json.loads(gzip.decompress(raw).decode("utf-8"))
    except (OSError, ValueError, EOFError):
        manifest = None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        print("The snapshot's file list cannot be read; try an older snapshot by naming it.")
        return 1
    os.makedirs(os.path.join(dest, "database"), exist_ok=True)
    db = os.path.join(dest, "database", "library.db")
    try:
        shutil.copyfile(os.path.join(folder, "library.db"), db)
        bad = 0 if sha256(db) == checked["sha256"].get("library.db") else 1
    except OSError as exc:
        print("The snapshot's database could not be read (%s); the files are restored all the same." % (
            exc.strerror or exc))
        bad = 1
    if bad:
        print("Damaged: the database (try an older snapshot by naming it)")
    roots = {}
    for k, v in (manifest.get("roots") or {}).items():
        roots[int(k)] = "%s %s" % (k, safe((v.get("name") if isinstance(v, dict) else None) or "disk"))
    done = 0
    for root_id, rel, digest, size, flag in manifest["files"]:
        src = os.path.join(root, "objects", digest[:2], digest)
        if not os.path.isfile(src):
            print("Missing in the backup: %s" % rel)
            bad += 1
            continue
        top = roots.get(int(root_id), "%s disk" % root_id)
        out, error = None, None
        # The name as it was; a disk that refuses it (NTFS, FAT and exFAT refuse CON, a:b, a trailing dot)
        # gets the safe name, as the app restores it.
        for parts in ([top] + rel.split("/"), [top] + [safe(p) for p in rel.split("/")]):
            try:
                out = place(src, os.path.join(dest, "files", *parts))
                break
            except OSError as exc:
                out, error = None, exc
        if out is None:
            print("Could not be written to the folder restored into: %s (%s)" % (rel, error.strerror or error))
            bad += 1
            continue
        if sha256(out) != digest:
            print("Damaged: %s" % rel)
            bad += 1
            continue
        done += 1
    print("Restored snapshot %s: %d files and the database into %s; %s." % (
        name, done, dest, "every checksum matches" if not bad else "%d could not be restored or did not match" % bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
