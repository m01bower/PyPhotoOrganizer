"""State for the delete vault scenes (CC-026): vaults set up before CC-026, made on the fresh library.

What: by_hand is the operator's case: a delete vault added by hand in Settings with a folder that
already held their own files ("My stuff": a PDF and a recipes folder), then three photos deleted,
so the vault's year folders sit straight among them. unplugged is a delete vault whose folder is
gone (a USB stick not plugged in). Each starts the engine with every module real on the scene's
copy of the library, makes the state through the real services, and stops it.
Why: the fresh library has no delete vault at all; these are the two states a Delete can meet
besides that. Everything is made up and deterministic.
"""
from __future__ import annotations

from pathlib import Path

from core.contracts.context import RequestContext
from core.db.connection import open_database
from core.shared import fakes, runtime


def _engine(db_path: Path):  # type: ignore[no-untyped-def]
    fakes.reset()
    db = open_database(db_path)
    runtime.start_engine(db, standins=set())
    return db


def _hand_made_vault(ctx: RequestContext, folder: Path) -> int:
    """A delete vault root located at folder, as Settings' Add a disk made it before CC-026."""
    from core.storage import service as storage
    rid = storage.create_storage_root(ctx, {"kind": "delete_vault", "name": "Delete vault"})["root_id"]
    storage.set_root_location(ctx, rid, str(folder))
    return rid


def by_hand(db_path: Path, folder: Path) -> None:
    from core.vault import service as vault
    db = _engine(db_path)
    try:
        ctx = RequestContext.new("scene")
        stuff = folder / "My stuff"
        (stuff / "Recipes").mkdir(parents=True, exist_ok=True)
        (stuff / "Taxes 2024.pdf").write_bytes(b"%PDF-1.4 made up")
        (stuff / "Recipes" / "Bread.txt").write_text("flour, water, salt\n")
        _hand_made_vault(ctx, stuff)
        ids = [r[0] for r in db.query("SELECT photo_id FROM UniquePhotos WHERE root_id IS NOT NULL "
                                      "ORDER BY photo_id DESC LIMIT 3")]
        vault.run_send_to_vault(ctx, ids, "deleted")
    finally:
        runtime.stop_engine()
        db.close()


def unplugged(db_path: Path, folder: Path) -> None:
    db = _engine(db_path)
    try:
        stick = folder / "USB stick"
        stick.mkdir(exist_ok=True)
        _hand_made_vault(RequestContext.new("scene"), stick)
        stick.rmdir()
    finally:
        runtime.stop_engine()
        db.close()
