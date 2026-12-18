"""The folder-tree grouping (CC-064), shared by the filters module and its stand-in.

What: headings for the original folders as a tree, below the photos' common top folder; each named by
its own folder name only and followed by its sub-folders, so "Day trips" may head groups at several places.
Why: a source imported with "Make an album from its folders" is one album whose photos show under
their folders, never under a disk path (the operator's decision of 2026-12-18).
Outcome: PhotoGroup rows in display order; level is the depth; the key is the folder as stored (for
a folder with no photos of its own, its path made from a sub-folder's), so list_photos finds its photos.
"""
from __future__ import annotations

from typing import Any


def parts(folder: str) -> list[str]:
    return [p for p in folder.replace("\\", "/").split("/") if p]


def folder_tree_groups(counts: dict[str, int], missing: int, missing_label: str) -> list[dict[str, Any]]:
    """counts: photos directly in each original folder; missing: photos with no original folder."""
    split = {k: parts(k) for k in counts}
    top: list[str] = []
    if split:
        lows = [[x.casefold() for x in v] for v in split.values()]
        for level in zip(*lows):
            if len(set(level)) != 1:
                break
            top.append(level[0])
        if any(len(v) == len(top) for v in lows):      # photos in the top folder itself: it heads them
            top = top[:-1]
    n = len(top)
    nodes: dict[tuple[str, ...], dict[str, Any]] = {}  # by the casefolded folder names below the top
    for key, ps in sorted(split.items()):
        rel = ps[n:]
        for depth in range(1, len(rel) + 1):
            path = tuple(x.casefold() for x in rel[:depth])
            sep = "\\" if "\\" in key and "/" not in key else "/"
            lead = sep if key.startswith(sep) else ""
            node = nodes.setdefault(path, {"label": rel[depth - 1], "key": None, "count": 0,
                                           "made": lead + sep.join(ps[:n + depth])})
            if depth == len(rel):
                node["key"] = node["key"] or key
                node["count"] += counts[key]
    out: list[dict[str, Any]] = []

    def walk(prefix: tuple[str, ...]) -> None:
        kids = sorted((p for p in nodes if len(p) == len(prefix) + 1 and p[:-1] == prefix),
                      key=lambda p: (nodes[p]["label"].casefold(), p))
        for p in kids:
            node = nodes[p]
            out.append({"keys": [node["key"] or node["made"]], "label": node["label"], "level": len(p),
                        "count": node["count"]})
            walk(p)
    walk(())
    if missing:
        out.append({"keys": ["none"], "label": missing_label, "level": 1, "count": missing})
    return out
