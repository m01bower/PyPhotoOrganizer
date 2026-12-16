"""Build the frozen engine and the bundled ExifTool for the desktop installer (C18).

What: python packaging/build_engine.py [--screens] [--skip-engine] [--skip-exiftool]
  1. --screens: builds the screens first (npm ci && npm run build in v2/screens).
  2. Freezes the engine with PyInstaller (pyphoto-engine.spec) into packaging/dist/engine/.
  3. Fetches the pinned Image-ExifTool release, checks its SHA-256 and unpacks the program and
     its library into packaging/dist/exiftool/ (Linux and Mac; the system perl runs it).
Why: electron-builder ships packaging/dist/engine and packaging/dist/exiftool as extraResources,
so the installed app needs neither Python nor the repository (Stack decisions: frozen engine).
Outcome: the two folders above; run with the repository's .venv python, which has the engine's
packages and the build extra (pip install -e '.[build]').
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent
V2 = PACKAGING.parent
DIST = PACKAGING / "dist"
WORK = PACKAGING / "build"

# ExifTool: pinned release and the SHA-256 from https://exiftool.org/checksums.txt.
# exiftool.org keeps only the newest release; older ones stay on SourceForge.
EXIFTOOL_VERSION = "13.69"
EXIFTOOL_SHA256 = "6426f72d4c1e4f5893f0d00da7b4131512c31722bed07fc15f189f50b2c9af36"
EXIFTOOL_URLS = (
    f"https://exiftool.org/Image-ExifTool-{EXIFTOOL_VERSION}.tar.gz",
    f"https://sourceforge.net/projects/exiftool/files/Image-ExifTool-{EXIFTOOL_VERSION}.tar.gz/download",
)


def run(cmd: list[str], cwd: Path) -> None:
    print("+", " ".join(cmd), f"(in {cwd})", flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def build_screens() -> None:
    npm = shutil.which("npm") or sys.exit("npm is not on PATH")
    run([npm, "ci", "--no-audit", "--no-fund"], V2 / "screens")
    run([npm, "run", "build"], V2 / "screens")


def freeze_engine() -> Path:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        sys.exit("PyInstaller is missing: pip install -e '.[build]' (from v2/) into the build Python")
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
         "--distpath", str(DIST), "--workpath", str(WORK / "pyinstaller"),
         str(PACKAGING / "pyphoto-engine.spec")], PACKAGING)
    exe = DIST / "engine" / ("pyphoto-engine.exe" if os.name == "nt" else "pyphoto-engine")
    if not exe.exists():
        sys.exit(f"PyInstaller finished but {exe} is missing")
    return exe


def _download() -> Path:
    cache = WORK / "downloads" / f"Image-ExifTool-{EXIFTOOL_VERSION}.tar.gz"
    if cache.exists() and _sha256(cache) == EXIFTOOL_SHA256:
        return cache
    cache.parent.mkdir(parents=True, exist_ok=True)
    errors = []
    for url in EXIFTOOL_URLS:
        try:
            print(f"downloading {url}", flush=True)
            req = urllib.request.Request(url, headers={"User-Agent": "pyphoto-build"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(cache, "wb") as out:
                shutil.copyfileobj(resp, out)
        except OSError as e:
            errors.append(f"{url}: {e}")
            print(f"  failed: {e}", flush=True)
            continue
        if _sha256(cache) == EXIFTOOL_SHA256:
            return cache
        errors.append(f"{url}: checksum does not match")
        cache.unlink()
    sys.exit("could not fetch ExifTool:\n  " + "\n  ".join(errors))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def bundle_exiftool() -> Path:
    """packaging/dist/exiftool/: the exiftool script, lib/ (Image::ExifTool, File::RandomAccess)
    and README (which holds the licence: the same terms as Perl). Docs and tests are left out."""
    if os.name == "nt":
        sys.exit("Windows: bundle the exiftool.org Windows build instead (not done yet)")
    archive = _download()
    out = DIST / "exiftool"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    top = f"Image-ExifTool-{EXIFTOOL_VERSION}/"
    with tarfile.open(archive) as tar:
        members = [m for m in tar.getmembers()
                   if m.name in (top + "exiftool", top + "README") or m.name.startswith(top + "lib/")]
        for m in members:
            m.name = m.name[len(top):]
        tar.extractall(out, members=members, filter="data")
    script = out / "exiftool"
    # The release starts with "#!/usr/bin/perl -w"; env finds perl wherever the system keeps it.
    text = script.read_bytes()
    first, rest = text.split(b"\n", 1)
    if first.startswith(b"#!") and b"perl" in first:
        script.write_bytes(b"#!/usr/bin/env perl\n" + rest)
    script.chmod(0o755)
    (out / "VERSION").write_text(EXIFTOOL_VERSION + "\n")
    perl = shutil.which("perl")
    if perl:
        ver = subprocess.run([perl, str(script), "-ver"], capture_output=True, text=True, check=True)
        print(f"bundled ExifTool runs: {ver.stdout.strip()}", flush=True)
    return out


def folder_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--screens", action="store_true", help="build the screens first (npm ci && npm run build)")
    p.add_argument("--skip-engine", action="store_true", help="do not run PyInstaller")
    p.add_argument("--skip-exiftool", action="store_true", help="do not fetch and unpack ExifTool")
    args = p.parse_args(argv)
    if args.screens:
        build_screens()
    if not args.skip_engine:
        exe = freeze_engine()
        print(f"frozen engine: {exe} ({folder_size(exe.parent) / 1e6:.0f} MB)", flush=True)
    if not args.skip_exiftool:
        out = bundle_exiftool()
        print(f"ExifTool {EXIFTOOL_VERSION}: {out} ({folder_size(out) / 1e6:.0f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
