"""The FastAPI app: one web address per contract function, images, errors and the guard.

What: build_app() publishes every function from api.routes, the image address, the
one-time launch address, and maps errors to {code, message, details}.
Why: Spec 5, C17 and Errors; Stack decisions SD-13, SD-15, SD-16.
Outcome: a call's JSON body is checked against the function's type hints, the
function runs with a fresh RequestContext, and its result comes back as JSON
(or as image bytes). Long work is never done here: start_ functions return
their job ID at once and the job runner does the work.
"""
from __future__ import annotations

import html
import json
import logging
import secrets
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from core.contracts import HTTP_STATUS, ErrorCode, RequestContext, ServiceError
import core.albumexport.service as albumexport
import core.images.service as images
import core.places.service as places
import core.settings.service as settings
from core.shared.runtime import NotBuilt

from api.routes import (API_PREFIX, CONVERTED_VIDEO_FUNCTIONS, FILE_FUNCTIONS, IMAGE_FUNCTIONS, IMAGE_PATH,
                        IMAGE_PREFIX, MAPS_PATH, VIDEO_FUNCTIONS, VIDEO_PATH, VIDEO_PLAY_PATH, FunctionRoute,
                        published_functions)
from api.security import KEY_COOKIE, KEY_HEADER, LAUNCH_PATH, Guard

log = logging.getLogger("api")

OAUTH_GOOGLE_PATH = "/oauth/google"
"""Where Google sends the browser back after sign-in (CC-004 item 23)."""
INTERNAL_ERROR = "INTERNAL_ERROR"
NOT_BUILT = "NOT_BUILT"
IMAGE_SIZES_FROM_GET_IMAGE = ("screen", "full")
CACHE_FOREVER = "private, max-age=31536000, immutable"
"""The address holds the file hash and thumbnail version, so the bytes there never change (SD-13).
private: a shared cache (Cloudflare in server mode) never keeps someone's photos."""
NO_STORE = "no-store"


SCREEN_CHOICES_PATH = "/screen-choices.js"
"""What this computer's screens kept, for the page to read before it draws (CC-087)."""

_SEED = """(function (kept, run) {
  // Made by the engine (api/app.py, CC-087): the choices this computer's screens keep, put into the
  // browser's storage once for each start of the engine, before the page draws.
  try {
    var s = window.localStorage, mark = "pyphoto.keptFor";
    window.__pyphotoChoices = { kept: kept };
    if (s.getItem(mark) === run) return;
    if (Object.keys(kept).length) {
      for (var i = s.length - 1; i >= 0; i--) if ((s.key(i) || "").indexOf("pyphoto.") === 0) s.removeItem(s.key(i));
      for (var k in kept) s.setItem(k, kept[k]);
    }
    s.setItem(mark, run);
  } catch (e) { /* a browser that keeps nothing */ }
})(%s, %s);
"""


def _seed_script(ctx: RequestContext, run: str) -> str:
    kept = json.dumps(settings.get_screen_choices(ctx)).replace("<", "\\u003c")
    return _SEED % (kept, json.dumps(run))


def _error(status: int, code: str, message: str, details: dict[str, Any] | None = None) -> JSONResponse:
    return JSONResponse({"code": code, "message": message, "details": jsonable_encoder(details or {})},
                        status_code=status, headers={"Cache-Control": NO_STORE})


def _invalid(errors: list[dict[str, Any]]) -> JSONResponse:
    found = [{"field": ".".join(str(part) for part in e["loc"] if part != "body"), "why": e["msg"]} for e in errors]
    first = found[0] if found else {"field": "", "why": "the input is not valid"}
    return _error(400, ErrorCode.INVALID_INPUT, f"{first['field'] or 'body'}: {first['why']}",
                  {"field": first["field"], "errors": found})


def _run(ctx: RequestContext, call: Any) -> Response:
    """Run one service call and turn its outcome, good or bad, into a response."""
    try:
        return call()
    except ServiceError as e:
        return _error(HTTP_STATUS[e.code], e.code, e.message, e.details)
    except NotBuilt as e:
        return _error(501, NOT_BUILT, str(e))
    except Exception:
        log.exception("request %s failed", ctx.request_id)
        return _error(500, INTERNAL_ERROR, "the engine hit a problem; the details are in its log",
                      {"request_id": ctx.request_id})


def _bytes_with_ranges(data: bytes, media_type: str, range_header: str | None, head: bool = False) -> Response:
    """Bytes held in memory, whole or the one range asked for (bytes=a-b, a-, -n), so a player can seek."""
    total = len(data)
    headers = {"Cache-Control": "private, no-cache", "Accept-Ranges": "bytes"}
    spec = (range_header or "").strip()
    if spec.startswith("bytes=") and "," not in spec:
        first, _, last = spec[6:].partition("-")
        try:
            if first == "":
                start, end = max(total - int(last), 0), total - 1
            else:
                start, end = int(first), (int(last) if last else total - 1)
        except ValueError:
            start, end = 0, total - 1
        end = min(end, total - 1)
        if start > end or start >= total:
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{total}"})
        part = data[start:end + 1]
        return Response(b"" if head else part, status_code=206, media_type=media_type,
                        headers={**headers, "Content-Range": f"bytes {start}-{end}/{total}",
                                 "Content-Length": str(len(part))})
    return Response(b"" if head else data, media_type=media_type, headers={**headers, "Content-Length": str(total)})


def _sign_in_page(status: int, title: str, text: str) -> HTMLResponse:
    """The page the browser shows after Google's sign-in comes back."""
    body = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title></head>"
            f"<body><h1>{html.escape(title)}</h1><p>{html.escape(text)}</p></body></html>")
    return HTMLResponse(body, status_code=status, headers={"Cache-Control": NO_STORE})


def _image_response(shape: dict[str, Any], cache: str) -> Response:
    """Image bytes as the body; the shape's other values as X-Image-<name> headers."""
    headers = {"Cache-Control": cache}
    for name, value in shape.items():
        if name not in ("data", "media_type", "etag"):
            headers[f"X-Image-{name.replace('_', '-').title()}"] = str(value)
    if "etag" in shape:
        headers["ETag"] = f'"{shape["etag"]}"'
    return Response(shape["data"], media_type=shape["media_type"], headers=headers)


def image_address(photo_id: int, file_hash: str, thumbnail_version: int, size: str) -> str:
    """The cache-for-ever address of one image (the screens build the same, see types.ts imagePath)."""
    return f"{IMAGE_PREFIX}/{photo_id}/{file_hash}/{thumbnail_version}/{size}"


def _function_endpoint(route: FunctionRoute, source: Literal["screen", "web"]) -> Any:
    async def endpoint(request: Request) -> Response:
        try:
            if request.method == "GET":
                args = route.checker.validate_python(dict(request.query_params))
            else:
                args = route.checker.validate_json(await request.body() or b"{}", strict=True)
        except ValidationError as e:
            return _invalid(e.errors(include_url=False, include_context=False, include_input=False))
        ctx = RequestContext.new(source)

        def call() -> Response:
            result = route.fn(ctx, **args)
            if route.binary:
                return _image_response(result, NO_STORE)
            return JSONResponse(result, headers={"Cache-Control": NO_STORE})

        return await run_in_threadpool(_run, ctx, call)

    endpoint.__name__ = f"{route.module}__{route.name}"
    endpoint.__doc__ = route.fn.__doc__
    return endpoint


def _image_endpoint(source: Literal["screen", "web"]) -> Any:
    async def image(request: Request, photo_id: int, file_hash: str, thumbnail_version: int,
                    size: str) -> Response:
        """A thumbnail (phone, small, medium, large) or image (screen, full) at its cache-for-ever address."""
        ctx = RequestContext.new(source)

        def call() -> Response:
            now = images.get_thumbnail_address(ctx, photo_id)
            if (now["file_hash"], now["thumbnail_version"]) != (file_hash, thumbnail_version):
                # An old address: the photo was edited or turned since. Send the screen to the current one.
                current = image_address(photo_id, now["file_hash"], now["thumbnail_version"], size)
                return RedirectResponse(current, status_code=307, headers={"Cache-Control": NO_STORE})
            if size in IMAGE_SIZES_FROM_GET_IMAGE:
                shape = images.get_image(ctx, photo_id, size)  # type: ignore[arg-type]
            else:
                shape = images.get_thumbnail(ctx, photo_id, size)  # type: ignore[arg-type]
            etag = f'"{shape["etag"]}"'
            if etag in request.headers.get("if-none-match", ""):
                return Response(status_code=304, headers={"ETag": etag, "Cache-Control": CACHE_FOREVER})
            return _image_response(dict(shape), CACHE_FOREVER)

        return await run_in_threadpool(_run, ctx, call)

    return image


def build_app(guard: Guard, *, source: Literal["screen", "web"] = "screen",
              screens_dir: Path | None = None) -> FastAPI:
    """The web app for an engine already started with core.shared.runtime.start_engine.

    source: 'screen' for the desktop app on this computer, 'web' in server mode.
    screens_dir: the built screens (index.html and its files), served at '/'.
    """
    app = FastAPI(title="PyPhotoOrganizer engine", version="3.0", docs_url=f"{API_PREFIX}/docs",
                  openapi_url=f"{API_PREFIX}/openapi.json", redoc_url=None)
    app.state.guard = guard
    app.state.routes = published_functions()

    @app.middleware("http")
    async def check_caller(request: Request, call_next: Any) -> Response:
        why = guard.refusal(host=request.headers.get("host"), origin=request.headers.get("origin"),
                            fetch_site=request.headers.get("sec-fetch-site"),
                            key=request.headers.get(KEY_HEADER) or request.cookies.get(KEY_COOKIE),
                            needs_key=not request.url.path.startswith(f"{LAUNCH_PATH}/"),
                            sign_in_return=request.method == "GET" and request.url.path == OAUTH_GOOGLE_PATH)
        if why:
            return _error(403, ErrorCode.PERMISSION_DENIED, why)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def bad_input(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _invalid(list(exc.errors()))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: ErrorCode.NOT_FOUND, 405: ErrorCode.INVALID_INPUT}.get(exc.status_code, INTERNAL_ERROR)
        return _error(exc.status_code, code, str(exc.detail))

    @app.get(f"{LAUNCH_PATH}/{{token}}", include_in_schema=False)
    async def launch(token: str) -> Response:
        """Hand a plain browser the key once, in a cookie no other site can read (SD-15)."""
        if not guard.use_launch_token(token):
            return _error(403, ErrorCode.PERMISSION_DENIED, "this launch address was already used or is wrong")
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(KEY_COOKIE, guard.key, httponly=True, samesite="strict",
                            secure=guard.secure_cookie, path="/")
        return response

    for route in app.state.routes:
        if (route.module, route.name) in IMAGE_FUNCTIONS | FILE_FUNCTIONS | VIDEO_FUNCTIONS | CONVERTED_VIDEO_FUNCTIONS:
            continue
        methods = ["POST", "GET"] if route.allows_get else ["POST"]
        app.add_api_route(route.path, _function_endpoint(route, source), methods=methods,
                          tags=[route.module], summary=route.name)
    app.add_api_route(IMAGE_PATH, _image_endpoint(source), methods=["GET"], tags=["images"])

    @app.api_route(MAPS_PATH, methods=["GET", "HEAD"], include_in_schema=False)
    async def map_file(relative: str) -> Response:
        """Map files for MapLibre, read with range requests (L3, CC-004: places.get_map_file says which)."""
        ctx = RequestContext.new(source)

        def call() -> Response:
            found = places.get_map_file(ctx, relative)
            return FileResponse(found["path"], headers={"Cache-Control": "private, max-age=3600"})

        return await run_in_threadpool(_run, ctx, call)

    @app.api_route(VIDEO_PATH, methods=["GET", "HEAD"], include_in_schema=False)
    async def video_file(photo_id: int) -> Response:
        """A video's own file for the player, read with range requests so it can seek (CC-070:
        images.get_video says which file). Nothing is converted; the file is opened read only."""
        ctx = RequestContext.new(source)

        def call() -> Response:
            found = images.get_video(ctx, photo_id)
            return FileResponse(found["path"], media_type=found["media_type"],
                                headers={"Cache-Control": "private, no-cache"})

        return await run_in_threadpool(_run, ctx, call)

    @app.api_route(VIDEO_PLAY_PATH, methods=["GET", "HEAD"], include_in_schema=False)
    async def converted_video(request: Request, photo_id: int, size: Literal["small", "full"]) -> Response:
        """A video converted for playing (CC-075: images.get_converted_video): streamed while ffmpeg makes
        it, so playback starts at once; once whole in memory, served with range requests so the player
        can seek. Nothing is written to disk."""
        ctx = RequestContext.new(source)

        def call() -> Response:
            found = images.get_converted_video(ctx, photo_id, size)
            headers = {"Cache-Control": "private, no-cache", "Accept-Ranges": "none"}
            if found["whole"] is not None:
                return _bytes_with_ranges(found["whole"], found["media_type"], request.headers.get("range"),
                                          head=request.method == "HEAD")
            if request.method == "HEAD":
                found["chunks"].close()
                return Response(status_code=200, media_type=found["media_type"], headers=headers)
            return StreamingResponse(found["chunks"], media_type=found["media_type"], headers=headers)

        return await run_in_threadpool(_run, ctx, call)

    @app.get(OAUTH_GOOGLE_PATH, include_in_schema=False)
    async def google_sign_in_return(state: str = "", code: str = "", error: str = "") -> Response:
        """Google's redirect after sign-in: hand state and code to albumexport (CC-004 item 23)."""
        ctx = RequestContext.new(source)

        def call() -> Response:
            if error:
                return _sign_in_page(400, "Google did not sign you in", f"Google said: {error}.")
            try:
                account = albumexport.set_google_sign_in_code(ctx, state, code)
            except ServiceError as e:
                return _sign_in_page(HTTP_STATUS[e.code], "Signing in to Google Photos did not finish", e.message)
            who = account.get("email") or "your Google account"
            return _sign_in_page(200, "Signed in to Google Photos", f"Signed in as {who}. You can close this window.")

        return await run_in_threadpool(_run, ctx, call)

    run = secrets.token_hex(8)

    @app.get(SCREEN_CHOICES_PATH, include_in_schema=False)
    async def screen_choices() -> Response:
        """This computer's kept screen choices as a script the page runs before it draws (CC-087). In server
        mode there are none: each device keeps its own, at an address that stays the same."""
        script = "" if source == "web" else await run_in_threadpool(_seed_script, RequestContext.new(source), run)
        return Response(script, media_type="text/javascript", headers={"Cache-Control": NO_STORE})

    if screens_dir is not None:
        app.mount("/", StaticFiles(directory=screens_dir, html=True), name="screens")
    else:
        @app.get("/", include_in_schema=False)
        async def home() -> dict[str, str]:
            return {"app": "PyPhotoOrganizer engine", "api": API_PREFIX}

    return app
