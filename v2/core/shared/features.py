"""Feature switches (Spec 3, Features page; Spec 5, NOT_AVAILABLE).

What: read which optional features are on, and refuse calls to a feature that is off.
Why: a switched-off feature is hidden everywhere and its functions raise
NOT_AVAILABLE, the same way in every module.
Outcome: modules call require_feature(db, "similar_photos") at the top of a
function that belongs to an optional feature.

Core parts have no switch: import, duplicate detection, date review and
approval, the archive, albums, the delete vault, the sidecar conflict check and
the metadata merge.
"""
from __future__ import annotations

import json
from typing import get_args

from core.contracts.errors import ErrorCode, ServiceError, feature_off
from core.contracts.shapes import Feature
from core.db.connection import Database

ALL_FEATURES: tuple[str, ...] = get_args(Feature)
DEFAULT_ON: frozenset[str] = frozenset(ALL_FEATURES) - {"review_before_archive", "google_photos_export"}


def enabled_features(db: Database) -> frozenset[str]:
    row = db.query_one("SELECT enabled_features FROM DatabaseMetadata WHERE id = 1")
    if row is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "the database has no settings row")
    return frozenset(json.loads(row[0]))


def is_on(db: Database, feature: Feature) -> bool:
    if feature not in ALL_FEATURES:
        raise ServiceError(ErrorCode.INVALID_INPUT, f"unknown feature {feature}", {"field": "feature"})
    return feature in enabled_features(db)


def require_feature(db: Database, feature: Feature) -> None:
    """Raise NOT_AVAILABLE when the feature is switched off."""
    if not is_on(db, feature):
        raise feature_off(feature)
