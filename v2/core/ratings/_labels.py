"""The colour labels' display names: C10's own setting, DatabaseMetadata.colour_label_names."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.ratings._common import COLOURS
from core.shared import audit_route, runtime

MAX_NAME = 40


def _read(conn: sqlite3.Connection) -> dict[str, str]:
    row = conn.execute("SELECT colour_label_names FROM DatabaseMetadata WHERE id = 1").fetchone()
    stored = json.loads(row[0] or "{}") if row else {}
    return {c: stored[c] for c in COLOURS if isinstance(stored.get(c), str) and stored[c]}


def get_names() -> dict[str, str]:
    return _read(runtime.db().connection())


def set_names(ctx: RequestContext, names: Any) -> dict[str, str]:
    if not isinstance(names, dict):
        raise invalid("names", "a name for each colour")
    for k, v in names.items():
        if k not in COLOURS:
            raise invalid("names", f"{k} is not a colour label")
        if not isinstance(v, str):
            raise invalid("names", "a name is text")
        if len(v.strip()) > MAX_NAME:
            raise invalid("names", f"a name can have at most {MAX_NAME} characters")

    def tx(conn: sqlite3.Connection) -> dict[str, str]:
        old = _read(conn)
        new = dict(old)
        for k, v in names.items():
            if v.strip():
                new[k] = v.strip()
            else:
                new.pop(k, None)
        new = {c: new[c] for c in COLOURS if c in new}
        key = "colour_label_names"
        if audit_route.record_change(ctx, conn, "setting", key, key, old, new) is not None:
            conn.execute("UPDATE DatabaseMetadata SET colour_label_names = ? WHERE id = 1",
                         (json.dumps(new, ensure_ascii=False),))
        return new
    return runtime.db().write(tx)
