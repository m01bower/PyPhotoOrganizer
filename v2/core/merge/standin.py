"""C4 stand-in: copy choice and metadata merge served from the shared sample library.

Follows every rule in service.py (gaps fill themselves, real differences are
never preselected, finish is one Undo, similar groups never settled in bulk,
rules change the list counts at once) with groups, details and copies kept in
this module. Photos not kept move to the sample library's delete vault.

Sample groups: 1 = photos 7 and 8 (exact, nothing to choose); 2 = photos 21
and 22 (exact, stars differ: needs the operator); 3 = photos 24 and 25
(normal: re-saved copy, nothing to choose); 4 = photos 27 and 28 (loose: a
crop, always needs the operator); 10 = similar photos 1, 2 and 3. Photo 26
has a sidecar conflict with sidecar 5.
"""
from __future__ import annotations

import copy

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, feature_off, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, JobId, Page, PhotoId
from core.db.connection import utc_now
from core.merge.service import (CopyChoice, DuplicateGroupSummary, DuplicateListKind, DuplicateRules,
                                DuplicateRulesSaved, LostMark, MergeKind, MergeResult, MergeView, MetadataResolution,
                                SettlePreview, SidecarConflict, SidecarKeep, SidecarSettled,
                                UpgradeCandidate)
from core.shared import fakes, features, runtime
from core.contracts.shapes import StepProgress  # CC-001

MAX_IDS = 10_000
STEPS = ("exact", "normal", "loose")
TIE_RULES = ("best_quality", "camera_date", "most_details", "preferred_folder")
STANDARD_RULES: DuplicateRules = {"same_picture": "normal", "tie_order": list(TIE_RULES),  # type: ignore[typeddict-item]
                                  "preferred_folder": None, "stars": "ask", "captions": "ask", "similar_seconds": 120}
ROWS = (("taken", "Date taken"), ("place", "Place"), ("rating", "Stars"), ("favourite", "Favourite"),
        ("tags", "Tags"), ("caption", "Caption"), ("albums", "Albums"), ("camera", "Camera"), ("size", "Size"),
        ("folder", "Original folder"))
CHOICE_FIELDS = ("taken", "place", "rating", "caption", "camera", "title", "copyright", "lens")
LABELS = dict(ROWS) | {"title": "Title", "copyright": "Copyright", "lens": "Lens", "orientation": "Rotation",
                       "maker_notes": "Maker notes"}
SIMILAR_OWN = {"taken", "camera", "lens"}    # similar photos keep their own date, time and camera details

_st: dict = {}


def _meta_for(p: fakes.FakePhoto, **kw) -> dict:  # type: ignore[no-untyped-def]
    m = {"taken": p.taken, "place": p.place[2] if p.place else None, "rating": str(p.rating) if p.rating else None,
         "favourite": p.favourite, "tags": sorted(p.tags), "caption": None, "title": None, "albums": [],
         "camera": p.camera, "copyright": None, "lens": None, "width": 4000, "height": 3000, "bytes": 3_100_000,
         "sharpness": 0.8, "folder": p.folder, "also_found_in": []}
    m.update(kw)
    return m


def _reset() -> None:
    ph = fakes.library().photos
    meta = {
        7: _meta_for(ph[7], caption="Siena from the tower", lens="EF-S 18-135"),
        8: _meta_for(ph[8], width=2000, height=1500, bytes=900_000, folder="F:/Old laptop/Pictures/Italy",
                     copyright="Anna", rating=None, caption=None),
        21: _meta_for(ph[21], rating="3", bytes=2_400_000),
        22: _meta_for(ph[22], rating="5", bytes=2_400_000, caption="Gondolas"),
        24: _meta_for(ph[24], caption="Grand Canal"),
        25: _meta_for(ph[25], bytes=1_200_000, folder="F:/Old laptop/Pictures/Venice", tags=["Trips|Italy|Venice",
                                                                                        "Boats"]),
        27: _meta_for(ph[27]),
        28: _meta_for(ph[28], width=3000, height=2000, folder="F:/Old laptop/Pictures/Venice"),
        1: _meta_for(ph[1], sharpness=0.8), 2: _meta_for(ph[2], sharpness=0.95, rating="3"),
        3: _meta_for(ph[3], sharpness=0.7, rating="4"),
        26: _meta_for(ph[26], caption="Rialto"),
    }
    for a, b in ((7, 8), (21, 22), (24, 25), (27, 28)):    # copies share one moment and place
        meta[b].update(taken=meta[a]["taken"], place=meta[a]["place"])
    groups = {
        1: {"kind": "duplicate", "members": [7, 8], "step": "exact", "status": "open"},
        2: {"kind": "duplicate", "members": [21, 22], "step": "exact", "status": "open"},
        3: {"kind": "duplicate", "members": [24, 25], "step": "normal", "status": "open"},
        4: {"kind": "duplicate", "members": [27, 28], "step": "loose", "status": "open"},
        10: {"kind": "similar", "members": [1, 2, 3], "step": "normal", "status": "open"},
    }
    sidecars = {26: {"sidecar_id": 5, "file_name": "2022-05-02-091200.xmp", "open": True,
                     "meta": {"caption": "Ponte di Rialto", "title": "Rialto", "rating": None}}}
    copies = {
        1: [{"copy_id": 101, "original_folder": "D:/Cards/2019 Tuscany", "original_filename": "IMG_0001.JPG",
             "session_id": "2026-11-30_001", "kept": True, "keep_reason": "best_own_date", "own_date_score": 95,
             "width": 6000, "height": 4000, "file_bytes": 7_800_000, "available": True},
            {"copy_id": 102, "original_folder": "F:/Old laptop/Pictures/Italy", "original_filename": "IMG_0001.JPG",
             "session_id": "2026-11-30_001", "kept": False, "keep_reason": None, "own_date_score": 50,
             "width": 6000, "height": 4000, "file_bytes": 7_800_000, "available": True},
            {"copy_id": 103, "original_folder": "G:/Card 2019", "original_filename": "IMG_0001.JPG",
             "session_id": "2026-11-30_001", "kept": False, "keep_reason": None, "own_date_score": 90,
             "width": 6000, "height": 4000, "file_bytes": 7_800_000, "available": False}],
        19: [{"copy_id": 104, "original_folder": "Phone/DCIM/100APPLE", "original_filename": "IMG_2201.HEIC",
              "session_id": "2026-11-30_001", "kept": True, "keep_reason": "only_copy", "own_date_score": 92,
              "width": 4032, "height": 3024, "file_bytes": 2_100_000, "available": True}],
    }
    upgrades = {
        1: {"photo_id": 10, "incoming_file_name": "IMG_0010.JPG", "incoming_folder": "F:/Old laptop/Pictures/Italy",
            "current_score": 95, "incoming_score": 98, "date_changes": False},
        2: {"photo_id": 31, "incoming_file_name": "IMG_2213.HEIC", "incoming_folder": "E:/Phone backup",
            "current_score": 92, "incoming_score": 97, "date_changes": True},
    }
    resolutions = {7: [{"field": "lens", "value": "EF-S 18-135", "source_kind": "file",
                        "source_label": "Copy from D:/Cards/2019 Tuscany", "rule": "fill_blank",
                        "decided": "2026-11-30T10:00:00Z"}]}
    _st.clear()
    _st.update(meta=meta, groups=groups, sidecars=sidecars, copies=copies, upgrades=upgrades,
               resolutions=resolutions, rules=copy.deepcopy(STANDARD_RULES), merges={}, next_merge=1, links=[])


_reset()
fakes.on_reset(_reset)


# -- helpers -----------------------------------------------------------------
def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def _show(m: dict, field: str) -> str | None:
    if field == "size":
        return f"{m['width']} x {m['height']}"
    if field == "favourite":
        return "Favourite" if m["favourite"] else None
    v = m.get(field)
    if isinstance(v, list):
        return ", ".join(v) if v else None
    return v


def _pixels(pid: int) -> int:
    return _st["meta"][pid]["width"] * _st["meta"][pid]["height"]


def _suggest_keep(members: list[int]) -> tuple[int, str]:
    meta, rules = _st["meta"], _st["rules"]
    best = max(_pixels(p) for p in members)
    tied = [p for p in members if _pixels(p) == best]
    if len(tied) == 1:
        return tied[0], "largest"
    keys = {"best_quality": lambda p: meta[p]["bytes"], "camera_date": lambda p: 1 if meta[p]["camera"] else 0,
            "most_details": lambda p: sum(1 for f in CHOICE_FIELDS if meta[p].get(f)),
            "preferred_folder": lambda p: 1 if meta[p]["folder"] == rules["preferred_folder"] else 0}
    for rule in rules["tie_order"]:
        top = max(keys[rule](p) for p in tied)
        narrowed = [p for p in tied if keys[rule](p) == top]
        if len(narrowed) < len(tied):
            return narrowed[0], rule
        tied = narrowed
    return tied[0], "largest"


def _source(pid: int) -> str:
    return f"photo:{pid}"


def _plan(kind: str, kept: list[int], others: list[int], sidecar: dict | None = None) -> dict:
    """Work out what the merge does: fills, differences, folders. Pure; changes nothing."""
    meta, rules = _st["meta"], _st["rules"]
    other_meta = [(_source(p), meta[p]) for p in others]
    if sidecar:
        other_meta = [(f"sidecar:{sidecar['sidecar_id']}", sidecar["meta"])]
    fills: list[dict] = []           # {photo_id, field, value, source}
    diffs: list[dict] = []
    if others or sidecar:
        for k in kept:
            km = meta[k]
            for f in CHOICE_FIELDS:
                if kind == "similar" and f in SIMILAR_OWN and km.get(f):
                    continue
                kv = km.get(f)
                vals = [(s, m.get(f)) for s, m in other_meta if m.get(f) not in (None, kv)]
                if not vals:
                    continue
                if len(kept) > 1:   # each kept photo keeps its own details; only blanks are filled
                    if kv is None:
                        fills.append({"photo_id": k, "field": f, "value": vals[0][1], "source": vals[0][0]})
                    continue
                distinct = {v for _, v in vals}
                if kv is None and len(distinct) == 1:
                    fills.append({"photo_id": k, "field": f, "value": vals[0][1], "source": vals[0][0]})
                    continue
                every = ([(_source(k), kv)] if kv is not None else []) + vals
                if f == "caption" and len({v for _, v in every}) == 2 and \
                        any(a != b and b.startswith(a) for _, a in every for _, b in every):
                    s, v = max(every, key=lambda sv: len(sv[1]))
                    if v != kv:
                        fills.append({"photo_id": k, "field": f, "value": v, "source": s})
                    continue
                if f == "rating" and rules["stars"] == "keep_highest":
                    s, v = max(every, key=lambda sv: int(sv[1]))
                    if v != kv:
                        fills.append({"photo_id": k, "field": f, "value": v, "source": s})
                    continue
                if f == "caption" and rules["captions"] == "keep_longest":
                    s, v = max(every, key=lambda sv: len(sv[1]))
                    if v != kv:
                        fills.append({"photo_id": k, "field": f, "value": v, "source": s})
                    continue
                seen, options = set(), []
                for s, v in every:
                    if v not in seen:
                        seen.add(v)
                        options.append({"source": s, "value": v})
                diffs.append({"field": f, "label": LABELS[f], "options": options, "chosen": None})
            if not sidecar:
                for f in ("tags", "albums"):
                    extra = sorted({t for _, m in other_meta for t in m[f]} - set(km[f]))
                    if extra:
                        fills.append({"photo_id": k, "field": f, "value": sorted(set(km[f]) | set(extra)),
                                      "source": other_meta[0][0]})
                if not km["favourite"] and any(m["favourite"] for _, m in other_meta):
                    fills.append({"photo_id": k, "field": "favourite", "value": True, "source": other_meta[0][0]})
    folders = [] if kind != "duplicate" or len(kept) != 1 else \
        sorted({meta[p]["folder"] for p in others} - {meta[kept[0]]["folder"]})
    return {"fills": fills, "diffs": diffs, "folders": folders}


def _target(kind: str, target_id: int) -> tuple[dict | None, list[int], dict | None]:
    """(group, members, sidecar) for a merge target, or the right error."""
    if kind not in ("duplicate_group", "similar_group", "sidecar_conflict"):
        raise invalid("kind", "unknown merge kind")
    if kind == "sidecar_conflict":
        sc = _st["sidecars"].get(target_id)
        if sc is None or target_id not in fakes.library().photos:
            raise not_found("sidecar conflict", target_id)
        if not sc["open"]:
            raise ServiceError(ErrorCode.CONFLICT, "the sidecar conflict is already settled")
        return None, [target_id], sc
    g = _st["groups"].get(target_id)
    if g is None or g["kind"] != ("duplicate" if kind == "duplicate_group" else "similar"):
        raise not_found(kind.replace("_", " "), target_id)
    if kind == "similar_group" and not features.is_on(runtime.db(), "similar_photos"):
        raise feature_off("similar_photos")
    if kind == "similar_group":   # CC-046: its photos still in the library; settled, it opens again on them
        left = [p for p in g["members"] if p in fakes.library().photos]
        if len(left) < 2:
            raise ServiceError(ErrorCode.CONFLICT, "fewer than two photos of this stack are left",
                               {"status": g["status"], "left": len(left)})
        return g, left, None
    if g["status"] != "open":
        raise ServiceError(ErrorCode.CONFLICT, "the group is already settled", {"status": g["status"]})
    if any(p not in fakes.library().photos for p in g["members"]):
        raise ServiceError(ErrorCode.CONFLICT, "the group has changed since it was shown")
    return g, list(g["members"]), None


def _view(kind: str, target_id: int, kept: list[int] | None, choices: dict[str, str] | None) -> MergeView:
    g, members, sc = _target(kind, target_id)
    if kept is not None:
        if not isinstance(kept, list) or not kept:
            raise invalid("kept_photo_ids", "keep at least one photo")
        if any(p not in members for p in kept):
            raise invalid("kept_photo_ids", "a kept photo is not in the group")
        kept = list(dict.fromkeys(kept))
    if sc is not None:
        kept = members
    meta, lib = _st["meta"], fakes.library()
    others = [p for p in members if p not in kept] if kept and sc is None else []
    gkind = "similar" if kind == "similar_group" else "duplicate" if kind == "duplicate_group" else "sidecar"
    plan = _plan(gkind, kept, others, sc) if kept else {"fills": [], "diffs": [], "folders": []}
    chosen = dict(choices or {})
    for f, s in chosen.items():
        d = next((d for d in plan["diffs"] if d["field"] == f), None)
        if d is None or s not in [o["source"] for o in d["options"]]:
            raise invalid("choices", f"{f}: not a difference, or not one of its values")
        d["chosen"] = s
    columns = [{"source": _source(p), "letter": chr(65 + i), "photo": fakes.summary(lib.photos[p]),
                "width": meta[p]["width"], "height": meta[p]["height"], "file_bytes": meta[p]["bytes"],
                "sharpness": meta[p]["sharpness"], "original_folder": meta[p]["folder"]} for i, p in enumerate(members)]
    col_meta = [meta[p] for p in members]
    if sc is not None:
        columns.append({"source": f"sidecar:{sc['sidecar_id']}", "letter": "B", "photo": None, "width": None,
                        "height": None, "file_bytes": None, "sharpness": None, "original_folder": None})
        col_meta.append({**{f: None for f, _ in ROWS}, **sc["meta"], "width": None, "height": None,
                         "favourite": False, "tags": [], "albums": []})
    rows = []
    for f, label in ROWS:
        vals = [{"source": c["source"], "value": _show(m, f) if not (f == "size" and m["width"] is None) else None}
                for c, m in zip(columns, col_meta)]
        rows.append({"field": f, "label": label, "values": vals, "differs": len({v["value"] for v in vals}) > 1})
    filled = [{"field": x["field"], "label": LABELS[x["field"]], "source": x["source"],
               "value": ", ".join(x["value"]) if isinstance(x["value"], list) else
               ("Favourite" if x["value"] is True else x["value"])} for x in plan["fills"]]
    filled = list({(f["field"], f["value"]): f for f in reversed(filled)}.values())[::-1]   # one line a detail (CC-053)
    blank = [LABELS[f] for f in CHOICE_FIELDS if all(m.get(f) is None for m in col_meta)] if kept else []
    other_fields = []
    if kept:
        k = kept[0]
        for f in ("copyright", "lens"):
            fill = any(x["field"] == f for x in plan["fills"])
            outcome = "filled_in" if fill else "blank_everywhere" if all(m.get(f) is None for m in col_meta) \
                else "staying"
            other_fields.append({"field": f, "value": meta[k].get(f), "outcome": outcome})
        other_fields += [{"field": "orientation", "value": "Normal", "outcome": "not_copied"},
                         {"field": "maker_notes", "value": None, "outcome": "kept_on_record"}]
    counts = {o: sum(1 for x in other_fields if x["outcome"] == o) for o in
              ("filled_in", "staying", "blank_everywhere", "not_copied", "kept_on_record")}
    poorer = None
    if kept and len(kept) == 1 and others:
        k = kept[0]
        bigger = [p for p in others if _pixels(p) > _pixels(k)]
        sharper = [p for p in others if meta[p]["sharpness"] > meta[k]["sharpness"]]
        if bigger:
            poorer = {"kept_photo_id": k, "better_photo_id": bigger[0], "reason": "smaller"}
        elif sharper and gkind == "similar":
            poorer = {"kept_photo_id": k, "better_photo_id": sharper[0], "reason": "less_sharp"}
    if sc is not None:
        suggestion = None
    elif gkind == "similar":
        suggestion = _source(max(members, key=lambda p: meta[p]["sharpness"]))
    else:
        suggestion = _source(_suggest_keep(members)[0])
    needed = sum(1 for d in plan["diffs"] if d["chosen"] is None)
    return {"kind": kind, "target_id": target_id, "columns": columns, "suggestion": suggestion,  # type: ignore[typeddict-item]
            "kept_photo_ids": kept or [], "to_vault": others, "rows": rows, "filled_in": filled,
            "still_blank": blank, "differences": plan["diffs"],
            "came_from": {"kept_folder": meta[kept[0]]["folder"] if kept else None, "added_folders": plan["folders"]},
            "other_details": {**counts, "fields": other_fields}, "poorer_picture": poorer,
            "choices_needed": needed, "can_finish": bool(kept) and needed == 0, "_plan": plan}


def _public(view: dict) -> MergeView:
    return {k: v for k, v in view.items() if k != "_plan"}  # type: ignore[return-value]


def _group_summary(gid: int) -> DuplicateGroupSummary:
    g = _st["groups"][gid]
    kept, rule = _suggest_keep(g["members"])
    others = [p for p in g["members"] if p != kept]
    plan = _plan("duplicate", [kept], others)
    needs = g["step"] == "loose" or bool(plan["diffs"])
    lib = fakes.library()
    return {"group_id": gid, "list_kind": "needs_operator" if needs else "nothing_to_choose", "step": g["step"],
            "photos": [fakes.summary(lib.photos[p]) for p in g["members"]], "kept_photo_id": kept,
            "keep_rule": rule, "to_vault": others, "blanks_filled": len(plan["fills"]),  # type: ignore[typeddict-item]
            "folders_added": len(plan["folders"]), "differences": [d["label"] for d in plan["diffs"]]}


def _listed(gid: int) -> bool:
    g = _st["groups"][gid]
    return g["kind"] == "duplicate" and g["status"] == "open" and \
        STEPS.index(g["step"]) <= STEPS.index(_st["rules"]["same_picture"]) and \
        all(p in fakes.library().photos for p in g["members"])


def _apply(ctx: RequestContext, record: dict, gid: int | None, kept: list[int], others: list[int], plan: dict,
           chosen: dict[str, str], sidecar: dict | None, keep_all: bool) -> tuple[int, int]:
    meta, lib = _st["meta"], fakes.library()
    now = utc_now()
    for k in kept:
        record["meta"].setdefault(k, copy.deepcopy(meta[k]))
        record["resolutions"].setdefault(k, len(_st["resolutions"].get(k, [])))
    filled = 0
    for x in plan["fills"]:
        meta[x["photo_id"]][x["field"]] = x["value"]
        filled += 1
        _st["resolutions"].setdefault(x["photo_id"], []).append(
            {"field": x["field"], "value": str(x["value"]), "source_kind": "sidecar" if sidecar else "file",
             "source_label": x["source"], "rule": "fill_blank", "decided": now})
    for d in plan["diffs"]:
        val = next(o["value"] for o in d["options"] if o["source"] == chosen[d["field"]])
        meta[kept[0]][d["field"]] = val
        _st["resolutions"].setdefault(kept[0], []).append(
            {"field": d["field"], "value": val, "source_kind": "operator", "source_label": chosen[d["field"]],
             "rule": "operator", "decided": now})
    if plan["folders"]:
        meta[kept[0]]["also_found_in"] = sorted(set(meta[kept[0]]["also_found_in"]) | set(plan["folders"]))
    for p in others:
        photo = lib.photos.pop(p)
        photo.stage = "in_vault"
        lib.vault[p] = photo
        record["vaulted"].append(p)
    if gid is not None:
        g = _st["groups"][gid]
        record["groups"].append((gid, g["status"]))
        g["status"] = "kept_all" if keep_all else "settled"
    if sidecar is not None:
        record["sidecars"].append(kept[0])
        sidecar["open"] = False
    return filled, len(plan["folders"])


def _new_record() -> dict:
    mid = _st["next_merge"]
    _st["next_merge"] += 1
    rec = {"merge_id": mid, "undone": False, "meta": {}, "resolutions": {}, "vaulted": [], "groups": [],
           "sidecars": [], "links": 0}
    _st["merges"][mid] = rec
    return rec


# -- contract ----------------------------------------------------------------
def list_duplicate_groups(ctx: RequestContext, list_kind: DuplicateListKind | None = None,
                          cursor: str | None = None, page_size: int | None = None) -> Page[DuplicateGroupSummary]:
    if list_kind not in (None, "nothing_to_choose", "needs_operator"):
        raise invalid("list_kind", "nothing_to_choose, needs_operator or None")
    rows = [_group_summary(g) for g in sorted(_st["groups"]) if _listed(g)]
    return _page([r for r in rows if list_kind is None or r["list_kind"] == list_kind], cursor, page_size)


def get_merge_view(ctx: RequestContext, kind: MergeKind, target_id: int,
                   kept_photo_ids: list[PhotoId] | None = None) -> MergeView:
    return _public(_view(kind, target_id, kept_photo_ids, None))


def preview_merge(ctx: RequestContext, kind: MergeKind, target_id: int, kept_photo_ids: list[PhotoId],
                  choices: dict[str, str]) -> MergeView:
    if not kept_photo_ids:
        raise invalid("kept_photo_ids", "keep at least one photo")
    return _public(_view(kind, target_id, kept_photo_ids, choices))


def approve_merge(ctx: RequestContext, kind: MergeKind, target_id: int, kept_photo_ids: list[PhotoId],
                  choices: dict[str, str], link_as_edit: bool = False) -> MergeResult:
    if not kept_photo_ids:
        raise invalid("kept_photo_ids", "keep at least one photo")
    with fakes.lock():
        view = _view(kind, target_id, kept_photo_ids, choices)
        kept = view["kept_photo_ids"]
        if link_as_edit and (len(kept) != 2 or kind == "sidecar_conflict"):
            raise invalid("link_as_edit", "linking needs exactly two kept photos")
        if not view["can_finish"]:
            raise ServiceError(ErrorCode.PRECONDITION_FAILED,
                               f"Choose {view['choices_needed']} detail(s) above to finish",
                               {"fields": [d["field"] for d in view["differences"] if d["chosen"] is None]})
        g, members, sc = _target(kind, target_id)
        rec = _new_record()
        filled, folders = _apply(ctx, rec, None if g is None else target_id, kept, view["to_vault"], view["_plan"],
                                 choices, sc, keep_all=g is not None and len(kept) == len(g["members"]))
        if link_as_edit:
            _st["links"].append(tuple(kept))
            rec["links"] = 1
    return {"merge_id": rec["merge_id"], "kept_photo_ids": kept, "sent_to_vault": list(view["to_vault"]),
            "fields_filled": filled, "folders_added": folders}


def list_lost_marks(ctx: RequestContext) -> list[LostMark]:
    return []                       # the sample library was never written by an earlier version


def undo_merge(ctx: RequestContext, merge_id: int) -> BatchResult:
    with fakes.lock():
        rec = _st["merges"].get(merge_id)
        if rec is None:
            raise not_found("merge", merge_id)
        if rec["undone"]:
            raise ServiceError(ErrorCode.CONFLICT, "the merge has already been undone")
        lib = fakes.library()
        if any(p not in lib.vault for p in rec["vaulted"]):
            raise ServiceError(ErrorCode.CONFLICT, "a photo has been purged from the vault")
        for p in rec["vaulted"]:
            photo = lib.vault.pop(p)
            photo.stage = "archived"
            lib.photos[p] = photo
        for p, m in rec["meta"].items():
            _st["meta"][p] = m
        for p, n in rec["resolutions"].items():
            del _st["resolutions"].setdefault(p, [])[n:]
        for gid, status in rec["groups"]:
            _st["groups"][gid]["status"] = status
        for pid in rec["sidecars"]:
            _st["sidecars"][pid]["open"] = True
        if rec.get("sidecar_fields"):
            pid, fields = rec["sidecar_fields"]
            _st["sidecars"][pid]["fields"] = fields
        if rec["links"]:
            _st["links"].pop()
        rec["undone"] = True
        return {"changed": len(set(rec["vaulted"]) | set(rec["meta"])), "failed": []}


def get_sidecar_conflict(ctx: RequestContext, photo_id: PhotoId) -> SidecarConflict:
    view = _view("sidecar_conflict", photo_id, None, None)
    sc = _st["sidecars"][photo_id]
    named = sc.get("fields")
    rows = []
    for d in view["differences"]:
        if named is not None and d["field"] not in named:
            continue
        mine = next((o["value"] for o in d["options"] if o["source"] == _source(photo_id)), None)
        theirs = next((o["value"] for o in d["options"] if o["source"].startswith("sidecar:")), None)
        rows.append({"field": d["field"], "label": d["label"], "photo_value": mine, "notes_value": theirs})
    return {"photo_id": photo_id, "notes_file": sc["file_name"], "fields": rows}  # type: ignore[typeddict-item]


def set_sidecar_choice(ctx: RequestContext, photo_id: PhotoId, keep: dict[str, SidecarKeep]) -> SidecarSettled:
    if not isinstance(keep, dict) or any(v not in ("photo", "notes_file") for v in keep.values()):
        raise invalid("keep", "field -> 'photo' or 'notes_file'")
    with fakes.lock():
        open_rows = {r["field"]: r for r in get_sidecar_conflict(ctx, photo_id)["fields"]}
        unknown = [f for f in keep if f not in open_rows]
        if unknown:
            raise invalid("keep", f"{', '.join(unknown)}: not a detail that disagrees")
        if not keep and open_rows:
            raise invalid("keep", "choose the photo's or the notes file's value for at least one detail")
        sc = _st["sidecars"][photo_id]
        rec = _new_record()
        rec["meta"][photo_id] = copy.deepcopy(_st["meta"][photo_id])
        rec["resolutions"][photo_id] = len(_st["resolutions"].get(photo_id, []))
        rec["sidecar_fields"] = (photo_id, sc.get("fields"))
        now = utc_now()
        for f, which in keep.items():
            value = sc["meta"].get(f) if which == "notes_file" else _st["meta"][photo_id].get(f)
            if which == "notes_file":
                _st["meta"][photo_id][f] = value
            _st["resolutions"].setdefault(photo_id, []).append(
                {"field": f, "value": value, "source_kind": "operator",
                 "source_label": f"sidecar:{sc['sidecar_id']}" if which == "notes_file" else _source(photo_id),
                 "rule": "operator", "decided": now})
        left = [f for f in open_rows if f not in keep]
        sc["fields"] = left
        if not left:
            sc["open"] = False
            rec["sidecars"].append(photo_id)
    return {"merge_id": rec["merge_id"], "settled": list(keep), "left": left}


def _check_groups(group_ids: list[int]) -> list[int]:
    if not isinstance(group_ids, list) or not group_ids:
        raise invalid("group_ids", "tick at least one group")
    if len(group_ids) > MAX_IDS:
        raise invalid("group_ids", f"at most {MAX_IDS} groups per call")
    return list(dict.fromkeys(group_ids))


def _settleable(gid: int) -> tuple[DuplicateGroupSummary | None, Failure | None]:
    g = _st["groups"].get(gid)
    if g is None:
        return None, Failure(id=gid, code=str(ErrorCode.NOT_FOUND), reason="group not found")
    if g["kind"] == "similar":
        return None, Failure(id=gid, code=str(ErrorCode.INVALID_INPUT),
                             reason="similar photos are only settled one group at a time")
    if g["status"] != "open" or not _listed(gid):
        return None, Failure(id=gid, code=str(ErrorCode.CONFLICT), reason="the group is settled or no longer listed")
    s = _group_summary(gid)
    if s["list_kind"] != "nothing_to_choose":
        return None, Failure(id=gid, code=str(ErrorCode.CONFLICT), reason="the group needs you to choose")
    return s, None


def preview_settle_duplicates(ctx: RequestContext, group_ids: list[int]) -> SettlePreview:
    groups, failed = [], []
    for gid in _check_groups(group_ids):
        s, f = _settleable(gid)
        groups.append(s) if s else failed.append(f)
    return {"groups": groups, "photos_kept": len(groups), "blanks_filled": sum(g["blanks_filled"] for g in groups),
            "folders_added": sum(g["folders_added"] for g in groups),
            "copies_deleted": sum(len(g["to_vault"]) for g in groups), "failed": failed}


def _settle_handler(handle) -> dict:  # type: ignore[no-untyped-def]
    totals = {"photos_kept": 0, "blanks_filled": 0, "folders_added": 0, "copies_deleted": 0}
    failed, changed = [], 0
    with fakes.lock():
        rec = _new_record()
        for gid in handle.params["group_ids"]:
            s, f = _settleable(gid)
            if f:
                failed.append(f)
                continue
            plan = _plan("duplicate", [s["kept_photo_id"]], s["to_vault"])
            filled, folders = _apply(handle.ctx, rec, gid, [s["kept_photo_id"]], s["to_vault"], plan, {}, None, False)
            changed += 1
            totals["photos_kept"] += 1
            totals["blanks_filled"] += filled
            totals["folders_added"] += folders
            totals["copies_deleted"] += len(s["to_vault"])
    handle.progress(len(handle.params["group_ids"]), len(handle.params["group_ids"]))
    return {"changed": changed, "failed": failed, "merge_id": rec["merge_id"], **totals}


def start_settle_duplicates(ctx: RequestContext, group_ids: list[int]) -> JobId:
    ids = _check_groups(group_ids)
    runtime.jobs().register("settle_duplicates", _settle_handler)
    return runtime.jobs().submit(ctx, "settle_duplicates", {"group_ids": ids})


def get_duplicate_rules(ctx: RequestContext) -> DuplicateRules:
    return copy.deepcopy(_st["rules"])


def _saved() -> DuplicateRulesSaved:
    rows = [_group_summary(g) for g in sorted(_st["groups"]) if _listed(g)]
    return {"rules": copy.deepcopy(_st["rules"]),
            "nothing_to_choose": sum(1 for r in rows if r["list_kind"] == "nothing_to_choose"),
            "needs_operator": sum(1 for r in rows if r["list_kind"] == "needs_operator")}


def set_duplicate_rules(ctx: RequestContext, rules: DuplicateRules) -> DuplicateRulesSaved:
    if not isinstance(rules, dict) or set(rules) != set(STANDARD_RULES):
        raise invalid("rules", "every rule must be given, and no others")
    if rules["same_picture"] not in STEPS:
        raise invalid("rules.same_picture", "exact, normal or loose")
    if sorted(rules["tie_order"]) != sorted(TIE_RULES):
        raise invalid("rules.tie_order", "list the four tie rules once each")
    if rules["stars"] not in ("ask", "keep_highest"):
        raise invalid("rules.stars", "ask or keep_highest")
    if rules["captions"] not in ("ask", "keep_longest"):
        raise invalid("rules.captions", "ask or keep_longest")
    if rules["similar_seconds"] not in (2, 10, 60, 120, 600):
        raise invalid("rules.similar_seconds", "2, 10 or 60 seconds, or 2 or 10 minutes")
    folders = {m["folder"] for m in _st["meta"].values()} | {p.folder for p in fakes.library().photos.values()}
    if rules["preferred_folder"] is not None and rules["preferred_folder"] not in folders:
        raise invalid("rules.preferred_folder", "choose one of the original folders")
    _st["rules"] = copy.deepcopy(rules)
    return _saved()


def restore_standard_duplicate_rules(ctx: RequestContext) -> DuplicateRulesSaved:
    _st["rules"] = copy.deepcopy(STANDARD_RULES)
    return _saved()


def list_metadata_resolutions(ctx: RequestContext, photo_id: PhotoId, cursor: str | None = None,
                              page_size: int | None = None) -> Page[MetadataResolution]:
    lib = fakes.library()
    if photo_id not in lib.photos and photo_id not in lib.vault:
        raise not_found("photo", photo_id)
    return _page(list(reversed(_st["resolutions"].get(photo_id, []))), cursor, page_size)


def list_copies(ctx: RequestContext, photo_id: PhotoId) -> list[CopyChoice]:
    p = fakes.get_photo(photo_id)
    copies = _st["copies"].get(photo_id)
    if copies is None:
        copies = [{"copy_id": photo_id * 1000, "original_folder": p.folder, "original_filename": p.file_name,
                   "session_id": "2026-11-30_001", "kept": True, "keep_reason": "only_copy",
                   "own_date_score": p.date_score, "width": None, "height": None, "file_bytes": None,
                   "available": True}]
    return sorted(copy.deepcopy(copies), key=lambda c: (not c["kept"], c["copy_id"]))


def set_kept_copy(ctx: RequestContext, photo_id: PhotoId, copy_id: int) -> list[CopyChoice]:
    p = fakes.get_photo(photo_id)
    copies = _st["copies"].get(photo_id, [])
    chosen = next((c for c in copies if c["copy_id"] == copy_id), None)
    if chosen is None:
        raise not_found("copy", copy_id)
    if not chosen["kept"]:
        if not chosen["available"]:
            raise ServiceError(ErrorCode.CONFLICT, "the copy's original file can no longer be read",
                               {"copy_id": copy_id})
        for c in copies:
            if c["kept"]:
                c["kept"], c["keep_reason"] = False, None
        chosen["kept"], chosen["keep_reason"] = True, "operator"
        p.thumbnail_version += 1
    return list_copies(ctx, photo_id)


def list_upgrade_candidates(ctx: RequestContext, cursor: str | None = None,
                            page_size: int | None = None) -> Page[UpgradeCandidate]:
    lib = fakes.library()
    rows = []
    for cid, u in sorted(_st["upgrades"].items()):
        p = lib.photos.get(u["photo_id"])
        if p is None:
            continue
        rows.append({"candidate_id": cid, "photo": fakes.summary(p), "incoming_file_name": u["incoming_file_name"],
                     "incoming_folder": u["incoming_folder"], "session_id": "2026-11-30_001",
                     "current_score": u["current_score"], "incoming_score": u["incoming_score"],
                     "incoming_taken": fakes.summary(p)["taken"], "date_changes": u["date_changes"]})
    return _page(rows, cursor, page_size)


def _upgrade_handler(handle) -> dict:  # type: ignore[no-untyped-def]
    changed, failed = 0, []
    with fakes.lock():
        lib = fakes.library()
        for cid in handle.params["candidate_ids"]:
            u = _st["upgrades"].get(cid)
            p = lib.photos.get(u["photo_id"]) if u else None
            if p is None:
                failed.append(Failure(id=cid, code=str(ErrorCode.NOT_FOUND), reason="candidate not found"))
            elif p.date_score == 100:
                failed.append(Failure(id=cid, code=str(ErrorCode.CONFLICT), reason="you corrected this photo's date"))
            else:
                p.thumbnail_version += 1
                del _st["upgrades"][cid]
                changed += 1
    return {"changed": changed, "failed": failed}


def start_metadata_upgrades(ctx: RequestContext, candidate_ids: list[int]) -> JobId:
    if not isinstance(candidate_ids, list) or not candidate_ids:
        raise invalid("candidate_ids", "choose at least one candidate")
    runtime.jobs().register("metadata_upgrade", _upgrade_handler)
    return runtime.jobs().submit(ctx, "metadata_upgrade", {"candidate_ids": list(dict.fromkeys(candidate_ids))})


# --- Engine-only functions (CC-001): stand-ins do nothing and report nothing left. ---


def run_choose_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]


def run_merge_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    return {"done": 0, "remaining": 0, "failed": []}  # type: ignore[return-value]
