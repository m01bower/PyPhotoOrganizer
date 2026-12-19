"""The table of published functions, built by walking every core/<module>/service.py.

What: one FunctionRoute per contract function, with its input checker (a pydantic
TypeAdapter over a TypedDict made from the signature) and how it is served.
Why: one web address per contract function, with no hand-written list to forget
(Spec 5, C17). run_ functions are engine-only and are never published (CC-001).
Outcome: the app and the TypeScript generator read the same table.
"""
from __future__ import annotations

import importlib
import inspect
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, NotRequired, TypedDict, Union

from pydantic import ConfigDict, TypeAdapter

from core.shared.runtime import MODULES, contract_functions

API_PREFIX = "/api/v1"
IMAGE_PREFIX = "/img"
ENGINE_ONLY_PREFIX = "run_"
GET_VERBS = ("get_", "list_", "find_")
IMAGE_PATH = f"{IMAGE_PREFIX}/{{photo_id}}/{{file_hash}}/{{thumbnail_version}}/{{size}}"
IMAGE_FUNCTIONS = {("images", "get_thumbnail"), ("images", "get_image")}
"""Served as GET /img/<photo_id>/<file_hash>/<thumbnail_version>/<size>, cached for ever (SD-13, SD-16)."""
MAPS_PREFIX = "/maps"
MAPS_PATH = f"{MAPS_PREFIX}/{{relative:path}}"
FILE_FUNCTIONS = {("places", "get_map_file")}
"""Served as GET/HEAD /maps/<relative> with range requests (CC-004), never under /api: they give a file."""
VIDEO_PREFIX = "/video"
VIDEO_PATH = f"{VIDEO_PREFIX}/{{photo_id}}"
VIDEO_FUNCTIONS = {("images", "get_video")}
"""Served as GET/HEAD /video/<photo_id> with range requests, so the player can seek (CC-070); never under /api."""
VIDEO_PLAY_PATH = f"{VIDEO_PREFIX}/{{photo_id}}/play/{{size}}"
CONVERTED_VIDEO_FUNCTIONS = {("images", "get_converted_video")}
"""Served as GET /video/<photo_id>/play/<size>: the video converted for playing, streamed as it is made, or
from memory with range requests once whole (CC-075); never under /api."""

@dataclass(frozen=True)
class FunctionRoute:
    module: str
    name: str
    fn: Callable[..., Any]
    params: dict[str, Any]           # parameter name -> type hint, ctx left out
    defaults: dict[str, Any]         # parameters that may be left out, with their default
    result: Any                      # the return type hint
    checker: TypeAdapter[Any]        # validates the parameters as one JSON object
    allows_get: bool                 # simple get_/list_/find_ call: also served as GET with query parameters
    binary: bool                     # the result carries image bytes: sent as the response body

    @property
    def key(self) -> str:
        return f"{self.module}/{self.name}"

    @property
    def path(self) -> str:
        if (self.module, self.name) in IMAGE_FUNCTIONS:
            return IMAGE_PATH
        if (self.module, self.name) in FILE_FUNCTIONS:
            return MAPS_PATH
        if (self.module, self.name) in VIDEO_FUNCTIONS:
            return VIDEO_PATH
        if (self.module, self.name) in CONVERTED_VIDEO_FUNCTIONS:
            return VIDEO_PLAY_PATH
        return f"{API_PREFIX}/{self.module}/{self.name}"


def service_modules() -> list[str]:
    """Every module with a service.py, by name (core.MODULES, CC-004)."""
    return sorted(MODULES)


def _is_scalar(hint: Any) -> bool:
    if hint in (int, str, float, bool, type(None)):
        return True
    origin = typing.get_origin(hint)
    if origin is Literal:
        return True
    if origin in (Union, types.UnionType):
        return all(_is_scalar(a) for a in typing.get_args(hint))
    return False


def is_binary_shape(hint: Any) -> bool:
    """A TypedDict holding raw image bytes (images.ImageData, edits.PreviewImage, underwater.DepthMap)."""
    return typing.is_typeddict(hint) and typing.get_type_hints(hint).get("data") is bytes


def _build(module: str, name: str, fn: Callable[..., Any]) -> FunctionRoute:
    hints = typing.get_type_hints(inspect.unwrap(fn))
    sig = inspect.signature(fn)
    params: dict[str, Any] = {}
    defaults: dict[str, Any] = {}
    fields: dict[str, Any] = {}
    for p in list(sig.parameters.values())[1:]:          # ctx is made by the web layer
        params[p.name] = hints[p.name]
        if p.default is inspect.Parameter.empty:
            fields[p.name] = hints[p.name]
        else:
            defaults[p.name] = p.default
            fields[p.name] = NotRequired[hints[p.name]]
    shape = TypedDict(f"{module}_{name}_params", fields)  # type: ignore[misc]
    shape.__pydantic_config__ = ConfigDict(extra="forbid")  # type: ignore[attr-defined]
    result = hints["return"]
    return FunctionRoute(
        module=module, name=name, fn=fn, params=params, defaults=defaults, result=result,
        checker=TypeAdapter(shape),
        allows_get=name.startswith(GET_VERBS) and (module, name) not in IMAGE_FUNCTIONS | FILE_FUNCTIONS | VIDEO_FUNCTIONS | CONVERTED_VIDEO_FUNCTIONS and all(_is_scalar(h) for h in params.values()),
        binary=is_binary_shape(result))


def published_functions() -> list[FunctionRoute]:
    """Every contract function the web layer publishes: all of them except run_ (CC-001)."""
    out = []
    for module in service_modules():
        svc = importlib.import_module(f"core.{module}.service")
        for name, fn in sorted(contract_functions(svc).items()):
            if not name.startswith(ENGINE_ONLY_PREFIX):
                out.append(_build(module, name, fn))
    return out
