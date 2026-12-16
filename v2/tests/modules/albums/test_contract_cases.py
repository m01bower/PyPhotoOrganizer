"""The C9 contract tests, run against the real albums module with C8 and the rest served from stand-ins
(their real runs in tests/contracts are skipped while C8 is not built)."""
from tests.contracts.test_albums import *  # noqa: F401,F403
