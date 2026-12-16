"""PyPhotoOrganizer version 2 engine.

Every module is a package under core/ with one public file, service.py.
Nothing else inside a module is imported from outside it (Spec 5, contract
style guide). Shared shapes, errors and the request context live in
core.contracts, owned by the architect.
"""
