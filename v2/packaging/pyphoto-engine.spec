# -*- mode: python -*-
"""PyInstaller spec for the frozen engine (C18): v2/packaging/build_engine.py runs it.

What: freezes desktop/python/engine_launcher.py (create the database if missing, watch stdin,
then run `python -m api`'s main) into one folder, dist/engine/, with the pyphoto-engine program,
the engine packages, core/db/schema.sql, core/shared/exiftool.config, the print finder's model
(core/edits/models/u2netp.onnx) and the built screens.
Why: the installed app must run without Python or the repository's .venv (Stack decisions,
"Frozen engine plus Electron Builder installers"). One-folder mode, not one-file: a one-file
program unpacks itself to a temporary folder on every start, which is slow for an app this size.
Outcome: dist/engine/pyphoto-engine [--watch-stdin] [--create-db] -- <python -m api arguments>;
the screens are at dist/engine/_internal/screens.

The core and api packages are kept as plain .py files on disk (module_collection_mode "py"),
not inside the program's archive, because the engine finds its modules by listing folders:
api.routes.service_modules() globs core/*/service.py and runtime.register_job_handlers() looks
for core/<module>/jobs.py. Inside the archive those folders would look empty.
"""
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

PACKAGING = Path(SPECPATH)
V2 = PACKAGING.parent
SCREENS = Path(os.environ.get("PYPHOTO_SCREENS_DIST", V2 / "screens" / "dist"))
if not (SCREENS / "index.html").exists():
    raise SystemExit(f"the screens are not built ({SCREENS}); run `npm ci && npm run build` in v2/screens")

# collect_submodules imports the packages in a helper process: it must find v2/ (core, api).
sys.path.insert(0, str(V2))
os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [str(V2), os.environ.get("PYTHONPATH")]))
engine_modules = collect_submodules("core", filter=lambda m: ".tests" not in m) + collect_submodules("api")
if not any(m.startswith("core.imports") for m in engine_modules):
    raise SystemExit("collect_submodules found no engine modules; is v2/ on the path?")

a = Analysis(
    [str(V2 / "desktop" / "python" / "engine_launcher.py")],
    pathex=[str(V2)],
    datas=[
        (str(V2 / "core" / "db" / "schema.sql"), "core/db"),
        (str(V2 / "core" / "shared" / "exiftool.config"), "core/shared"),
        (str(SCREENS), "screens"),
        # The holidays library's translations: holiday names in English come from its .mo files.
        *collect_data_files("holidays", includes=["locale/**/*.mo"]),
        # Crop for me's face detector (core/edits/_framing.py): the one Haar cascade file it loads.
        *collect_data_files("cv2", includes=["data/haarcascade_frontalface_alt2.xml"]),
        # Crop for me's print finder (core/edits/_printfinder.py): its salient-object model, run by cv2.dnn.
        (str(V2 / "core" / "edits" / "models" / "u2netp.onnx"), "core/edits/models"),
        (str(V2 / "core" / "edits" / "models" / "u2netp.LICENSE.txt"), "core/edits/models"),
        (str(V2 / "core" / "edits" / "models" / "face_detection_yunet_2023mar.onnx"), "core/edits/models"),
        (str(V2 / "core" / "edits" / "models" / "face_detection_yunet_2023mar.LICENSE.txt"), "core/edits/models"),
    ],
    # The holidays library imports each country and market module by name when it is first asked for it.
    # Voice typing (CC-092): whisper.cpp's binding, a top-level extension (_pywhispercpp) beside its package.
    hiddenimports=engine_modules + collect_submodules("uvicorn") + collect_submodules("holidays")
                  + ["_pywhispercpp", "pywhispercpp.model", "pywhispercpp.utils", "pywhispercpp.constants"],
    hookspath=[],
    runtime_hooks=[str(PACKAGING / "hooks" / "rthook_subprocess_env.py")],
    # The repository's .venv also holds version 1 (PySide6, SciPy); the engine never uses them.
    excludes=["PySide6", "shiboken6", "scipy", "tkinter", "matplotlib", "pytest", "_pytest", "IPython",
              "pywt", "imagehash", "piexif", "pygments", "jinja2",
              # pywhispercpp's examples and GUI (CC-092); its utils need tqdm and requests, so those stay
              "pywhispercpp.examples", "sounddevice", "webrtcvad", "PyQt5"],
    module_collection_mode={"core": "py", "api": "py"},
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="pyphoto-engine",
    console=True,
    strip=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="engine")
