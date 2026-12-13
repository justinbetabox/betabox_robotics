"""Security regression tests for curriculum rendering."""

import unittest

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from betabox_robotics.launchpad.curriculum.formatting import (
    format_text,
    format_inline,
)


ROOT = Path(__file__).resolve().parents[1]

ASSET_PREFIX = "/api/learn/reference/assets/"

PAYLOAD = (
    'Security marker '
    '<script>alert(1)</script>'
    '<img src=x onerror="alert(1)">'
    '<iframe src="https://example.com"></iframe>'
    '<svg onload="alert(1)"></svg>'
    '[External link](https://example.com) '
    '![External image](https://example.com/image.png)'
)


class SecurityHTMLParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.content = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.content.append(data)


class CurriculumSecurityTests(unittest.TestCase):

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

    def render_blocks(self, blocks):
        return str(self.renderer(
            blocks,
            format_text,
            format_inline,
            lambda asset_id: ASSET_PREFIX + asset_id,
        ))

    def parse(self, result):
        parser = SecurityHTMLParser()
        parser.feed(result)
        parser.close()
        return parser

    def assert_safe_markup(self, parser):
        forbidden_tags = {
            "script",
            "iframe",
            "object",
            "embed",
            "svg",
            "math",
            "link",
            "meta",
            "base",
            "style",
            "form",
        }

        for tag, attrs in parser.elements:
            self.assertNotIn(tag, forbidden_tags)

            for name, value in attrs.items():
                self.assertFalse(
                    name.lower().startswith("on"),
                    f"Unexpected event handler: {name}",
                )

                self.assertNotIn(
                    name.lower(),
                    {
                        "srcdoc",
                        "style",
                        "action",
                        "formaction",
                        "srcset",
                        "autoplay",
                    },
                )

                if name in ("src", "href", "poster"):
                    self.assertIsNotNone(value)

                    self.assertTrue(
                        value.startswith(ASSET_PREFIX),
                        f"Unexpected resource URL: {value}",
                    )

    def test_formatted_content_is_safe(self):
        blocks = [
            {
                "id": "text-security",
                "type": "text",
                "content": PAYLOAD,
            },
            {
                "id": "list-security",
                "type": "list",
                "ordered": False,
                "items": [PAYLOAD],
            },
            {
                "id": "callout-security",
                "type": "callout",
                "variant": "warning",
                "content": PAYLOAD,
            },
            {
                "id": "table-security",
                "type": "table",
                "headers": [PAYLOAD],
                "rows": [[PAYLOAD]],
                "caption": PAYLOAD,
            },
            {
                "id": "checklist-security",
                "type": "checklist",
                "items": [
                    {
                        "id": "item",
                        "content": PAYLOAD,
                    },
                ],
            },
            {
                "id": "question-security",
                "type": "question",
                "prompt": PAYLOAD,
            },
            {
                "id": "quiz-security",
                "type": "quiz",
                "prompt": PAYLOAD,
                "choices": [
                    {"id": "a", "content": PAYLOAD},
                    {"id": "b", "content": PAYLOAD},
                ],
            },
            {
                "id": "challenge-security",
                "type": "challenge",
                "title": "Challenge",
                "instructions": PAYLOAD,
            },
            {
                "id": "python-security",
                "type": "python",
                "instructions": PAYLOAD,
                "source": "print(123)",
            },
        ]

        for block in blocks:
            with self.subTest(block=block["type"]):
                result = self.render_blocks([block])
                parser = self.parse(result)

                self.assert_safe_markup(parser)

                self.assertIn(
                    "Security marker",
                    "".join(parser.content),
                )

    def test_plain_text_fields_are_escaped(self):
        payload = 'Title"><img src=x onerror="alert(1)">'

        blocks = [
            {
                "id": "heading-title",
                "type": "heading",
                "level": 2,
                "content": payload,
            },
            {
                "id": "callout-title",
                "type": "callout",
                "variant": "note",
                "title": payload,
                "content": "Example.",
            },
            {
                "id": "checklist-title",
                "type": "checklist",
                "title": payload,
                "items": [
                    {"id": "a", "content": "Example."},
                ],
            },
            {
                "id": "challenge-title",
                "type": "challenge",
                "title": payload,
                "instructions": "Example.",
            },
            {
                "id": "collapsible-title",
                "type": "collapsible",
                "title": payload,
                "blocks": [
                    {
                        "id": "nested-title",
                        "type": "text",
                        "content": "Example.",
                    },
                ],
            },
            {
                "id": "editor-title",
                "type": "python",
                "title": payload,
                "source": "",
            },
        ]

        for block in blocks:
            with self.subTest(block=block["type"]):
                parser = self.parse(
                    self.render_blocks([block])
                )

                self.assert_safe_markup(parser)

                self.assertIn(
                    payload,
                    "".join(parser.content),
                )

    def test_media_attributes_and_content_are_safe(self):
        payload = 'Media" onerror="alert(1)'

        blocks = [
            {
                "id": "image-security",
                "type": "image",
                "asset_id": "image-example",
                "alt": payload,
                "caption": PAYLOAD,
            },
            {
                "id": "video-security",
                "type": "video",
                "asset_id": "video-example",
                "poster_asset_id": "poster-example",
                "captions_asset_id": "captions-example",
                "title": payload,
                "caption": PAYLOAD,
                "transcript": PAYLOAD,
            },
            {
                "id": "audio-security",
                "type": "audio",
                "asset_id": "audio-example",
                "title": payload,
                "caption": PAYLOAD,
                "transcript": PAYLOAD,
            },
            {
                "id": "download-security",
                "type": "download",
                "asset_id": "download-example",
                "label": payload,
                "description": PAYLOAD,
            },
        ]

        parser = self.parse(self.render_blocks(blocks))

        self.assert_safe_markup(parser)

        images = [
            attrs
            for tag, attrs in parser.elements
            if tag == "img"
        ]

        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["alt"], payload)

        for tag, attrs in parser.elements:
            if tag in ("video", "audio"):
                self.assertEqual(
                    attrs["aria-label"],
                    payload,
                )

                self.assertIn("controls", attrs)
                self.assertNotIn("autoplay", attrs)

        actual_urls = [
            value
            for _, attrs in parser.elements
            for name, value in attrs.items()
            if name in ("src", "href", "poster")
        ]

        expected_urls = [
            ASSET_PREFIX + asset_id
            for asset_id in (
                "image-example",
                "video-example",
                "poster-example",
                "captions-example",
                "audio-example",
                "download-example",
            )
        ]

        self.assertEqual(
            Counter(actual_urls),
            Counter(expected_urls),
        )

    def test_source_cannot_escape_its_container(self):
        source = (
            '</textarea></code></pre>'
            '<script>alert(1)</script>'
            '<img src=x onerror="alert(1)">'
        )

        for block_type in ("code", "python"):
            with self.subTest(block=block_type):
                block = {
                    "id": "source-security",
                    "type": block_type,
                    "source": source,
                }

                if block_type == "code":
                    block["language"] = "python"

                parser = self.parse(
                    self.render_blocks([block])
                )

                self.assert_safe_markup(parser)

                self.assertIn(
                    source,
                    "".join(parser.content),
                )

    def test_nested_content_remains_safe(self):
        blocks = [
            {
                "id": "outer-security",
                "type": "challenge",
                "title": "Security Challenge",
                "instructions": PAYLOAD,
                "blocks": [
                    {
                        "id": "nested-collapsible",
                        "type": "collapsible",
                        "title": "Nested Content",
                        "blocks": [
                            {
                                "id": "nested-columns",
                                "type": "columns",
                                "columns": [
                                    {
                                        "blocks": [
                                            {
                                                "id": "nested-text",
                                                "type": "text",
                                                "content": PAYLOAD,
                                            },
                                        ],
                                    },
                                    {
                                        "blocks": [
                                            {
                                                "id": "nested-image",
                                                "type": "image",
                                                "asset_id": "local-image",
                                                "alt": PAYLOAD,
                                                "caption": PAYLOAD,
                                            },
                                        ],
                                    },
                                ],
                            },
                        ],
                    },
                ],
            },
        ]

        parser = self.parse(self.render_blocks(blocks))

        self.assert_safe_markup(parser)

        images = [
            attrs
            for tag, attrs in parser.elements
            if tag == "img"
        ]

        self.assertEqual(len(images), 1)

        self.assertEqual(
            images[0]["src"],
            ASSET_PREFIX + "local-image",
        )

    def test_python_requires_explicit_execution(self):
        for runnable in (True, False):
            with self.subTest(runnable=runnable):
                parser = self.parse(
                    self.render_blocks([
                        {
                            "id": "execution-security",
                            "type": "python",
                            "source": "print(123)",
                            "runnable": runnable,
                        },
                    ])
                )

                self.assert_safe_markup(parser)

                run_buttons = [
                    attrs
                    for tag, attrs in parser.elements
                    if (
                        tag == "button"
                        and attrs.get("data-action") == "run"
                    )
                ]

                if runnable:
                    self.assertEqual(len(run_buttons), 1)

                    self.assertEqual(
                        run_buttons[0]["type"],
                        "button",
                    )

                    self.assertIn(
                        "disabled",
                        run_buttons[0],
                    )

                else:
                    self.assertEqual(run_buttons, [])


if __name__ == "__main__":
    unittest.main()
