"""The merge rules: which fields exist, how a value is read from tags, and how values from
several copies (or a file and its sidecar) settle.

What: pure functions with no database. A photo's details are a dict of field -> raw value
(text, int, bool, list or a place dict); `resolve` settles one field across sources.
Why: the same fixed comparisons serve the import step, the compare view, settling
duplicates and the sidecar check (Spec 3, Metadata merge; Sidecar conflicts at import).
Outcome: one place says what counts as the same value, a gap, or a real difference.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

# Fields shown under every photo, in the fixed order of the compare view.
ROWS = (("taken", "Date taken"), ("place", "Place"), ("rating", "Stars"), ("favourite", "Favourite"),
        ("tags", "Tags"), ("caption", "Caption"), ("albums", "Albums"), ("camera", "Camera"), ("size", "Size"),
        ("folder", "Original folder"))
# Single-valued fields the merge settles (a real difference here is the operator's).
CHOICE_FIELDS = ("taken", "place", "rating", "caption", "title", "camera", "lens", "copyright", "artist")
LIST_FIELDS = ("tags", "albums")
LABELS = dict(ROWS) | {"title": "Title", "lens": "Lens", "copyright": "Copyright", "artist": "Photographer"}
SIMILAR_OWN = ("taken", "camera", "lens")   # similar photos keep their own date, time and camera
GPS_SAME_METRES = 50.0

# Tag names (ExifTool, any group) that feed each field, best first.
_TEXT_TAGS = {
    "caption": ("Description", "ImageDescription", "Caption-Abstract", "description"),
    "title": ("Title", "ObjectName", "XPTitle", "Headline", "XPSubject"),   # CC-073: XMP Title is the master
    "lens": ("LensModel", "Lens", "LensID"),
    "copyright": ("Copyright", "Rights", "CopyrightNotice"),
    "artist": ("Artist", "Creator", "By-line"),
}
_DATE_TAGS = ("DateTimeOriginal", "CreateDate", "DateCreated")
_TAG_TAGS = ("HierarchicalSubject", "Subject", "Keywords", "keywords", "LastKeywordXMP")
_FAVOURITE_TAGS = ("Favorited", "favorited", "Favorite", "Favourite", "star", "Pick")
"""Google Takeout, other apps' XMP, the app's own private section, a Picasa star, a Lightroom or digiKam pick."""
_KNOWN = {t for ts in _TEXT_TAGS.values() for t in ts} | set(_DATE_TAGS) | set(_TAG_TAGS) | set(_FAVOURITE_TAGS) | {
    "Rating", "Make", "Model", "GPSLatitude", "GPSLongitude", "GPSLatitudeRef", "GPSLongitudeRef", "latitude",
    "longitude", "GPSPosition"}
HOUSEKEEPING = {"Software", "CreatorTool", "DocumentID", "InstanceID", "OriginalDocumentID", "MetadataDate",
                "ModifyDate", "XMPToolkit", "RatingPercent", "SourceFile", "title", "photoTakenTime",
                "creationTime", "ExifVersion", "FlashpixVersion", "Version"}
PER_FILE = {"ImageWidth", "ImageHeight", "ExifImageWidth", "ExifImageHeight", "Orientation", "ColorSpace",
            "Compression", "ThumbnailImage", "PreviewImage", "ThumbnailOffset", "ThumbnailLength",
            "BitsPerSample", "ColorComponents", "YCbCrSubSampling", "YCbCrPositioning", "XResolution",
            "YResolution", "ResolutionUnit", "EncodingProcess", "ProfileDescription", "ImageSize", "Megapixels",
            "JFIFVersion", "ComponentsConfiguration", "PixelXDimension", "PixelYDimension"}
_PER_FILE_GROUPS = ("File", "System", "Composite", "ExifTool", "JFIF", "ICC", "ICC_Profile", "ICC-header",
                    "ICC-view", "ICC-meas", "PNG", "QuickTime")
_PRIVATE_GROUPS = ("MakerNotes", "Canon", "Nikon", "Sony", "Apple", "Olympus", "Panasonic", "FujiFilm",
                   "Samsung", "Pentax", "Ricoh", "Leica", "Sigma", "Casio", "Minolta", "Kodak")


def tag_kind(group: str | None, name: str) -> str:
    """'known', 'housekeeping', 'per_file', 'private' or 'other' for one tag."""
    g = group or ""
    if name in _KNOWN:
        return "known"
    if name in HOUSEKEEPING or name.startswith(("History", "DerivedFrom")):
        return "housekeeping"
    if g.startswith(_PRIVATE_GROUPS) or name.startswith("MakerNote"):
        return "private"
    if name in PER_FILE or g.startswith(_PER_FILE_GROUPS) or g.startswith("ICC"):
        return "per_file"
    return "other"


# -- reading details from tags --------------------------------------------------------
def _values(raw: str | None) -> list[str]:
    if raw is None:
        return []
    text = str(raw).strip()
    if text.startswith("["):
        try:
            return [str(v) for v in json.loads(text)]
        except ValueError:
            pass
    return [text] if text else []


def _num(raw: str | None) -> float | None:
    try:
        return float(str(raw).split()[0]) if raw not in (None, "") else None
    except ValueError:
        return None


def details_from_tags(rows: list[tuple[str | None, str, str | None]]) -> dict[str, Any]:
    """The details a file (or sidecar) holds, from its MetadataEvidence rows (group, name, value).

    Includes 'other': {name: value} for tags the app does not know, and the
    names of private (maker note) tags in 'private'."""
    by_name: dict[str, list[tuple[str | None, str | None]]] = {}
    for group, name, value in rows:
        by_name.setdefault(name, []).append((group, value))

    def first(names: tuple[str, ...]) -> str | None:
        for n in names:
            for _, v in by_name.get(n, []):
                if v not in (None, "") and str(v).strip():
                    return str(v).strip()
        return None

    d: dict[str, Any] = {f: first(tags) for f, tags in _TEXT_TAGS.items()}
    d["taken"] = norm_date(first(_DATE_TAGS))
    rating = _num(first(("Rating",)))
    d["rating"] = int(rating) if rating and rating > 0 else None
    make, model = first(("Make",)), first(("Model",))
    d["camera"] = camera_text(make, model)
    paths: list[str] = []
    for n in _TAG_TAGS:
        for group, v in by_name.get(n, []):
            # .picasa.ini keeps a photo's keywords in one line, with commas
            paths += str(v or "").split(",") if group == "Picasa" else _values(v)
    d["tags"] = tidy_tags(paths)
    d["favourite"] = any(str(v).strip().lower() in ("1", "true", "yes") for n in _FAVOURITE_TAGS
                         for _, v in by_name.get(n, []))
    d["place"] = _place(by_name)
    d["albums"] = []
    other: dict[str, str] = {}
    private: list[str] = []
    for group, name, value in rows:
        kind = tag_kind(group, name)
        if kind == "other" and value not in (None, "") and name not in other:
            other[name] = str(value)
        elif kind == "private":
            private.append(name)
    d["other"] = other
    d["private"] = sorted(set(private))
    return d


def _place(by_name: dict[str, list[tuple[str | None, str | None]]]) -> dict[str, Any] | None:
    for lat_n, lon_n in (("GPSLatitude", "GPSLongitude"), ("latitude", "longitude")):
        for group, lat_raw in by_name.get(lat_n, []):
            lon_raw = next((v for g, v in by_name.get(lon_n, []) if g == group), None)
            lat, lon = _num(lat_raw), _num(lon_raw)
            if lat is None or lon is None or (lat == 0 and lon == 0):
                continue
            lat_ref = next((v for g, v in by_name.get("GPSLatitudeRef", []) if g == group), None)
            lon_ref = next((v for g, v in by_name.get("GPSLongitudeRef", []) if g == group), None)
            if str(lat_ref or "").upper().startswith("S") and lat > 0:
                lat = -lat
            if str(lon_ref or "").upper().startswith("W") and lon > 0:
                lon = -lon
            return {"lat": lat, "lon": lon, "digits": min(_digits(lat_raw), _digits(lon_raw))}
    return None


def _digits(raw: Any) -> int:
    text = str(raw).split()[0] if raw is not None else ""
    return len(text.split(".")[1]) if "." in text else 0


# -- normal forms ---------------------------------------------------------------------
def norm_text(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v)).strip().casefold()


def norm_date(v: str | None) -> str | None:
    """'2019:06:14 10:00:00+02:00' -> '2019-06-14T10:00:00' (time zone dropped: it is a form, not a value)."""
    if not v:
        return None
    m = re.match(r"(\d{4})[:\-](\d{2})(?:[:\-](\d{2}))?(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?", str(v).strip())
    if not m or m.group(1) == "0000":
        return None
    y, mo, d, h, mi, s = m.groups()
    out = f"{y}-{mo}"
    if d:
        out += f"-{d}"
        if h:
            out += f"T{h}:{mi}" + (f":{s}" if s else "")
    return out


def camera_text(make: str | None, model: str | None) -> str | None:
    make, model = (make or "").strip(), (model or "").strip()
    if model and make and model.casefold().startswith(make.split()[0].casefold()):
        return model
    return " ".join(p for p in (make, model) if p) or None


def tidy_tags(paths: list[str]) -> list[str]:
    """Keep each tag once; a flat tag that is the leaf of a nested one is the same tag (the nested form wins)."""
    seen: dict[str, str] = {}
    for p in paths:
        p = "|".join(x.strip() for x in str(p).replace(">", "|").split("|") if x.strip())
        if p and p.casefold() not in seen:
            seen[p.casefold()] = p
    leaves = {k.split("|")[-1] for k in seen if "|" in k}
    return sorted(v for k, v in seen.items() if "|" in k or k not in leaves)


def distance_m(a: dict[str, Any], b: dict[str, Any]) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def show(field: str, v: Any) -> str | None:
    """Display text of a raw value; None shows as Blank."""
    if v is None or v == [] or v is False:
        return None
    if field == "favourite":
        return "Favourite"
    if field == "place":
        name = ", ".join(x for x in (v.get("city"), v.get("region"), v.get("country")) if x)
        return name or f"{v['lat']:.5f}, {v['lon']:.5f}"
    if field == "size":
        return f"{v[0]} x {v[1]}"
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    return str(v)


# -- settling one field ---------------------------------------------------------------
@dataclass
class Outcome:
    """What happens to one field of the kept photo.

    kind: 'same' (nothing to do), 'fill' (take value from source by rule), 'diff' (the operator
    chooses among options), 'kept_wins' (a field the app does not know: the kept photo keeps its own)."""
    kind: str
    value: Any = None
    source: str | None = None
    rule: str | None = None
    options: list[tuple[str, Any]] | None = None


def _blank(v: Any) -> bool:
    return v is None or v == [] or v is False or v == ""


def resolve(field: str, kept: tuple[str, Any], others: list[tuple[str, Any]], rules: dict[str, Any] | None = None,
            fill_only: bool = False) -> Outcome:
    """Settle one field of the kept photo against the other sources (copies or sidecars).

    fill_only: the kept photo keeps every value it has; only blanks are filled (keeping several
    photos, or similar photos' own date and camera)."""
    rules = rules or {}
    src, mine = kept
    filled = [(s, v) for s, v in others if not _blank(v)]
    if field in LIST_FIELDS:
        extra = [x for _, v in filled for x in v if x not in (mine or [])]
        if not extra:
            return Outcome("same")
        merged = tidy_tags(list(mine or []) + extra) if field == "tags" else sorted(set(mine or []) | set(extra))
        if sorted(merged) == sorted(mine or []):
            return Outcome("same")
        source = next(s for s, v in filled if any(x in v for x in extra))
        return Outcome("fill", merged, source, "fill_blank" if _blank(mine) else "larger_set")
    if field == "favourite":
        if mine or not filled:
            return Outcome("same")
        return Outcome("fill", True, filled[0][0], "favourite_any_copy")
    if not filled:
        return Outcome("same")
    if fill_only and not _blank(mine):
        return Outcome("same")
    every = ([(src, mine)] if not _blank(mine) else []) + filled
    if field == "place":
        return _resolve_place(src, mine, every, fill_only)
    if field == "rating":
        distinct = {v for _, v in every}
        if len(distinct) == 1:
            return Outcome("same") if not _blank(mine) else Outcome("fill", filled[0][1], filled[0][0], "fill_blank")
        if fill_only:
            return Outcome("fill", filled[0][1], filled[0][0], "fill_blank")
        if rules.get("stars") == "keep_highest":
            s, v = max(every, key=lambda sv: sv[1])
            return Outcome("same") if s == src else Outcome("fill", v, s, "operator")
        return Outcome("diff", options=_options(every, lambda v: v))
    key = str if field == "taken" else norm_text
    groups: dict[str, tuple[str, Any]] = {}
    for s, v in every:
        groups.setdefault(key(v), (s, v))
    if len(groups) == 1:
        if _blank(mine):
            return Outcome("fill", filled[0][1], filled[0][0], "fill_blank")
        return Outcome("same")
    if fill_only:
        return Outcome("fill", filled[0][1], filled[0][0], "fill_blank")
    longest = max(groups, key=len)
    if all(longest.startswith(k) for k in groups):     # a shortened text, or a date with seconds added
        s, v = groups[longest]
        if s == src:
            return Outcome("same")
        rule = "same_value" if field == "taken" else "fill_blank" if _blank(mine) else "longer_text"
        return Outcome("fill", v, s, rule)
    if field == "caption" and rules.get("captions") == "keep_longest":
        s, v = groups[longest]
        return Outcome("same") if s == src else Outcome("fill", v, s, "longer_text")
    if field not in CHOICE_FIELDS:
        return Outcome("kept_wins")
    return Outcome("diff", options=[groups[k] for k in groups])


def _resolve_place(src: str, mine: Any, every: list[tuple[str, Any]], fill_only: bool) -> Outcome:
    if fill_only:
        return Outcome("fill", every[0][1], every[0][0], "fill_blank")
    clusters: list[list[tuple[str, Any]]] = []
    for s, v in every:
        for c in clusters:
            if distance_m(c[0][1], v) <= GPS_SAME_METRES:
                c.append((s, v))
                break
        else:
            clusters.append([(s, v)])
    if len(clusters) > 1:
        return Outcome("diff", options=[c[0] for c in clusters])
    s, v = max(clusters[0], key=lambda sv: (sv[1].get("digits", 0), sv[0] == src))
    if s == src:
        return Outcome("same")
    return Outcome("fill", v, s, "fill_blank" if _blank(mine) else "more_precise_gps")


def _options(every: list[tuple[str, Any]], key: Any) -> list[tuple[str, Any]]:
    seen: dict[Any, tuple[str, Any]] = {}
    for s, v in every:
        seen.setdefault(key(v), (s, v))
    return list(seen.values())
