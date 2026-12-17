"""CC-045 at scale (opt-in, takes minutes): migrate 10,000 photos and import 1,000 new ones with an app write running
throughout; every row checked, no write failed as busy. The 50,000-photo run and the 5,000-file import into a
40,000-photo archive are run from the command line (tests/scale/engine_scale.py)."""
from __future__ import annotations

import os

import pytest

from tests.scale import engine_scale


@pytest.mark.skipif(not os.environ.get("PYPHOTO_SCALE_TESTS"), reason="takes minutes: set PYPHOTO_SCALE_TESTS=1")
def test_ten_thousand_photos_and_an_import_while_the_app_writes(tmp_path, capsys):
    rc = engine_scale.main(["--photos", "10000", "--import-new", "1000", "--keep", str(tmp_path / "scale")])
    out = capsys.readouterr().out
    print(out)
    assert rc == 0, out
