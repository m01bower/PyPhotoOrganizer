"""The compare view, finishing and undoing merges, settling duplicates and the duplicate rules,
on archived photos with real files."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.merge import service as merge
from core.shared import runtime
from tests.modules.merge import _data


def _err(fn, *args, **kw) -> ErrorCode:
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _snapshot(pid: int) -> dict:
    one = lambda sql: [tuple(r) for r in _data.rows(sql, (pid,))]  # noqa: E731
    return {"fields": one("SELECT caption, title, taken_local FROM PhotoFields WHERE photo_id = ?"),
            "marks": one("SELECT rating FROM PhotoMarks WHERE photo_id = ?"),
            "tags": one("SELECT tag_path FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL ORDER BY 1"),
            "folders": one("SELECT folder_path, is_original FROM PhotoFolders WHERE photo_id = ? ORDER BY 1"),
            "gps": one("SELECT latitude, longitude FROM PhotoGPS WHERE photo_id = ? AND status = 'approved'"),
            "vault": one("SELECT COUNT(*) FROM DeletedFiles WHERE photo_id = ? AND is_restored = 0")}


@pytest.fixture
def pair(engine, tmp_path):
    """Photo A (larger, no caption) and photo B (smaller, caption, GPS, a tag, another folder): nothing to choose."""
    archive, vault = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", size=(1200, 900), tags=["Trips|Italy"])
    b = _data.archived(tmp_path, archive, "B.jpg", size=(600, 450), caption="Grand Canal", tags=["Boats"],
                       folder="F:/Old laptop/Venice", gps=(45.4371, 12.3326))
    return a, b, _data.duplicate_group([a, b], bits=1), tmp_path


def test_view_fills_blanks_from_the_other_copy(pair, ctx):
    a, b, gid, _ = pair
    plain = merge.get_merge_view(ctx, "duplicate_group", gid)
    assert plain["kept_photo_ids"] == [] and plain["suggestion"] == f"photo:{a}" and not plain["can_finish"]
    assert [c["letter"] for c in plain["columns"]] == ["A", "B"]
    v = merge.get_merge_view(ctx, "duplicate_group", gid, [a])
    assert v["differences"] == [] and v["can_finish"] and v["to_vault"] == [b]
    filled = {f["field"]: f for f in v["filled_in"]}
    assert filled["caption"]["value"] == "Grand Canal" and filled["caption"]["source"] == f"photo:{b}"
    assert filled["tags"]["value"] == "Boats, Trips|Italy" and "place" in filled
    assert v["came_from"] == {"kept_folder": "D:/Cards/2019", "added_folders": ["F:/Old laptop/Venice"]}
    small = merge.get_merge_view(ctx, "duplicate_group", gid, [b])
    assert small["poorer_picture"] == {"kept_photo_id": b, "better_photo_id": a, "reason": "smaller"}
    [g] = merge.list_duplicate_groups(ctx, "nothing_to_choose")["items"]
    assert (g["kept_photo_id"], g["keep_rule"], g["to_vault"], g["folders_added"]) == (a, "largest", [b], 1)


def test_undo_of_a_merge_restores_everything(pair, ctx):
    a, b, gid, tmp = pair
    before_a, before_b = _snapshot(a), _snapshot(b)
    r = merge.approve_merge(ctx, "duplicate_group", gid, [a], {})
    assert r["sent_to_vault"] == [b] and r["folders_added"] == 1 and r["fields_filled"] >= 3
    after = _snapshot(a)
    assert after["fields"][0][0] == "Grand Canal" and after["tags"] == [("Boats",), ("Trips|Italy",)]
    assert ("F:/Old laptop/Venice", 0) in after["folders"] and after["gps"]
    assert _snapshot(b)["vault"] == [(1,)] and not (tmp / "archive/2019/06/14/B.jpg").exists()
    assert (tmp / "delete_vault/2019/06/14/B.jpg").exists()
    assert _err(merge.get_merge_view, ctx, "duplicate_group", gid) is ErrorCode.CONFLICT
    assert merge.list_metadata_resolutions(ctx, a)["items"]
    assert merge.undo_merge(ctx, r["merge_id"])["changed"] == 2
    assert _snapshot(a) == before_a and _snapshot(b) == before_b
    assert (tmp / "archive/2019/06/14/B.jpg").exists() and not (tmp / "delete_vault/2019/06/14/B.jpg").exists()
    assert merge.list_metadata_resolutions(ctx, a)["items"] == []
    assert [g["group_id"] for g in merge.list_duplicate_groups(ctx)["items"]] == [gid]
    assert _err(merge.undo_merge, ctx, r["merge_id"]) is ErrorCode.CONFLICT
    assert _err(merge.undo_merge, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_real_differences_wait_for_the_operator(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", rating=3)
    b = _data.archived(tmp_path, archive, "B.jpg", rating=5)
    gid = _data.duplicate_group([a, b])
    [g] = merge.list_duplicate_groups(ctx, "needs_operator")["items"]
    assert g["differences"] == ["Stars"]
    v = merge.get_merge_view(ctx, "duplicate_group", gid, [b])
    assert [d["chosen"] for d in v["differences"]] == [None] and v["choices_needed"] == 1
    assert _err(merge.approve_merge, ctx, "duplicate_group", gid, [b], {}) is ErrorCode.PRECONDITION_FAILED
    assert _err(merge.preview_merge, ctx, "duplicate_group", gid, [b], {"caption": f"photo:{a}"}) is \
        ErrorCode.INVALID_INPUT
    assert merge.preview_merge(ctx, "duplicate_group", gid, [b], {"rating": f"photo:{a}"})["can_finish"]
    merge.approve_merge(ctx, "duplicate_group", gid, [b], {"rating": f"photo:{a}"})
    assert _data.rows("SELECT rating FROM PhotoMarks WHERE photo_id = ?", (b,))[0][0] == 3
    res = merge.list_metadata_resolutions(ctx, b)["items"]
    assert any(x["field"] == "rating" and x["rule"] == "operator" and x["value"] == "3" for x in res)
    saved = merge.set_duplicate_rules(ctx, {**merge.get_duplicate_rules(ctx), "stars": "keep_highest"})
    assert saved["needs_operator"] == 0          # the group is settled now; nothing left


def test_keep_rules_settle_stars_and_change_counts(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", rating=3)
    b = _data.archived(tmp_path, archive, "B.jpg", rating=5)
    _data.duplicate_group([a, b])
    crop = [_data.archived(tmp_path, archive, n) for n in ("C.jpg", "D.jpg")]
    _data.duplicate_group(crop, bits=20)
    rules = merge.get_duplicate_rules(ctx)
    assert rules["same_picture"] == "normal" and rules["similar_seconds"] == 120
    assert merge.set_duplicate_rules(ctx, {**rules, "stars": "keep_highest"})["nothing_to_choose"] == 1
    loose = merge.set_duplicate_rules(ctx, {**rules, "same_picture": "loose"})
    assert loose["needs_operator"] == 2
    assert merge.set_duplicate_rules(ctx, {**rules, "preferred_folder": "D:/Cards/2019"})["rules"]["preferred_folder"]
    assert _err(merge.set_duplicate_rules, ctx, {**rules, "preferred_folder": "C:/Nowhere"}) is ErrorCode.INVALID_INPUT
    back = merge.restore_standard_duplicate_rules(ctx)
    assert back["rules"] == rules and back["needs_operator"] == 1


def test_keep_all_and_link_as_edit(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", caption="Lake")
    b = _data.archived(tmp_path, archive, "B.jpg", taken="2019-06-15T09:00:00")
    gid = _data.duplicate_group([a, b])
    assert _err(merge.approve_merge, ctx, "duplicate_group", gid, [a], {}, link_as_edit=True) is ErrorCode.INVALID_INPUT
    r = merge.approve_merge(ctx, "duplicate_group", gid, [a, b], {}, link_as_edit=True)
    assert r["sent_to_vault"] == [] and r["folders_added"] == 0
    assert _data.rows("SELECT caption, taken_local FROM PhotoFields WHERE photo_id = ?", (b,))[0][:] == \
        (None, "2019-06-14T10:00:00")      # keeping all fills nothing; the edit takes the original's date
    assert _data.rows("SELECT photo_id, linked_photo_id FROM PhotoLinks")[0][:] == (b, a)
    assert _data.rows("SELECT status FROM SimilarGroups WHERE id = ?", (gid,))[0][0] == "kept_all"
    merge.undo_merge(ctx, r["merge_id"])
    assert _data.rows("SELECT COUNT(*) FROM PhotoLinks")[0][0] == 0
    assert _data.rows("SELECT taken_local FROM PhotoFields WHERE photo_id = ?", (b,))[0][0] == "2019-06-15T09:00:00"


def test_similar_photos_keep_their_own_date(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", taken="2019-06-14T10:00:00")
    b = _data.archived(tmp_path, archive, "B.jpg", taken="2019-06-14T10:00:04", caption="Lake")
    gid = _data.duplicate_group([a, b], bits=9, kind="similar")
    v = merge.get_merge_view(ctx, "similar_group", gid, [a])
    assert "taken" not in [d["field"] for d in v["differences"]] and v["came_from"]["added_folders"] == []
    assert [f["field"] for f in v["filled_in"]] == ["caption"]
    p = merge.preview_settle_duplicates(ctx, [gid])
    assert [f["code"] for f in p["failed"]] == ["INVALID_INPUT"]


def test_a_similar_photo_never_gives_its_place_to_another(engine, ctx, tmp_path):
    """CC-096: a similar photo is another photo; its place is not filled in by itself (Location review may suggest it)."""
    archive, _ = _data.roots(tmp_path)
    a = _data.archived(tmp_path, archive, "A.jpg", taken="2019-06-14T10:00:00")
    b = _data.archived(tmp_path, archive, "B.jpg", taken="2019-06-14T10:00:04", caption="Lake", gps=(36.7, -3.8))
    gid = _data.duplicate_group([a, b], bits=9, kind="similar")
    for kept in ([a], [a, b]):
        v = merge.get_merge_view(ctx, "similar_group", gid, kept)
        assert "place" not in [f["field"] for f in v["filled_in"]]


def test_settle_duplicates_is_one_job_with_one_undo(engine, ctx, tmp_path):
    archive, _ = _data.roots(tmp_path)
    easy = []
    for n in range(2):
        big = _data.archived(tmp_path, archive, f"big{n}.jpg", size=(1200, 900))
        small = _data.archived(tmp_path, archive, f"small{n}.jpg", size=(600, 450), caption=f"Caption {n}",
                               folder=f"E:/Backup/{n}")
        easy.append((_data.duplicate_group([big, small]), big, small))
    hard = _data.duplicate_group([_data.archived(tmp_path, archive, "x.jpg", rating=2),
                                  _data.archived(tmp_path, archive, "y.jpg", rating=4)])
    ids = [g for g, _, _ in easy] + [hard, 999_999]
    p = merge.preview_settle_duplicates(ctx, ids)
    assert (p["photos_kept"], p["copies_deleted"], p["folders_added"]) == (2, 2, 2)
    assert sorted(f["code"] for f in p["failed"]) == ["CONFLICT", "NOT_FOUND"]
    assert _err(merge.start_settle_duplicates, ctx, []) is ErrorCode.INVALID_INPUT
    job = merge.start_settle_duplicates(ctx, ids)
    assert runtime.jobs().wait(job) == "succeeded"
    res = jobs.get_job(ctx, job)["result"]
    assert res["changed"] == 2 and res["copies_deleted"] == 2 and len(res["failed"]) == 2
    assert [g["group_id"] for g in merge.list_duplicate_groups(ctx)["items"]] == [hard]
    assert _data.rows("SELECT caption FROM PhotoFields WHERE photo_id = ?", (easy[0][1],))[0][0] == "Caption 0"
    assert merge.undo_merge(ctx, res["merge_id"])["changed"] == 4
    assert sorted(g["group_id"] for g in merge.list_duplicate_groups(ctx)["items"]) == sorted(ids[:3])
    assert _data.rows("SELECT caption FROM PhotoFields WHERE photo_id = ?", (easy[0][1],))[0][0] is None


def test_sidecar_conflict_takes_the_chosen_value_and_clears_the_flag(engine, ctx, tmp_path):
    from tests.photo_factory import make_photo, make_sidecar
    s = _data.session()
    pid = _data.photo_id("h1")
    photo = make_photo(tmp_path / "a/1.jpg", extra={"XMP-dc:Description": "Rialto"})
    side = make_sidecar(photo, "xmp", **{"XMP-dc:Description": "Ponte di Rialto bridge"})
    _data.copy(s, photo, pid=pid, group="g", score=95, sidecar=side)
    merge.run_choose_step(ctx, s, 100)
    merge.run_merge_step(ctx, s, 100)
    v = merge.get_merge_view(ctx, "sidecar_conflict", pid)
    assert v["kept_photo_ids"] == [pid] and v["columns"][1]["photo"] is None and v["to_vault"] == []
    diff = next(d for d in v["differences"] if d["field"] == "caption")
    side_src = next(o["source"] for o in diff["options"] if o["source"].startswith("sidecar:"))
    r = merge.approve_merge(ctx, "sidecar_conflict", pid, [pid], {"caption": side_src})
    assert _data.rows("SELECT sidecar_conflict FROM ImportStaging")[0][0] == 0
    assert _err(merge.get_merge_view, ctx, "sidecar_conflict", pid) is ErrorCode.CONFLICT
    latest = merge.list_metadata_resolutions(ctx, pid)["items"][0]
    assert (latest["field"], latest["value"], latest["rule"]) == ("caption", "Ponte di Rialto bridge", "operator")
    merge.undo_merge(ctx, r["merge_id"])
    assert merge.get_merge_view(ctx, "sidecar_conflict", pid)["choices_needed"] == 1


def test_copies_and_keeping_another(engine, ctx, tmp_path):
    from tests.photo_factory import make_photo
    s = _data.session()
    pid = _data.photo_id("h1")
    first = _data.copy(s, make_photo(tmp_path / "a/1.jpg", seed="x"), pid=pid, group="g", score=95)
    second = _data.copy(s, make_photo(tmp_path / "b/1.jpg", seed="x", extra={"XMP-dc:Description": "Lake"}),
                        pid=pid, group="g", score=50)
    merge.run_choose_step(ctx, s, 100)
    merge.run_merge_step(ctx, s, 100)
    copies = merge.list_copies(ctx, pid)
    assert [c["copy_id"] for c in copies] == [first, second] and copies[0]["keep_reason"] == "best_own_date"
    assert copies[0]["width"] == 1200 and all(c["available"] for c in copies)
    after = merge.set_kept_copy(ctx, pid, second)
    assert after[0]["copy_id"] == second and after[0]["keep_reason"] == "operator"
    assert merge.set_kept_copy(ctx, pid, second) == after
    assert _err(merge.set_kept_copy, ctx, pid, 999_999) is ErrorCode.NOT_FOUND
    assert _err(merge.list_copies, ctx, 999_999) is ErrorCode.NOT_FOUND
    (tmp_path / "a/1.jpg").unlink()
    assert _err(merge.set_kept_copy, ctx, pid, first) is ErrorCode.CONFLICT


def test_upgrade_candidates(engine, ctx, tmp_path):
    from tests.photo_factory import make_photo
    archive, _ = _data.roots(tmp_path)
    pid = _data.archived(tmp_path, archive, "IMG_1.jpg")
    s = _data.session()
    better = _data.copy(s, make_photo(tmp_path / "old/IMG_1.jpg"), pid=pid, group="g", score=99)
    _data.copy(s, make_photo(tmp_path / "older/IMG_1.jpg"), pid=pid, group="g", score=40)
    merge.run_choose_step(ctx, s, 100)
    [c] = merge.list_upgrade_candidates(ctx)["items"]
    assert (c["candidate_id"], c["current_score"], c["incoming_score"]) == (better, 95, 99)
    assert _err(merge.start_metadata_upgrades, ctx, []) is ErrorCode.INVALID_INPUT


def test_keeping_another_copy_of_an_archived_photo_replaces_its_file(engine, ctx, tmp_path):
    """CC-004: the archive writer files the chosen copy as a new revision (replace_copy)."""
    import hashlib

    from core.db.connection import utc_now
    from core.shared import storage
    from tests.photo_factory import make_photo
    root, _ = _data.roots(tmp_path)
    pid = _data.archived(tmp_path, root, "A.jpg")
    old = _data.rows("SELECT file_hash, relative_path FROM UniquePhotos WHERE photo_id = ?", (pid,))[0]

    def located(kind: str) -> int:
        (tmp_path / kind).mkdir(exist_ok=True)

        def add(c):  # type: ignore[no-untyped-def]
            rid = c.execute("INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES (?, ?, ?)",
                            (kind, kind, utc_now())).lastrowid
            c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                      (rid, storage.machine_id(), str(tmp_path / kind)))
            return rid
        return engine.write(add)
    located("prior_revision")
    card = located("source")
    s = _data.session()
    kept = _data.copy(s, tmp_path / "archive" / old["relative_path"], pid=pid, group="g", score=95, kept=True,
                      status="Archived", step="filed")
    better = make_photo(tmp_path / "source" / "DCIM/IMG_1.JPG", size=(1600, 1200), seed="A.jpg")
    other = _data.copy(s, better, pid=pid, group="g", score=60, status="NotKept", step="filed")
    engine.write(lambda c: c.execute("UPDATE ImportStaging SET source_root_id = ?, source_relative_path = ? "
                                     "WHERE id = ?", (card, "DCIM/IMG_1.JPG", other)))
    source_bytes = better.read_bytes()

    after = merge.set_kept_copy(ctx, pid, other)
    assert [(c["copy_id"], c["kept"], c["keep_reason"]) for c in after][:2] == [(other, True, "operator"),
                                                                              (kept, False, None)]
    new = _data.rows("SELECT * FROM UniquePhotos u WHERE photo_id = ? AND NOT EXISTS "
                     "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash)", (pid,))[0]
    assert (new["file_hash"], new["revised_photo"], new["revision_reason"]) == \
        (hashlib.sha256(source_bytes).hexdigest(), old["file_hash"], "replace_copy")
    assert (tmp_path / "archive" / old["relative_path"]).read_bytes() == source_bytes
    assert (tmp_path / "prior_revision" / old["relative_path"]).is_file()
    assert better.read_bytes() == source_bytes                               # the source is only read
    assert _data.rows("SELECT COUNT(*) FROM DeletedFiles")[0][0] == 0


def test_sidecar_conflict_is_settled_detail_by_detail_and_fills_nothing_else(engine, ctx, tmp_path):
    """CC-074: the Issues box's choice per detail. Keeping the photo's caption leaves the photo as it is and the
    rating still open; keeping the notes file's rating settles the last detail and clears the issue. Tags only in
    the notes file are not added (only what the operator chose changes). Undo takes a step back."""
    from tests.photo_factory import make_photo, make_sidecar
    s = _data.session()
    pid = _data.photo_id("h2")
    photo = make_photo(tmp_path / "b/2.jpg", extra={"XMP-dc:Description": "Rialto", "XMP-xmp:Rating": 2})
    side = make_sidecar(photo, "xmp", **{"XMP-dc:Description": "The bridge", "XMP-xmp:Rating": 5,
                                         "XMP-dc:Subject": ["Venice"]})
    _data.copy(s, photo, pid=pid, group="g", score=95, sidecar=side)
    merge.run_choose_step(ctx, s, 100)
    merge.run_merge_step(ctx, s, 100)
    tags = "SELECT tag_path, origin FROM PhotoTags WHERE photo_id = ?"
    at_import = [tuple(r) for r in _data.rows(tags, (pid,))]
    assert at_import == [("Venice", "imported")]         # the import itself fills the gap (Spec 3, Metadata merge)
    c = merge.get_sidecar_conflict(ctx, pid)
    assert c["notes_file"] == "2.xmp"
    rows = {r["field"]: r for r in c["fields"]}
    assert (rows["caption"]["photo_value"], rows["caption"]["notes_value"]) == ("Rialto", "The bridge")
    assert set(rows) >= {"caption", "rating"}
    first = merge.set_sidecar_choice(ctx, pid, {"caption": "photo"})
    assert "caption" not in first["left"] and "rating" in first["left"]
    assert [r["field"] for r in merge.get_sidecar_conflict(ctx, pid)["fields"]] == first["left"]
    rest = merge.set_sidecar_choice(ctx, pid, {f: "notes_file" for f in first["left"]})
    assert rest["left"] == []
    assert _err(merge.get_sidecar_conflict, ctx, pid) is ErrorCode.CONFLICT
    assert _data.rows("SELECT sidecar_conflict FROM ImportStaging WHERE photo_id = ?", (pid,))[0][0] == 0
    assert [tuple(r) for r in _data.rows(tags, (pid,))] == at_import
    merge.undo_merge(ctx, rest["merge_id"])
    assert [r["field"] for r in merge.get_sidecar_conflict(ctx, pid)["fields"]] == first["left"]
