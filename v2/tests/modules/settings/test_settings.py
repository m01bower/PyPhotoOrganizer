"""L8 rules beyond the contract tests: every change audited once, mirrored columns, template checks."""
from __future__ import annotations

import json
from typing import Any

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.settings import service as settings
from core.shared import fakes, runtime


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


@pytest.fixture
def db(tmp_path):
    fakes.reset()
    database = create_database(tmp_path / "settings.db")
    runtime.start_engine(database, standins=set())
    yield database
    runtime.stop_engine()


def _log(db: Any) -> list[tuple[str, str, Any, Any]]:
    return [(r["target_type"], r["field"], json.loads(r["old_value"]), json.loads(r["new_value"]))
            for r in db.query("SELECT * FROM ChangeLog ORDER BY id")]


def _meta(db: Any, column: str) -> Any:
    return db.query_one(f"SELECT {column} FROM DatabaseMetadata WHERE id = 1")[0]


def test_feature_switch_is_audited_with_its_mirror(db, ctx):
    settings.set_feature(ctx, "review_before_archive", True)
    settings.set_feature(ctx, "review_before_archive", True)          # already on: nothing recorded
    assert _log(db) == [("setting", "feature:review_before_archive", False, True),
                        ("setting", "auto_approve_level", 5, 0)]
    assert _meta(db, "auto_approve_level") == 0


def test_date_names_mirrors_enable_file_rename(db, ctx):
    settings.set_feature(ctx, "date_names", False)
    assert _meta(db, "enable_file_rename") == 0
    settings.set_feature(ctx, "date_names", True)
    assert _meta(db, "enable_file_rename") == 1


def test_switches_keep_the_page_order(db, ctx):
    settings.set_feature(ctx, "google_photos_export", True)
    stored = json.loads(_meta(db, "enabled_features"))
    order = [f["feature"] for f in settings.get_features(ctx)]
    assert stored == [f for f in order if f in stored] and "google_photos_export" in stored
    with pytest.raises(ServiceError) as e:
        settings.set_feature(ctx, "tags", "yes")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_archive_settings_audited_per_changed_key(db, ctx):
    settings.update_archive_settings(ctx, {"rotate_pixels": True, "neighbour_window_minutes": 120,
                                           "album_copies_mode": "snapshot"})
    assert _log(db) == [("setting", "rotate_pixels", False, True),
                        ("setting", "album_copies_mode", "live", "snapshot")]
    assert _meta(db, "rotate_pixels") == 1


def test_a_bad_key_changes_nothing(db, ctx):
    with pytest.raises(ServiceError):
        settings.update_archive_settings(ctx, {"rotate_pixels": True, "neighbour_distance_m": 1})
    assert settings.get_archive_settings(ctx)["rotate_pixels"] is False and _log(db) == []


@pytest.mark.parametrize("template, ok", [
    ("{YYYY}/{MM}", True), (" {year}/{month}/{day} ", True), ("/{YYYY}", False), ("C:/{YYYY}", False),
    ("{YYYY}//{MM}", False), ("{YYYY}\\..\\x", False), ("", False), (12, False),
])
def test_organization_template(db, ctx, template, ok):
    if ok:
        assert settings.update_archive_settings(ctx, {"organization_template": template})[
            "organization_template"] == template.strip()
    else:
        with pytest.raises(ServiceError) as e:
            settings.update_archive_settings(ctx, {"organization_template": template})
        assert e.value.code is ErrorCode.INVALID_INPUT


# --- People (CC-004) ---------------------------------------------------------------------------

def test_people_changes_are_audited_once(db, ctx):
    anna = settings.add_person(ctx, " Anna ")
    settings.update_person(ctx, anna["person_id"], "Anna")            # the same name: nothing recorded
    settings.update_person(ctx, anna["person_id"], "Anna B")
    settings.update_person(ctx, 1, "Michael")
    rows = [(r["target_type"], r["target_id"], r["field"], r["old_value"], r["new_value"])
            for r in db.query("SELECT * FROM ChangeLog ORDER BY id")]
    pid = str(anna["person_id"])
    assert rows == [("person", pid, "name", None, '"Anna"'), ("person", pid, "name", '"Anna"', '"Anna B"'),
                    ("person", "1", "name", '"Me"', '"Michael"')]
    people = settings.list_people(ctx)
    assert [(p["name"], p["is_operator"]) for p in people] == [("Michael", True), ("Anna B", False)]


def test_a_name_differing_only_in_case_is_taken(db, ctx):
    settings.add_person(ctx, "Anna")
    with pytest.raises(ServiceError) as e:
        settings.add_person(ctx, "ANNA")
    assert e.value.code is ErrorCode.CONFLICT and e.value.details["person_id"] == 2
    with pytest.raises(ServiceError) as e:
        settings.update_person(ctx, 2, "   ")
    assert e.value.code is ErrorCode.INVALID_INPUT


# --- Removing someone (CC-097) ------------------------------------------------------------------

def test_removing_someone_moves_what_they_own_and_one_undo_puts_it_back(db, ctx):
    anna = settings.add_person(ctx, "Anna")["person_id"]
    db.write(lambda c: c.execute("INSERT INTO Albums (album_name, created_timestamp, shared_with) VALUES ('Trip', 'x', ?)",
                                 (json.dumps([anna]),)))
    assert settings.get_person_use(ctx, anna) == {"person_id": anna, "photos": 0, "sources": 0, "shared_albums": 1}
    out = settings.remove_person(ctx, anna)
    assert out["photos_to"] == 1 and db.query_one("SELECT shared_with FROM Albums")[0] == "[]"
    row = db.query_one("SELECT old_value, new_value FROM ChangeLog WHERE field = 'removed'")
    assert json.loads(row[0])["shared_albums"] == [1] and row[1] is None and out["change_id"]
    settings.restore_person(ctx, anna)
    assert json.loads(db.query_one("SELECT shared_with FROM Albums")[0]) == [anna]
    settings.remove_person(ctx, anna)                 # removed again, and put back again from the newer row
    assert settings.restore_person(ctx, anna)["name"] == "Anna"
