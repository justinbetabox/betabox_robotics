"""Semantic regression tests for the curriculum format."""

import json
import unittest

from copy import deepcopy
from pathlib import Path

from curriculum_format.semantic_validation import (
    SemanticValidationError,
    iter_lessons,
    lesson_path,
    validate_manifest_semantics,
    validate_lesson_semantics,
    validate_curriculum_documents,
)


ROOT = Path(__file__).resolve().parents[1]


def example(name):
    return json.loads(
        (ROOT / "examples" / name).read_text(
            encoding="utf-8"
        )
    )


def reference_documents():
    hierarchy = example("hierarchy.json")

    lessons = {}

    for course, unit, lesson in iter_lessons(hierarchy):
        path = lesson_path(
            course["id"],
            unit["id"],
            lesson["id"],
        )

        lessons[path] = {
            "id": lesson["id"],
            "blocks": [
                {
                    "id": "example",
                    "type": "divider",
                }
            ],
        }

        if lesson["id"] == "using-your-car":
            lessons[path]["blocks"] = (
                example("lesson.json")["blocks"]
                + example("media-blocks.json")
                + example("activity-blocks.json")
            )

    asset_specs = [
        ("car-top-view", "images", "webp", "image/webp"),
        ("ultrasonic-sensor", "images", "png", "image/png"),
        ("driving-demonstration", "videos", "mp4", "video/mp4"),
        ("driving-captions", "captions", "vtt", "text/vtt"),
        ("robot-greeting", "audio", "mp3", "audio/mpeg"),
        ("driving-starter-code", "downloads", "py", "text/x-python"),
    ]

    assets = [
        {
            "id": asset_id,
            "path": (
                f"assets/{category}/{asset_id}.{extension}"
            ),
            "media_type": media_type,
        }
        for asset_id, category, extension, media_type
        in asset_specs
    ]

    paths = list(lessons) + [
        asset["path"] for asset in assets
    ]

    manifest = {
        "format_version": "1.0.0",
        "curriculum_version": "1.0.0",
        "package_type": "student-curriculum",
        "compatibility": {
            "platform_id": "betabox-robotics",
            "minimum_sdk_version": "0.1.0",
            "maximum_sdk_version_exclusive": "0.10.0",
        },
        "curriculum": hierarchy,
        "assets": assets,
        "files": [
            {
                "path": path,
                "size_bytes": 1024,
                "sha256": "0" * 64,
            }
            for path in paths
        ],
    }

    return manifest, lessons


def make_lesson(*blocks):
    return {
        "id": "test-lesson",
        "blocks": list(blocks),
    }


def divider(block_id):
    return {
        "id": block_id,
        "type": "divider",
    }


class CurriculumSemanticTests(unittest.TestCase):

    def setUp(self):
        self.manifest, self.lessons = reference_documents()

        self.assets = validate_manifest_semantics(
            self.manifest
        )

    def validate_lesson(self, document):
        validate_lesson_semantics(
            document,
            assets=self.assets,
        )

    def test_complete_reference_documents(self):
        validate_curriculum_documents(
            self.manifest,
            self.lessons,
            sdk_version="0.9.0",
        )

    def test_scoped_hierarchy_uniqueness(self):
        for level in ("courses", "units", "lessons"):
            for field in ("id", "slug"):
                with self.subTest(level=level, field=field):
                    manifest = deepcopy(self.manifest)

                    courses = manifest["curriculum"]["courses"]

                    collections = {
                        "courses": courses,
                        "units": courses[0]["units"],
                        "lessons": courses[0]["units"][0]["lessons"],
                    }

                    collection = collections[level]

                    duplicate = deepcopy(collection[0])

                    other = (
                        "slug" if field == "id" else "id"
                    )

                    duplicate[other] = "different-identifier"

                    collection.append(duplicate)

                    with self.assertRaises(
                        SemanticValidationError
                    ):
                        validate_manifest_semantics(manifest)

    def test_sdk_compatibility(self):
        for version in ("0.1.0", "0.9.0", "0.9.99"):
            validate_manifest_semantics(
                self.manifest,
                sdk_version=version,
            )

        for version in ("0.0.9", "0.10.0", "1.0.0"):
            with self.subTest(version=version):
                with self.assertRaises(
                    SemanticValidationError
                ):
                    validate_manifest_semantics(
                        self.manifest,
                        sdk_version=version,
                    )

        self.manifest["compatibility"][
            "maximum_sdk_version_exclusive"
        ] = "0.1.0"

        with self.assertRaises(SemanticValidationError):
            validate_manifest_semantics(self.manifest)

    def test_incompatible_platform(self):
        with self.assertRaises(SemanticValidationError):
            validate_manifest_semantics(
                self.manifest,
                platform_id="different-platform",
            )

    def test_asset_definitions(self):
        cases = [
            {"media_type": "image/png"},
            {"path": "assets/images/different-name.webp"},
            {"path": "assets/videos/car-top-view.webp"},
        ]

        for changes in cases:
            with self.subTest(changes=changes):
                manifest = deepcopy(self.manifest)

                manifest["assets"][0].update(changes)

                with self.assertRaises(
                    SemanticValidationError
                ):
                    validate_manifest_semantics(manifest)

        manifest = deepcopy(self.manifest)

        manifest["assets"].append(
            deepcopy(manifest["assets"][0])
        )

        with self.assertRaises(SemanticValidationError):
            validate_manifest_semantics(manifest)

    def test_file_inventory(self):
        missing = deepcopy(self.manifest)
        missing["files"].pop()

        duplicate = deepcopy(self.manifest)
        duplicate["files"].append(
            deepcopy(duplicate["files"][0])
        )

        unexpected = deepcopy(self.manifest)
        unexpected["files"].append({
            "path": "assets/images/unexpected.webp",
            "size_bytes": 1024,
            "sha256": "0" * 64,
        })

        oversized = deepcopy(self.manifest)
        oversized["files"][0]["size_bytes"] = (
            1024 * 1024 + 1
        )

        for name, candidate in (
            ("missing", missing),
            ("duplicate", duplicate),
            ("unexpected", unexpected),
            ("oversized", oversized),
        ):
            with self.subTest(case=name):
                with self.assertRaises(
                    SemanticValidationError
                ):
                    validate_manifest_semantics(candidate)

    def test_lesson_document_completeness(self):
        missing = deepcopy(self.lessons)
        missing.pop(next(iter(missing)))

        extra = deepcopy(self.lessons)
        extra["unexpected.json"] = make_lesson(
            divider("extra")
        )

        mismatch = deepcopy(self.lessons)

        first = next(iter(mismatch))

        mismatch[first]["id"] = "incorrect-lesson-id"

        for name, documents in (
            ("missing", missing),
            ("extra", extra),
            ("mismatch", mismatch),
        ):
            with self.subTest(case=name):
                with self.assertRaises(
                    SemanticValidationError
                ):
                    validate_curriculum_documents(
                        self.manifest,
                        documents,
                    )

    def test_nested_block_uniqueness(self):
        document = make_lesson(
            divider("shared-id"),
            {
                "id": "container",
                "type": "collapsible",
                "title": "Example",
                "blocks": [
                    divider("shared-id")
                ],
            },
        )

        with self.assertRaises(SemanticValidationError):
            self.validate_lesson(document)

    def test_activity_semantics(self):
        invalid = [
            {
                "id": "bad-table",
                "type": "table",
                "headers": ["A", "B"],
                "rows": [["Only one cell"]],
            },
            {
                "id": "bad-checklist",
                "type": "checklist",
                "items": [
                    {"id": "same", "content": "First"},
                    {"id": "same", "content": "Second"},
                ],
            },
            {
                "id": "bad-quiz",
                "type": "quiz",
                "prompt": "Example?",
                "choices": [
                    {"id": "same", "content": "First"},
                    {"id": "same", "content": "Second"},
                ],
            },
        ]

        for block in invalid:
            with self.subTest(block=block["id"]):
                with self.assertRaises(
                    SemanticValidationError
                ):
                    self.validate_lesson(
                        make_lesson(block)
                    )

    def test_container_depth(self):
        def nested(levels):
            block = divider("leaf")

            for index in range(levels):
                block = {
                    "id": f"container-{index}",
                    "type": "collapsible",
                    "title": "Nested",
                    "blocks": [block],
                }

            return make_lesson(block)

        self.validate_lesson(nested(3))

        with self.assertRaises(SemanticValidationError):
            self.validate_lesson(nested(4))

    def test_total_block_count(self):
        columns = [
            {
                "blocks": [
                    divider(f"block-{column}-{index}")
                    for index in range(count)
                ],
            }
            for column, count in enumerate(
                (166, 166, 167)
            )
        ]

        document = make_lesson({
            "id": "layout",
            "type": "columns",
            "columns": columns,
        })

        # 499 child blocks plus one columns block.
        self.validate_lesson(document)

        columns[0]["blocks"].append(
            divider("one-too-many")
        )

        with self.assertRaises(SemanticValidationError):
            self.validate_lesson(document)

    def test_python_utf8_byte_limit(self):
        block = {
            "id": "python-source",
            "type": "python",
            "source": "é" * 32768,
        }

        self.validate_lesson(make_lesson(block))

        block["source"] += "é"

        with self.assertRaises(SemanticValidationError):
            self.validate_lesson(make_lesson(block))

    def test_asset_references(self):
        invalid = [
            {
                "id": "missing-image",
                "type": "image",
                "asset_id": "nonexistent",
                "alt": "Example",
            },
            {
                "id": "wrong-media",
                "type": "image",
                "asset_id": "robot-greeting",
                "alt": "Example",
            },
            {
                "id": "wrong-poster",
                "type": "video",
                "asset_id": "driving-demonstration",
                "poster_asset_id": "robot-greeting",
            },
            {
                "id": "wrong-captions",
                "type": "video",
                "asset_id": "driving-demonstration",
                "captions_asset_id": "car-top-view",
            },
            {
                "id": "wrong-download",
                "type": "download",
                "asset_id": "car-top-view",
                "label": "Download",
            },
        ]

        for block in invalid:
            with self.subTest(block=block["id"]):
                with self.assertRaises(
                    SemanticValidationError
                ):
                    self.validate_lesson(
                        make_lesson(block)
                    )


if __name__ == "__main__":
    unittest.main()
