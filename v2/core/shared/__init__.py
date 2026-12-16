"""Shared engine parts owned by the architect (Spec 5, A2): the audit write
route, the job runner, storage roots and feature switches.

Engine modules import these; builders never edit them. Request changes in
CONTRACT_CHANGES.md. The web layer (C17) and the screens never import them.
"""
