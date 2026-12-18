"""Tag paths as search words (Spec 3, Imported folder trees; CC-064), shared by the filters module and its stand-in.

What: each tag path and every path above it ("My Homes|NH" and "My Homes") is a search word by its last
level ("NH") and by its whole path, typed with |, / or › between the levels ("My Homes/NH").
Why: a folder tree's tags are paths; "NH" may sit under My Homes and under Paintball, which are different
places, so a suggestion names the whole path and the operator picks the one they mean.
Outcome: entries (phrase, path, chip); merged() gives "NH" as one chip that matches every path ending in
an NH level, for a search that is run without picking a suggestion.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

SEPARATORS = ("|", "/", " › ", " > ", " / ")


def shown(path: str) -> str:
    return " › ".join(path.split("|"))


def entries(paths: Iterable[str], make_rule: Callable[..., Any]) -> list[tuple[str, str, dict[str, Any]]]:
    out: list[tuple[str, str, dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()
    for full in sorted(set(paths), key=str.casefold):
        levels = full.split("|")
        for i in range(len(levels)):
            path = "|".join(levels[:i + 1])
            chip = {"label": f"Tag: {shown(path)}", "rule": make_rule("tag", tag_paths=[path])}
            phrases = {levels[i]} | ({sep.join(levels[:i + 1]) for sep in SEPARATORS} if i else set())
            for phrase in sorted(phrases):
                key = (phrase.casefold(), path)
                if phrase.strip() and key not in seen:
                    seen.add(key)
                    out.append((phrase.casefold(), path, chip))
    return out


def merged(found: list[tuple[str, str, dict[str, Any]]], make_rule: Callable[..., Any]) -> dict[str, dict[str, Any]]:
    """Each phrase once: a bare name that ends several paths matches them all ("Tag: NH")."""
    paths: dict[str, list[str]] = {}
    chips: dict[str, dict[str, Any]] = {}
    for phrase, path, chip in found:
        paths.setdefault(phrase, [])
        if path not in paths[phrase]:
            paths[phrase].append(path)
        chips.setdefault(phrase, chip)
    out = {}
    for phrase, ps in paths.items():
        if len(ps) == 1:
            out[phrase] = chips[phrase]
        else:
            name = ps[0].split("|")[-1]
            out[phrase] = {"label": f"Tag: {name}", "rule": make_rule("tag", tag_paths=sorted(ps))}
    return out
