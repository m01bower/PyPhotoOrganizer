"""Plain-words search for tablets and phones: words become filter chips, and suggestions as the operator types."""
from __future__ import annotations

import re

from core.contracts.context import RequestContext
from core.contracts.shapes import Page
from core.filters import _query as q
from core.filters import _plainwords, _tagwords
from core.filters._check import check_text, feature_on, make_filter, rule, small_page
from core.filters._holidays import archive_years
from core.filters._photos import count_filter, list_photos
from core.filters._trees import segments
from core.filters.service import FilterRule, FoundPhotos, SearchChip, SearchSuggestion
from core.shared import runtime

KIND_OF_RULE = {"gps_area": "place", "in_album": "album", "tag": "tag", "camera": "camera", "years": "year",
                "date_window": "month", "original_folder": "original_folder", "text": "text"}


def vocabulary() -> list[tuple[str, str, SearchChip]]:
    """(lower-case phrase, kind, chip) for every name search understands, places first, each phrase once per kind."""
    db = runtime.db()
    out: list[tuple[str, str, SearchChip]] = []
    seen: set[tuple[str, str]] = set()

    def add(phrase: str | None, kind: str, label: str, r: FilterRule) -> None:
        if phrase and phrase.strip() and (phrase.casefold(), kind) not in seen:
            seen.add((phrase.casefold(), kind))
            out.append((phrase.casefold(), kind, {"label": label, "rule": r}))

    for level in ("country", "region", "city"):
        for (name,) in db.query(f"SELECT DISTINCT {level} FROM PhotoGPS WHERE status = 'approved' "
                                f"AND {level} IS NOT NULL ORDER BY 1"):
            add(name, "place", f"Place: {name}",
                rule("gps_area", area={"shape": "place", "place_level": level, "place_name": name}))
    for r in db.query("SELECT id, album_name FROM Albums ORDER BY id"):
        add(r["album_name"], "album", f"Album: {r['album_name']}",
            rule("in_album", album_ids=[r["id"]], include_sub_albums=True))
    tag_paths = [] if not feature_on("tags") else [r[0] for r in db.query("SELECT DISTINCT tag_path FROM PhotoTags WHERE removed_timestamp IS NULL")]
    for phrase, _path, chip in _tagwords.entries(tag_paths, rule):   # each path its own word (CC-064)
        out.append((phrase, "tag", chip))   # type: ignore[arg-type]
    for make, camera in db.query(f"SELECT DISTINCT IFNULL(p.camera_make, ''), {q.CAMERA} FROM PhotoFields p "
                                 f"WHERE {q.CAMERA} IS NOT NULL ORDER BY 2, 1"):
        add(camera, "camera", f"Camera: {camera}", rule("camera", cameras=[camera]))
        if make.strip() and not camera.casefold().startswith(make.casefold()):      # "Apple" finds an "iPhone 13"
            add(f"{make} {camera}", "camera", f"Camera: {camera}", rule("camera", cameras=[camera]))
    for (folder,) in db.query("SELECT DISTINCT folder_path FROM PhotoFolders ORDER BY 1"):
        last = segments(folder)[-1]
        add(last, "original_folder", f"Original folder: {last}", rule("original_folder", words=[last]))
    return out


def read_words(text: str) -> list[SearchChip]:
    """What Enter looks for (core.filters._plainwords)."""
    vocab = vocabulary()
    tags = _tagwords.merged([(ph, c["rule"]["tag_paths"][0], c) for ph, kind, c in vocab if kind == "tag"],  # type: ignore[typeddict-item]
                            rule)
    return _plainwords.read(text, [(ph, kind, tags[ph] if kind == "tag" else c) for ph, kind, c in vocab],
                            rule)  # type: ignore[return-value]


def find_photos(ctx: RequestContext, text: str, cursor: str | None, page_size: int | None) -> FoundPhotos:
    chips = read_words(check_text(text))
    f = make_filter(*[c["rule"] for c in chips])
    return {"chips": chips, "filter": f, "photos": list_photos(ctx, f, None, None, None, cursor, page_size)}


def enter_first(rows: list[SearchSuggestion], chips: list[SearchChip]) -> list[SearchSuggestion]:
    """The first suggestion is what Enter opens, so the count shown for it is the count you get (CC-090)."""
    if len(chips) != 1:
        return rows             # several chips ("Italy 2019") are no single suggestion
    chip = chips[0]
    same = [r for r in rows if r["rule"] == chip["rule"]]
    if not same and chip["rule"]["kind"] == "tag":
        return rows             # a name at several places in the tag tree: each place is its own line (CC-064)
    first: SearchSuggestion = same[0] if same else {
        "kind": KIND_OF_RULE[chip["rule"]["kind"]], "label": chip["label"], "count": 0,  # type: ignore[typeddict-item]
        "rule": chip["rule"], "filter_id": None}
    return [first, *[r for r in rows if r is not first]]


def find_search_suggestions(ctx: RequestContext, text: str, cursor: str | None,
                            page_size: int | None) -> Page[SearchSuggestion]:
    t = check_text(text).casefold()
    rows: list[SearchSuggestion] = []
    shown: set[tuple[str, str]] = set()
    for phrase, kind, chip in vocabulary():     # a tag path typed several ways is suggested once (CC-064)
        if t in phrase and (kind, chip["label"]) not in shown:
            shown.add((kind, chip["label"]))
            rows.append({"kind": kind, "label": chip["label"], "count": 0, "rule": chip["rule"],  # type: ignore[typeddict-item]
                         "filter_id": None})
    if re.fullmatch(r"\d{1,4}", t):
        rows += [{"kind": "year", "label": f"Taken in {y}", "count": 0, "rule": rule("years", years=[y]),
                  "filter_id": None} for y in archive_years() if str(y).startswith(t)]
    rows += [{"kind": "saved_filter", "label": r["name"], "count": 0, "rule": None, "filter_id": r["id"]}
             for r in runtime.db().query("SELECT id, name FROM SavedQueries WHERE is_system = 1 AND instr(casefold(name), ?) > 0 "
                                         "ORDER BY id", (t,))]
    rows = enter_first(rows, read_words(check_text(text)))
    page = small_page(rows, cursor, page_size)
    for s in page["items"]:     # counts only for the suggestions shown
        if s["rule"] is not None:
            f = make_filter(s["rule"])
        else:
            from core.filters._saved import get_saved_filter
            f = get_saved_filter(ctx, s["filter_id"])["filter"]  # type: ignore[arg-type]
        s["count"] = count_filter(f)
    return page
