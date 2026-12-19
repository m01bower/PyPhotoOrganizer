"""TypeScript types generated from the contracts, for the screens (Spec 5, C17; Spec 3, Service layer).

What: one TypeScript file with an interface per shape (TypedDict), a type per named
choice list (Literal), and ApiFunctions: each published function's params and result,
keyed '<module>/<function>' like its address.
Why: the screens and the engine must always agree; the types come from the same
type hints the web layer checks inputs with.
Outcome: `python -m api.typescript` rewrites v2/screens/src/api/types.ts; a test fails
when the file is out of date.

Usage: python -m api.typescript [--out PATH] [--check]
"""
from __future__ import annotations

import argparse
import collections.abc
import enum
import importlib
import json
import sys
import types
import typing
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal, NotRequired, Required, TypeVar, Union

import core.contracts.errors as errors
import core.contracts.shapes as shapes

from api.routes import API_PREFIX, IMAGE_PREFIX, VIDEO_PREFIX, FunctionRoute, published_functions, service_modules
from api.security import KEY_HEADER

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "screens" / "src" / "api" / "types.ts"


def _strip(hint: Any) -> Any:
    while typing.get_origin(hint) in (NotRequired, Required):
        hint = typing.get_args(hint)[0]
    return hint


def _pascal(module: str) -> str:
    return "".join(part.title() for part in module.split("_"))


class _Writer:
    def __init__(self, routes: list[FunctionRoute]):
        self.routes = routes
        self.shapes: list[type] = []
        self.enums: list[type[enum.Enum]] = []
        self.aliases = self._literal_aliases()
        for r in routes:
            for hint in [*r.params.values(), r.result]:
                self._collect(hint)
        self.names = self._shape_names()

    @staticmethod
    def _literal_aliases() -> dict[Any, str]:
        """Named choice lists (e.g. ImageSize) from the shared shapes and every service, first name wins."""
        found: dict[Any, str] = {}
        taken: set[str] = set()
        modules = [shapes] + [importlib.import_module(f"core.{m}.service") for m in service_modules()]
        for mod in modules:
            for name, value in vars(mod).items():
                if typing.get_origin(value) is Literal and value not in found and name not in taken:
                    found[value] = name
                    taken.add(name)
        return found

    def _collect(self, hint: Any) -> None:
        hint = _strip(hint)
        origin = typing.get_origin(hint)
        if typing.is_typeddict(origin or hint):
            td = origin or hint
            if td not in self.shapes:
                self.shapes.append(td)
                for h in typing.get_type_hints(td).values():
                    self._collect(h)
        elif isinstance(hint, type) and issubclass(hint, enum.Enum):
            if hint not in self.enums:
                self.enums.append(hint)
        for arg in typing.get_args(hint) if origin is not Literal else ():
            self._collect(arg)

    def _shape_names(self) -> dict[type, str]:
        """A shape's own name, or <Module><Name> when two modules use the same name."""
        count: dict[str, int] = {}
        for td in self.shapes:
            count[td.__name__] = count.get(td.__name__, 0) + 1
        return {td: td.__name__ if count[td.__name__] == 1 else _pascal(td.__module__.split(".")[1]) + td.__name__
                for td in self.shapes}

    def ts(self, hint: Any) -> str:
        hint = _strip(hint)
        origin = typing.get_origin(hint)
        args = typing.get_args(hint)
        if hint is None or hint is type(None):
            return "null"
        if hint is bool:
            return "boolean"
        if hint in (int, float):
            return "number"
        if hint is str:
            return "string"
        if hint is bytes:
            return "Blob"
        if hint is Any or hint is object:
            return "unknown"
        if origin in (collections.abc.Iterator, collections.abc.Iterable):
            return "unknown"                   # a stream the web layer sends as the body (CC-075)
        if isinstance(hint, TypeVar):
            return hint.__name__
        if origin is Literal:
            return self.aliases.get(hint) or " | ".join(json.dumps(a) for a in args)
        if origin in (Union, types.UnionType):
            return " | ".join(dict.fromkeys(self.ts(a) for a in args))
        if hint is list or origin is list:
            inner = self.ts(args[0]) if args else "unknown"
            return f"({inner})[]" if " | " in inner else f"{inner}[]"
        if hint is dict or origin is dict:
            return f"Record<string, {self.ts(args[1]) if args else 'unknown'}>"
        if typing.is_typeddict(origin or hint):
            name = self.names[origin or hint]
            return f"{name}<{', '.join(self.ts(a) for a in args)}>" if args else name
        if isinstance(hint, type) and issubclass(hint, enum.Enum):
            return hint.__name__
        raise TypeError(f"no TypeScript type for {hint!r}")

    def _doc(self, text: str | None, indent: str = "") -> list[str]:
        first = (text or "").strip().split("\n\n")[0].strip()
        if not first:
            return []
        first = " ".join(first.split()).replace("*/", "* /")
        return [f"{indent}/** {first} */"]

    def _shape(self, td: type) -> list[str]:
        params = getattr(td, "__parameters__", ())
        generic = f"<{', '.join(p.__name__ for p in params)}>" if params else ""
        own_doc = td.__dict__.get("__doc__")
        lines = self._doc(own_doc) + [f"export interface {self.names[td]}{generic} {{"]
        for key, hint in typing.get_type_hints(td, include_extras=True).items():
            # With postponed annotations __optional_keys__ misses NotRequired, so read the hint too.
            origin = typing.get_origin(hint)
            optional = origin is NotRequired or (key in td.__optional_keys__ and origin is not Required)  # type: ignore[attr-defined]
            lines.append(f"  {key}{'?' if optional else ''}: {self.ts(hint)};")
        return lines + ["}"]

    def _function(self, r: FunctionRoute) -> list[str]:
        params = "; ".join(f"{name}{'?' if name in r.defaults else ''}: {self.ts(h)}" for name, h in r.params.items())
        return self._doc(r.fn.__doc__, "  ") + [
            f'  "{r.key}": {{ params: {{ {params} }}; result: {self.ts(r.result)} }};']

    def render(self) -> str:
        out = [
            "// Generated from core/*/service.py by `python -m api.typescript`. Do not edit by hand.",
            "/* eslint-disable */",
            "",
            f'export const API_BASE = "{API_PREFIX}";',
            f'export const IMAGE_BASE = "{IMAGE_PREFIX}";',
            f'export const VIDEO_BASE = "{VIDEO_PREFIX}";',
            f'export const KEY_HEADER = "{KEY_HEADER}";',
            "",
            f"export type ErrorCode = {' | '.join(json.dumps(c.value) for c in errors.ErrorCode)};",
            "",
            "/** Every failed call answers with this body. INTERNAL_ERROR is a bug in the engine;",
            " * NOT_BUILT a function whose real code is not written yet. */",
            "export interface ApiError {",
            '  code: ErrorCode | "INTERNAL_ERROR" | "NOT_BUILT";',
            "  message: string;",
            "  details: Record<string, unknown>;",
            "}",
            "",
        ]
        for value, name in sorted(self.aliases.items(), key=lambda kv: kv[1]):
            out.append(f"export type {name} = {' | '.join(json.dumps(a) for a in typing.get_args(value))};")
        out.append("")
        for e in sorted(self.enums, key=lambda e: e.__name__):
            if e is not errors.ErrorCode:
                out.append(f"export type {e.__name__} = {' | '.join(json.dumps(m.value) for m in e)};")
        for td in sorted(self.shapes, key=lambda t: self.names[t]):
            out += self._shape(td) + [""]
        out += ["/** Each published function, keyed like its address: POST API_BASE/<key> with params as the",
                " * JSON body. Functions whose result holds `data: Blob` answer with the image bytes as the body",
                " * and the other values in X-Image-<Name> headers. images/get_thumbnail and images/get_image",
                " * are served only at imagePath(), as GET; images/get_video only at videoPath(), as GET/HEAD",
                " * with range requests. */",
                "export interface ApiFunctions {"]
        for r in self.routes:
            out += self._function(r)
        out += ["}", "", "export type ApiKey = keyof ApiFunctions;",
                "export type ApiParams<K extends ApiKey> = ApiFunctions[K][\"params\"];",
                "export type ApiResult<K extends ApiKey> = ApiFunctions[K][\"result\"];", ""]
        out += self._list("GET_ALLOWED", "Also served as GET with the params as query parameters.",
                          (r.key for r in self.routes if r.allows_get))
        out += self._list("BINARY_RESULTS", "Answer with image bytes, not JSON.",
                          (r.key for r in self.routes if r.binary))
        out += ["/** The cache-for-ever address of a thumbnail or image (sizes phone, small, medium, large,",
                " * screen, full); file_hash and thumbnail_version come from PhotoSummary. */",
                "export function imagePath(photoId: number, fileHash: string, thumbnailVersion: number,"
                " size: ImageSize): string {",
                "  return `${IMAGE_BASE}/${photoId}/${fileHash}/${thumbnailVersion}/${size}`;",
                "}", "",
                "/** Where a video's own file streams from, with range requests (CC-070): the <video> element's src. */",
                "export function videoPath(photoId: number): string {",
                "  return `${VIDEO_BASE}/${photoId}`;",
                "}", "",
                "/** A video converted for playing (CC-075): H.264/AAC MP4, small (at most 720 pixels on its shorter",
                " * side) or full size; it streams as it is made. */",
                "export function videoPlayPath(photoId: number, size: VideoSize): string {",
                "  return `${VIDEO_BASE}/${photoId}/play/${size}`;",
                "}", ""]
        return "\n".join(out)

    @staticmethod
    def _list(name: str, doc: str, keys: Iterable[str]) -> list[str]:
        items = "".join(f'\n  "{k}",' for k in keys)
        return [f"/** {doc} */", f"export const {name}: readonly ApiKey[] = [{items}\n];", ""]


def generate() -> str:
    """The text of types.ts for the current contracts."""
    return _Writer(published_functions()).render()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m api.typescript", description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write types.ts")
    parser.add_argument("--check", action="store_true", help="only check the file is up to date")
    args = parser.parse_args(argv)
    text = generate()
    if args.check:
        same = args.out.exists() and args.out.read_text(encoding="utf-8") == text
        print("types.ts is up to date" if same else f"{args.out} is out of date: run python -m api.typescript")
        return 0 if same else 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
