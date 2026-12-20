"""C10 rules against the real module: what is stored, audited, queued for writing and undone."""
from __future__ import annotations

import json

import pytest

from core.albums import service as albums
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db.connection import utc_now
from core.ratings import service as ratings
from core.shared import exiftool, runtime
from tests.modules.ratings.conftest import start


def _features(lib, *off: str) -> None:
    on = [f for f in ("ratings_labels", "tags", "write_into_files") if f not in off]
    lib.db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = ? WHERE id = 1",
                                     (json.dumps(on),)))


def _code(fn, *args) -> ErrorCode:
    with pytest.raises(ServiceError) as e:
        fn(*args)
    return e.value.code


# -- ratings and colour labels --------------------------------------------------------------
def test_rating_is_stored_audited_and_queued(lib, ctx):
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    assert ratings.set_rating(ctx, [a, b], 4) == {"changed": 2, "failed": []}
    row = lib.db.query_one("SELECT * FROM PhotoMarks WHERE photo_id = ?", (a,))
    assert (row["rating"], row["origin"], row["written_to_file"]) == (4, "operator", 0)
    assert [(r["target_id"], r["old_value"], r["new_value"]) for r in lib.changes("rating")] == \
        [(str(a), "0", "4"), (str(b), "0", "4")]
    assert lib.queued == [([a, b], ["rating"])]
    # the same value again is no change: nothing recorded, nothing queued
    assert ratings.set_rating(ctx, [a, b], 4) == {"changed": 0, "failed": []}
    assert len(lib.changes("rating")) == 2 and len(lib.queued) == 1


def test_rating_zero_on_unrated_photo_is_no_change(lib, ctx):
    a = lib.photo("a.jpg")
    assert ratings.set_rating(ctx, [a], 0)["changed"] == 0
    assert lib.db.query_one("SELECT 1 FROM PhotoMarks") is None


def test_label_and_rating_share_a_row(lib, ctx):
    a = lib.photo("a.jpg")
    ratings.set_rating(ctx, [a], 3)
    lib.db.write(lambda c: c.execute("UPDATE PhotoMarks SET written_to_file = 1"))
    assert ratings.set_colour_label(ctx, [a], "Green")["changed"] == 1
    row = lib.db.query_one("SELECT * FROM PhotoMarks WHERE photo_id = ?", (a,))
    assert (row["rating"], row["color_label"], row["written_to_file"]) == (3, "Green", 0)
    assert ratings.set_colour_label(ctx, [a], None)["changed"] == 1
    assert lib.queued[-1] == ([a], ["colour_label"])


def test_bad_ids_and_limits(lib, ctx):
    a = lib.photo("a.jpg")
    r = ratings.set_rating(ctx, [a, a, 12345, "x"], 2)        # repeats count once
    assert r["changed"] == 1 and [f["code"] for f in r["failed"]] == ["NOT_FOUND", "NOT_FOUND"]
    assert _code(ratings.set_rating, ctx, [], 2) is ErrorCode.INVALID_INPUT
    assert _code(ratings.set_rating, ctx, list(range(10_001)), 2) is ErrorCode.INVALID_INPUT


def test_feature_switches(lib, ctx):
    a = lib.photo("a.jpg")
    _features(lib, "ratings_labels")
    assert _code(ratings.set_rating, ctx, [a], 2) is ErrorCode.NOT_AVAILABLE
    assert _code(ratings.set_colour_label, ctx, [a], "Red") is ErrorCode.NOT_AVAILABLE
    assert ratings.add_tags(ctx, [a], ["Bear"])["changed"] == 1
    assert ratings.toggle_favourite(ctx, [a])["changed"] == 1        # core: no switch
    _features(lib, "tags")
    for fn, args in ((ratings.add_tags, ([a], ["X"])), (ratings.remove_tags, ([a], ["Bear"])),
                     (ratings.list_tags, ()), (ratings.find_tags, ("b",))):
        assert _code(fn, ctx, *args) is ErrorCode.NOT_AVAILABLE
    assert ratings.set_rating(ctx, [a], 2)["changed"] == 1


# -- tags --------------------------------------------------------------------------------------
def test_tags_are_trimmed_stored_and_removal_keeps_the_row(lib, ctx):
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    r = ratings.add_tags(ctx, [a, b], [" Trips | Italy|Venice", "Bear", "Bear"])
    assert r == {"changed": 2, "failed": []}
    rows = lib.db.query("SELECT tag, tag_path, origin, written_to_file FROM PhotoTags WHERE photo_id = ? "
                        "ORDER BY tag_path", (a,))
    assert [tuple(x) for x in rows] == [("Bear", "Bear", "operator", 0), ("Venice", "Trips|Italy|Venice", "operator", 0)]
    assert lib.queued[-1] == ([a, b], ["tags"])
    assert ratings.add_tags(ctx, [a], ["Bear"])["changed"] == 0
    assert ratings.remove_tags(ctx, [a], ["Bear", "Unknown"])["changed"] == 1
    gone = lib.db.query_one("SELECT removed_timestamp, written_to_file FROM PhotoTags WHERE photo_id = ? "
                            "AND tag_path = 'Bear'", (a,))
    assert gone["removed_timestamp"] and gone["written_to_file"] == 0
    assert [t["tag_path"] for t in ratings.list_photo_tags(ctx, a)] == ["Trips|Italy|Venice"]
    assert ratings.add_tags(ctx, [a], ["Bear"])["changed"] == 1      # added again: a new row
    assert _code(ratings.list_photo_tags, ctx, 999) is ErrorCode.NOT_FOUND


def test_tag_tree_levels_counts_and_paging(lib, ctx):
    p = [lib.photo(f"{i}.jpg") for i in range(4)]
    ratings.add_tags(ctx, p[:3], ["Trips|Italy|Venice"])
    ratings.add_tags(ctx, [p[3]], ["Trips|Spain"])
    ratings.add_tags(ctx, [p[0]], ["Trips", "bear", "Anna"])
    top = ratings.list_tags(ctx)
    assert [(t["tag_path"], t["count"], t["has_children"]) for t in top["items"]] == \
        [("Anna", 1, False), ("bear", 1, False), ("Trips", 4, True)]
    level = ratings.list_tags(ctx, "Trips")["items"]
    assert [(t["tag_path"], t["name"], t["count"], t["has_children"]) for t in level] == \
        [("Trips|Italy", "Italy", 3, True), ("Trips|Spain", "Spain", 1, False)]
    first = ratings.list_tags(ctx, None, page_size=2)
    assert len(first["items"]) == 2 and first["total"] == 3 and first["next_cursor"]
    rest = ratings.list_tags(ctx, None, first["next_cursor"], 2)
    assert [t["tag_path"] for t in rest["items"]] == ["Trips"] and rest["next_cursor"] == ""
    assert _code(ratings.list_tags, ctx, None, "!!bad", None) is ErrorCode.INVALID_INPUT


def test_find_tags_by_name_path_and_branch(lib, ctx):
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    ratings.add_tags(ctx, [a], ["Trips|Italy|Venice", "People|Anna"])
    ratings.add_tags(ctx, [b], ["Trips|Italy"])
    by_name = ratings.find_tags(ctx, "ITA")["items"]
    assert [(t["tag_path"], t["count"], t["has_children"]) for t in by_name] == [("Trips|Italy", 2, True)]
    assert [t["tag_path"] for t in ratings.find_tags(ctx, "trips|it", "path")["items"]] == \
        ["Trips|Italy", "Trips|Italy|Venice"]
    assert [t["tag_path"] for t in ratings.find_tags(ctx, "trips", "branch")["items"]] == \
        ["Trips", "Trips|Italy", "Trips|Italy|Venice"]
    assert _code(ratings.find_tags, ctx, "  ") is ErrorCode.INVALID_INPUT
    assert _code(ratings.find_tags, ctx, "a", "word") is ErrorCode.INVALID_INPUT


def test_photos_in_the_vault_are_not_counted(lib_vault, ctx):
    lib = lib_vault
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    ratings.add_tags(ctx, [a, b], ["Bear"])
    ratings.toggle_red_x(ctx, [a])
    ratings.delete_red_x_photos(ctx, [a])
    assert ratings.list_tags(ctx)["items"][0]["count"] == 1
    assert ratings.set_rating(ctx, [a], 3)["failed"][0]["code"] == "NOT_FOUND"


def test_protected_album_tags_refuse_removal(lib, ctx):
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    now = utc_now()

    def add(c):
        c.execute("INSERT INTO Albums (id, album_name, created_timestamp) VALUES (1, 'Trips', ?)", (now,))
        c.execute("INSERT INTO Albums (id, album_name, created_timestamp, parent_id) VALUES (2, 'Tuscany 2019', ?, 1)",
                  (now,))
        for pid in (a, b):
            c.execute("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, album_id, added_timestamp, "
                      "written_to_file) VALUES (?, 'Tuscany 2019', 'Albums|Trips|Tuscany 2019', 'album', 2, ?, 1)",
                      (pid, now))
    lib.db.write(add)
    ratings.add_tags(ctx, [a], ["Bear"])
    albums.set_album_protected(ctx, 1, True)              # the parent: album 2 is protected through it
    r = ratings.remove_tags(ctx, [a, b], ["Albums|Trips|Tuscany 2019", "Bear"])
    assert r["changed"] == 0 and [(f["id"], f["code"]) for f in r["failed"]] == [(a, "CONFLICT"), (b, "CONFLICT")]
    assert {t["tag_path"] for t in ratings.list_photo_tags(ctx, a)} == {"Albums|Trips|Tuscany 2019", "Bear"}
    albums.set_album_protected(ctx, 1, False)
    assert ratings.remove_tags(ctx, [a], ["Albums|Trips|Tuscany 2019"])["changed"] == 1
    assert _code(ratings.add_tags, ctx, [a], ["Albums|Mine"]) is ErrorCode.INVALID_INPUT


# -- favourite and red X ---------------------------------------------------------------------
def test_toggle_keeps_triage_history(lib, ctx):
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    assert ratings.toggle_red_x(ctx, [a])["action"] == "added"
    r = ratings.toggle_red_x(ctx, [a, b, 777])
    assert (r["action"], r["changed"], [f["code"] for f in r["failed"]]) == ("added", 1, ["NOT_FOUND"])
    r = ratings.toggle_red_x(ctx, [a, b])
    assert (r["action"], r["changed"]) == ("removed", 2)
    rows = lib.db.query("SELECT photo_id, action_type, unmarked_timestamp, file_hash FROM TriageActions ORDER BY id")
    assert [(x["photo_id"], x["action_type"], x["unmarked_timestamp"] is not None) for x in rows] == \
        [(a, "delete", True), (b, "delete", True)]
    assert all(x["file_hash"] for x in rows)
    assert [(c["target_id"], c["new_value"]) for c in lib.changes("red_x")] == \
        [(str(a), "true"), (str(b), "true"), (str(a), "false"), (str(b), "false")]
    assert lib.queued == []                                 # the red X is never written into files
    ratings.toggle_favourite(ctx, [a])
    assert lib.queued == [([a], ["favourite"])]


def test_flags_on_a_waiting_photo(lib, ctx):
    """CC-004 item 16: a photo waiting for approval can be favourited or given a red X; its row
    is found by photo ID and has no file hash yet."""
    w = lib.waiting_photo()
    assert ratings.toggle_favourite(ctx, [w]) == {"action": "added", "changed": 1, "failed": []}
    assert ratings.toggle_red_x(ctx, [w])["changed"] == 1
    rows = lib.db.query("SELECT action_type, file_hash FROM TriageActions WHERE photo_id = ? ORDER BY id", (w,))
    assert [tuple(r) for r in rows] == [("favorite", None), ("delete", None)]
    assert ratings.toggle_favourite(ctx, [w])["action"] == "removed"
    assert ratings.set_rating(ctx, [w], 5)["changed"] == 1   # stars work while waiting


def test_photo_text_is_stored_audited_queued_and_undone(lib, ctx):
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    r = ratings.set_photo_text(ctx, [a, b], title="  Siena ", caption="From the tower")
    assert r == {"changed": 2, "failed": []}
    assert tuple(lib.db.query_one("SELECT title, caption FROM PhotoFields WHERE photo_id = ?", (a,))) == \
        ("Siena", "From the tower")
    assert lib.queued[-1] == ([a, b], ["caption", "title"])
    assert [(c["target_id"], c["new_value"]) for c in lib.changes("title")] == [(str(a), '"Siena"'), (str(b), '"Siena"')]
    assert ratings.set_photo_text(ctx, [a], caption="")["changed"] == 1          # "" clears
    assert lib.db.query_one("SELECT caption FROM PhotoFields WHERE photo_id = ?", (a,))[0] is None
    assert ratings.undo_last_apply(ctx)["changed"] == 1                          # the caption is back
    assert lib.db.query_one("SELECT caption FROM PhotoFields WHERE photo_id = ?", (a,))[0] == "From the tower"


def test_photo_text_on_a_photo_not_filed_yet(lib, ctx):
    w = lib.waiting_photo()
    r = ratings.set_photo_text(ctx, [w], title="Later")
    assert r["changed"] == 0 and r["failed"][0]["code"] == "CONFLICT"


# -- undo -------------------------------------------------------------------------------------
def test_undo_is_one_call_even_within_one_request(lib, ctx):
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    ratings.set_rating(ctx, [a, b], 5)
    ratings.set_rating(ctx, [a], 2)
    ratings.toggle_favourite(ctx, [a])                    # a step of its own (CC-090)
    assert ratings.undo_last_apply(ctx) == {"changed": 1, "failed": []}
    assert lib.db.query_one("SELECT 1 FROM TriageActions WHERE unmarked_timestamp IS NULL") is None
    assert lib.db.query_one("SELECT rating FROM PhotoMarks WHERE photo_id = ?", (a,))[0] == 2    # the stars stay
    assert ratings.undo_last_apply(ctx) == {"changed": 1, "failed": []}
    assert lib.db.query_one("SELECT rating FROM PhotoMarks WHERE photo_id = ?", (a,))[0] == 5
    assert ratings.undo_last_apply(ctx)["changed"] == 2
    assert [r[0] for r in lib.db.query("SELECT rating FROM PhotoMarks ORDER BY photo_id")] == [0, 0]
    assert _code(ratings.undo_last_apply, ctx) is ErrorCode.CONFLICT
    undo_rows = lib.db.query("SELECT * FROM ChangeLog WHERE undoes_change_id IS NOT NULL AND field = 'rating'")
    assert len(undo_rows) == 3


def test_undo_of_favourite_is_written_and_of_red_x_is_not(lib, ctx):
    a = lib.photo("a.jpg")
    ratings.toggle_favourite(ctx, [a])
    ratings.toggle_favourite(ctx, [a])                    # off again; Undo puts it back on
    assert ratings.undo_last_apply(ctx)["changed"] == 1
    assert lib.db.query_one("SELECT COUNT(*) FROM TriageActions WHERE unmarked_timestamp IS NULL")[0] == 1
    assert lib.queued[-1] == ([a], ["favourite"])
    queued = len(lib.queued)
    ratings.toggle_red_x(ctx, [a])
    assert ratings.undo_last_apply(ctx)["changed"] == 1
    assert ratings.list_red_x_photos(ctx)["count"] == 0 and len(lib.queued) == queued


def test_undo_tags_brings_back_removed_rows(lib, ctx):
    a = lib.photo("a.jpg")
    lib.db.write(lambda c: c.execute(
        "INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp, written_to_file) "
        "VALUES (?, 'Old', 'Old', 'imported', ?, 1)", (a, utc_now())))
    ratings.remove_tags(RequestContext.new("test"), [a], ["Old"])
    ratings.add_tags(RequestContext.new("test"), [a], ["New"])
    assert ratings.undo_last_apply(ctx)["changed"] == 1
    assert ratings.undo_last_apply(ctx)["changed"] == 1
    assert [(t["tag_path"], t["origin"]) for t in ratings.list_photo_tags(ctx, a)] == [("Old", "imported")]
    assert lib.queued[-1] == ([a], ["tags"])


def test_undo_refuses_when_a_later_change_touched_the_values(lib, ctx):
    a = lib.photo("a.jpg")
    ratings.set_colour_label(RequestContext.new("test"), [a], "Red")
    lib.db.write(lambda c: c.execute("UPDATE PhotoMarks SET color_label = 'Blue'"))   # changed elsewhere
    assert _code(ratings.undo_last_apply, ctx) is ErrorCode.CONFLICT
    assert lib.db.query_one("SELECT color_label FROM PhotoMarks")[0] == "Blue"


def test_undo_only_takes_this_users_changes(lib, ctx):
    a = lib.photo("a.jpg")
    ratings.set_rating(RequestContext.new("test", user_id=2), [a], 3)
    assert _code(ratings.undo_last_apply, ctx) is ErrorCode.CONFLICT


# -- label names ------------------------------------------------------------------------------
def test_label_names(lib, ctx):
    assert ratings.get_colour_label_names(ctx) == {}
    assert ratings.set_colour_label_names(ctx, {"Red": " To print ", "Blue": "Family"}) == \
        {"Red": "To print", "Blue": "Family"}
    assert ratings.set_colour_label_names(ctx, {"Blue": ""}) == {"Red": "To print"}
    assert ratings.get_colour_label_names(ctx) == {"Red": "To print"}
    assert len(lib.changes("colour_label_names")) == 2
    ratings.set_colour_label_names(ctx, {"Red": "To print"})
    assert len(lib.changes("colour_label_names")) == 2
    for bad in ({"Orange": "x"}, {"Red": "x" * 41}):
        assert _code(ratings.set_colour_label_names, ctx, bad) is ErrorCode.INVALID_INPUT


# -- Delete marked photos (the real vault moves the files) ---------------------------------------
@pytest.fixture
def lib_vault(tmp_path, monkeypatch):
    yield start(tmp_path, {"ratings", "vault", "storage"}, monkeypatch)   # the vault asks storage for its root (CC-026)
    runtime.stop_engine()


def test_red_x_list_and_delete_to_vault(lib_vault, ctx):
    lib = lib_vault
    old, new, undated = (lib.photo("old.jpg", "2001-01-01T00:00:00"), lib.photo("new.jpg", "2020-01-01T00:00:00"),
                         lib.photo("undated.jpg", None))
    keep = lib.photo("keep.jpg")
    ratings.toggle_red_x(ctx, [new, old, undated])
    listed = ratings.list_red_x_photos(ctx)
    assert [p["photo_id"] for p in listed["photos"]["items"]] == [undated, old, new]
    assert listed["count"] == 3
    sizes = sum(lib.path("archive", f"2019/06/{n}").stat().st_size for n in ("old.jpg", "new.jpg", "undated.jpg"))
    assert listed["total_bytes"] == sizes
    page = ratings.list_red_x_photos(ctx, None, 2)
    assert ratings.list_red_x_photos(ctx, page["photos"]["next_cursor"], 2)["photos"]["items"][0]["photo_id"] == new

    r = ratings.delete_red_x_photos(ctx, [old, keep, 4242])
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(keep, "CONFLICT"), (4242, "NOT_FOUND")]
    assert not lib.path("archive", "2019/06/old.jpg").exists()
    assert lib.path("delete_vault", "2019/06/old.jpg").exists()
    d = lib.db.query_one("SELECT * FROM DeletedFiles WHERE photo_id = ?", (old,))
    assert (d["deletion_reason"], d["relative_vault_path"], d["vault_root_id"], d["is_restored"]) == \
        ("red_x", "2019/06/old.jpg", lib.roots["delete_vault"], 0)
    assert lib.changes("vault")[0]["target_id"] == str(old)
    assert ratings.list_red_x_photos(ctx)["count"] == 2
    assert _code(ratings.list_photo_tags, ctx, old) is ErrorCode.NOT_FOUND
    assert ratings.delete_red_x_photos(ctx, [old])["failed"][0]["code"] == "NOT_FOUND"


def test_delete_without_file_or_vault_fails_per_photo(lib_vault, ctx):
    lib = lib_vault
    a, b = lib.photo("a.jpg"), lib.photo("b.jpg")
    ratings.toggle_red_x(ctx, [a, b])
    lib.path("archive", "2019/06/a.jpg").unlink()
    r = ratings.delete_red_x_photos(ctx, [a])
    assert r["failed"][0]["code"] == "EXTERNAL_FAILED"
    # A vault this computer does not know the place of is never replaced silently (CC-026).
    lib.db.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id IN "
                                     "(SELECT id FROM StorageRoots WHERE kind = 'delete_vault')"))
    assert ratings.delete_red_x_photos(ctx, [b])["failed"][0]["code"] == "PRECONDITION_FAILED"
    assert lib.path("archive", "2019/06/b.jpg").exists()
    assert lib.db.query_one("SELECT 1 FROM DeletedFiles") is None


# -- the immediate write (real C6) -------------------------------------------------------------
@pytest.fixture
def lib_fw(tmp_path, monkeypatch):
    yield start(tmp_path, {"ratings", "filewriter", "jobs"}, monkeypatch)
    runtime.stop_engine()
    exiftool.close()


@pytest.mark.skipif(not exiftool.available(), reason="ExifTool not installed")
def test_small_change_starts_the_write_job_large_one_waits(lib_fw, ctx):
    lib = lib_fw
    lib.db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET filter_defaults = ? WHERE id = 1",
                                     (json.dumps({"immediate_write_limit": 2}),)))
    a, b, c = lib.photo("a.jpg"), lib.photo("b.jpg"), lib.photo("c.jpg")
    v = lib.photo("v.mp4", video=True)
    ratings.set_rating(ctx, [a, b, c], 3)                 # 3 photos: over the limit, waits
    assert lib.db.query_one("SELECT COUNT(*) FROM MarkWriteJobs")[0] == 0
    ratings.add_tags(ctx, [a, v], ["Bear"])               # 1 photo once the video is left out: written now
    runtime.jobs().shutdown(wait=True)
    scope = json.loads(lib.db.query_one("SELECT scope FROM MarkWriteJobs")[0])
    assert scope["photo_ids"] == [a]
