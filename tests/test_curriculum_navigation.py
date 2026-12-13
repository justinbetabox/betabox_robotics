"""HTTP navigation and permission tests for structured curriculum."""

import unittest

from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from betabox_robotics import __version__

from betabox_robotics.launchpad.curriculum import (
    load_reference_curriculum,
)

from betabox_robotics.launchpad.routes import curriculum as routes


PREFIX = "/learn/reference"


class CurriculumNavigationTests(unittest.IsolatedAsyncioTestCase):

    @classmethod
    def setUpClass(cls):
        cls.curriculum = load_reference_curriculum(
            sdk_version=__version__,
        )

    async def asyncSetUp(self):
        self.allowed = True

        @web.middleware
        async def test_context(request, handler):
            request[routes.LAUNCHPAD_CONTEXT_KEY] = SimpleNamespace(
                can=lambda permission: (
                    self.allowed
                    and permission == routes.Permission.CODE
                )
            )

            return await handler(request)

        async def learn_page(request):
            return web.Response(text="Learn")

        app = web.Application(
            middlewares=[test_context],
        )

        app.router.add_get(
            "/learn",
            learn_page,
            name="learn-page",
        )

        routes.setup_curriculum_routes(app)

        loader_patch = patch.object(
            routes,
            "load_curriculum",
            return_value=self.curriculum,
        )

        self.loader = loader_patch.start()
        self.addCleanup(loader_patch.stop)

        renderer_patch = patch.object(
            routes.aiohttp_jinja2,
            "render_template",
            side_effect=lambda template, request, context: (
                web.Response(text=template)
            ),
        )

        self.renderer = renderer_patch.start()
        self.addCleanup(renderer_patch.stop)

        self.client = TestClient(TestServer(app))

        await self.client.start_server()

        self.addAsyncCleanup(self.client.close)

    async def get_page(self, path, template):
        self.renderer.reset_mock()

        async with self.client.get(path) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(await response.text(), template)

        self.renderer.assert_called_once()

        args = self.renderer.call_args.args

        self.assertEqual(args[0], template)

        return args[2]

    async def assert_status(self, path, status):
        async with self.client.get(path) as response:
            self.assertEqual(response.status, status)

    def lesson_paths(self):
        for course in self.curriculum.courses:
            for unit in course["units"]:
                for lesson in unit["lessons"]:
                    yield (
                        f"{PREFIX}/{course['slug']}"
                        f"/{unit['slug']}/{lesson['slug']}"
                    )

    async def test_curriculum_navigation(self):
        template = "learn/reference/navigation.html"

        context = await self.get_page(
            PREFIX,
            template,
        )

        self.assertEqual(
            context["title"],
            self.curriculum.title,
        )

        self.assertEqual(context["back_url"], "/learn")

        self.assertEqual(
            [card["href"] for card in context["cards"]],
            [
                f"{PREFIX}/{course['slug']}"
                for course in self.curriculum.courses
            ],
        )

        for course in self.curriculum.courses:
            course_path = f"{PREFIX}/{course['slug']}"

            with self.subTest(course=course["slug"]):
                context = await self.get_page(
                    course_path,
                    template,
                )

                self.assertEqual(
                    context["title"],
                    course["title"],
                )

                self.assertEqual(
                    context["back_url"],
                    PREFIX,
                )

                self.assertEqual(
                    [card["href"] for card in context["cards"]],
                    [
                        f"{course_path}/{unit['slug']}"
                        for unit in course["units"]
                    ],
                )

            for unit in course["units"]:
                unit_path = f"{course_path}/{unit['slug']}"

                with self.subTest(unit=unit["slug"]):
                    context = await self.get_page(
                        unit_path,
                        template,
                    )

                    self.assertEqual(
                        context["title"],
                        unit["title"],
                    )

                    self.assertEqual(
                        context["back_url"],
                        course_path,
                    )

                    self.assertEqual(
                        [
                            card["href"]
                            for card in context["cards"]
                        ],
                        [
                            f"{unit_path}/{lesson['slug']}"
                            for lesson in unit["lessons"]
                        ],
                    )

    async def test_every_lesson_route(self):
        template = "learn/reference/lesson_preview.html"

        for course in self.curriculum.courses:
            for unit in course["units"]:
                unit_path = (
                    f"{PREFIX}/{course['slug']}"
                    f"/{unit['slug']}"
                )

                lessons = unit["lessons"]

                for index, lesson in enumerate(lessons):
                    path = f"{unit_path}/{lesson['slug']}"

                    with self.subTest(path=path):
                        context = await self.get_page(
                            path,
                            template,
                        )

                        selection = context["selection"]

                        self.assertEqual(
                            selection.lesson,
                            lesson,
                        )

                        expected = self.curriculum.get_lesson(
                            course["slug"],
                            unit["slug"],
                            lesson["slug"],
                        )

                        self.assertEqual(
                            selection.document,
                            expected.document,
                        )

                        self.assertEqual(
                            context["unit_url"],
                            unit_path,
                        )

                        previous_url = (
                            f"{unit_path}/{lessons[index - 1]['slug']}"
                            if index > 0
                            else None
                        )

                        next_url = (
                            f"{unit_path}/{lessons[index + 1]['slug']}"
                            if index + 1 < len(lessons)
                            else None
                        )

                        self.assertEqual(
                            context["previous_url"],
                            previous_url,
                        )

                        self.assertEqual(
                            context["next_url"],
                            next_url,
                        )

    async def test_missing_navigation_returns_404(self):
        course = self.curriculum.courses[0]
        unit = course["units"][0]

        paths = [
            f"{PREFIX}/nonexistent-course",
            (
                f"{PREFIX}/{course['slug']}"
                "/nonexistent-unit"
            ),
            (
                f"{PREFIX}/{course['slug']}"
                f"/{unit['slug']}/nonexistent-lesson"
            ),
            "/api/learn/reference/assets/nonexistent-asset",
        ]

        for path in paths:
            with self.subTest(path=path):
                await self.assert_status(path, 404)

        self.renderer.assert_not_called()

    async def test_permission_denied(self):
        self.allowed = False

        paths = [
            PREFIX,
            "/api/learn/reference/assets/example",
        ]

        for course in self.curriculum.courses:
            course_path = f"{PREFIX}/{course['slug']}"

            paths.append(course_path)

            for unit in course["units"]:
                paths.append(
                    f"{course_path}/{unit['slug']}"
                )

        paths.extend(self.lesson_paths())

        for path in paths:
            with self.subTest(path=path):
                await self.assert_status(path, 403)

        self.renderer.assert_not_called()
        self.loader.assert_not_called()

    async def test_unavailable_curriculum_returns_503(self):
        self.loader.side_effect = RuntimeError(
            "Simulated curriculum loading failure"
        )

        with self.assertLogs(
            routes.logger.name,
            level="ERROR",
        ):
            await self.assert_status(PREFIX, 503)

        self.renderer.assert_not_called()

    async def test_lesson_asset_url(self):
        path = next(self.lesson_paths())

        context = await self.get_page(
            path,
            "learn/reference/lesson_preview.html",
        )

        self.assertEqual(
            context["asset_url"]("example-image"),
            "/api/learn/reference/assets/example-image",
        )


if __name__ == "__main__":
    unittest.main()
