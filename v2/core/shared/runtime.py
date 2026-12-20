"""The engine's running parts, and how stand-ins replace unfinished modules.

What: one Engine per process holds the database and the job runner. Service
functions reach them through engine(). The @contract decorator marks every
public service function; while a module is listed as a stand-in, calls go to
the same-named function in that module's standin.py.
Why: builders work in parallel against modules that do not exist yet
(Spec 5, Launch the builders), and callers (other modules, the web layer)
always import core.<module>.service, never a stand-in.
Outcome: switching a module from its stand-in to the real code is one line of
configuration, and the contract tests run the same checks against both.
"""
from __future__ import annotations

import functools
import importlib
import inspect
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from core import MODULES
from core.db.connection import Database
from core.shared.jobs import JobRunner

F = TypeVar("F", bound=Callable[..., Any])

STANDINS_ENV = "PYPHOTO_STANDINS"
"""Comma-separated module names to serve from their stand-ins, or 'all'."""


@dataclass
class Engine:
    db: Database
    jobs: JobRunner
    standins: set[str] = field(default_factory=set)
    scheduler: Any = None          # the in-engine scheduler, when start_scheduler() started one
    address: str | None = None     # the engine's own web address ("http://127.0.0.1:<port>"), set by the
                                   # web layer once it listens; None when nothing serves it (CC-005 item 7)


_engine: Engine | None = None
_stopping = False


def start_engine(db: Database, *, standins: set[str] | None = None, job_workers: int = 2,
                 resume: bool = False) -> Engine:
    """Create the process's engine: marks jobs left running as interrupted, registers every module's
    job handlers and, with resume, continues the interrupted jobs that can resume."""
    global _engine, _stopping
    _stopping = False
    if standins is None:
        raw = os.environ.get(STANDINS_ENV, "")
        standins = {"all"} if raw.strip() == "all" else {s.strip() for s in raw.split(",") if s.strip()}
    _engine = Engine(db=db, jobs=JobRunner(db, workers=job_workers), standins=standins)
    _engine.jobs.mark_interrupted()
    register_job_handlers(_engine)
    if resume:
        _engine.jobs.resume_interrupted()
    return _engine


def open_engine(path: str | os.PathLike[str], *, standins: set[str] | None = None, job_workers: int = 2,
                resume: bool = True) -> Engine:
    """Open an existing database and start the engine on it (for entry points such as C17's
    `python -m api`, which may not import core.db themselves)."""
    from core.db import open_database
    return start_engine(open_database(Path(path)), standins=standins, job_workers=job_workers, resume=resume)


def register_job_handlers(e: Engine) -> list[str]:
    """Call register(runner) in every core/<module>/jobs.py of core.MODULES, so a job interrupted by a
    restart can resume before anyone calls the module again (CC-002). Returns the modules registered."""
    done = []
    for name in MODULES:
        try:
            jobs_module = importlib.import_module(f"core.{name}.jobs")
        except ModuleNotFoundError as exc:
            if exc.name != f"core.{name}.jobs":
                raise
            continue
        jobs_module.register(e.jobs)
        done.append(name)
    return done


def start_scheduler() -> bool:
    """Run L2's scheduler on a thread of this engine (CC-004 item 26); stop_engine stops it.
    False when another scheduler (the system service, another engine) already serves the database."""
    e = engine()
    if e.scheduler is None:
        e.scheduler = importlib.import_module("core.utilities.scheduler").start_in_engine()
    return e.scheduler is not None


def library_ready(job_id: int | None = None) -> None:
    """Every catch-up of this start has ended: the one list of files to write is made now (CC-089)."""
    import sys
    try:                                              # small changes a stopped engine had not written yet
        importlib.import_module("core.filewriter.jobs").catch_up_small_writes(job_id)
    except Exception as exc:                          # noqa: BLE001 - start-up must go on
        print(f"writing waiting changes: {exc}", file=sys.stderr, flush=True)


def start_catch_ups() -> None:
    """Work the engine starts once on an archive that needs it, each as a resumable background job:
    placing the camera GPS of photos already archived (places), the stars and tags earlier photos had in
    their files (merge), and then, when those have ended, a few changes still waiting to be written into files
    (filewriter): no file is written before, so each is written once (CC-089). Called by the web layer after it
    is ready; a module's refusal is printed, never stops the engine."""
    import sys
    importlib.import_module("core.filewriter.jobs").hold_writes()
    try:
        importlib.import_module("core.places.jobs").catch_up_camera_positions()
    except Exception as exc:                          # noqa: BLE001 - start-up must go on
        print(f"placing camera GPS: {exc}", file=sys.stderr, flush=True)
    try:                                              # stars and tags photos imported earlier had in their files
        waits = importlib.import_module("core.merge.jobs").start_catch_up() is not None
    except Exception as exc:                          # noqa: BLE001 - start-up must go on
        print(f"stars and tags of earlier photos: {exc}", file=sys.stderr, flush=True)
        waits = False
    if not waits:
        library_ready()                               # else the catch-up calls it when it ends
    try:                                              # back up whenever the backup folder can be reached (D-45)
        importlib.import_module("core.backup.jobs").start_watcher()
    except Exception as exc:                          # noqa: BLE001 - start-up must go on
        print(f"backup watcher: {exc}", file=sys.stderr, flush=True)


def stopping() -> bool:
    """The engine is being stopped: work that goes on at the next start ends now."""
    return _stopping


def stop_engine() -> None:
    global _engine, _stopping
    _stopping = True
    if _engine is not None:
        if _engine.scheduler is not None:
            _engine.scheduler.stop()
        _engine.jobs.shutdown(wait=True)
        _engine.db.close()
    _engine = None
    from core.shared import exiftool
    exiftool.close_all()


def engine() -> Engine:
    if _engine is None:
        raise RuntimeError("the engine has not been started (core.shared.runtime.start_engine)")
    return _engine


def db() -> Database:
    return engine().db


def jobs() -> JobRunner:
    return engine().jobs


def _module_name(fn: Callable[..., Any]) -> str:
    # core.<module>.service -> <module>
    parts = fn.__module__.split(".")
    if len(parts) != 3 or parts[0] != "core" or parts[2] != "service":
        raise TypeError(f"@contract is only for functions in core.<module>.service, not {fn.__module__}")
    return parts[1]


def uses_standin(module: str) -> bool:
    e = _engine
    return e is not None and ("all" in e.standins or module in e.standins)


def contract(fn: F) -> F:
    """Mark a public service function. Dispatches to the stand-in while the module is a stand-in."""
    module = _module_name(fn)

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if uses_standin(module):
            standin = importlib.import_module(f"core.{module}.standin")
            return getattr(standin, fn.__name__)(*args, **kwargs)
        return fn(*args, **kwargs)

    wrapper.__contract__ = True  # type: ignore[attr-defined]
    return wrapper  # type: ignore[return-value]


def contract_functions(module_obj: Any) -> dict[str, Callable[..., Any]]:
    """Every @contract function in a service module, by name."""
    return {name: f for name, f in inspect.getmembers(module_obj, inspect.isfunction)
            if getattr(f, "__contract__", False)}


class NotBuilt(NotImplementedError):
    """Raised by a contract function whose real code has not been written yet."""

    def __init__(self, fn: str):
        super().__init__(f"{fn} is not built yet; run with its module as a stand-in")
