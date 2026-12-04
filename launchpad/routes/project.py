from __future__ import annotations

from pathlib import Path

from aiohttp import web

# Offline copy of the Self-Driving Car project from projects.betabox.com.
# Installed by deployment/portal/install.sh. Nginx serves it at /project/;
# these routes cover direct Launchpad access on port 8088.
PORTAL_DIR = Path("/opt/betabox/portal")


async def project_page(
    _request: web.Request,
) -> web.Response:
    raise web.HTTPFound("/project/")


async def project_index(
    _request: web.Request,
) -> web.StreamResponse:
    index = PORTAL_DIR / "index.html"

    if not index.is_file():
        raise web.HTTPNotFound(
            text="The project portal is not installed on this robot.",
        )

    return web.FileResponse(index)


def setup_project_routes(
    app: web.Application,
) -> None:
    _ = app.router.add_get(
        "/project",
        project_page,
        name="project-page",
    )

    _ = app.router.add_get(
        "/project/",
        project_index,
        name="project-index",
    )

    if PORTAL_DIR.is_dir():
        _ = app.router.add_static(
            "/project/",
            PORTAL_DIR,
            name="project-static",
        )
