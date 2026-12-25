"""Make countries.json (CC-099) from Natural Earth's admin-0 countries (public domain), 1:50m.

Run by hand when the list should change:
  python -m core.places.make_countries ne_50m_admin_0_countries.geojson
(from https://github.com/nvkelso/natural-earth-vector, geojson/ne_50m_admin_0_countries.geojson).
Each country keeps one bounding box per group of its land parts (parts closer than GAP degrees are one group),
so a country with far-apart parts (the USA: lower 48, Alaska, Hawaii; Spain and the Canary Islands; France and
its overseas regions) downloads only the tiles around its parts, not the whole rectangle between them.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

GAP = 1.0
OUT = Path(__file__).with_name("countries.json")


def _boxes(geometry: dict) -> list[list[float]]:
    polys = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    boxes = []
    for poly in polys:
        xs = [p[0] for p in poly[0]]
        ys = [p[1] for p in poly[0]]
        boxes.append([min(xs), min(ys), max(xs), max(ys)])
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a[0] - GAP <= b[2] and b[0] - GAP <= a[2] and a[1] - GAP <= b[3] and b[1] - GAP <= a[3]:
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    out = [[math.floor(w * 100) / 100, math.floor(s * 100) / 100, math.ceil(e * 100) / 100, math.ceil(n * 100) / 100]
           for w, s, e, n in boxes]
    return sorted(out, key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))


def main(path: str) -> None:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = []
    for f in data["features"]:
        p = f["properties"]
        code = p["ADM0_A3"]
        items.append({"code": code, "name": p.get("NAME_EN") or p["NAME"], "boxes": _boxes(f["geometry"])})
    items.sort(key=lambda c: c["name"])
    OUT.write_text(json.dumps({"source": "Natural Earth 1:50m admin-0 countries (public domain)",
                               "countries": items}, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")
    print(len(items), "countries,", OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main(sys.argv[1])
