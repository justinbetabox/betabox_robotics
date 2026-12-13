"""Development routes for the reference curriculum."""

from __future__ import annotations

import asyncio
import logging

from functools import lru_cache

import aiohttp_jinja2
from aiohttp import web

from betabox_robotics.launchpad.auth import (
    LAUNCHPAD_CONTEXT_KEY,
    Permission,
)


logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load_curriculum():
    """Load and cache the trusted reference curriculum."""

    from betabox_robotics import __version__

    from betabox_robotics.launchpad.curriculum import (
        load_reference_curriculum,
    )

    return load_reference_curriculum(
        sdk_version=__version__,
    )


async def get_curriculum(request):
    context = request[LAUNCHPAD_CONTEXT_KEY]

    if not context.can(Permission.CODE):
        raise web.HTTPForbidden()

    try:
        return await asyncio.to_thread(load_curriculum)

    except Exception as exc:
        logger.exception(
            "Unable to load reference curriculum."
        )

        raise web.HTTPServiceUnavailable(
            text="Reference curriculum unavailable."
        ) from exc


def route_url(request, name, **parameters):
    return str(
        request.app.router[name].url_for(
            **parameters
        )
    )


def navigation_card(number, item, label, href):
    return {
        "number": number,
        "title": item["title"],
        "description": item["description"],
        "label": label,
        "href": href,
    }


def render_navigation(
    request,
    *,
    title,
    description,
    cards,
    back_url,
    back_label,
    section_title,
    eyebrow="Reference Curriculum",
):
    return aiohttp_jinja2.render_template(
        "learn/reference/navigation.html",
        request,
        {
            "page": {
                "title": title,
                "eyebrow": eyebrow,
                "main_class": (
                    "page-layout learn-course-layout"
                ),
            },
            "title": title,
            "description": description,
            "cards": cards,
            "back_url": back_url,
            "back_label": back_label,
            "section_title": section_title,
        },
    )


async def reference_page(request):
    curriculum = await get_curriculum(request)

    cards = [
        navigation_card(
            number,
            course,
            "Course",
            route_url(
                request,
                "reference-course-page",
                course=course["slug"],
            ),
        )
        for number, course in enumerate(
            curriculum.courses, 1
        )
    ]

    return render_navigation(
        request,
        title=curriculum.title,
        description=curriculum.description,
        cards=cards,
        back_url=route_url(request, "learn-page"),
        back_label="Learn",
        section_title="Courses",
    )


async def reference_course_page(request):
    curriculum = await get_curriculum(request)

    course_slug = request.match_info["course"]

    course = curriculum.get_course(course_slug)

    if course is None:
        raise web.HTTPNotFound()

    cards = [
        navigation_card(
            number,
            unit,
            "Unit",
            route_url(
                request,
                "reference-unit-page",
                course=course_slug,
                unit=unit["slug"],
            ),
        )
        for number, unit in enumerate(
            course["units"], 1
        )
    ]

    return render_navigation(
        request,
        title=course["title"],
        description=course["description"],
        cards=cards,
        back_url=route_url(
            request,
            "reference-page",
        ),
        back_label="All Courses",
        section_title="Units",
    )


async def reference_unit_page(request):
    curriculum = await get_curriculum(request)

    course_slug = request.match_info["course"]
    unit_slug = request.match_info["unit"]

    unit = curriculum.get_unit(
        course_slug,
        unit_slug,
    )

    if unit is None:
        raise web.HTTPNotFound()

    cards = [
        navigation_card(
            number,
            lesson,
            "Lesson",
            route_url(
                request,
                "reference-lesson-page",
                course=course_slug,
                unit=unit_slug,
                lesson=lesson["slug"],
            ),
        )
        for number, lesson in enumerate(
            unit["lessons"], 1
        )
    ]

    return render_navigation(
        request,
        title=unit["title"],
        description=unit["description"],
        cards=cards,
        back_url=route_url(
            request,
            "reference-course-page",
            course=course_slug,
        ),
        back_label="All Units",
        section_title="Lessons",
    )


async def reference_lesson_page(request):
    curriculum = await get_curriculum(request)

    course_slug = request.match_info["course"]
    unit_slug = request.match_info["unit"]
    lesson_slug = request.match_info["lesson"]

    selection = curriculum.get_lesson(
        course_slug,
        unit_slug,
        lesson_slug,
    )

    if selection is None:
        raise web.HTTPNotFound()

    from betabox_robotics.launchpad.curriculum.formatting import (
        format_text,
        format_inline,
    )

    def lesson_url(lesson):
        if lesson is None:
            return None

        return route_url(
            request,
            "reference-lesson-page",
            course=course_slug,
            unit=unit_slug,
            lesson=lesson["slug"],
        )

    return aiohttp_jinja2.render_template(
        "learn/reference/lesson_preview.html",
        request,
        {
            "page": {
                "title": selection.lesson["title"],
                "eyebrow": "Reference Curriculum",
                "main_class": (
                    "page-layout learn-lesson-layout"
                ),
            },
            "selection": selection,
            "asset_url": lambda asset_id: route_url(
                request,
                "reference-asset",
                asset_id=asset_id,
            ),
            "format_text": format_text,
            "format_inline": format_inline,
            "unit_url": route_url(
                request,
                "reference-unit-page",
                course=course_slug,
                unit=unit_slug,
            ),
            "previous_url": lesson_url(
                selection.previous_lesson
            ),
            "next_url": lesson_url(
                selection.next_lesson
            ),
        },
    )


async def reference_asset(request):
    curriculum = await get_curriculum(request)

    asset_id = request.match_info["asset_id"]

    result = curriculum.get_asset_content(asset_id)

    if result is None:
        raise web.HTTPNotFound()

    asset, data = result

    from betabox_robotics.launchpad.curriculum.media import (
        asset_response,
    )

    return asset_response(request, asset, data)


def setup_curriculum_routes(app):
    app.router.add_get(
        "/api/learn/reference/assets/{asset_id}",
        reference_asset,
        name="reference-asset",
    )

    app.router.add_get(
        "/learn/reference",
        reference_page,
        name="reference-page",
    )

    app.router.add_get(
        "/learn/reference/{course}",
        reference_course_page,
        name="reference-course-page",
    )

    app.router.add_get(
        "/learn/reference/{course}/{unit}",
        reference_unit_page,
        name="reference-unit-page",
    )

    app.router.add_get(
        "/learn/reference/{course}/{unit}/{lesson}",
        reference_lesson_page,
        name="reference-lesson-page",
    )
