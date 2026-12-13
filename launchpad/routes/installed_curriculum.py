"""Production curriculum navigation and disk-backed asset delivery."""
from __future__ import annotations

import asyncio
import logging
from pathlib import PurePosixPath

import aiohttp_jinja2
from aiohttp import web
from jsonschema import ValidationError

from betabox_robotics import __version__
from betabox_robotics.curriculum_format.registry import (
    discover_active, read_release, check_installed_root,
)
from betabox_robotics.curriculum_format.storage import (
    CurriculumStorage, validate_identifier, validate_version,
)
from betabox_robotics.launchpad.auth import LAUNCHPAD_CONTEXT_KEY, Permission
from betabox_robotics.launchpad.curriculum.installed import InstalledCurriculum
from betabox_robotics.launchpad.curriculum.formatting import format_text, format_inline
from .curriculum import navigation_card, render_navigation, route_url


logger = logging.getLogger(__name__)
ERRORS = (OSError, ValueError, ValidationError, RecursionError)
PREFIX = "/learn/curricula"


def require_code(request):
    if not request[LAUNCHPAD_CONTEXT_KEY].can(Permission.CODE):
        raise web.HTTPForbidden()


def load_installed(curriculum_id, version):
    storage = CurriculumStorage()
    if not check_installed_root(storage):
        raise FileNotFoundError("No installed curriculum store")
    return InstalledCurriculum(read_release(storage, curriculum_id, version,
                                            sdk_version=__version__))


async def installed_catalog():
    """Get active metadata without reading lesson or asset payloads."""
    return await asyncio.to_thread(discover_active, sdk_version=__version__)


async def get_installed(request):
    require_code(request)
    curriculum_id = request.match_info["curriculum_id"]
    version = request.match_info["version"]
    try:
        validate_identifier(curriculum_id)
        validate_version(version)
    except ValueError:
        raise web.HTTPNotFound() from None
    try:
        return await asyncio.to_thread(load_installed, curriculum_id, version)
    except FileNotFoundError:
        raise web.HTTPNotFound() from None
    except ERRORS as exc:
        logger.exception("Unable to load installed curriculum release")
        raise web.HTTPServiceUnavailable(text="Curriculum release unavailable.") from exc


def release_url(request, curriculum, name, **parameters):
    return route_url(request, name, curriculum_id=curriculum.id,
                     version=curriculum.version, **parameters)


async def installed_navigation(request):
    curriculum = await get_installed(request)
    course_slug = request.match_info.get("course")
    unit_slug = request.match_info.get("unit")
    if course_slug is None:
        title, description = curriculum.title, curriculum.description
        items, label, section = curriculum.courses, "Course", "Courses"
        name, params = "installed-course-page", {}
        back, back_label = route_url(request, "learn-page"), "Learn"
    else:
        course = curriculum.get_course(course_slug)
        if course is None:
            raise web.HTTPNotFound()
        if unit_slug is None:
            title, description = course["title"], course["description"]
            items, label, section = course["units"], "Unit", "Units"
            name, params = "installed-unit-page", {"course": course_slug}
            back = release_url(request, curriculum, "installed-curriculum-page")
            back_label = "All Courses"
        else:
            unit = curriculum.get_unit(course_slug, unit_slug)
            if unit is None:
                raise web.HTTPNotFound()
            title, description = unit["title"], unit["description"]
            items, label, section = unit["lessons"], "Lesson", "Lessons"
            name, params = "installed-lesson-page", {"course": course_slug, "unit": unit_slug}
            back = release_url(request, curriculum, "installed-course-page", course=course_slug)
            back_label = "All Units"
    key = label.lower()
    cards = [navigation_card(number, item, label,
             release_url(request, curriculum, name, **params, **{key: item["slug"]}))
             for number, item in enumerate(items, 1)]
    return render_navigation(request, title=title, description=description,
                             cards=cards, back_url=back, back_label=back_label,
                             section_title=section, eyebrow="Betabox Curriculum")


async def installed_lesson(request):
    curriculum = await get_installed(request)
    course, unit, lesson = (request.match_info[key] for key in ("course", "unit", "lesson"))
    try:
        selection = await asyncio.to_thread(curriculum.get_lesson, course, unit, lesson)
    except ERRORS as exc:
        logger.exception("Unable to load installed lesson")
        raise web.HTTPServiceUnavailable(text="Lesson unavailable.") from exc
    if selection is None:
        raise web.HTTPNotFound()

    def lesson_url(item):
        if item is None:
            return None
        return release_url(request, curriculum, "installed-lesson-page",
                           course=course, unit=unit, lesson=item["slug"])

    return aiohttp_jinja2.render_template("learn/reference/lesson_preview.html", request, {
        "page": {"title": selection.lesson["title"], "eyebrow": curriculum.title,
                 "main_class": "page-layout learn-lesson-layout"},
        "selection": selection, "lesson_url": lesson_url,
        "asset_url": lambda asset_id: release_url(request, curriculum, "installed-asset", asset_id=asset_id),
        "format_text": format_text, "format_inline": format_inline,
        "unit_url": release_url(request, curriculum, "installed-unit-page", course=course, unit=unit),
        "previous_url": lesson_url(selection.previous_lesson),
        "next_url": lesson_url(selection.next_lesson),
    })


async def installed_asset(request):
    curriculum = await get_installed(request)
    try:
        result = await asyncio.to_thread(curriculum.get_asset_file, request.match_info["asset_id"])
    except ERRORS as exc:
        logger.exception("Unable to read installed asset")
        raise web.HTTPServiceUnavailable(text="Curriculum asset unavailable.") from exc
    if result is None:
        raise web.HTTPNotFound()
    asset, path = result
    headers = {
        "Content-Type": asset["media_type"],
        "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Cache-Control": "private, no-store",
    }
    relative = PurePosixPath(asset["path"])
    if relative.parts[1] == "downloads":
        headers["Content-Disposition"] = f'attachment; filename="{relative.name}"'
        headers["Content-Security-Policy"] = "sandbox"
    # aiohttp streams file ranges (including HEAD) rather than reading all bytes.
    # Installed releases are immutable and root-owned, with no writable ancestors.
    return web.FileResponse(path, headers=headers)


def setup_installed_curriculum_routes(app):
    base = PREFIX + "/{curriculum_id}/{version}"
    app.router.add_get(base, installed_navigation, name="installed-curriculum-page")
    app.router.add_get(base + "/{course}", installed_navigation, name="installed-course-page")
    app.router.add_get(base + "/{course}/{unit}", installed_navigation, name="installed-unit-page")
    app.router.add_get(base + "/{course}/{unit}/{lesson}", installed_lesson, name="installed-lesson-page")
    app.router.add_get("/api/learn/curricula/{curriculum_id}/{version}/assets/{asset_id}",
                       installed_asset, name="installed-asset")
