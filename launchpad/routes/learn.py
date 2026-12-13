from __future__ import annotations

import asyncio
import json
from contextlib import suppress

import aiohttp_jinja2
from aiohttp import web

from betabox_robotics.launchpad.auth import (
    LAUNCHPAD_CONTEXT_KEY,
    SESSION_MANAGER_KEY,
    LaunchpadContext,
    Permission,
)
from betabox_robotics.services.accounts import (
    STUDENT_USERNAMES,
)

EXECUTION_ACCOUNTS = STUDENT_USERNAMES | {"guest"}

MAX_SOURCE_BYTES = 64 * 1024
# Allow the execution service to enforce its own
# deadline and return the final program output.
EXECUTION_REQUEST_TIMEOUT = 110

PYTHON_LESSONS = (
    {
        "number": 1,
        "slug": "your-first-python-code",
        "title": "Your First Python Code",
        "description": "Write your first Python programs.",
        "template": "learn/python/lesson01.html",
    },
    {
        "number": 2,
        "slug": "variables-and-values",
        "title": "Variables and Values",
        "description": "Store and work with information.",
        "template": "learn/python/lesson02.html",
    },
    {
        "number": 3,
        "slug": "comparisons-and-decisions",
        "title": "Comparisons and Decisions",
        "description": "Teach your programs to make decisions.",
        "template": "learn/python/lesson03.html",
    },
    {
        "number": 4,
        "slug": "functions",
        "title": "Functions, Arguments, and Return Values",
        "description": "Create reusable blocks of code.",
        "template": "learn/python/lesson04.html",
    },
    {
        "number": 5,
        "slug": "loops",
        "title": "Loops and Repetition",
        "description": "Repeat instructions automatically.",
        "template": "learn/python/lesson05.html",
    },
    {
        "number": 6,
        "slug": "lists",
        "title": "Lists and Collections",
        "description": "Organize and work with collections of data.",
        "template": "learn/python/lesson06.html",
    },
    {
        "number": 7,
        "slug": "imports",
        "title": "Imports and Libraries",
        "description": "Extend Python with additional tools.",
        "template": "learn/python/lesson07.html",
    },
)

_execution_lock = asyncio.Lock()


async def learn_page(
    request: web.Request,
) -> web.Response:
    from .installed_curriculum import ERRORS, installed_catalog, logger

    cards = []
    catalog_error = False
    can_use_curriculum = request[LAUNCHPAD_CONTEXT_KEY].can(Permission.CODE)
    if can_use_curriculum:
        try:
            catalog = await installed_catalog()
            catalog_error = bool(catalog.issues)
            for issue in catalog.issues:
                logger.warning("Unavailable curriculum %s: %s", issue.curriculum_id, issue.message)
            for release in catalog.releases:
                cards.append({
                    "title": release.title,
                    "description": release.manifest["curriculum"]["description"],
                    "version": release.version,
                    "href": str(request.app.router["installed-curriculum-page"].url_for(
                        curriculum_id=release.curriculum_id, version=release.version)),
                })
        except ERRORS:
            logger.exception("Unable to discover installed curricula")
            catalog_error = True

    return aiohttp_jinja2.render_template(
        "learn.html",
        request,
        {
            "page": {
                "title": "Learn",
                "eyebrow": "Betabox Curriculum",
                "main_class": "page-layout learn-layout",
            },
            "installed_curricula": cards,
            "catalog_error": catalog_error,
            "can_use_curriculum": can_use_curriculum,
        },
    )


async def learn_python_page(
    request: web.Request,
) -> web.Response:
    return aiohttp_jinja2.render_template(
        "learn/course.html",
        request,
        {
            "page": {
                "title": "Python Fundamentals",
                "eyebrow": "Betabox Curriculum",
                "main_class": "page-layout learn-course-layout",
            },
            "course": {
                "title": "Python Fundamentals",
                "unit": "Unit 1",
                "description": ("Learn the building blocks of Python programming."),
            },
            "lessons": PYTHON_LESSONS,
        },
    )


async def learn_python_lesson_page(
    request: web.Request,
) -> web.Response:
    slug = request.match_info["lesson"]

    lesson_index = next(
        (
            index
            for index, lesson in enumerate(PYTHON_LESSONS)
            if lesson["slug"] == slug
        ),
        None,
    )

    if lesson_index is None:
        raise web.HTTPNotFound()

    lesson = PYTHON_LESSONS[lesson_index]

    if lesson["template"] is None:
        raise web.HTTPNotFound()

    previous_lesson = PYTHON_LESSONS[lesson_index - 1] if lesson_index > 0 else None

    next_lesson = (
        PYTHON_LESSONS[lesson_index + 1]
        if lesson_index < len(PYTHON_LESSONS) - 1
        else None
    )

    return aiohttp_jinja2.render_template(
        lesson["template"],
        request,
        {
            "page": {
                "title": lesson["title"],
                "eyebrow": "Python Fundamentals",
                "main_class": "page-layout learn-lesson-layout",
            },
            "lesson": lesson,
            "lessons": PYTHON_LESSONS,
            "previous_lesson": previous_lesson,
            "next_lesson": next_lesson,
        },
    )


async def learn_car_page(
    request: web.Request,
) -> web.Response:
    return aiohttp_jinja2.render_template(
        "learn_car.html",
        request,
        {
            "page": {
                "title": "Using Your Car",
                "eyebrow": "Betabox Curriculum",
                "main_class": "page-layout learn-layout",
            },
        },
    )


def setup_learn_routes(
    app: web.Application,
) -> None:
    _ = app.router.add_get(
        "/learn",
        learn_page,
        name="learn-page",
    )

    _ = app.router.add_get(
        "/learn/python",
        learn_python_page,
        name="learn-python-page",
    )

    _ = app.router.add_get(
        "/learn/python/{lesson}",
        learn_python_lesson_page,
        name="learn-python-lesson-page",
    )

    _ = app.router.add_get(
        "/learn/car",
        learn_car_page,
        name="learn-car-page",
    )

    _ = app.router.add_post(
        "/api/learn/run",
        run_python,
        name="learn-run",
    )


async def execute_source(
    username: str,
    source: bytes,
) -> dict:

    if username not in EXECUTION_ACCOUNTS:
        raise ValueError("Unsupported execution account")

    socket_path = f"/run/betabox-execution-{username}.sock"

    writer = None

    try:
        async with asyncio.timeout(EXECUTION_REQUEST_TIMEOUT):
            reader, writer = await asyncio.open_unix_connection(socket_path)

            writer.write(source)

            await writer.drain()

            writer.write_eof()

            response = await reader.read()

            return json.loads(response)

    finally:
        if writer is not None:
            writer.close()

            with suppress(OSError):
                await writer.wait_closed()


async def run_python(
    request: web.Request,
) -> web.Response:
    context: LaunchpadContext = request[LAUNCHPAD_CONTEXT_KEY]

    session_manager = request.app[SESSION_MANAGER_KEY]

    session = session_manager.resolve(request)

    if not session.established:
        return web.json_response(
            {"message": "Please enter Betabox first."},
            status=401,
        )

    username = context.identity.username

    if username not in EXECUTION_ACCOUNTS:
        return web.json_response(
            {"message": "Execution is not permitted."},
            status=403,
        )

    context.require(Permission.CODE)

    origin = request.headers.get("Origin")

    if origin not in {
        f"http://{request.host}",
        f"https://{request.host}",
    }:
        return web.json_response(
            {"message": "Invalid request origin."},
            status=403,
        )

    if request.content_type != "application/json":
        return web.json_response(
            {"message": "Expected JSON request."},
            status=415,
        )

    try:
        payload = await request.json()
    except (ValueError, UnicodeError):
        return web.json_response(
            {"message": "Invalid JSON request."},
            status=400,
        )

    if not isinstance(payload, dict):
        return web.json_response(
            {"message": "Invalid request."},
            status=400,
        )

    source = payload.get("source")

    if not isinstance(source, str):
        return web.json_response(
            {"message": "Python source must be text."},
            status=400,
        )

    try:
        source_bytes = source.encode("utf-8")
    except UnicodeError:
        return web.json_response(
            {"message": "Invalid source encoding."},
            status=400,
        )

    if len(source_bytes) > MAX_SOURCE_BYTES:
        return web.json_response(
            {"message": "Python source is too large."},
            status=400,
        )

    if _execution_lock.locked():
        return web.json_response(
            {"message": "Another program is running."},
            status=409,
        )

    async with _execution_lock:
        try:
            result = await execute_source(
                username,
                source_bytes,
            )

        except TimeoutError:
            return web.json_response(
                {"message": "Execution service timed out."},
                status=504,
            )

        except (OSError, ValueError):
            return web.json_response(
                {"message": "Python execution service unavailable."},
                status=503,
            )

    return web.json_response(result)
