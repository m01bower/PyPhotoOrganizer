"""Screenshots of the real app in each design board's state, beside the board, for comparing.

Usage (from v2/):
    python -m tests.visual.shoot [--board NAME ...] [--theme dark|light] [--out DIR]
    python -m tests.visual.shoot --scene fresh-albums [--theme dark|light] [--out DIR]

What: builds a fresh database and archive from the sample library with made-up photos
(tests/visual/library.py), builds the screens when screens/dist is older than screens/src,
then runs Electron (desktop/node_modules) with driver.js: the real engine on that database,
an offscreen 1600 x 1000 window, one small script per board (boards.js) driving the real UI,
and capturePage() to DIR/<Board>.png (DIR/<Board>-light.png in the light theme). Writes
DIR/index.html: each board's title (Spec 7's Board list), its design JPG and the screenshot
side by side, with what could not be reached.
Boards: every board of the Board list but Tablet and Phone (not built). Without --theme, all
of them dark plus the "Light mode" boards light; --theme picks one theme for all given boards.
--board takes a board name (PhotoReview, PhotoReviewLight...).
--scene takes a scene (SCENES): shots that are not boards, on another library, each beside the
board it is compared with. fresh-albums: a fresh library (tests/visual/fresh.py: an empty
database and a real import, no albums, no saved filters of the operator's own), the album
editor from empty to a written filter album; shot dark and light unless --theme is given.
DIR defaults to $CLAUDE_SCRATCH/pyphoto-boards when set, else /tmp/pyphoto-boards. Nothing is
written into the repository. Not collected by pytest (no test_ files).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

V2 = Path(__file__).resolve().parents[2]
REPO = V2.parent
SPEC7 = REPO / "docs" / "v2" / "Spec 7 - Screen design.md"
DESIGNS = REPO / "docs" / "v2" / "screens"
NOT_BUILT = ("Tablet", "Phone")


SCENES: dict[str, dict] = {
    "fresh-albums": {
        "library": "fresh",
        "title": "Albums from a fresh library: imported photos, no albums, no saved filters of the operator's own",
        "shots": [  # (script in boards/fresh.js, board compared, what the shot shows)
            ("FreshAlbumsEmpty", "AlbumTree", "Albums opened with no albums yet"),
            ("FreshAlbumsHandPicked", "AlbumHandPicked", "+ Album: a new hand-picked album, nothing in it yet"),
            ("FreshAlbumsNone", "AlbumTree", "+ Album, then None: an album that holds albums"),
            ("FreshAlbumsFilter", "AlbumNew", "+ Album, then Filter: no saved filter chosen yet"),
            ("FreshAlbumsFilterList", "AlbumNew", "The Saved filter list, ending with + Build a new filter here…"),
            ("FreshAlbumsBuild", "FilterFinalWindow", "+ Build a new filter here…: the filter builder with a live count"),
            ("FreshAlbumsScope", "AlbumNew", "The new filter chosen; where it looks still to choose"),
            ("FreshAlbumsWritten", "AlbumTree", "Where it looks chosen and written: the album shows its photos"),
        ],
    },
}


def scene_plan(names: list[str], theme: str | None) -> list[dict[str, str]]:
    shots = []
    for name in names:
        for script, board, what in SCENES[name]["shots"]:
            for t in ([theme] if theme else ["dark", "light"]):
                shots.append({"name": script, "base": script, "theme": t, "file": script + ("-light" if t == "light" else ""),
                              "board": board, "what": what, "scene": name})
    return shots


def write_scene_index(out: Path, shots: list[dict[str, str]], results: list[dict]) -> Path:
    by_file = {r["file"]: r for r in results}
    designs = out / "designs"
    designs.mkdir(exist_ok=True)
    e = html.escape
    rows = []
    for s in shots:
        design_name = s["board"] + ("Light" if s["theme"] == "light" and (DESIGNS / f"{s['board']}Light.jpg").exists() else "")
        jpg = DESIGNS / f"{design_name}.jpg"
        if jpg.exists():
            shutil.copyfile(jpg, designs / jpg.name)
        notes = by_file.get(s["file"] + ".png", {"notes": ["no screenshot: the shooter stopped before this shot"]})["notes"]
        note_html = "".join(f"<li>{e(n)}</li>" for n in notes)
        rows.append(f'<section id="{e(s["file"])}"><h2>{e(s["what"])} <small>{e(s["file"])} beside {e(design_name)}</small></h2>'
                    f'{f"<ul class=notes>{note_html}</ul>" if note_html else ""}'
                    f'<div class=pair><figure><img src="designs/{e(jpg.name)}" alt="design"><figcaption>Design board {e(design_name)}'
                    f'</figcaption></figure><figure><img src="{e(s["file"])}.png" alt="screenshot"><figcaption>The app ({e(s["theme"])})'
                    f'</figcaption></figure></div></section>')
    titles = "; ".join(SCENES[n]["title"] for n in dict.fromkeys(s["scene"] for s in shots))
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Scenes and the boards</title><style>
body{{font:14px system-ui,sans-serif;margin:16px;background:#f4f4f6;color:#111}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:12px}} figure{{margin:0}} img{{width:100%;border:1px solid #bbb}}
figcaption{{color:#555;font-size:12px}} section{{margin-bottom:36px}} h2{{font-size:16px}} small{{color:#777;font-weight:normal}}
.notes{{background:#fff3cd;border:1px solid #e0c060;padding:6px 6px 6px 24px}}
</style></head><body><h1>{e(titles)}</h1><p>Built {time.strftime('%Y-%m-%d %H:%M')}, 1600 x 1000.</p>{''.join(rows)}</body></html>"""
    index = out / "index.html"
    index.write_text(page, encoding="utf-8")
    return index


def board_list() -> list[dict[str, str]]:
    """Spec 7's Board list: page, title and name of each board, in its order."""
    text = SPEC7.read_text(encoding="utf-8")
    rows = text.split("## Board list", 1)[1]
    out = []
    for page, title, name in re.findall(r"^\| ([^|]+?) \| ([^|]+?) \| \[(\w+)\]", rows, re.M):
        out.append({"page": page, "title": title, "name": name})
    return out


def plan(boards: list[dict[str, str]], wanted: list[str], theme: str | None) -> list[dict[str, str]]:
    """The shots to take: name (the board compared), base (its script), theme and file name."""
    wanted = set(wanted) | {n[:-len("Light")] for n in wanted if n.endswith("Light")}
    shots = []
    for b in boards:
        light = b["page"] == "Light mode"
        base = b["name"][:-len("Light")] if light else b["name"]
        if b["page"] in NOT_BUILT or (wanted and b["name"] not in wanted and base not in wanted):
            continue
        if theme is None:
            t = "light" if light else "dark"
        elif light:
            continue              # one theme for all: the base board is shot in it
        else:
            t = theme
        shots.append({"name": b["name"], "base": base, "theme": t, "file": base + ("-light" if t == "light" else "")})
    return shots


def default_out() -> Path:
    scratch = os.environ.get("CLAUDE_SCRATCH")
    return Path(scratch) / "pyphoto-boards" if scratch else Path(tempfile.gettempdir()) / "pyphoto-boards"


def build_screens() -> Path:
    screens = V2 / "screens"
    dist = screens / "dist" / "index.html"
    newest = max(p.stat().st_mtime for p in (screens / "src").rglob("*") if p.is_file())
    newest = max(newest, *(p.stat().st_mtime for p in (screens / "index.html", screens / "vite.config.ts")))
    if not dist.exists() or dist.stat().st_mtime < newest:
        print("building the screens (screens/dist is older than screens/src)...", flush=True)
        subprocess.run(["npm", "run", "build"], cwd=screens, check=True, stdout=subprocess.DEVNULL)
    return dist.parent


def electron() -> Path:
    exe = os.environ.get("PYPHOTO_ELECTRON") or str(V2 / "desktop" / "node_modules" / "electron" / "dist" / "electron")
    if not Path(exe).exists():
        sys.exit(f"Electron not found at {exe}: run npm ci in v2/desktop, or set PYPHOTO_ELECTRON")
    return Path(exe)


def run_driver(cfg_path: Path, env: dict[str, str], timeout: int) -> int:
    proc = subprocess.Popen([str(electron()), str(Path(__file__).with_name("driver.js")), "--config", str(cfg_path),
                             "--no-sandbox"], env={**os.environ, **env}, start_new_session=True)
    try:
        return proc.wait(timeout=timeout)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        print("the board shooter took too long; stopping it", file=sys.stderr)
        return 1
    finally:
        # Electron stops the engine itself; whatever is still alive in its group goes now
        # (Ctrl+C first, so the engine runs its own stop; then for good).
        for sig, wait in ((signal.SIGINT, 10), (signal.SIGKILL, 0)):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                break
            end = time.time() + wait
            while time.time() < end and _group_alive(proc.pid):
                time.sleep(0.2)
        proc.wait()


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False


def write_index(out: Path, boards: list[dict[str, str]], shots: list[dict[str, str]], results: list[dict]) -> Path:
    by_file = {r["file"]: r for r in results}
    info = {b["name"]: b for b in boards}
    designs = out / "designs"
    designs.mkdir(exist_ok=True)
    e = html.escape
    rows = []

    def row(b: dict[str, str], design_name: str, shot: str, notes: list[str]) -> str:
        jpg = DESIGNS / f"{design_name}.jpg"
        if jpg.exists():
            shutil.copyfile(jpg, designs / jpg.name)
        design = f'<img src="designs/{e(jpg.name)}" alt="design {e(design_name)}">' if jpg.exists() else "<p>no design image</p>"
        note_html = "".join(f"<li>{e(n)}</li>" for n in notes)
        return (f'<section id="{e(b["name"])}"><h2>{e(b["page"])}: {e(b["title"])} <small>{e(b["name"])}</small></h2>'
                f'{f"<ul class=notes>{note_html}</ul>" if note_html else ""}'
                f'<div class=pair><figure>{design}<figcaption>Design board</figcaption></figure>'
                f'<figure>{shot}<figcaption>The app</figcaption></figure></div></section>')

    for s in shots:
        b = info[s["name"]]
        design_name = s["name"]
        if s["theme"] == "light" and (DESIGNS / f"{s['base']}Light.jpg").exists():
            design_name = f"{s['base']}Light"
        r = by_file.get(s["file"] + ".png", {"notes": ["no screenshot: the shooter stopped before this board"]})
        rows.append(row(b, design_name, f'<img src="{e(s["file"])}.png" alt="screenshot {e(s["file"])}">', r["notes"]))
    for b in boards:
        if b["page"] in NOT_BUILT:
            rows.append(row(b, b["name"], "<p class=nb>not built: the tablet and phone layouts are later work</p>", []))
    boards = [info[s["name"]] for s in shots] + [b for b in boards if b["page"] in NOT_BUILT]
    toc = "".join(f'<a href="#{html.escape(b["name"])}">{html.escape(b["name"])}</a> ' for b in boards)
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Boards and the app</title><style>
body{{font:14px system-ui,sans-serif;margin:16px;background:#f4f4f6;color:#111}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:12px}} figure{{margin:0}} img{{width:100%;border:1px solid #bbb}}
figcaption{{color:#555;font-size:12px}} section{{margin-bottom:36px}} h2{{font-size:16px}} small{{color:#777;font-weight:normal}}
.notes{{background:#fff3cd;border:1px solid #e0c060;padding:6px 6px 6px 24px}} .nb{{color:#a00}} .toc a{{margin-right:6px}}
</style></head><body><h1>Design boards beside the real app</h1><p>Built {time.strftime('%Y-%m-%d %H:%M')}, 1600 x 1000.</p>
<p class=toc>{toc}</p>{''.join(rows)}</body></html>"""
    index = out / "index.html"
    index.write_text(page, encoding="utf-8")
    return index


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m tests.visual.shoot", description=__doc__.split("\n\n")[0])
    p.add_argument("--board", action="append", default=[], help="a board name (repeat for more); default all")
    p.add_argument("--theme", choices=["dark", "light"], help="one theme for every board; default dark, Light boards light")
    p.add_argument("--scene", action="append", default=[], choices=sorted(SCENES), help="a scene instead of boards (repeat for more)")
    p.add_argument("--out", type=Path, default=None, help="output folder (default $CLAUDE_SCRATCH/pyphoto-boards)")
    p.add_argument("--timeout", type=int, default=600, help="seconds before the shooter is stopped")
    args = p.parse_args(argv)
    out = (args.out or default_out()).resolve()
    if out == REPO or REPO in out.parents:
        sys.exit("the output folder must be outside the repository")
    boards = board_list()
    names = {b["name"] for b in boards}
    unknown = [n for n in args.board if n not in names]
    if unknown:
        sys.exit(f"unknown board(s): {', '.join(unknown)}")
    if args.scene and args.board:
        sys.exit("give boards or scenes, not both (they use different libraries)")
    shots = scene_plan(args.scene, args.theme) if args.scene else plan(boards, args.board, args.theme)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()
    started = time.time()
    work = Path(tempfile.mkdtemp(prefix="pyphoto-boards-"))
    try:
        if args.scene:
            from tests.visual import fresh
            db, env = fresh.build(work / "library")
        else:
            from tests.visual import library
            db, env = library.build(work / "library")
        print(f"library ready ({time.time() - started:.0f} s)", flush=True)
        cfg = {"v2": str(V2), "python": sys.executable, "db": str(db), "screens": str(build_screens()),
               "out": str(out), "boards": shots}
        cfg_path = work / "config.json"
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        code = run_driver(cfg_path, env, args.timeout)
    finally:
        from core.shared import exiftool
        exiftool.close_all()
        shutil.rmtree(work, ignore_errors=True)
    results_file = out / "results.json"
    results = json.loads(results_file.read_text(encoding="utf-8")) if results_file.exists() else []
    index = write_scene_index(out, shots, results) if args.scene else write_index(out, boards, shots, results)
    gaps = [r for r in results if r["notes"]]
    print(f"\n{len(results)} of {len(shots)} {'shots' if args.scene else 'boards'} shot in {time.time() - started:.0f} s; "
          f"{len(gaps)} with notes. Open {index}")
    return code


if __name__ == "__main__":
    sys.exit(main())
