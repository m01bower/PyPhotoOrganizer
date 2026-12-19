"""Plain-words search for tablets and phones: words become filter chips, and suggestions as the operator types."""
from __future__ import annotations

import re

from core.contracts.context import RequestContext
from core.contracts.shapes import Page
from core.filters import _query as q
from core.filters import _tagwords
from core.filters._check import check_text, make_filter, rule, small_page
from core.filters._holidays import archive_years
from core.filters._photos import count_filter, list_photos
from core.filters._trees import segments
from core.filters.service import FilterRule, FoundPhotos, SearchChip, SearchSuggestion
from core.shared import runtime

YEAR = re.compile(r"(18|19|20|21)\d\d")
LONGEST_PHRASE = 4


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
    tag_paths = [r[0] for r in db.query("SELECT DISTINCT tag_path FROM PhotoTags WHERE removed_timestamp IS NULL")]
    for phrase, _path, chip in _tagwords.entries(tag_paths, rule):   # each path its own word (CC-064)
        out.append((phrase, "tag", chip))   # type: ignore[arg-type]
    for (camera,) in db.query(f"SELECT DISTINCT {q.CAMERA} FROM PhotoFields p WHERE {q.CAMERA} IS NOT NULL ORDER BY 1"):
        add(camera, "camera", f"Camera: {camera}", rule("camera", cameras=[camera]))
    for (folder,) in db.query("SELECT DISTINCT folder_path FROM PhotoFolders ORDER BY 1"):
        last = segments(folder)[-1]
        add(last, "original_folder", f"Original folder: {last}", rule("original_folder", words=[last]))
    return out


def read_words(text: str) -> list[SearchChip]:
    """Longest phrases first; a year is "Taken in"; words that match nothing become one text chip."""
    known: dict[str, SearchChip] = {}
    vocab = vocabulary()
    tags = _tagwords.merged([(ph, c["rule"]["tag_paths"][0], c) for ph, kind, c in vocab if kind == "tag"],  # type: ignore[typeddict-item]
                            rule)
    for phrase, kind, chip in vocab:
        known.setdefault(phrase, tags[phrase] if kind == "tag" else chip)  # type: ignore[assignment]
    words = text.split()
    chips: list[SearchChip] = []
    leftover: list[str] = []
    i = 0
    while i < len(words):
        for n in range(min(LONGEST_PHRASE, len(words) - i), 0, -1):
            chip = known.get(" ".join(words[i:i + n]).casefold())
            if chip:
                if chip not in chips:
                    chips.append(chip)
                i += n
                break
        else:
            if YEAR.fullmatch(words[i]):
                chips.append({"label": f"Taken in {words[i]}", "rule": rule("years", years=[int(words[i])])})
            else:
                leftover.append(words[i])
            i += 1
    if leftover:
        text = " ".join(leftover)
        chips.append({"label": f"Title, caption or tag: {text}", "rule": rule("text", text=text)})
    return chips


def find_photos(ctx: RequestContext, text: str, cursor: str | None, page_size: int | None) -> FoundPhotos:
    chips = read_words(check_text(text))
    f = make_filter(*[c["rule"] for c in chips])
    return {"chips": chips, "filter": f, "photos": list_photos(ctx, f, None, None, None, cursor, page_size)}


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
    page = small_page(rows, cursor, page_size)
    for s in page["items"]:     # counts only for the suggestions shown
        if s["rule"] is not None:
            f = make_filter(s["rule"])
        else:
            from core.filters._saved import get_saved_filter
            f = get_saved_filter(ctx, s["filter_id"])["filter"]  # type: ignore[arg-type]
        s["count"] = count_filter(f)
    return page
