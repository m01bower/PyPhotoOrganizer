"""CC-043: a photo a stack decision sent to the delete vault and that was brought back from it rejoins
its stack undecided, so Compare side by side works on it again (the operator's report: restored
photos showed again but their compare refused). Runs the real merge and vault on a fresh database."""
from __future__ import annotations

import pytest

from core.db import create_database
from core.merge import service as merge
from core.shared import exiftool, fakes, runtime
from core.similar import service as similar
from core.vault import service as vault
from tests.modules.merge import _data


@pytest.fixture
def engine(tmp_path):
    if not exiftool.available():
        pytest.skip("ExifTool not installed")
    fakes.reset()
    runtime.start_engine(create_database(tmp_path / "rejoin.db"), standins={"filewriter"})
    yield runtime.db()
    runtime.stop_engine()


def _stack(tmp_path, n: int, archive: int | None = None, first: int = 0) -> tuple[int, list[int]]:
    if archive is None:
        archive, _ = _data.roots(tmp_path)
    ids = [_data.archived(tmp_path, archive, f"{chr(65 + first + i)}.jpg", taken=f"2019-06-14T10:00:0{i}") for i in range(n)]
    return _data.duplicate_group(ids, bits=9, kind="similar"), ids


def test_restored_photos_rejoin_their_stack_undecided_and_compare_again(engine, ctx, tmp_path):
    gid, (a, b, c) = _stack(tmp_path, 3)
    merge.approve_merge(ctx, "similar_group", gid, [a], {})
    assert similar.list_similar_groups(ctx, status="open", photo_id=b)["items"] == []
    assert vault.restore_deleted_photos(ctx, [b, c])["changed"] == 2

    [g] = similar.list_similar_groups(ctx, status="open", photo_id=b)["items"]
    assert g["group_id"] == gid and g["count"] == 3
    detail = similar.get_similar_group(ctx, gid)
    assert [m["decision"] for m in detail["members"]] == [None, None, None]
    view = merge.get_merge_view(ctx, "similar_group", gid)            # compare opens again
    assert len(view["columns"]) == 3
    assert {r[0] for r in _data.rows("SELECT photo_id FROM PhotoIssues WHERE issue = 'similar_stack'")} == {a, b, c}
    logged = _data.rows("SELECT target_id FROM ChangeLog WHERE field = 'similar_group'")
    assert sorted(int(r[0]) for r in logged) == [b, c]

    merge.approve_merge(ctx, "similar_group", gid, [b], {})          # and can be decided again
    assert similar.list_similar_groups(ctx, status="open", photo_id=b)["items"] == []


def test_photos_still_in_the_vault_leave_the_reopened_stack(engine, ctx, tmp_path):
    gid, (a, b, c, d) = _stack(tmp_path, 4)
    merge.approve_merge(ctx, "similar_group", gid, [a], {})
    vault.restore_deleted_photos(ctx, [b])
    [g] = similar.list_similar_groups(ctx, status="open", photo_id=a)["items"]
    assert g["count"] == 2
    assert len(merge.get_merge_view(ctx, "similar_group", gid)["columns"]) == 2


def test_a_two_photo_stack_opens_again_and_one_kept_whole_is_left_alone(engine, ctx, tmp_path):
    gid, (a, b) = _stack(tmp_path, 2)
    merge.approve_merge(ctx, "similar_group", gid, [a], {})
    vault.restore_deleted_photos(ctx, [b])                              # a and b are both back: opens
    assert similar.list_similar_groups(ctx, status="open")["total"] == 1
    archive = int(_data.rows("SELECT id FROM StorageRoots WHERE kind = 'archive'")[0][0])
    gid2, (x, y, z) = _stack(tmp_path, 3, archive, first=10)
    merge.approve_merge(ctx, "similar_group", gid2, [x, y, z], {})      # kept all: nothing went to the vault
    assert similar.list_similar_groups(ctx, status="kept_all")["total"] == 1
