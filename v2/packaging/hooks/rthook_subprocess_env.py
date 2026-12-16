"""PyInstaller runtime hook: give programs the engine starts the computer's own library path.

What: the frozen program's loader points LD_LIBRARY_PATH at the bundled libraries and keeps the
original in LD_LIBRARY_PATH_ORIG; this puts the original back in os.environ.
Why: the engine starts the system's perl (ExifTool) and ffmpeg; with the bundled libraries first
they could load the wrong libssl, libz or libstdc++ and fail. The engine itself is unaffected:
the dynamic loader reads LD_LIBRARY_PATH only when the process starts.
Outcome: child processes see the same library path the user's session has.
"""
import os
import sys

if sys.platform.startswith("linux"):
    bundled = getattr(sys, "_MEIPASS", None)
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is not None:
        os.environ["LD_LIBRARY_PATH"] = original
    elif bundled and bundled in os.environ.get("LD_LIBRARY_PATH", "").split(os.pathsep):
        os.environ.pop("LD_LIBRARY_PATH", None)
