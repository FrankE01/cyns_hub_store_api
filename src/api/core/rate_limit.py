import logging
import time
from collections.abc import Callable, Iterable
from typing import Any

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.routing import BaseRoute
from starlette.types import Scope

from api.core.config import settings

logger = logging.getLogger(__name__)

# Security-critical or unauthenticated paths that must never expose rate-limit
# metadata in headers or response bodies.
_SECURITY_CRITICAL_PREFIXES: tuple[str, ...] = (
    f"{settings.api_v1_prefix}/auth/login",
    f"{settings.api_v1_prefix}/auth/token",
    f"{settings.api_v1_prefix}/auth/refresh",
    f"{settings.api_v1_prefix}/auth/setup-initial-admin",
)

_AUTHENTICATED_NON_CRITICAL_PREFIXES: tuple[str, ...] = (
    f"{settings.api_v1_prefix}/admin",
    f"{settings.api_v1_prefix}/auth/me",
)


def get_client_ip(request: Request) -> str:
    """Extracts the real client IP address, honoring reverse-proxy forwarding headers."""
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        # First IP in X-Forwarded-For is the original client
        client_ip = forwarded_for.split(",")[0].strip()
        if client_ip:
            return client_ip

    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()

    return get_remote_address(request)


def should_expose_rate_limit_headers(request: Request) -> bool:
    """Returns True only for authenticated, non-security-critical endpoints.

    Public, unauthenticated, and security-critical endpoints (login, checkout,
    payments, tracking, catalog, analytics) must not expose rate-limit headers
    so brute-force and scraping bots receive no quota feedback.
    """
    path = request.url.path

    if any(path.startswith(prefix) for prefix in _SECURITY_CRITICAL_PREFIXES):
        return False

    if not request.headers.get("authorization"):
        return False

    return any(
        path.startswith(prefix) for prefix in _AUTHENTICATED_NON_CRITICAL_PREFIXES
    )


def _find_route_endpoint(
    routes: Iterable[BaseRoute],
    scope: Scope,
) -> Callable[..., Any] | None:
    """Finds the matching FastAPI endpoint callable.

    FastAPI 0.100+ uses nested ``_IncludedRouter`` trees for sub-routers instead of
    flat ``APIRoute`` lists.  We recurse two levels deep:
      app.routes → [_IncludedRouter (prefix=/api/v1)] → effective_candidates()
                 → [_IncludedRouter (prefix=/api/v1/auth, /orders, ...)] → effective_candidates()
                 → [_EffectiveRouteContext (has path_regex + endpoint)]
    """
    path: str = scope.get("path", "")
    method: str = scope.get("method", "GET")

    def _walk(node: Any) -> Callable[..., Any] | None:
        """Recursively descend until we reach a node with path_regex."""
        if hasattr(node, "path_regex") and hasattr(node, "endpoint"):
            if node.path_regex.match(path) and (
                not node.methods or method in node.methods
            ):
                return node.endpoint
            return None

        if hasattr(node, "effective_candidates"):
            for child in node.effective_candidates():
                result = _walk(child)
                if result is not None:
                    return result

        return None

    for route in routes:
        result = _walk(route)
        if result is not None:
            return result

    return None


limiter = Limiter(
    key_func=get_client_ip,
    default_limits=[settings.rate_limit.default_limit],
    enabled=settings.rate_limit.enabled,
    headers_enabled=False,
)


def _inject_standard_headers(
    request: Request,
    response: Response,
    *,
    is_exceeded: bool = False,
) -> None:
    """Attaches standard RateLimit-* (and Retry-After on 429) headers if permitted."""
    if not settings.rate_limit.enabled or not should_expose_rate_limit_headers(request):
        return

    view_rate_limit = getattr(request.state, "view_rate_limit", None)
    if not view_rate_limit:
        return

    try:
        limit_item, key_args = view_rate_limit
        window_stats = limiter.limiter.get_window_stats(limit_item, *key_args)
        reset_seconds = max(1, int(1 + window_stats[0] - time.time()))
        remaining = 0 if is_exceeded else max(0, int(window_stats[1]))

        response.headers["RateLimit-Limit"] = str(limit_item.amount)
        response.headers["RateLimit-Remaining"] = str(remaining)
        response.headers["RateLimit-Reset"] = str(reset_seconds)
        if is_exceeded:
            response.headers["Retry-After"] = str(reset_seconds)
    except Exception as exc:
        logger.debug(f"Could not compute rate limit headers: {exc}")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Enforces default rate limits across all FastAPI routes (including nested routers)
    and conditionally injects standard RateLimit-* headers on permitted responses.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        if limiter.enabled:
            handler = _find_route_endpoint(request.app.routes, request.scope)
            if handler is not None:
                handler_name = f"{handler.__module__}.{handler.__name__}"
                if (
                    handler_name not in limiter._exempt_routes
                    and handler_name not in limiter._route_limits
                    and not getattr(request.state, "_rate_limiting_complete", False)
                ):
                    try:
                        limiter._check_request_limit(
                            request, handler, in_middleware=True
                        )
                    except RateLimitExceeded as exc:
                        return await rate_limit_exceeded_handler(request, exc)

        response = await call_next(request)
        if response.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            _inject_standard_headers(request, response, is_exceeded=False)
        return response


async def rate_limit_exceeded_handler(
    request: Request,
    exc: RateLimitExceeded,
) -> JSONResponse:
    """Returns a generic 429 JSON response without leaking retry rules in the body."""
    client_ip = get_client_ip(request)
    logger.warning(
        f"Rate limit exceeded for IP={client_ip} on {request.method} {request.url.path}: {exc.detail}"
    )
    response = JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "detail": "Too many requests. Please try again later.",
            "error": "rate_limit_exceeded",
        },
    )
    _inject_standard_headers(request, response, is_exceeded=True)
    return response
