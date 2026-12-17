#!/usr/bin/env python3
"""Restore a PyPhotoOrganizer backup without the app (Python 3.8 or later, nothing else needed).

    python3 restore_without_the_app.py "<the backup folder>" "<an empty folder>" [snapshot]

Restores the newest fully checked snapshot (or the one named) into the empty folder: the library
database as database/library.db and every file under files/<disk>/<its folders>/<its name>, each
checked by its SHA-256 checksum. It never changes anything in the backup folder.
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
    body = {k: v for k, v in data.items() if k != "self"}
    return body if data.get("self") == hashlib.sha256(canonical(body)).hexdigest() else None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def newest(root, wanted=None):
    found = []
    lines = os.path.join(root, "lines")
    for line in sorted(os.listdir(lines)) if os.path.isdir(lines) else []:
        snaps = os.path.join(lines, line, "snapshots")
        for name in os.listdir(snaps) if os.path.isdir(snaps) else []:
            m = SNAPSHOT.match(name)
            checked = sealed_json(os.path.join(snaps, name, "CHECKED.json")) if m else None
            if checked and checked.get("snapshot_id") == name and (wanted in (None, name)):
                found.append((int(m.group(1)), name, os.path.join(snaps, name), checked))
    found.sort(reverse=True)
    return found[0] if found else None


def safe(part):
    part = re.sub(r'[<>:"|?*\x00-\x1f]', "_", part).rstrip(" .")
    return part or "_"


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
        print("No fully checked snapshot was found.")
        return 1
    _, name, folder, checked = snap
    raw = open(os.path.join(folder, "files.json.gz"), "rb").read()
    if hashlib.sha256(raw).hexdigest() != checked["sha256"]["files.json.gz"]:
        print("The snapshot's file list is damaged; try an older snapshot by naming it.")
        return 1
    manifest = json.loads(gzip.decompress(raw).decode("utf-8"))
    os.makedirs(os.path.join(dest, "database"), exist_ok=True)
    db = os.path.join(dest, "database", "library.db")
    shutil.copyfile(os.path.join(folder, "library.db"), db)
    bad = 0 if sha256(db) == checked["sha256"]["library.db"] else 1
    roots = {int(k): "%s %s" % (k, safe(v.get("name") or "disk")) for k, v in manifest["roots"].items()}
    for root_id, rel, digest, size, flag in manifest["files"]:
        parts = [roots[int(root_id)]] + [safe(p) for p in rel.split("/")]
        out = os.path.join(dest, "files", *parts)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if os.path.exists(out):
            stem, ext = os.path.splitext(out)
            n = 2
            while os.path.exists("%s (%d)%s" % (stem, n, ext)):
                n += 1
            out = "%s (%d)%s" % (stem, n, ext)
        shutil.copyfile(os.path.join(root, "objects", digest[:2], digest), out)
        if sha256(out) != digest:
            print("Damaged: %s" % rel)
            bad += 1
    print("Restored snapshot %s: %d files and the database into %s; %s." % (
        name, len(manifest["files"]), dest, "every checksum matches" if not bad else "%d did not match" % bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
