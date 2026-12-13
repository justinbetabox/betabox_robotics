"""Regression tests for structured curriculum rendering."""

import json
import unittest

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from betabox_robotics.launchpad.curriculum.formatting import (
    format_text,
    format_inline,
)


ROOT = Path(__file__).resolve().parents[1]


class CurriculumRenderingTests(unittest.TestCase):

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
        ))

    def test_markdown_emphasis(self):
        result = str(format_text(
            "**Bold** and *italic*."
        ))

        self.assertIn("<strong>Bold</strong>", result)
        self.assertIn("<em>italic</em>", result)

    def test_inline_code(self):
        result = str(format_inline(
            "Use `print()`."
        ))

        self.assertIn("<code>print()</code>", result)
        self.assertNotIn("<p>", result)

    def test_paragraphs(self):
        result = str(format_text(
            "First paragraph.\n\nSecond paragraph."
        ))

        self.assertEqual(result.count("<p>"), 2)

    def test_escaped_characters(self):
        result = str(format_inline(
            r"\*not italic\*"
        ))

        self.assertEqual(result, "*not italic*")

    def test_raw_html_is_escaped(self):
        result = str(format_text(
            '<script>alert("test")</script>'
        ))

        self.assertNotIn("<script>", result)
        self.assertIn("&lt;script&gt;", result)

    def test_external_images_are_not_rendered(self):
        result = str(format_text(
            "![Image](https://example.com/image.png)"
        ))

        self.assertNotIn("<img", result)

    def test_external_links_are_not_rendered(self):
        result = str(format_text(
            "[Link](https://example.com)"
        ))

        self.assertNotIn("<a ", result)

    def test_structural_markdown_disabled(self):
        result = str(format_text(
            "# Heading\n\n- List item"
        ))

        self.assertNotIn("<h1", result)
        self.assertNotIn("<ul", result)

    def test_reference_lesson(self):
        document = json.loads(
            (
                ROOT
                / "curriculum_format/examples/lesson.json"
            ).read_text(encoding="utf-8")
        )

        result = self.render_blocks(document["blocks"])

        self.assertIn("<h2>Meet Your Robot</h2>", result)

        self.assertIn(
            "<strong>programmable robot</strong>",
            result,
        )

        self.assertIn("<ul>", result)
        self.assertIn("<hr>", result)

        self.assertIn(
            "curriculum-callout-warning",
            result,
        )

        self.assertIn(
            "from betabox_robotics import BetaboxCar",
            result,
        )

        self.assertIn(
            'data-block-id="battery-example"',
            result,
        )

    def test_ordered_list(self):
        result = self.render_blocks([
            {
                "id": "ordered-list",
                "type": "list",
                "ordered": True,
                "items": [
                    "**First** step",
                    "Second step",
                ],
            },
        ])

        self.assertIn("<ol>", result)
        self.assertIn("<strong>First</strong>", result)

    def test_source_code_is_escaped(self):
        result = self.render_blocks([
            {
                "id": "code-example",
                "type": "code",
                "language": "python",
                "source": "<script>alert(1)</script>",
            },
        ])

        self.assertNotIn("<script>", result)
        self.assertIn("&lt;script&gt;", result)

    def test_heading_is_escaped(self):
        result = self.render_blocks([
            {
                "id": "heading-example",
                "type": "heading",
                "level": 2,
                "content": "<img src=x>",
            },
        ])

        self.assertNotIn("<img", result)
        self.assertIn("&lt;img", result)

    def test_unsupported_block_placeholder(self):
        result = self.render_blocks([
            {
                "id": "unsupported-example",
                "type": "unsupported",
            },
        ])

        self.assertIn("curriculum-block-placeholder", result)

    def test_table_block(self):
        result = self.render_blocks([
            {
                "id": "table-example",
                "type": "table",
                "headers": ["Sensor", "Measurement"],
                "rows": [["Ultrasonic", "Distance"]],
                "caption": "**Robot sensors**",
            },
        ])

        self.assertIn('<table class="curriculum-table">', result)
        self.assertIn("<th", result)
        self.assertIn("<td>Ultrasonic</td>", result)
        self.assertIn("<strong>Robot sensors</strong>", result)
        self.assertNotIn("curriculum-block-placeholder", result)

    def test_checklist_block(self):
        result = self.render_blocks([
            {
                "id": "checklist-example",
                "type": "checklist",
                "title": "Prepare Your Robot",
                "items": [
                    {
                        "id": "power",
                        "content": "Turn on your robot.",
                    },
                    {
                        "id": "connect",
                        "content": "Connect to Wi-Fi.",
                    },
                ],
            },
        ])

        self.assertIn("curriculum-checklist", result)
        self.assertEqual(result.count('type="checkbox"'), 2)
        self.assertIn("Prepare Your Robot", result)
        self.assertIn('data-item-id="power"', result)
        self.assertNotIn("curriculum-block-placeholder", result)

    def test_question_block(self):
        result = self.render_blocks([
            {
                "id": "question-example",
                "type": "question",
                "prompt": "Example question?",
            },
        ])

        self.assertIn("curriculum-question", result)
        self.assertIn("<textarea", result)
        self.assertIn("Example question?", result)
        self.assertNotIn("curriculum-block-placeholder", result)

    def test_quiz_block(self):
        result = self.render_blocks([
            {
                "id": "quiz-example",
                "type": "quiz",
                "prompt": "Which sensor measures distance?",
                "choices": [
                    {
                        "id": "camera",
                        "content": "Camera",
                    },
                    {
                        "id": "ultrasonic",
                        "content": "Ultrasonic",
                    },
                ],
            },
        ])

        self.assertIn("curriculum-quiz", result)
        self.assertEqual(result.count('type="radio"'), 2)
        self.assertEqual(
            result.count('name="quiz-quiz-example"'),
            2,
        )
        self.assertIn("Select one answer.", result)
        self.assertNotIn("curriculum-block-placeholder", result)

    def test_collapsible_block(self):
        result = self.render_blocks([
            {
                "id": "collapsible-example",
                "type": "collapsible",
                "title": "Need a Hint?",
                "blocks": [
                    {
                        "id": "hint-text",
                        "type": "text",
                        "content": "Example hint.",
                    },
                ],
            },
        ])

        self.assertIn("<details", result)
        self.assertIn("<summary>Need a Hint?</summary>", result)
        self.assertIn('id="block-hint-text"', result)
        self.assertIn("Example hint.", result)
        self.assertNotIn("curriculum-block-placeholder", result)

    def test_columns_block(self):
        result = self.render_blocks([
            {
                "id": "columns-example",
                "type": "columns",
                "columns": [
                    {
                        "blocks": [
                            {
                                "id": "left-text",
                                "type": "text",
                                "content": "Left column.",
                            },
                        ],
                    },
                    {
                        "blocks": [
                            {
                                "id": "right-text",
                                "type": "text",
                                "content": "Right column.",
                            },
                        ],
                    },
                ],
            },
        ])

        self.assertIn("curriculum-columns-2", result)
        self.assertEqual(
            result.count('class="curriculum-column"'),
            2,
        )
        self.assertIn('id="block-left-text"', result)
        self.assertIn('id="block-right-text"', result)
        self.assertNotIn("curriculum-block-placeholder", result)

    def test_challenge_block(self):
        result = self.render_blocks([
            {
                "id": "challenge-example",
                "type": "challenge",
                "title": "Programming Challenge",
                "instructions": "Write a Python program.",
                "blocks": [
                    {
                        "id": "challenge-editor",
                        "type": "python",
                        "source": "print(123)",
                    },
                ],
            },
        ])

        self.assertIn("curriculum-challenge", result)
        self.assertIn("Programming Challenge", result)
        self.assertIn('id="editor-challenge-editor"', result)
        self.assertIn("print(123)", result)
        self.assertIn("Run Code", result)
        self.assertNotIn("curriculum-block-placeholder", result)


    def test_question_response_modes(self):
        for mode in ("none", "short", "long"):
            with self.subTest(mode=mode):
                result = self.render_blocks([
                    {
                        "id": "question-modes",
                        "type": "question",
                        "prompt": "Example question?",
                        "response": mode,
                    },
                ])

                self.assertIn("Example question?", result)

                if mode == "none":
                    self.assertNotIn("<input", result)
                    self.assertNotIn("<textarea", result)

                elif mode == "short":
                    self.assertIn('type="text"', result)
                    self.assertNotIn("<textarea", result)

                else:
                    self.assertIn("<textarea", result)

    def test_multiple_selection_quiz(self):
        result = self.render_blocks([
            {
                "id": "multiple-quiz",
                "type": "quiz",
                "prompt": "Select the sensors.",
                "selection": "multiple",
                "choices": [
                    {"id": "a", "content": "Camera"},
                    {"id": "b", "content": "Ultrasonic"},
                    {"id": "c", "content": "Motor"},
                ],
            },
        ])

        self.assertEqual(result.count('type="checkbox"'), 3)
        self.assertNotIn('type="radio"', result)
        self.assertIn("Select all that apply.", result)
        self.assertNotRegex(result, r"\schecked(?:\s|=|>)")

    def test_independent_quiz_groups(self):
        blocks = []

        for number in range(2):
            blocks.append({
                "id": f"quiz-{number}",
                "type": "quiz",
                "prompt": "Choose an answer.",
                "choices": [
                    {"id": "a", "content": "Answer A"},
                    {"id": "b", "content": "Answer B"},
                ],
            })

        result = self.render_blocks(blocks)

        self.assertEqual(result.count('name="quiz-quiz-0"'), 2)
        self.assertEqual(result.count('name="quiz-quiz-1"'), 2)
        self.assertEqual(result.count('type="radio"'), 4)

    def test_checklist_without_title(self):
        result = self.render_blocks([
            {
                "id": "untitled-checklist",
                "type": "checklist",
                "items": [
                    {"id": "a", "content": "**First task**"},
                ],
            },
        ])

        self.assertIn('aria-label="Checklist"', result)
        self.assertIn("<strong>First task</strong>", result)
        self.assertEqual(result.count('type="checkbox"'), 1)
        self.assertNotRegex(result, r"\schecked(?:\s|=|>)")

    def test_collapsible_initial_states(self):
        for initially_open in (None, False, True):
            with self.subTest(initially_open=initially_open):
                block = {
                    "id": "collapsible-state",
                    "type": "collapsible",
                    "title": "Example section",
                    "blocks": [
                        {
                            "id": "nested-text",
                            "type": "text",
                            "content": "Nested content.",
                        },
                    ],
                }

                if initially_open is not None:
                    block["initially_open"] = initially_open

                result = self.render_blocks([block])

                if initially_open:
                    self.assertRegex(
                        result,
                        r"<details\b[^>]*\sopen\s*>",
                    )
                else:
                    self.assertNotRegex(
                        result,
                        r"<details\b[^>]*\sopen\s*>",
                    )

    def test_three_column_layout(self):
        result = self.render_blocks([
            {
                "id": "three-columns",
                "type": "columns",
                "columns": [
                    {
                        "blocks": [
                            {
                                "id": f"column-{number}",
                                "type": "text",
                                "content": f"Column {number}",
                            },
                        ],
                    }
                    for number in range(1, 4)
                ],
            },
        ])

        self.assertIn("curriculum-columns-3", result)
        self.assertEqual(
            result.count('class="curriculum-column"'),
            3,
        )

        self.assertLess(
            result.index('id="block-column-1"'),
            result.index('id="block-column-2"'),
        )
        self.assertLess(
            result.index('id="block-column-2"'),
            result.index('id="block-column-3"'),
        )

    def test_challenge_without_nested_blocks(self):
        result = self.render_blocks([
            {
                "id": "simple-challenge",
                "type": "challenge",
                "title": "Discussion Challenge",
                "instructions": "Discuss your solution.",
            },
        ])

        self.assertIn("Discussion Challenge", result)
        self.assertIn("Discuss your solution.", result)
        self.assertNotIn("curriculum-challenge-content", result)
        self.assertNotIn("curriculum-block-placeholder", result)

    def test_three_level_nested_content(self):
        result = self.render_blocks([
            {
                "id": "outer-challenge",
                "type": "challenge",
                "title": "Nested Challenge",
                "instructions": "Complete the activity.",
                "blocks": [
                    {
                        "id": "inner-collapsible",
                        "type": "collapsible",
                        "title": "Programming Activity",
                        "blocks": [
                            {
                                "id": "inner-columns",
                                "type": "columns",
                                "columns": [
                                    {
                                        "blocks": [
                                            {
                                                "id": "nested-editor-a",
                                                "type": "python",
                                                "source": "print(1)",
                                            },
                                        ],
                                    },
                                    {
                                        "blocks": [
                                            {
                                                "id": "nested-editor-b",
                                                "type": "python",
                                                "source": "print(2)",
                                            },
                                        ],
                                    },
                                ],
                            },
                        ],
                    },
                ],
            },
        ])

        self.assertIn("curriculum-challenge", result)
        self.assertIn("curriculum-collapsible", result)
        self.assertIn("curriculum-columns-2", result)

        self.assertEqual(
            result.count('id="editor-nested-editor-a"'),
            1,
        )
        self.assertEqual(
            result.count('id="editor-nested-editor-b"'),
            1,
        )
        self.assertEqual(
            result.count('data-action="run"'),
            2,
        )
        self.assertEqual(
            result.count('data-action="reset"'),
            2,
        )
        self.assertNotIn("curriculum-block-placeholder", result)


if __name__ == "__main__":
    unittest.main()
