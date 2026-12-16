"""Shared contract parts, owned by the architect (Spec 5, A2).

Builders may import from here but never edit it. To change anything here,
log a request in CONTRACT_CHANGES.md.
"""
from core.contracts.context import RequestContext, Source
from core.contracts.errors import ErrorCode, ServiceError, HTTP_STATUS

__all__ = ["RequestContext", "Source", "ErrorCode", "ServiceError", "HTTP_STATUS"]
