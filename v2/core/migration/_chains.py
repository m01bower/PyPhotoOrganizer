"""Revision chains: one photo ID per chain of file versions (Spec 2, Copies and assigns photo IDs).

What: follow UniquePhotos.revised_photo from each file version back to the
first version of its chain.
Why: version 2 gives every version of a photo the same photo_id; today a
revision points at the version it replaced.
Outcome: each file hash's chain start, and the chain starts in a stable order
(the order the first versions were added), so a rerun gives the same IDs.

A revised_photo that points at a hash not in the table starts its own chain
(the version it replaced is gone); a loop, which today's app never makes, is
cut at its smallest hash. Both are reported.
"""
from __future__ import annotations

import sqlite3


def load_links(conn: sqlite3.Connection) -> dict[str, tuple[int, str | None]]:
    """file_hash -> (rowid, revised_photo) for every row of today's UniquePhotos."""
    return {r[0]: (int(r[1]), r[2]) for r in conn.execute("SELECT file_hash, rowid, revised_photo FROM UniquePhotos")}


def chain_roots(links: dict[str, tuple[int, str | None]]) -> tuple[dict[str, str], list[str], list[str]]:
    """(root of each hash, roots in rowid order, hashes whose revised_photo is missing or loops)."""
    root: dict[str, str] = {}
    odd: list[str] = []
    for start in links:
        path: list[str] = []
        seen: set[str] = set()
        h = start
        while h not in root:
            parent = links[h][1]
            if parent is None:
                root[h] = h
                break
            if parent not in links:
                odd.append(h)
                root[h] = h
                break
            if h in seen:                      # a loop: cut it at its smallest hash
                cycle = path[path.index(h):]
                cut = min(cycle)
                odd.append(cut)
                root[cut] = cut
                break
            seen.add(h)
            path.append(h)
            h = parent
        for p in reversed(path):
            q = p
            while q not in root:
                q = links[q][1]  # type: ignore[assignment]
            root[p] = root[q]
    starts = sorted(set(root.values()), key=lambda r: links[r][0])
    return root, starts, odd
