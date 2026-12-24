"""PyPhotoOrganizer version 2 engine.

Every module is a package under core/ with one public file, service.py.
Nothing else inside a module is imported from outside it (Spec 5, contract
style guide). Shared shapes, errors and the request context live in
core.contracts, owned by the architect.
"""

MODULES: tuple[str, ...] = (
    "albumexport", "albums", "archive", "audit", "backup", "checkout", "copies", "dates", "edits", "filewriter", "filters",
    "images", "imports", "jobs", "merge", "migration", "places", "ratings", "review", "settings", "similar",
    "storage", "underwater", "utilities", "vault", "voice",
)
"""Every module with a service.py, by name (CC-004 item 29). The web layer and the job runner use this
list rather than looking at folders, so a frozen engine need not ship core as loose files.
tests/architecture checks it against the folders: a new module is added here too."""
