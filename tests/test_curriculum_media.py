"""Regression tests for curriculum media and resources."""

import json
import unittest

from pathlib import Path
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from betabox_robotics import __version__

from betabox_robotics.launchpad.auth import (
    LAUNCHPAD_CONTEXT_KEY,
)

from betabox_robotics.launchpad.curriculum import (
    load_reference_curriculum,
)

from betabox_robotics.launchpad.curriculum.formatting import (
    format_text,
    format_inline,
)

from betabox_robotics.launchpad.routes.curriculum import (
    reference_asset,
)


ROOT = Path(__file__).resolve().parents[1]

ASSET_PREFIX = "/api/learn/reference/assets/"


class CurriculumMediaRenderingTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        environment = Environment(
            loader=FileSystemLoader(
                ROOT / "launchpad/templates"
            ),
            autoescape=True,
            undefined=StrictUndefined,
        )

        template = environment.get_template(
            "learn/reference/blocks.html"
        )

        cls.renderer = template.module.render_blocks

        cls.blocks = json.loads(
            (
                ROOT
                / "curriculum_format/examples/media-blocks.json"
            ).read_text(encoding="utf-8")
        )

    def render(self, blocks):
        return str(self.renderer(
            blocks,
            format_text,
            format_inline,
            lambda asset_id: ASSET_PREFIX + asset_id,
        ))

    def test_images(self):
        result = self.render(self.blocks[:2])

        self.assertIn("<img", result)
        self.assertIn('loading="lazy"', result)
        self.assertIn("curriculum-image-full", result)
        self.assertIn("curriculum-image-medium", result)
        self.assertIn("<figcaption>", result)
        self.assertIn('alt="', result)

        self.assertIn(
            ASSET_PREFIX + "car-top-view",
            result,
        )

        self.assertNotIn(
            "curriculum-block-placeholder",
            result,
        )

    def test_video(self):
        result = self.render([
            block for block in self.blocks
            if block["type"] == "video"
        ])

        self.assertIn("<video", result)
        self.assertIn("controls", result)
        self.assertIn("<track", result)
        self.assertIn('kind="captions"', result)
        self.assertIn("poster=", result)
        self.assertIn("driving-captions", result)
        self.assertNotIn("autoplay", result)

    def test_audio_and_download(self):
        result = self.render([
            block for block in self.blocks
            if block["type"] in ("audio", "download")
        ])

        self.assertIn("<audio", result)
        self.assertIn("controls", result)
        self.assertIn("<details", result)
        self.assertIn("View transcript", result)
        self.assertIn("curriculum-download-button", result)
        self.assertIn("driving-starter-code", result)
        self.assertNotIn("autoplay", result)


class CurriculumMediaHTTPTests(
    unittest.IsolatedAsyncioTestCase
):

    @classmethod
    def setUpClass(cls):
        cls.curriculum = load_reference_curriculum(
            sdk_version=__version__,
        )

    async def asyncSetUp(self):

        @web.middleware
        async def test_context(request, handler):
            request[LAUNCHPAD_CONTEXT_KEY] = SimpleNamespace(
                can=lambda permission: (
                    request.headers.get("X-Test-Denied")
                    != "1"
                )
            )

            return await handler(request)

        app = web.Application(
            middlewares=[test_context]
        )

        app.router.add_get(
            ASSET_PREFIX + "{asset_id}",
            reference_asset,
        )

        self.client = TestClient(TestServer(app))

        await self.client.start_server()

        self.addAsyncCleanup(self.client.close)

    async def test_full_image_response(self):
        response = await self.client.get(
            ASSET_PREFIX + "car-top-view"
        )

        _, expected = self.curriculum.get_asset_content(
            "car-top-view"
        )

        self.assertEqual(response.status, 200)
        self.assertEqual(response.content_type, "image/webp")
        self.assertEqual(await response.read(), expected)

        self.assertEqual(
            response.headers["X-Content-Type-Options"],
            "nosniff",
        )

    async def test_video_byte_range(self):
        response = await self.client.get(
            ASSET_PREFIX + "driving-demonstration",
            headers={"Range": "bytes=0-99"},
        )

        _, expected = self.curriculum.get_asset_content(
            "driving-demonstration"
        )

        self.assertEqual(response.status, 206)

        self.assertEqual(
            response.headers["Content-Range"],
            f"bytes 0-99/{len(expected)}",
        )

        self.assertEqual(
            await response.read(),
            expected[:100],
        )

    async def test_suffix_range(self):
        response = await self.client.get(
            ASSET_PREFIX + "robot-greeting",
            headers={"Range": "bytes=-50"},
        )

        _, expected = self.curriculum.get_asset_content(
            "robot-greeting"
        )

        self.assertEqual(response.status, 206)

        self.assertEqual(
            await response.read(),
            expected[-50:],
        )

    async def test_invalid_range(self):
        _, data = self.curriculum.get_asset_content(
            "driving-demonstration"
        )

        for value in (
            f"bytes={len(data)}-",
            "bytes=50-10",
            "bytes=-0",
            "bytes=0-10,20-30",
        ):
            with self.subTest(value=value):
                response = await self.client.get(
                    ASSET_PREFIX + "driving-demonstration",
                    headers={"Range": value},
                )

                self.assertEqual(response.status, 416)

                self.assertEqual(
                    response.headers["Content-Range"],
                    f"bytes */{len(data)}",
                )

                await response.read()

    async def test_head_response(self):
        response = await self.client.head(
            ASSET_PREFIX + "car-top-view"
        )

        self.assertEqual(response.status, 200)
        self.assertEqual(response.content_type, "image/webp")
        self.assertEqual(await response.read(), b"")

    async def test_download_attachment(self):
        response = await self.client.get(
            ASSET_PREFIX + "driving-starter-code"
        )

        self.assertEqual(response.status, 200)

        self.assertEqual(
            response.headers["Content-Disposition"],
            'attachment; filename="driving-starter-code.py"',
        )

        self.assertEqual(
            response.content_type,
            "text/x-python",
        )

        self.assertIn(
            b"Hello, Betabox!",
            await response.read(),
        )

    async def test_missing_asset(self):
        response = await self.client.get(
            ASSET_PREFIX + "nonexistent-asset"
        )

        self.assertEqual(response.status, 404)

    async def test_permission_denied(self):
        response = await self.client.get(
            ASSET_PREFIX + "car-top-view",
            headers={"X-Test-Denied": "1"},
        )

        self.assertEqual(response.status, 403)


if __name__ == "__main__":
    unittest.main()
