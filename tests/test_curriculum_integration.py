"""Integration tests for complete curriculum package rendering."""

import unittest

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from betabox_robotics import __version__

from betabox_robotics.launchpad.curriculum import (
    load_reference_curriculum,
)

from betabox_robotics.launchpad.curriculum.formatting import (
    format_text,
    format_inline,
)


ROOT = Path(__file__).resolve().parents[1]

ASSET_PREFIX = "/api/learn/reference/assets/"

SUPPORTED_BLOCK_TYPES = {
    "heading",
    "text",
    "list",
    "divider",
    "callout",
    "code",
    "python",
    "image",
    "video",
    "audio",
    "download",
    "table",
    "checklist",
    "challenge",
    "question",
    "collapsible",
    "columns",
    "quiz",
}


def walk_blocks(blocks):
    """Traverse all blocks in their expected rendering order."""

    for block in blocks:
        yield block

        if block["type"] in ("challenge", "collapsible"):
            yield from walk_blocks(block.get("blocks", []))

        elif block["type"] == "columns":
            for column in block["columns"]:
                yield from walk_blocks(column["blocks"])


class RenderedLessonParser(HTMLParser):
    """Inspect rendered lesson markup without extra dependencies."""

    def __init__(self):
        super().__init__()

        self.blocks = []
        self.ids = []
        self.assets = []
        self.editors = []
        self.placeholders = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)

        element_id = attributes.get("id")

        if element_id:
            self.ids.append(element_id)

        classes = attributes.get("class", "").split()

        if "curriculum-block-placeholder" in classes:
            self.placeholders.append(tag)

        if "curriculum-block" in classes:
            self.blocks.append((
                attributes.get("data-block-id"),
                attributes.get("data-block-type"),
            ))

        if (
            tag == "textarea"
            and attributes.get("data-curriculum-editor") == "true"
        ):
            self.editors.append(element_id)

        for attribute in ("src", "href", "poster"):
            value = attributes.get(attribute)

            if value and value.startswith(ASSET_PREFIX):
                self.assets.append(
                    value[len(ASSET_PREFIX):]
                )

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


class CurriculumIntegrationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.curriculum = load_reference_curriculum(
            sdk_version=__version__,
        )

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

    def selections(self):
        """Resolve every lesson in the curriculum hierarchy."""

        for course in self.curriculum.courses:
            for unit in course["units"]:
                for lesson in unit["lessons"]:

                    selection = self.curriculum.get_lesson(
                        course["slug"],
                        unit["slug"],
                        lesson["slug"],
                    )

                    self.assertIsNotNone(selection)

                    yield selection

    def asset_url(self, asset_id):
        """Resolve assets using the production route structure."""

        self.assertIsNotNone(
            self.curriculum.get_asset(asset_id),
            f"Missing asset: {asset_id}",
        )

        return ASSET_PREFIX + asset_id

    def render_lesson(self, selection):
        return str(self.renderer(
            selection.document["blocks"],
            format_text,
            format_inline,
            self.asset_url,
        ))

    def test_every_lesson_renders(self):
        rendered_count = 0

        for selection in self.selections():
            with self.subTest(
                lesson=selection.lesson["slug"]
            ):
                result = self.render_lesson(selection)

                self.assertTrue(result.strip())

                parser = RenderedLessonParser()
                parser.feed(result)
                parser.close()

                self.assertFalse(parser.placeholders)

                rendered_count += 1

        self.assertGreater(rendered_count, 0)

        self.assertEqual(
            rendered_count,
            self.curriculum.lesson_count,
        )

    def test_every_block_renders_in_order(self):
        for selection in self.selections():
            with self.subTest(
                lesson=selection.lesson["slug"]
            ):
                expected = [
                    (block["id"], block["type"])
                    for block in walk_blocks(
                        selection.document["blocks"]
                    )
                ]

                parser = RenderedLessonParser()
                parser.feed(self.render_lesson(selection))
                parser.close()

                self.assertEqual(parser.blocks, expected)

    def test_all_supported_block_types_render(self):
        rendered_types = set()

        for selection in self.selections():
            parser = RenderedLessonParser()
            parser.feed(self.render_lesson(selection))
            parser.close()

            rendered_types.update(
                block_type
                for _, block_type in parser.blocks
            )

        self.assertEqual(
            rendered_types,
            SUPPORTED_BLOCK_TYPES,
        )

    def test_rendered_element_ids_are_unique(self):
        for selection in self.selections():
            with self.subTest(
                lesson=selection.lesson["slug"]
            ):
                parser = RenderedLessonParser()
                parser.feed(self.render_lesson(selection))
                parser.close()

                duplicates = [
                    element_id
                    for element_id, count
                    in Counter(parser.ids).items()
                    if count > 1
                ]

                self.assertEqual(
                    duplicates,
                    [],
                    f"Duplicate HTML IDs: {duplicates}",
                )

    def test_every_python_block_has_an_editor(self):
        for selection in self.selections():
            with self.subTest(
                lesson=selection.lesson["slug"]
            ):
                expected = [
                    f"editor-{block['id']}"
                    for block in walk_blocks(
                        selection.document["blocks"]
                    )
                    if block["type"] == "python"
                ]

                parser = RenderedLessonParser()
                parser.feed(self.render_lesson(selection))
                parser.close()

                self.assertEqual(
                    parser.editors,
                    expected,
                )

    def test_every_media_reference_is_rendered(self):
        for selection in self.selections():
            with self.subTest(
                lesson=selection.lesson["slug"]
            ):
                expected = []

                for block in walk_blocks(
                    selection.document["blocks"]
                ):
                    for key in (
                        "asset_id",
                        "poster_asset_id",
                        "captions_asset_id",
                    ):
                        if key in block:
                            asset_id = block[key]

                            self.assertIsNotNone(
                                self.curriculum.get_asset(
                                    asset_id
                                )
                            )

                            expected.append(asset_id)

                parser = RenderedLessonParser()
                parser.feed(self.render_lesson(selection))
                parser.close()

                self.assertEqual(
                    Counter(parser.assets),
                    Counter(expected),
                )

    def test_rendering_does_not_modify_curriculum(self):
        for selection in self.selections():
            with self.subTest(
                lesson=selection.lesson["slug"]
            ):
                original = self.curriculum.get_lesson(
                    selection.course["slug"],
                    selection.unit["slug"],
                    selection.lesson["slug"],
                )

                self.render_lesson(selection)

                self.assertEqual(
                    selection.document,
                    original.document,
                )

                reloaded = self.curriculum.get_lesson(
                    selection.course["slug"],
                    selection.unit["slug"],
                    selection.lesson["slug"],
                )

                self.assertEqual(
                    reloaded.document,
                    original.document,
                )


if __name__ == "__main__":
    unittest.main()
