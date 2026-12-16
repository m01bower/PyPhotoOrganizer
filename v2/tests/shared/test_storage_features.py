from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.db import utc_now
from core.shared import features, storage


def test_machine_id_is_stable(tmp_path):
    assert storage.machine_id() == storage.machine_id()


@pytest.mark.parametrize("bad", ["", "/abs/x.jpg", "C:/x.jpg", "a/../b.jpg", "a//b.jpg", "./a.jpg"])
def test_relative_path_rules(bad):
    with pytest.raises(ServiceError) as e:
        storage.check_relative_path(bad)
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_relative_path_normal_form():
    assert storage.check_relative_path("2019\\06\\a.jpg") == "2019/06/a.jpg"


def test_safe_name():
    assert storage.safe_name('a<b>:c?.jpg') == "a_b__c_.jpg"
    assert storage.safe_name("CON.txt") == "_CON.txt"
    assert storage.safe_name("trip. ") == "trip"


def test_resolve_needs_a_location_on_this_machine(db, tmp_path):
    rid = db.write(lambda c: c.execute("INSERT INTO StorageRoots (kind, name, created_timestamp) VALUES "
                                       "('archive', 'Disk 1', ?)", (utc_now(),)).lastrowid)
    with pytest.raises(ServiceError) as e:
        storage.resolve(db, rid, "2019/a.jpg")
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
    db.write(lambda c: c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?,?,?)",
                                 (rid, storage.machine_id(), str(tmp_path))))
    assert storage.resolve(db, rid, "2019/a.jpg") == tmp_path / "2019" / "a.jpg"
    with pytest.raises(ServiceError) as e:
        storage.resolve(db, 999, "a.jpg")
    assert e.value.code is ErrorCode.NOT_FOUND


def test_feature_switches(db):
    assert features.is_on(db, "similar_photos")
    assert not features.is_on(db, "google_photos_export")
    with pytest.raises(ServiceError) as e:
        features.require_feature(db, "google_photos_export")
    assert e.value.code is ErrorCode.NOT_AVAILABLE
    with pytest.raises(ServiceError) as e:
        features.is_on(db, "nonsense")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT
