"""CC-046: after a stack is decided, the screens show the photos left and can compare them again (the
operator's report: six similar, all but two removed, the panel still said "Compare 6" and its button
failed; the photos left could not be seen side by side). Real merge, ratings and vault, fresh database."""
from __future__ import annotations

from core.contracts.errors import ErrorCode, ServiceError
from core.merge import service as merge
from core.ratings import service as ratings
from core.shared import runtime
from core.similar import service as similar
from core.similar._find import sync_issues
from tests.modules.merge import _data
from tests.modules.similar.test_rejoin_restored import _stack, engine  # noqa: F401  (the fixture)


def _flagged() -> set[int]:
    return {int(r[0]) for r in _data.rows("SELECT photo_id FROM PhotoIssues WHERE issue = 'similar_stack'")}


def _decisions(gid: int) -> dict[int, str | None]:
    return {int(r[0]): r[1] for r in _data.rows("SELECT photo_id, decision FROM SimilarGroupMembers WHERE group_id = ?",
                                                (gid,))}


def _keep(ctx, gid: int, kept: list[int]) -> dict:
    v = merge.get_merge_view(ctx, "similar_group", gid, kept)
    return merge.approve_merge(ctx, "similar_group", gid, kept,
                               {d["field"]: d["options"][0]["source"] for d in v["differences"]})


def _delete(ctx, ids: list[int]) -> None:
    ratings.toggle_red_x(ctx, ids)
    assert ratings.delete_red_x_photos(ctx, ids)["changed"] == len(ids)


def test_a_decided_stack_shows_its_live_count_and_compares_the_kept_photos_again(engine, ctx, tmp_path):
    gid, ids = _stack(tmp_path, 6)
    runtime.db().write(sync_issues)
    assert _flagged() == set(ids)
    _keep(ctx, gid, ids[:3])

    # the flags and the count follow the decision as soon as the stacks are asked for
    [g] = similar.list_similar_groups(ctx, photo_id=ids[0])["items"]
    assert g["status"] == "settled" and g["count"] == 3
    assert similar.list_similar_groups(ctx, status="open")["items"] == []
    assert _flagged() == set()
    assert len(similar.get_similar_group(ctx, gid)["members"]) == 6          # the vaulted ones still listed

    # compare again: the three kept, and a change of mind
    again = merge.get_merge_view(ctx, "similar_group", gid)
    assert [c["photo"]["photo_id"] for c in again["columns"]] == ids[:3]
    r = _keep(ctx, gid, ids[:2])
    assert r["sent_to_vault"] == [ids[2]]
    assert similar.list_similar_groups(ctx, photo_id=ids[0])["items"][0]["count"] == 2
    assert _decisions(gid) == {**{p: "separate" for p in ids[:2]}, **{p: "reject" for p in ids[2:]}}

    # its Undo puts back the first decision, not an open stack
    merge.undo_merge(ctx, r["merge_id"])
    [g] = similar.list_similar_groups(ctx, photo_id=ids[0])["items"]
    assert g["status"] == "settled" and g["count"] == 3
    assert _decisions(gid) == {**{p: "separate" for p in ids[:3]}, **{p: "reject" for p in ids[3:]}}
    assert _flagged() == set()


def test_deleting_from_an_open_stack_counts_and_compares_only_the_photos_left(engine, ctx, tmp_path):
    gid, (a, b, c) = _stack(tmp_path, 3)
    runtime.db().write(sync_issues)
    _delete(ctx, [c])
    [g] = similar.list_similar_groups(ctx, status="open", photo_id=a)["items"]
    assert g["count"] == 2 and _flagged() == {a, b}
    assert [col["photo"]["photo_id"] for col in merge.get_merge_view(ctx, "similar_group", gid)["columns"]] == [a, b]

    _delete(ctx, [b])                                                        # one left: no stack to show
    assert similar.list_similar_groups(ctx, photo_id=a)["items"][0]["count"] == 1
    assert _flagged() == set()
    try:
        merge.get_merge_view(ctx, "similar_group", gid)
        raise AssertionError("one photo opened in compare")
    except ServiceError as e:
        assert e.code is ErrorCode.CONFLICT


def test_a_stack_kept_whole_opens_again_and_can_lose_one(engine, ctx, tmp_path):
    gid, (a, b, c) = _stack(tmp_path, 3)
    _keep(ctx, gid, [a, b, c])
    assert similar.list_similar_groups(ctx, photo_id=a)["items"][0]["status"] == "kept_all"
    _keep(ctx, gid, [a, b])
    [g] = similar.list_similar_groups(ctx, photo_id=a)["items"]
    assert g["status"] == "settled" and g["count"] == 2
