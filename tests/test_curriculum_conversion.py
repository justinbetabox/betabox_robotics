"""Regression coverage for the Unit 1 migration and package builder."""
import tempfile
import unittest
from pathlib import Path

from betabox_robotics import __version__
from betabox_robotics.curriculum_format import build_package, convert_unit1
from betabox_robotics.curriculum_format.semantic_validation import walk_blocks


SAMPLE = '''{% extends "learn/lesson.html" %}
{% block lesson_content %}
<section class="page-section">
<p class="eyebrow">Unit 1 · Lesson 1</p><h2>Example Lesson</h2>
<p>Try <strong>this</strong> with <code>print()</code>.</p>
<p>Keep literal asterisks * and underscores a_b.</p>
<h3>Examples</h3>
<pre><code>print(&quot;&lt;hello&gt;&quot;)
</code></pre>
<table><thead><tr><th>Expression</th></tr></thead><tbody><tr><td><code>2 * 3</code></td></tr></tbody></table>
<div class="learn-activity">
<h3>Simple editor</h3><p>Run it.</p>
<label for="simple"><strong>Python</strong></label>
<textarea class="learn-editor" id="simple" rows="4">
if 2 &lt; 3:
    print("&amp;lt;")</textarea>
<p><button class="button" type="button" disabled>Run Code</button></p><p><strong>Output</strong></p><pre class="learn-output" aria-live="polite">Ready.</pre>
</div>
<div class="learn-activity">
<h3>Complex editor</h3><p>Follow these steps.</p><ol><li>Change the code.</li><li>Run it.</li></ol>
<p>Compare the output.</p><label for="complex"><strong>Python</strong></label>
<textarea class="learn-editor" id="complex" rows="6">
print(2 + 2)</textarea>
<p><button class="button" type="button" disabled>Run Code</button></p><p><strong>Output</strong></p><pre class="learn-output" aria-live="polite">Ready.</pre>
</div>
</section>
{% endblock %}
'''


def convert(sample=SAMPLE):
    return convert_unit1.convert_lesson(sample, 'example-lesson', 'Example Lesson', 1)


class ConversionTests(unittest.TestCase):
    def test_preserves_source_and_order(self):
        document = convert()
        blocks = list(walk_blocks(document))
        editors = [b for b in blocks if b['type'] == 'python']
        self.assertEqual([b['id'] for b in editors], ['simple', 'complex'])
        self.assertEqual(editors[0]['source'], 'if 2 < 3:\n    print("&lt;")')
        self.assertEqual(editors[0]['min_lines'], 4)
        self.assertEqual(editors[1]['source'], 'print(2 + 2)')
        self.assertEqual(next(b for b in blocks if b['type'] == 'code')['source'], 'print("<hello>")\n')

    def test_preserves_native_content(self):
        blocks = convert()['blocks']
        self.assertEqual(blocks[0]['content'], 'Try **this** with `print()`.\n\nKeep literal asterisks \\* and underscores a\\_b.')
        self.assertEqual(next(b for b in blocks if b['type'] == 'table')['rows'], [['`2 * 3`']])
        challenge = next(b for b in blocks if b['type'] == 'challenge')
        self.assertEqual(challenge['instructions'], 'Follow these steps.')
        self.assertEqual([b['type'] for b in challenge['blocks']], ['list', 'text', 'python'])
        self.assertEqual(challenge['blocks'][0]['items'], ['Change the code.', 'Run it.'])

    def test_rejects_unknown_markup(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported source tag'):
            convert(SAMPLE.replace('<h3>Examples</h3>', '<h3>Examples</h3><img src="a">'))

    def test_rejects_unexpected_editor_tail(self):
        with self.assertRaisesRegex(ValueError, 'Unexpected editor output controls'):
            convert(SAMPLE.replace('<p><strong>Output</strong></p>', '<p>Do not omit this instruction.</p>', 1))

    def test_rejects_duplicate_editor_id(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate block identifier'):
            convert(SAMPLE.replace('id="complex"', 'id="simple"').replace('for="complex"', 'for="simple"'))

    def test_reviewed_unit_sources(self):
        # The migration is a one-time operation; this test verifies the original
        # seven integrated templates while they remain in the repository.
        source = convert_unit1.ROOT / 'launchpad/templates/learn/python'
        for number, (identifier, title, _, *expected) in enumerate(convert_unit1.LESSONS, 1):
            with self.subTest(lesson=identifier):
                text = (source / f'lesson{number:02d}.html').read_text(encoding='utf-8')
                document = convert_unit1.convert_lesson(text, identifier, title, number)
                counts = convert_unit1.audit(text, document)
                self.assertEqual([counts[k] for k in ('python', 'code', 'table', 'list')], expected)


class PackageBuilderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        item = dict(id='example-lesson', slug='example-lesson', title='Example Lesson', description='Practice Python.')
        unit = dict(id='python-fundamentals', slug='python', title='Python Fundamentals', description='Learn Python.', lessons=[item])
        course = dict(id='robotics-with-python', slug='robotics-with-python', title='Robotics with Python', description='Learn robotics.', units=[unit])
        hierarchy = dict(id='conversion-test', title='Conversion Test', description='Testing migration.', courses=[course])
        convert_unit1.write_json(self.source / 'hierarchy.json', hierarchy)
        convert_unit1.write_json(self.source / 'assets.json', [])
        convert_unit1.write_json(self.source / 'courses/robotics-with-python/units/python-fundamentals/lessons/example-lesson.json', convert())

    def build(self, name):
        output = self.root / name
        build_package.build_package(self.source, output, version='1.0.0',
                                    minimum_sdk_version=__version__, sdk_version=__version__)
        return output

    def test_deterministic_validated_build(self):
        first = self.build('first.betabox')
        second = self.build('second.betabox')
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_does_not_overwrite_existing_package(self):
        output = self.build('first.betabox')
        original = output.read_bytes()
        with self.assertRaisesRegex(ValueError, 'new .betabox'):
            self.build('first.betabox')
        self.assertEqual(output.read_bytes(), original)

    def test_rejects_extra_source_file(self):
        (self.source / 'unexpected.txt').write_text('not part of the package')
        with self.assertRaisesRegex(ValueError, 'Unexpected or missing source files'):
            self.build('bad.betabox')
        self.assertFalse((self.root / 'bad.betabox').exists())


if __name__ == '__main__':
    unittest.main()
