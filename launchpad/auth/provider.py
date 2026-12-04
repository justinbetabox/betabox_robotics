from __future__ import annotations

from collections.abc import Awaitable, Callable

from aiohttp import web

from betabox_robotics.config import PlatformConfig
from betabox_robotics.launchpad.services import (
    LAUNCHPAD_SERVICES_KEY,
)

from .context import LaunchpadContext
from .factory import build_account_context
from .session_manager import (
    SESSION_MANAGER_KEY,
)

RequestHandler = Callable[
    [web.Request],
    Awaitable[web.StreamResponse],
]


def _validate_platform(
    value: object,
) -> PlatformConfig:
    if not isinstance(
        value,
        PlatformConfig,
    ):
        raise TypeError("platform must be a PlatformConfig")

    return value


def _validate_request(
    value: object,
) -> web.Request:
    if not isinstance(
        value,
        web.Request,
    ):
        raise TypeError("request must be a web.Request")

    return value


class LaunchpadContextProvider:
    """Create Launchpad contexts for incoming requests."""

    _platform: PlatformConfig

    def __init__(
        self,
        platform: PlatformConfig,
    ) -> None:
        self._platform = _validate_platform(platform)

    @property
    def platform(
        self,
    ) -> PlatformConfig:
        return self._platform

    def context(
        self,
        request: web.Request,
    ) -> LaunchpadContext:
        """Return the Launchpad context for this request."""

        request_value = _validate_request(request)

        services = request_value.app[LAUNCHPAD_SERVICES_KEY]
        session_manager = request_value.app[SESSION_MANAGER_KEY]

        session = session_manager.resolve(request_value)

        return build_account_context(
            self._platform,
            services,
            session.username,
        )


LAUNCHPAD_CONTEXT_KEY = web.RequestKey(
    "launchpad_context",
    LaunchpadContext,
)

LAUNCHPAD_CONTEXT_PROVIDER_KEY = web.AppKey(
    "launchpad_context_provider",
    LaunchpadContextProvider,
)

PUBLIC_ROUTES: frozenset[str] = frozenset(
    (
        "welcome-page",
        "login-submit",
        "guest-submit",
        "logout-submit",
        "health-api",
        "clock-check-api",
        "static",
    )
)


@web.middleware
async def launchpad_context_middleware(
    request: web.Request,
    handler: RequestHandler,
) -> web.StreamResponse:
    """Require an established session for platform access."""

    route_name = request.match_info.route.name

    if route_name in PUBLIC_ROUTES:
        return await handler(request)

    session_manager = request.app[SESSION_MANAGER_KEY]

    session = session_manager.resolve(request)

    if not session.established:
        if (
            request.path.startswith("/api/")
            or request.path.startswith("/ws/")
            or request.method not in ("GET", "HEAD")
        ):
            return web.json_response(
                {
                    "error": "session_required",
                    "message": ("Please enter Betabox before accessing this resource."),
                },
                status=401,
                headers={"Cache-Control": "no-store"},
            )

        raise web.HTTPSeeOther(
            location=request.app.router["welcome-page"].url_for(),
            headers={"Cache-Control": "no-store"},
        )

    provider = request.app[LAUNCHPAD_CONTEXT_PROVIDER_KEY]

    request[LAUNCHPAD_CONTEXT_KEY] = provider.context(request)

    response = await handler(request)

    if not response.prepared:
        response.headers["Cache-Control"] = "no-store"

    return response
