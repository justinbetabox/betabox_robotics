"""Regression tests for structured Python editor markup."""

import unittest

from html.parser import HTMLParser
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from betabox_robotics.launchpad.curriculum.formatting import (
    format_text,
    format_inline,
)


ROOT = Path(__file__).resolve().parents[1]


class EditorHTML(HTMLParser):

    def __init__(self):
        super().__init__()

        self.textareas = []
        self.actions = []
        self.outputs = 0

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)

        if tag == "textarea":
            self.textareas.append(attributes)

        if tag == "button":
            self.actions.append(
                attributes.get("data-action")
            )

        if "learn-output" in attributes.get(
            "class", ""
        ).split():
            self.outputs += 1


class CurriculumEditorTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        environment = Environment(
            loader=FileSystemLoader(
                ROOT / "launchpad/templates"
            ),
            autoescape=True,
            undefined=StrictUndefined,
        )

        cls.renderer = environment.get_template(
            "learn/reference/blocks.html"
        ).module.render_blocks

    def render(self, **properties):
        block = {
            "id": "test-editor",
            "type": "python",
            "source": "print('Hello')",
            **properties,
        }

        html = str(self.renderer(
            [block],
            format_text,
            format_inline,
        ))

        parsed = EditorHTML()
        parsed.feed(html)

        return html, parsed

    def test_editor_defaults(self):
        _, parsed = self.render()

        editor = parsed.textareas[0]

        self.assertEqual(editor["rows"], "5")
        self.assertEqual(editor["data-line-numbers"], "true")
        self.assertEqual(editor["data-runnable"], "true")
        self.assertNotIn("readonly", editor)
        self.assertEqual(parsed.actions, ["run", "reset"])
        self.assertEqual(parsed.outputs, 1)

    def test_readonly_runnable(self):
        _, parsed = self.render(editable=False)

        self.assertIn("readonly", parsed.textareas[0])
        self.assertEqual(parsed.actions, ["run"])
        self.assertEqual(parsed.outputs, 1)

    def test_editable_not_runnable(self):
        _, parsed = self.render(runnable=False)

        self.assertNotIn("readonly", parsed.textareas[0])
        self.assertEqual(parsed.actions, ["reset"])
        self.assertEqual(parsed.outputs, 0)

    def test_readonly_not_runnable(self):
        _, parsed = self.render(
            editable=False,
            runnable=False,
        )

        self.assertIn("readonly", parsed.textareas[0])
        self.assertEqual(parsed.actions, [])
        self.assertEqual(parsed.outputs, 0)

    def test_editor_display_options(self):
        _, parsed = self.render(
            show_line_numbers=False,
            min_lines=12,
        )

        editor = parsed.textareas[0]

        self.assertEqual(editor["rows"], "12")
        self.assertEqual(editor["data-line-numbers"], "false")

    def test_editor_source_escaping(self):
        html, parsed = self.render(
            source="</textarea><script>alert(1)</script>"
        )

        self.assertNotIn("<script>", html)
        self.assertIn("&lt;/textarea&gt;", html)
        self.assertEqual(len(parsed.textareas), 1)

    def test_editor_source_whitespace(self):
        from html import unescape

        source = "\nif True:\n    print('Hello')\n"

        html, _ = self.render(source=source)

        self.assertIn(">\n" + source + "</textarea>", unescape(html))

    def test_editor_instructions(self):
        html, _ = self.render(
            title="Practice",
            instructions="Use **Python**.",
        )

        self.assertIn("<h3>Practice</h3>", html)
        self.assertIn("<strong>Python</strong>", html)


if __name__ == "__main__":
    unittest.main()
