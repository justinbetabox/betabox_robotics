"""One-time migration of the integrated Unit 1 Launchpad lessons."""
from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

from .semantic_validation import lesson_path, validate_lesson_semantics, walk_blocks

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT / 'curriculum_format/published/betabox-robotics'
LESSONS = (
    ('your-first-python-code', 'Your First Python Code', 'Write your first Python programs.', 9, 15, 1, 5),
    ('variables-and-values', 'Variables and Values', 'Store and work with information.', 11, 22, 0, 5),
    ('comparisons-and-decisions', 'Comparisons and Decisions', 'Teach your programs to make decisions.', 12, 16, 3, 6),
    ('functions', 'Functions, Arguments, and Return Values', 'Create reusable blocks of code.', 12, 25, 2, 5),
    ('loops', 'Loops and Repetition', 'Repeat instructions automatically.', 13, 15, 5, 5),
    ('lists', 'Lists and Collections', 'Organize and work with collections of data.', 14, 30, 4, 4),
    ('imports', 'Imports and Libraries', 'Extend Python with additional tools.', 11, 11, 3, 9),
)


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)


class LessonParser(HTMLParser):
    # HTML textarea is raw text with character references interpreted once.
    CDATA_CONTENT_ELEMENTS = ('textarea',)
    allowed = frozenset('section p h2 h3 h4 strong code pre ul ol li table thead tbody tr th td div label textarea button'.split())

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node('root')
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        if tag not in self.allowed:
            raise ValueError(f'Unsupported source tag: {tag}')
        node = Node(tag, dict(attrs))
        self.stack[-1].children.append(node)
        self.stack.append(node)

    def handle_endtag(self, tag):
        if self.stack[-1].tag != tag:
            raise ValueError(f'Unexpected closing tag: {tag}, expected {self.stack[-1].tag}')
        self.stack.pop()

    def handle_data(self, data):
        if self.stack[-1].tag == 'textarea':
            data = html.unescape(data)
        self.stack[-1].children.append(data)

    def handle_comment(self, data):
        raise ValueError('Unexpected HTML comment; review source before migration')

    def handle_startendtag(self, tag, attrs):
        raise ValueError(f'Unexpected self-closing tag: {tag}')

    def finish(self):
        self.close()
        if len(self.stack) != 1:
            raise ValueError('Unclosed source HTML elements')
        return self.root


def elements(node):
    result = []
    for child in node.children:
        if isinstance(child, Node):
            result.append(child)
        elif child.strip():
            raise ValueError(f'Unexpected text directly inside {node.tag}: {child[:80]!r}')
    return result


def raw(node):
    return ''.join(raw(child) if isinstance(child, Node) else child for child in node.children)


def normalized(text):
    return re.sub(r'\s+', ' ', text).strip()


def escape_text(text):
    return re.sub(r'([\\*_`])', r'\\\1', re.sub(r'\s+', ' ', text))


def inline(node):
    result = []
    for child in node.children:
        if isinstance(child, str):
            result.append(escape_text(child))
        elif child.tag == 'strong':
            content = inline(child)
            result.append('**' + content + '**')
        elif child.tag == 'code':
            content = re.sub(r'\s+', ' ', raw(child))
            runs = re.findall(r'`+', content)
            marker = '`' * (max(map(len, runs), default=0) + 1)
            if content.startswith((' ', '`')) or content.endswith((' ', '`')):
                content = ' ' + content + ' '
            result.append(marker + content + marker)
        else:
            raise ValueError(f'Unsupported inline element: {child.tag}')
    return ''.join(result).strip()


def editor_source(node):
    if any(isinstance(child, Node) for child in node.children):
        raise ValueError('Nested markup in Python editor')
    # The HTML textarea parsing algorithm removes one initial newline.
    return raw(node).removeprefix('\n')


def parse_template(source):
    match = re.fullmatch(
        r'\s*{% extends "learn/lesson.html" %}\s*{% block lesson_content %}(.*){% endblock %}\s*',
        source, flags=re.S,
    )
    if match is None:
        raise ValueError('Unexpected Jinja template wrapper')
    body = match.group(1)
    if re.search(r'{[%{#]', body):
        raise ValueError('Unexpected Jinja expression in lesson body')
    parser = LessonParser()
    parser.feed(body)
    return elements(parser.finish())


class Converter:
    def __init__(self):
        self.serial = 0
        self.ids = set()

    def block(self, kind, *, identifier=None, **properties):
        if identifier is None:
            self.serial += 1
            identifier = f'migrated-{self.serial:03d}'
        if identifier in self.ids:
            raise ValueError(f'Duplicate block identifier: {identifier}')
        self.ids.add(identifier)
        return {'id': identifier, 'type': kind, **properties}

    def sequence(self, nodes):
        result, paragraphs = [], []

        def flush():
            if paragraphs:
                result.append(self.block('text', content='\n\n'.join(paragraphs)))
                paragraphs.clear()

        for node in nodes:
            if node.tag == 'p' and not node.attrs:
                content = inline(node)
                if not content:
                    raise ValueError('Empty paragraph')
                # Group adjacent paragraphs, keeping the original boundaries.
                if sum(map(len, paragraphs)) + len(content) + 2 * len(paragraphs) > 32000:
                    flush()
                paragraphs.append(content)
                continue
            flush()
            result.append(self.convert(node))
        flush()
        return result

    def convert(self, node):
        tag = node.tag
        if tag in ('h2', 'h3', 'h4'):
            return self.block('heading', level=int(tag[1]), content=normalized(raw(node)))
        if tag in ('ul', 'ol'):
            items = elements(node)
            if not items or any(item.tag != 'li' for item in items):
                raise ValueError('Unexpected list structure')
            return self.block('list', ordered=tag == 'ol', items=[inline(item) for item in items])
        if tag == 'pre':
            children = elements(node)
            if len(children) != 1 or children[0].tag != 'code':
                raise ValueError('Unexpected static code structure')
            # Legacy preformatted samples include both Python and expected output;
            # do not guess the language or compile intentional error examples.
            return self.block('code', language='text', source=raw(children[0]))
        if tag == 'table':
            groups = elements(node)
            if [child.tag for child in groups] != ['thead', 'tbody']:
                raise ValueError('Unexpected table structure')
            head, body = map(elements, groups)
            if len(head) != 1 or head[0].tag != 'tr':
                raise ValueError('Expected one table header row')
            headers = elements(head[0])
            if any(cell.tag != 'th' for cell in headers):
                raise ValueError('Unexpected header cell')
            rows = []
            for row in body:
                cells = elements(row)
                if row.tag != 'tr' or any(cell.tag != 'td' for cell in cells):
                    raise ValueError('Unexpected table row')
                rows.append([inline(cell) for cell in cells])
            return self.block('table', headers=[inline(cell) for cell in headers], rows=rows)
        if tag == 'div' and node.attrs == {'class': 'learn-activity'}:
            return self.activity(node)
        raise ValueError(f'Unsupported lesson element: {tag}, {node.attrs}')

    def activity(self, node):
        children = elements(node)
        editors = [i for i, child in enumerate(children) if child.tag == 'textarea']
        if len(editors) != 1 or children[0].tag != 'h3':
            raise ValueError('Expected an activity title and exactly one editor')
        index = editors[0]
        editor = children[index]
        identifier = editor.attrs['id']
        title = normalized(raw(children[0]))
        if editor.attrs.get('class') != 'learn-editor':
            raise ValueError(f'Unexpected editor class: {identifier}')
        label = children[index - 1]
        if label.tag != 'label' or label.attrs.get('for') != identifier or normalized(raw(label)) != 'Python':
            raise ValueError(f'Unexpected editor label: {identifier}')
        # Only discard the known UI boilerplate, never instructional content.
        tail = children[index + 1:]
        if ([part.tag for part in tail] != ['p', 'p', 'pre'] or
                [normalized(raw(part)) for part in tail] != ['Run Code', 'Output', 'Ready.'] or
                tail[-1].attrs.get('class') != 'learn-output'):
            raise ValueError(f'Unexpected editor output controls: {identifier}')
        instructions = children[1:index - 1]
        properties = dict(source=editor_source(editor), editable=True, runnable=True,
                          show_line_numbers=True, min_lines=int(editor.attrs['rows']))
        if all(part.tag == 'p' and not part.attrs for part in instructions):
            text = '\n\n'.join(inline(part) for part in instructions)
            if text:
                properties['instructions'] = text
            return self.block('python', identifier=identifier, title=title, **properties)
        # A complex activity may contain lists, tables and static code. Keep
        # them inside a native challenge, in the same order as the source.
        opening = []
        while instructions and instructions[0].tag == 'p' and not instructions[0].attrs:
            opening.append(inline(instructions.pop(0)))
        nested = self.sequence(instructions)
        nested.append(self.block('python', identifier=identifier, **properties))
        return self.block('challenge', title=title,
                          instructions='\n\n'.join(opening) or 'Complete the activity below.', blocks=nested)


def convert_lesson(source, identifier, title, lesson_number):
    sections = parse_template(source)
    if not sections or any(section.tag != 'section' or section.attrs != {'class': 'page-section'} for section in sections):
        raise ValueError('Unexpected lesson section structure')
    converter = Converter()
    blocks = []
    for index, section in enumerate(sections):
        nodes = elements(section)
        if index == 0:
            if (len(nodes) < 3 or nodes[0].tag != 'p' or nodes[0].attrs != {'class': 'eyebrow'} or
                    normalized(raw(nodes[0])) != f'Unit 1 · Lesson {lesson_number}' or
                    nodes[1].tag != 'h2' or normalized(raw(nodes[1])) != title):
                raise ValueError('Unexpected introductory title or lesson number')
            nodes = nodes[2:]  # Native lesson banner already displays both.
        blocks.extend(converter.sequence(nodes))
    document = {'id': identifier, 'blocks': blocks}
    validate_lesson_semantics(document, assets={}, expected_id=identifier)
    audit(source, document)
    return document


def audit(source, document):
    """Independent source inventory: exact starter/static code and block counts."""
    blocks = list(walk_blocks(document))
    original = []
    for match in re.finditer(r'<textarea\b([^>]*)>(.*?)</textarea>', source, re.S):
        attributes, content = match.groups()
        editor_id = re.search(r'\bid="([^"]+)"', attributes).group(1)
        rows = int(re.search(r'\brows="(\d+)"', attributes).group(1))
        original.append((editor_id, html.unescape(content).removeprefix('\n'), rows))
    converted = [(b['id'], b['source'], b['min_lines']) for b in blocks if b['type'] == 'python']
    if original != converted:
        raise ValueError('Interactive editor IDs, source, order or dimensions changed')
    static = [html.unescape(code) for code in re.findall(r'<pre><code>(.*?)</code></pre>', source, re.S)]
    if static != [b['source'] for b in blocks if b['type'] == 'code']:
        raise ValueError('Static examples changed')
    counts = Counter(b['type'] for b in blocks)
    if counts['table'] != len(re.findall(r'<table\b', source)):
        raise ValueError('Table count changed')
    if counts['list'] != len(re.findall(r'<(?:ol|ul)\b', source)):
        raise ValueError('List count changed')
    return counts


def write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def migrate(source, destination):
    source, destination = Path(source), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError(f'Refusing to overwrite published source: {destination}')
    hierarchy = json.loads((ROOT / 'curriculum_format/examples/hierarchy.json').read_text(encoding='utf-8'))
    if hierarchy['id'] != 'betabox-robotics':
        raise ValueError('Unexpected production curriculum ID in hierarchy example')
    course = next(c for c in hierarchy['courses'] if c['id'] == 'robotics-with-python')
    unit = next(u for u in course['units'] if u['id'] == 'python-fundamentals')
    hierarchy['courses'] = [course]
    course['units'] = [unit]
    unit['lessons'] = []
    documents = {}
    for number, (identifier, title, description, *expected) in enumerate(LESSONS, 1):
        path = source / f'lesson{number:02d}.html'
        text = path.read_text(encoding='utf-8')
        document = convert_lesson(text, identifier, title, number)
        counts = audit(text, document)
        actual = [counts[k] for k in ('python', 'code', 'table', 'list')]
        if actual != expected:
            raise ValueError(f'{path}: inventory differs from reviewed branch: {actual} != {expected}')
        documents[lesson_path(course['id'], unit['id'], identifier)] = document
        unit['lessons'].append(dict(id=identifier, slug=identifier, title=title, description=description))
        print(f'{number}. {title}: {counts["python"]} editors, {len(document["blocks"])} top-level blocks, {sum(counts.values())} total blocks')
    # Validate and convert all seven lessons before creating any output files.
    destination.mkdir(parents=True, exist_ok=False)
    write_json(destination / 'hierarchy.json', hierarchy)
    write_json(destination / 'assets.json', [])
    for path, document in documents.items():
        write_json(destination / path, document)
    print(f'MIGRATION OK: {len(documents)} lessons; 82 editors; source: {destination}')
    return hierarchy, documents


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / 'launchpad/templates/learn/python')
    parser.add_argument('--destination', type=Path, default=PUBLISHED)
    args = parser.parse_args(argv)
    migrate(args.source, args.destination)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
