"""The compare view: what keeping the chosen photos will do, before anything changes.

What: find the target (a duplicate group, a similar group or a sidecar conflict), read every
photo's details, and plan the merge: blanks filled, real differences, folders added, the
suggested keep and the Duplicates list's summary of each group.
Why: every photo is shown before any is chosen, and nothing is preselected (Spec 3, Metadata
merge; Spec 7, Compare copies and similar photos; Settling duplicates together).
Outcome: plain MergeView and DuplicateGroupSummary values; nothing here writes.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.merge import _details, _fields
from core.shared import features, runtime

EXACT_BITS = 2      # only the size or file type differs; to be tuned on real libraries
NORMAL_BITS = 6     # also copies saved again at a lower quality
STEPS = ("exact", "normal", "loose")
PER_FILE_FIELDS = ("orientation", "colour_profile", "embedded_preview")


@dataclass
class Target:
    kind: str
    target_id: int
    members: list[int]
    group: sqlite3.Row | None = None
    sidecars: list[tuple[str, dict[str, Any]]] = field(default_factory=list)   # (source, details)


def step_of(bits: int) -> str:
    return "exact" if bits <= EXACT_BITS else "normal" if bits <= NORMAL_BITS else "loose"


def target(conn: sqlite3.Connection, kind: str, target_id: int) -> Target:
    """The merge target, or the right error."""
    if kind not in ("duplicate_group", "similar_group", "sidecar_conflict"):
        raise invalid("kind", "duplicate_group, similar_group or sidecar_conflict")
    if kind == "sidecar_conflict":
        if conn.execute("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (target_id,)).fetchone() is None:
            raise not_found("sidecar conflict", target_id)
        if conn.execute("SELECT 1 FROM PhotoIssues WHERE photo_id = ? AND issue = 'sidecar_conflict'",
                        (target_id,)).fetchone() is None:
            raise ServiceError(ErrorCode.CONFLICT, "the photo has no open sidecar conflict")
        kept = _details.kept_copy(conn, target_id)
        rows = _details.sidecars_of_copy(conn, kept["id"]) if kept else conn.execute(
            "SELECT id, source_path FROM Sidecars WHERE photo_id = ? AND version_kind = 'original' ORDER BY id",
            (target_id,)).fetchall()
        return Target(kind, target_id, [target_id],
                      sidecars=[(f"sidecar:{r['id']}", _details.sidecar_details(conn, r["id"])) for r in rows])
    g = conn.execute("SELECT * FROM SimilarGroups WHERE id = ?", (target_id,)).fetchone()
    if g is None or g["kind"] != ("duplicate" if kind == "duplicate_group" else "similar"):
        raise not_found(kind.replace("_", " "), target_id)
    if kind == "similar_group":
        features.require_feature(runtime.db(), "similar_photos")
        return _similar_target(conn, target_id, g)
    if g["status"] != "open":
        raise ServiceError(ErrorCode.CONFLICT, "the group is already settled", {"status": g["status"]})
    members = [r[0] for r in conn.execute("SELECT photo_id FROM SimilarGroupMembers WHERE group_id = ? "
                                          "ORDER BY photo_id", (target_id,))]
    if len(members) < 2 or any(_details.in_vault(conn, p) for p in members):
        raise ServiceError(ErrorCode.CONFLICT, "the group has changed since it was shown")
    return Target(kind, target_id, members, group=g)


def _similar_target(conn: sqlite3.Connection, target_id: int, g: sqlite3.Row) -> Target:
    """A similar stack is its photos still in the archive; those a decision or a Delete sent to the
    delete vault are left out. Settled or kept all, it opens again on them, so the operator can look
    at the photos kept and change their mind (CC-046); fewer than two left is nothing to compare."""
    members = [r[0] for r in conn.execute("SELECT photo_id FROM SimilarGroupMembers WHERE group_id = ? "
                                          "ORDER BY photo_id", (target_id,)) if not _details.in_vault(conn, r[0])]
    if len(members) < 2:
        raise ServiceError(ErrorCode.CONFLICT, "fewer than two photos of this stack are left",
                           {"status": g["status"], "left": len(members)})
    return Target("similar_group", target_id, members, group=g)


def suggest_keep(conn: sqlite3.Connection, members: list[int], det: dict[int, dict[str, Any]],
                 rules: dict[str, Any]) -> tuple[int, str]:
    """The copy the rules keep and which rule decided: the largest picture, then the tie order."""
    def pixels(p: int) -> int:
        size = det[p].get("size")
        return size[0] * size[1] if size and size[0] and size[1] else 0

    def camera_date(p: int) -> int:
        cur = _details.current_revision(conn, p)
        return int((cur is not None and cur["date_source"] == "camera") or conn.execute(
            "SELECT 1 FROM DateEvidence WHERE photo_id = ? AND family = 'camera' LIMIT 1", (p,)).fetchone() is not None)

    keys = {"best_quality": lambda p: det[p].get("file_bytes") or 0, "camera_date": camera_date,
            "most_details": lambda p: sum(1 for f in (*_fields.CHOICE_FIELDS, "tags") if det[p].get(f)),
            "preferred_folder": lambda p: int(rules["preferred_folder"] is not None
                                             and det[p].get("folder") == rules["preferred_folder"])}
    best = max(pixels(p) for p in members)
    tied = [p for p in members if pixels(p) == best]
    if len(tied) == 1:
        return tied[0], "largest"
    for rule in rules["tie_order"]:
        top = max(keys[rule](p) for p in tied)
        narrowed = [p for p in tied if keys[rule](p) == top]
        if len(narrowed) < len(tied):
            return narrowed[0], rule
        tied = narrowed
    return tied[0], "largest"


def plan(t: Target, det: dict[int, dict[str, Any]], kept: list[int], rules: dict[str, Any]) -> dict[str, Any]:
    """What the merge does: fills (per kept photo), differences, folders added. Pure."""
    others = [p for p in t.members if p not in kept]
    sources = t.sidecars if t.kind == "sidecar_conflict" else [(f"photo:{p}", det[p]) for p in others]
    fills: list[dict[str, Any]] = []
    diffs: list[dict[str, Any]] = []
    similar = t.kind == "similar_group"
    dup_rules = rules if t.kind == "duplicate_group" else None
    for k in kept if sources else []:
        base = det[k]
        for f in (*_fields.CHOICE_FIELDS, "tags", "albums", "favourite"):
            if f == "albums" and t.kind == "sidecar_conflict":
                continue
            fill_only = len(kept) > 1 or (similar and f in _fields.SIMILAR_OWN)
            out = _fields.resolve(f, (f"photo:{k}", base.get(f)), [(s, d.get(f)) for s, d in sources],
                                  dup_rules, fill_only)
            if out.kind == "fill" and f == "place" and similar:
                continue     # CC-096: a similar photo is another photo; its place is never given to this one by itself
            if out.kind == "fill":
                fills.append({"photo_id": k, "field": f, "value": out.value, "source": out.source, "rule": out.rule})
            elif out.kind == "diff":
                diffs.append({"field": f, "label": _fields.LABELS[f], "chosen": None,
                              "options": [{"source": s, "value": v} for s, v in out.options or []]})
        if not similar:     # tags the app does not know: blanks fill, otherwise the kept photo keeps its own
            for n in sorted({n for _, d in sources for n in d.get("other", {})} - set(base.get("other", {}))):
                s, v = next((s, d["other"][n]) for s, d in sources if n in d.get("other", {}))
                fills.append({"photo_id": k, "field": f"other:{n}", "value": v, "source": s, "rule": "fill_blank"})
    folders: list[str] = []
    if t.kind == "duplicate_group" and len(kept) == 1 and others:
        k = det[kept[0]]
        found = {det[p].get("folder") for p in others} | {f for p in others for f in det[p].get("also_found_in") or []}
        folders = sorted(found - {None, k.get("folder")} - set(k.get("also_found_in") or []))
    return {"fills": fills, "diffs": diffs, "folders": folders, "others": others}


def _pixels(d: dict[str, Any]) -> int:
    size = d.get("size")
    return size[0] * size[1] if size and size[0] and size[1] else 0


def view(conn: sqlite3.Connection, t: Target, kept: list[int] | None, choices: dict[str, str] | None,
         rules: dict[str, Any]) -> dict[str, Any]:
    """The MergeView, plus '_plan' and '_details' for approve (removed before it is returned)."""
    if t.kind == "sidecar_conflict":
        if kept is not None and any(p not in t.members for p in kept):
            raise invalid("kept_photo_ids", "a kept photo is not in the group")
        kept = list(t.members)
    elif kept is not None:
        if not isinstance(kept, list) or not kept:
            raise invalid("kept_photo_ids", "keep at least one photo")
        if any(p not in t.members for p in kept):
            raise invalid("kept_photo_ids", "a kept photo is not in the group")
        kept = list(dict.fromkeys(kept))
    det = {p: _details.photo_details(conn, p) for p in t.members}
    p = plan(t, det, kept, rules) if kept else {"fills": [], "diffs": [], "folders": [], "others": []}
    if choices is not None and not isinstance(choices, dict):
        raise invalid("choices", "field -> source")
    for f, s in (choices or {}).items():
        d = next((d for d in p["diffs"] if d["field"] == f), None)
        if d is None or s not in [o["source"] for o in d["options"]]:
            raise invalid("choices", f"{f}: not a difference, or not one of its values")
        d["chosen"] = s
    for d in p["diffs"]:
        d["options"] = [{"source": o["source"], "value": _fields.show(d["field"], o["value"]),
                         "_raw": o["value"]} for o in d["options"]]
    columns = [{"source": f"photo:{m}", "letter": chr(65 + i), "photo": _details.summary(conn, m),
                "width": (det[m].get("size") or [None, None])[0], "height": (det[m].get("size") or [None, None])[1],
                "file_bytes": det[m].get("file_bytes"), "sharpness": None, "original_folder": det[m].get("folder")}
               for i, m in enumerate(t.members)]
    col_det = [det[m] for m in t.members]
    for s, d in t.sidecars:
        columns.append({"source": s, "letter": chr(65 + len(columns)), "photo": None, "width": None, "height": None,
                        "file_bytes": None, "sharpness": None, "original_folder": None})
        col_det.append(d)
    rows = []
    for f, label in _fields.ROWS:
        vals = []
        for c, d in zip(columns, col_det):
            v = d.get(f)
            if f == "albums":
                v = _details.album_names(conn, v or [])
            vals.append({"source": c["source"], "value": _fields.show(f, v)})
        rows.append({"field": f, "label": label, "values": vals, "differs": len({v["value"] for v in vals}) > 1})
    filled = [{"field": x["field"], "label": _fields.LABELS.get(x["field"], x["field"].split(":", 1)[-1]),
               "source": x["source"], "value": _fields.show(x["field"], x["value"] if x["field"] != "albums" else
                                                            _details.album_names(conn, x["value"]))}
              for x in p["fills"]]
    # The plan fills each kept photo on its own; the operator reads one line per detail and value, not one per
    # kept photo ("B and D are missing these 2", not the same two lines twice).
    filled = list({(f["field"], f["value"]): f for f in reversed(filled)}.values())[::-1]
    still_blank = [_fields.LABELS[f] for f in _fields.CHOICE_FIELDS
                   if all(_fields.show(f, d.get(f)) is None for d in col_det)] if kept else []
    other = _other_details(det, col_det, kept, p) if kept else []
    counts = {o: sum(1 for x in other if x["outcome"] == o) for o in
              ("filled_in", "staying", "blank_everywhere", "not_copied", "kept_on_record")}
    poorer = None
    if kept and len(kept) == 1 and p["others"]:
        bigger = [o for o in p["others"] if _pixels(det[o]) > _pixels(det[kept[0]])]
        if bigger:
            poorer = {"kept_photo_id": kept[0], "better_photo_id": bigger[0], "reason": "smaller"}
    if t.kind == "duplicate_group":
        suggestion = f"photo:{suggest_keep(conn, t.members, det, rules)[0]}"
    elif t.kind == "similar_group" and t.group is not None and t.group["pick_photo_id"] in t.members:
        suggestion = f"photo:{t.group['pick_photo_id']}"
    else:
        suggestion = None
    needed = sum(1 for d in p["diffs"] if d["chosen"] is None)
    return {"kind": t.kind, "target_id": t.target_id, "columns": columns, "suggestion": suggestion,
            "kept_photo_ids": kept or [], "to_vault": p["others"], "rows": rows, "filled_in": filled,
            "still_blank": still_blank, "differences": p["diffs"],
            "came_from": {"kept_folder": det[kept[0]].get("folder") if kept else None, "added_folders": p["folders"]},
            "other_details": {**counts, "fields": other}, "poorer_picture": poorer, "choices_needed": needed,
            "can_finish": bool(kept) and needed == 0, "_plan": p, "_details": det}


def _other_details(det: dict[int, dict[str, Any]], col_det: list[dict[str, Any]], kept: list[int],
                   p: dict[str, Any]) -> list[dict[str, Any]]:
    k = det[kept[0]]
    filled = {x["field"] for x in p["fills"] if x["photo_id"] == kept[0]}
    out = []
    for f in ("title", "lens", "copyright", "artist"):
        outcome = "filled_in" if f in filled else "blank_everywhere" if all(not d.get(f) for d in col_det) \
            else "staying"
        out.append({"field": f, "value": k.get(f), "outcome": outcome})
    for n in sorted({n for d in col_det for n in d.get("other", {})}):
        out.append({"field": n, "value": k.get("other", {}).get(n),
                    "outcome": "filled_in" if f"other:{n}" in filled else "staying"})
    out += [{"field": f, "value": None, "outcome": "not_copied"} for f in PER_FILE_FIELDS]
    private = sorted({n for d in col_det for n in d.get("private", [])})
    out += [{"field": n, "value": None, "outcome": "kept_on_record"} for n in private]
    return out


def public(v: dict[str, Any]) -> dict[str, Any]:
    out = {k: x for k, x in v.items() if not k.startswith("_")}
    out["differences"] = [{**d, "options": [{k: x for k, x in o.items() if k != "_raw"} for o in d["options"]]}
                          for d in v["differences"]]
    return out


# -- the Duplicates list ----------------------------------------------------------------
def group_step(conn: sqlite3.Connection, gid: int) -> str:
    bits = conn.execute("SELECT MAX(closeness_bits) FROM SimilarGroupMembers WHERE group_id = ?", (gid,)).fetchone()[0]
    return step_of(bits or 0)


def listed(conn: sqlite3.Connection, g: sqlite3.Row, rules: dict[str, Any]) -> bool:
    if g["kind"] != "duplicate" or g["status"] != "open":
        return False
    if STEPS.index(group_step(conn, g["id"])) > STEPS.index(rules["same_picture"]):
        return False
    members = [r[0] for r in conn.execute("SELECT photo_id FROM SimilarGroupMembers WHERE group_id = ?", (g["id"],))]
    return len(members) >= 2 and not any(_details.in_vault(conn, p) for p in members)


def group_summary(conn: sqlite3.Connection, gid: int, rules: dict[str, Any]) -> dict[str, Any]:
    t = target(conn, "duplicate_group", gid)
    det = {p: _details.photo_details(conn, p) for p in t.members}
    kept, rule = suggest_keep(conn, t.members, det, rules)
    p = plan(t, det, [kept], rules)
    step = group_step(conn, gid)
    smaller = any(_pixels(det[o]) > _pixels(det[kept]) for o in p["others"])
    needs = step == "loose" or bool(p["diffs"]) or smaller
    return {"group_id": gid, "list_kind": "needs_operator" if needs else "nothing_to_choose", "step": step,
            "photos": [_details.summary(conn, m) for m in t.members], "kept_photo_id": kept, "keep_rule": rule,
            "to_vault": p["others"], "blanks_filled": len(p["fills"]), "folders_added": len(p["folders"]),
            "differences": [d["label"] for d in p["diffs"]], "_plan": p, "_details": det}
