"""The duplicate rules (Spec 3, Duplicate rules; Spec 7, Duplicate rules).

What: read, save and reset the rules kept in DatabaseMetadata.duplicate_rules (JSON, '{}' means
the standard rules) and similar_time_window (shared with L4's settings, D-35).
Why: the operator decides what counts as the same picture, which copy is kept on a tie, and
whether differing stars or captions are settled by a rule.
Outcome: plain DuplicateRules; saving records the change through the audit route.
"""
from __future__ import annotations

import copy
import json
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.shared import audit_route, runtime

STEPS = ("exact", "normal", "loose")
TIE_RULES = ("best_quality", "camera_date", "most_details", "preferred_folder")
STANDARD: dict[str, Any] = {"same_picture": "normal", "tie_order": list(TIE_RULES), "preferred_folder": None,
                            "stars": "ask", "captions": "ask", "similar_seconds": 120}
_STORED = ("same_picture", "tie_order", "preferred_folder", "stars", "captions")


def get() -> dict[str, Any]:
    row = runtime.db().query_one("SELECT duplicate_rules, similar_time_window FROM DatabaseMetadata WHERE id = 1")
    stored = json.loads(row["duplicate_rules"] or "{}")
    rules = copy.deepcopy(STANDARD)
    rules.update({k: v for k, v in stored.items() if k in _STORED})
    rules["similar_seconds"] = row["similar_time_window"]
    return rules


def check(rules: Any) -> dict[str, Any]:
    if not isinstance(rules, dict) or set(rules) != set(STANDARD):
        raise invalid("rules", "every rule must be given, and no others")
    if rules["same_picture"] not in STEPS:
        raise invalid("rules.same_picture", "exact, normal or loose")
    if not isinstance(rules["tie_order"], list) or sorted(map(str, rules["tie_order"])) != sorted(TIE_RULES):
        raise invalid("rules.tie_order", "list the four tie rules once each")
    if rules["stars"] not in ("ask", "keep_highest"):
        raise invalid("rules.stars", "ask or keep_highest")
    if rules["captions"] not in ("ask", "keep_longest"):
        raise invalid("rules.captions", "ask or keep_longest")
    if rules["similar_seconds"] not in (2, 10, 60, 120, 600) or isinstance(rules["similar_seconds"], bool):
        raise invalid("rules.similar_seconds", "2, 10 or 60 seconds, or 2 or 10 minutes")
    folder = rules["preferred_folder"]
    if folder is not None and runtime.db().query_one("SELECT 1 FROM PhotoFolders WHERE folder_path = ? LIMIT 1",
                                                     (folder,)) is None:
        raise invalid("rules.preferred_folder", "choose one of the original folders")
    return copy.deepcopy(rules)


def save(ctx: RequestContext, rules: dict[str, Any]) -> None:
    old = get()
    stored = {k: rules[k] for k in _STORED}

    def write(conn) -> None:  # type: ignore[no-untyped-def]
        if audit_route.record_change(ctx, conn, "setting", "duplicate_rules", "duplicate_rules",
                                     {k: old[k] for k in _STORED}, stored) is not None:
            conn.execute("UPDATE DatabaseMetadata SET duplicate_rules = ? WHERE id = 1", (json.dumps(stored),))
        if audit_route.record_change(ctx, conn, "setting", "similar_time_window", "similar_time_window",
                                     old["similar_seconds"], rules["similar_seconds"]) is not None:
            conn.execute("UPDATE DatabaseMetadata SET similar_time_window = ? WHERE id = 1", (rules["similar_seconds"],))
    runtime.db().write(write)
