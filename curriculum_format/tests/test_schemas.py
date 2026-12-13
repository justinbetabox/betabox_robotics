"""Structural regression tests for the curriculum format."""

import json
import unittest

from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator

from curriculum_format.schema_validation import (
    SCHEMA_PREFIX,
    get_validator,
    load_schemas,
)


ROOT = Path(__file__).resolve().parents[1]


def example(name):
    return json.loads(
        (ROOT / "examples" / name).read_text(
            encoding="utf-8"
        )
    )


def reference_manifest():
    hierarchy = example("hierarchy.json")

    files = []

    for course in hierarchy["courses"]:
        for unit in course["units"]:
            for lesson in unit["lessons"]:
                path = (
                    f"courses/{course['id']}/units/"
                    f"{unit['id']}/lessons/"
                    f"{lesson['id']}.json"
                )

                files.append({
                    "path": path,
                    "size_bytes": 1024,
                    "sha256": "0" * 64,
                })

    return {
        "format_version": "1.0.0",
        "curriculum_version": "1.0.0",
        "package_type": "student-curriculum",
        "compatibility": {
            "platform_id": "betabox-robotics",
            "minimum_sdk_version": "0.0.0",
        },
        "curriculum": hierarchy,
        "assets": [],
        "files": files,
    }


class CurriculumSchemaTests(unittest.TestCase):

    def test_all_schemas(self):
        schemas, _ = load_schemas()

        expected = {
            f"{SCHEMA_PREFIX}{name}"
            for name in (
                "common",
                "hierarchy",
                "blocks",
                "manifest",
                "lesson",
            )
        }

        self.assertEqual(set(schemas), expected)

    def test_identifiers_and_versions(self):
        _, registry = load_schemas()

        cases = {
            "identifier": {
                "valid": [
                    "betabox-robotics",
                    "lesson-01",
                    "a",
                    "a" * 80,
                ],
                "invalid": [
                    "",
                    "Python",
                    "lesson_01",
                    "lesson 01",
                    "-lesson",
                    "lesson-",
                    "lesson--01",
                    "../lesson",
                    "lesson\n",
                    "a" * 81,
                ],
            },
            "version": {
                "valid": [
                    "0.0.0",
                    "1.0.0",
                    "12.34.56",
                ],
                "invalid": [
                    "1.0",
                    "v1.0.0",
                    "01.0.0",
                    "latest",
                    "1.0.0-beta",
                    "1.0.0\n",
                ],
            },
        }

        for name, values in cases.items():
            validator = Draft202012Validator(
                {
                    "$ref": (
                        f"{SCHEMA_PREFIX}common"
                        f"#/$defs/{name}"
                    )
                },
                registry=registry,
            )

            for value in values["valid"]:
                with self.subTest(
                    definition=name,
                    value=value,
                ):
                    self.assertTrue(
                        validator.is_valid(value)
                    )

            for value in values["invalid"]:
                with self.subTest(
                    definition=name,
                    value=value,
                ):
                    self.assertFalse(
                        validator.is_valid(value)
                    )

    def test_hierarchy(self):
        validator = get_validator("hierarchy")

        hierarchy = example("hierarchy.json")

        validator.validate(hierarchy)

        invalid = deepcopy(hierarchy)
        invalid["courses"] = []

        self.assertFalse(
            validator.is_valid(invalid)
        )

    def test_all_block_types(self):
        validator = get_validator("blocks")

        blocks = (
            example("lesson.json")["blocks"]
            + example("media-blocks.json")
            + example("activity-blocks.json")
        )

        observed_types = {
            block["type"]
            for block in blocks
        }

        self.assertEqual(len(observed_types), 18)

        for block in blocks:
            with self.subTest(
                block=block["id"]
            ):
                validator.validate(block)

    def test_invalid_blocks(self):
        validator = get_validator("blocks")

        invalid = [
            {
                "id": "invalid",
                "type": "javascript",
            },
            {
                "id": "invalid",
                "type": "html",
            },
            {
                "id": "invalid",
                "type": "python",
            },
            {
                "id": "invalid",
                "type": "python",
                "source": "",
                "memory_limit": 1024,
            },
            {
                "id": "invalid",
                "type": "image",
                "asset_id": "../image",
                "alt": "Image",
            },
            {
                "id": "invalid",
                "type": "image",
                "asset_id": "image",
            },
            {
                "id": "invalid",
                "type": "video",
                "asset_id": "video",
                "autoplay": True,
            },
            {
                "id": "invalid",
                "type": "heading",
                "level": 1,
                "content": "Heading",
            },
            {
                "id": "invalid",
                "type": "list",
                "ordered": True,
                "items": [],
            },
            {
                "id": "invalid",
                "type": "divider",
                "style": "display: none",
            },
            {
                "id": "invalid",
                "type": "collapsible",
                "title": "Invalid nested content",
                "blocks": [
                    {
                        "id": "nested-invalid",
                        "type": "javascript",
                    }
                ],
            },
        ]

        for block in invalid:
            with self.subTest(block=block):
                self.assertFalse(
                    validator.is_valid(block)
                )

    def test_lesson_document(self):
        validator = get_validator("lesson")

        lesson = example("lesson.json")

        validator.validate(lesson)

        combined = {
            "id": lesson["id"],
            "blocks": (
                lesson["blocks"]
                + example("media-blocks.json")
                + example("activity-blocks.json")
            ),
        }

        validator.validate(combined)

        invalid = [
            {
                "id": "lesson",
                "blocks": [],
            },
            {
                "blocks": lesson["blocks"],
            },
            {
                "id": "lesson",
                "blocks": lesson["blocks"],
                "title": "Duplicated title",
            },
            {
                "id": "lesson",
                "blocks": [
                    {"id": "invalid", "type": "html"}
                ],
            },
            {
                "id": "lesson",
                "blocks": lesson["blocks"] * 29,
            },
        ]

        for document in invalid:
            with self.subTest(
                document_id=document.get("id"),
                block_count=len(
                    document.get("blocks", [])
                ),
            ):
                self.assertFalse(
                    validator.is_valid(document)
                )

    def test_manifest(self):
        validator = get_validator("manifest")

        manifest = reference_manifest()

        validator.validate(manifest)

        invalid = deepcopy(manifest)
        invalid["format_version"] = "2.0.0"

        self.assertFalse(
            validator.is_valid(invalid)
        )

        invalid = deepcopy(manifest)
        invalid["files"][0]["path"] = "/etc/passwd"

        self.assertFalse(
            validator.is_valid(invalid)
        )

        invalid = deepcopy(manifest)
        invalid["files"][0]["sha256"] = "invalid"

        self.assertFalse(
            validator.is_valid(invalid)
        )

        invalid = deepcopy(manifest)
        invalid["teacher_solutions"] = []

        self.assertFalse(
            validator.is_valid(invalid)
        )


if __name__ == "__main__":
    unittest.main()
