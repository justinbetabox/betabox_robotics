"""Tests for production curriculum storage paths."""

import tempfile
import unittest

from pathlib import Path

from betabox_robotics.curriculum_format.storage import (
    CURRICULUM_ROOT,
    CurriculumStorage,
    validate_identifier,
    validate_version,
)


class CurriculumStorageTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = (
            Path(temporary.name) / "curriculum"
        )

        self.storage = CurriculumStorage(self.root)

    def test_default_root(self):
        self.assertEqual(
            CurriculumStorage().root,
            Path("/var/lib/betabox-curriculum"),
        )

        self.assertEqual(
            CurriculumStorage().root,
            CURRICULUM_ROOT,
        )

    def test_storage_directories(self):
        self.assertEqual(
            self.storage.installed,
            self.root / "installed",
        )

        self.assertEqual(
            self.storage.staging,
            self.root / "staging",
        )

        self.assertEqual(
            self.storage.installation_lock,
            self.root / "staging/installation.lock",
        )

    def test_release_paths(self):
        expected = (
            self.root
            / "installed"
            / "betabox-robotics"
        )

        self.assertEqual(
            self.storage.curriculum_directory(
                "betabox-robotics"
            ),
            expected,
        )

        self.assertEqual(
            self.storage.versions_directory(
                "betabox-robotics"
            ),
            expected / "versions",
        )

        self.assertEqual(
            self.storage.version_directory(
                "betabox-robotics",
                "1.0.0",
            ),
            expected / "versions/1.0.0",
        )

        self.assertEqual(
            self.storage.manifest_path(
                "betabox-robotics",
                "1.0.0",
            ),
            expected / "versions/1.0.0/manifest.json",
        )

        self.assertEqual(
            self.storage.active_record(
                "betabox-robotics"
            ),
            expected / "active.json",
        )

    def test_valid_identifiers(self):
        for value in (
            "a",
            "robotics-with-python",
            "betabox-robotics",
            "curriculum-123",
            "a" * 80,
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    validate_identifier(value),
                    value,
                )

    def test_invalid_identifiers(self):
        for value in (
            "",
            ".",
            "..",
            "../teacher",
            "/etc",
            "folder/name",
            "folder\\name",
            "Uppercase",
            "contains spaces",
            "-leading",
            "trailing-",
            "double--hyphen",
            "a" * 81,
            "name\n",
            None,
            123,
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_identifier(value)

                with self.assertRaises(ValueError):
                    self.storage.curriculum_directory(
                        value
                    )

    def test_valid_versions(self):
        for value in (
            "0.0.0",
            "1.0.0",
            "1.10.2",
            "2026.12.13",
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    validate_version(value),
                    value,
                )

    def test_invalid_versions(self):
        for value in (
            "",
            ".",
            "..",
            "../1.0.0",
            "/1.0.0",
            "v1.0.0",
            "1.0",
            "1.0.0.0",
            "01.0.0",
            "1.01.0",
            "1.0.01",
            "1.0.0-beta",
            "1.0.0\n",
            "1" * 256 + ".0.0",
            None,
            1,
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_version(value)

                with self.assertRaises(ValueError):
                    self.storage.version_directory(
                        "betabox-robotics",
                        value,
                    )

    def test_unsafe_storage_root(self):
        for path in (
            Path("relative"),
            Path("/var/lib/../unsafe"),
        ):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    CurriculumStorage(path)

    def test_path_construction_has_no_side_effects(self):
        self.storage.active_record(
            "betabox-robotics"
        )

        self.storage.manifest_path(
            "betabox-robotics",
            "1.0.0",
        )

        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
