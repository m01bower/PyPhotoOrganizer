"""The screens (v2/screens) type-check and build.

What: runs `npm run build` (tsc --noEmit, then vite build into a temporary folder).
Why: the screens are typed against the generated api/types.ts, so a contract change that
breaks a screen shows up in the Python suite too.
Outcome: skipped when Node or the screens' node_modules are not installed (`npm install`
in v2/screens), so the suite stays green on a machine without Node.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

SCREENS = Path(__file__).resolve().parents[2] / "screens"


@pytest.mark.skipif(not (SCREENS / "node_modules").is_dir() or shutil.which("npm") is None,
                    reason="screens not installed (run npm install in v2/screens)")
def test_screens_build(tmp_path):
    out = tmp_path / "dist"
    done = subprocess.run(["npm", "run", "build", "--", "--outDir", str(out), "--emptyOutDir"],
                          cwd=SCREENS, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-4000:]
    assert (out / "index.html").is_file()
