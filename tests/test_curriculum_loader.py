"""Regression tests for Launchpad reference curriculum loading."""

import tempfile
import unittest
import zipfile

from pathlib import Path

from betabox_robotics import __version__

from betabox_robotics.launchpad.curriculum import (
    CurriculumLoadError,
    load_reference_curriculum,
)

from betabox_robotics.launchpad.curriculum.loader import (
    REFERENCE_PACKAGE,
    parse_json,
)

from betabox_robotics.curriculum_format.semantic_validation import (
    walk_blocks,
)


class CurriculumLoaderTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.curriculum = load_reference_curriculum(
            sdk_version=__version__,
        )

    def test_reference_metadata(self):
        curriculum = self.curriculum

        self.assertEqual(
            curriculum.id,
            "betabox-format-reference",
        )

        self.assertEqual(curriculum.version, "1.0.0")
        self.assertEqual(curriculum.lesson_count, 5)
        self.assertEqual(curriculum.asset_count, 6)

    def test_course_lookup(self):
        course = self.curriculum.get_course(
            "robotics-with-python"
        )

        self.assertIsNotNone(course)
        self.assertEqual(len(course["units"]), 2)

    def test_unit_lookup(self):
        unit = self.curriculum.get_unit(
            "robotics-with-python",
            "python",
        )

        self.assertIsNotNone(unit)

        self.assertEqual(
            unit["title"],
            "Python Fundamentals",
        )

    def test_first_lesson_navigation(self):
        selection = self.curriculum.get_lesson(
            "robotics-with-python",
            "car",
            "using-your-car",
        )

        self.assertIsNotNone(selection)
        self.assertEqual(selection.course_number, 1)
        self.assertEqual(selection.unit_number, 2)
        self.assertEqual(selection.lesson_number, 1)
        self.assertIsNone(selection.previous_lesson)

        self.assertEqual(
            selection.next_lesson["id"],
            "driving-and-steering",
        )

    def test_last_lesson_navigation(self):
        selection = self.curriculum.get_lesson(
            "robotics-with-python",
            "car",
            "driving-and-steering",
        )

        self.assertIsNotNone(selection)
        self.assertEqual(selection.lesson_number, 2)
        self.assertIsNone(selection.next_lesson)

        self.assertEqual(
            selection.previous_lesson["id"],
            "using-your-car",
        )

    def test_missing_navigation(self):
        self.assertIsNone(
            self.curriculum.get_course("missing")
        )

        self.assertIsNone(
            self.curriculum.get_unit(
                "robotics-with-python",
                "missing",
            )
        )

        self.assertIsNone(
            self.curriculum.get_lesson(
                "robotics-with-python",
                "car",
                "missing",
            )
        )

    def test_all_block_types(self):
        selection = self.curriculum.get_lesson(
            "robotics-with-python",
            "car",
            "using-your-car",
        )

        observed = {
            block["type"]
            for block in walk_blocks(
                selection.document
            )
        }

        self.assertEqual(len(observed), 18)

    def test_asset_lookup(self):
        asset = self.curriculum.get_asset(
            "car-top-view"
        )

        self.assertIsNotNone(asset)

        self.assertEqual(
            asset["media_type"],
            "image/webp",
        )

        self.assertIsNone(
            self.curriculum.get_asset("missing")
        )

    def test_document_isolation(self):
        selection = self.curriculum.get_lesson(
            "robotics-with-python",
            "car",
            "using-your-car",
        )

        selection.document["blocks"].clear()

        fresh = self.curriculum.get_lesson(
            "robotics-with-python",
            "car",
            "using-your-car",
        )

        self.assertGreater(
            len(fresh.document["blocks"]),
            0,
        )

    def test_corrupted_payload(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "corrupted.betabox"

            with (
                zipfile.ZipFile(REFERENCE_PACKAGE) as original,
                zipfile.ZipFile(path, "w") as modified,
            ):
                for name in original.namelist():
                    data = original.read(name)

                    if name == "assets/images/car-top-view.webp":
                        data = bytes([data[0] ^ 1]) + data[1:]

                    modified.writestr(name, data)

            with self.assertRaisesRegex(
                CurriculumLoadError,
                "SHA-256 mismatch",
            ):
                load_reference_curriculum(
                    sdk_version=__version__,
                    path=path,
                )

    def test_unexpected_payload(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "unexpected.betabox"

            with (
                zipfile.ZipFile(REFERENCE_PACKAGE) as original,
                zipfile.ZipFile(path, "w") as modified,
            ):
                for name in original.namelist():
                    modified.writestr(
                        name,
                        original.read(name),
                    )

                modified.writestr(
                    "unexpected.txt",
                    "Unexpected file.",
                )

            with self.assertRaisesRegex(
                CurriculumLoadError,
                "inventory does not match",
            ):
                load_reference_curriculum(
                    sdk_version=__version__,
                    path=path,
                )

    def test_invalid_json(self):
        for data in (
            b'{"id": "first", "id": "second"}',
            b'{"value": NaN}',
            b'{"value": Infinity}',
        ):
            with self.subTest(data=data):
                with self.assertRaises(
                    CurriculumLoadError
                ):
                    parse_json(data)


    def test_renderer_test_lab(self):
        selection = self.curriculum.get_lesson(
            "robotics-with-python",
            "python",
            "renderer-test-lab",
        )

        self.assertIsNotNone(selection)

        self.assertEqual(
            selection.lesson["title"],
            "Renderer Test Lab",
        )

        self.assertEqual(selection.lesson_number, 3)
        self.assertIsNone(selection.next_lesson)

        self.assertEqual(
            selection.previous_lesson["id"],
            "variables-and-values",
        )

        observed = {
            block["type"]
            for block in walk_blocks(selection.document)
        }

        self.assertTrue({
            "table",
            "columns",
            "python",
            "challenge",
            "collapsible",
            "quiz",
            "question",
            "checklist",
            "image",
            "video",
            "audio",
            "download",
        }.issubset(observed))


if __name__ == "__main__":
    unittest.main()
