"""Restricted Markdown rendering for curriculum content."""

from markdown_it import MarkdownIt
from markupsafe import Markup


_parser = MarkdownIt(
    "zero",
    {
        "html": False,
        "linkify": False,
        "typographer": False,
        "breaks": False,
        "maxNesting": 20,
    },
).enable([
    "emphasis",
    "backticks",
    "escape",
    "newline",
])


def format_text(source: str) -> Markup:
    """Render restricted Markdown with paragraph formatting."""

    return Markup(_parser.render(source))


def format_inline(source: str) -> Markup:
    """Render restricted Markdown without paragraph wrappers."""

    return Markup(_parser.renderInline(source))
