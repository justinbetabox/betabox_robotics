from __future__ import annotations

from urllib.parse import urlsplit

import aiohttp_jinja2
from aiohttp import web

from betabox_robotics.launchpad.auth import (
    AUTHENTICATION_SERVICE_KEY,
    SESSION_COOKIE_NAME,
    SESSION_MANAGER_KEY,
    AuthenticationError,
)


def require_same_origin(
    request: web.Request,
) -> None:
    """Reject cross-origin authentication submissions."""

    expected = f"{request.scheme}://{request.host}"

    origin = request.headers.get("Origin")

    if origin is not None:
        if origin == expected:
            return

        raise web.HTTPForbidden(text="Invalid request origin.")

    referer = request.headers.get("Referer")

    if referer:
        try:
            parsed = urlsplit(referer)
        except ValueError:
            parsed = None

        if parsed is not None:
            referer_origin = f"{parsed.scheme}://{parsed.netloc}"

            if referer_origin == expected:
                return

    raise web.HTTPForbidden(text="Unable to verify request origin.")


def session_response(
    request: web.Request,
    session_id: str,
) -> web.StreamResponse:
    """Redirect to Launchpad with a new session cookie."""

    response = web.HTTPSeeOther(location=request.app.router["home-page"].url_for())

    response.set_cookie(
        SESSION_COOKIE_NAME,
        session_id,
        httponly=True,
        samesite="Lax",
        secure=request.secure,
        path="/",
    )

    response.headers["Cache-Control"] = "no-store"

    return response


async def welcome(
    request: web.Request,
) -> web.StreamResponse:
    """Display the Betabox entry page."""

    session_manager = request.app[SESSION_MANAGER_KEY]

    session = session_manager.resolve(request)

    if session.established:
        raise web.HTTPSeeOther(
            location=request.app.router["home-page"].url_for(),
            headers={"Cache-Control": "no-store"},
        )

    response = aiohttp_jinja2.render_template(
        "welcome.html",
        request,
        {
            "login_failed": (request.query.get("login") == "failed"),
        },
    )

    response.headers["Cache-Control"] = "no-store"

    return response


async def login(
    request: web.Request,
) -> web.StreamResponse:
    """Authenticate an existing student account."""

    require_same_origin(request)

    form = await request.post()

    username = str(form.get("username", "")).strip()

    password = str(form.get("password", ""))

    authentication_service = request.app[AUTHENTICATION_SERVICE_KEY]

    session_manager = request.app[SESSION_MANAGER_KEY]

    try:
        await authentication_service.authenticate(
            username,
            password,
        )

        session = session_manager.create(username)

    except (
        AuthenticationError,
        ValueError,
    ):
        raise web.HTTPSeeOther(
            location="/?login=failed",
            headers={"Cache-Control": "no-store"},
        )

    assert session.id is not None

    session_manager.remove_from_request(request)

    return session_response(
        request,
        session.id,
    )


async def continue_as_guest(
    request: web.Request,
) -> web.StreamResponse:
    """Establish an explicit Guest session."""

    require_same_origin(request)

    session_manager = request.app[SESSION_MANAGER_KEY]

    session = session_manager.create_guest()

    assert session.id is not None

    session_manager.remove_from_request(request)

    return session_response(
        request,
        session.id,
    )


async def logout(
    request: web.Request,
) -> web.StreamResponse:
    """End the current session."""

    require_same_origin(request)

    session_manager = request.app[SESSION_MANAGER_KEY]

    session_manager.remove_from_request(request)

    response = web.HTTPSeeOther(location=request.app.router["welcome-page"].url_for())

    response.del_cookie(
        SESSION_COOKIE_NAME,
        path="/",
    )

    response.headers["Cache-Control"] = "no-store"

    return response


def setup_auth_routes(
    app: web.Application,
) -> None:
    """Register Betabox entry and authentication routes."""

    _ = app.router.add_get(
        "/",
        welcome,
        name="welcome-page",
    )

    _ = app.router.add_post(
        "/login",
        login,
        name="login-submit",
    )

    _ = app.router.add_post(
        "/guest",
        continue_as_guest,
        name="guest-submit",
    )

    _ = app.router.add_post(
        "/logout",
        logout,
        name="logout-submit",
    )
