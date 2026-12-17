"""Settings › Keys: the keys the operator changed (CC-013).

What: a map from a screen action (its own name, such as "red_x") to the key the operator chose
for it, kept under "key_bindings" in DatabaseMetadata.photo_review_state (a JSON object carried
from today's app; its other keys are left as they are). An action not in the map keeps its
standard key, which the screens know.
Why: Spec 7, Help: "Every key can be changed in Settings › Keys"; the keys follow the archive to
every computer that opens it.
Outcome: the whole map is replaced in one change, recorded through the audit route (target
setting, target_id "archive", field key_bindings); the same map again records nothing.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.shared import audit_route, runtime

FIELD = "key_bindings"
MAX_ACTIONS = 200


def check(bindings: Any) -> dict[str, str]:
    """The map in normal form (keys trimmed), or INVALID_INPUT naming what is wrong."""
    if not isinstance(bindings, dict) or len(bindings) > MAX_ACTIONS:
        raise invalid("bindings", f"must be a dictionary of at most {MAX_ACTIONS} actions")
    out: dict[str, str] = {}
    taken: dict[str, str] = {}
    for action, key in bindings.items():
        if not isinstance(action, str) or not action.strip() or len(action) > 60:
            raise invalid("bindings", "each action needs a name of 1 to 60 characters")
        if not isinstance(key, str) or not key.strip() or len(key.strip()) > 40:
            raise invalid("bindings", f"{action}: the key must be 1 to 40 characters")
        key = key.strip()
        if key.lower() in taken:
            raise invalid("bindings", f"{key} is already the key for {taken[key.lower()]}")
        taken[key.lower()] = action
        out[action.strip()] = key
    return out


def _state(conn: sqlite3.Connection) -> dict[str, Any]:
    raw = conn.execute("SELECT photo_review_state FROM DatabaseMetadata WHERE id = 1").fetchone()[0]
    try:
        state = json.loads(raw or "{}")
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


def read(conn: sqlite3.Connection) -> dict[str, str]:
    found = _state(conn).get(FIELD)
    return {str(k): str(v) for k, v in found.items()} if isinstance(found, dict) else {}


def get_key_bindings() -> dict[str, str]:
    return read(runtime.db().connection())


def set_key_bindings(ctx: RequestContext, bindings: Any) -> dict[str, str]:
    new = check(bindings)

    def change(conn: sqlite3.Connection) -> None:
        old = read(conn)
        if old == new:
            return
        state = _state(conn)
        state[FIELD] = new
        conn.execute("UPDATE DatabaseMetadata SET photo_review_state = ? WHERE id = 1", (json.dumps(state),))
        audit_route.record_change(ctx, conn, "setting", "archive", FIELD, old, new)
    runtime.db().write(change)
    return get_key_bindings()
