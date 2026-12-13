"""Semantic validation for Betabox curriculum documents."""

import re

from .schema_validation import (
    validate_manifest as validate_manifest_schema,
    validate_lesson as validate_lesson_schema,
)


MIB = 1024 * 1024

PLATFORM_ID = "betabox-robotics"

MAX_BLOCKS_PER_LESSON = 500
MAX_CONTAINER_DEPTH = 3
MAX_TOP_LEVEL_BLOCKS = 200
MAX_SOURCE_BYTES = 64 * 1024

MAX_PAYLOAD_BYTES = 512 * MIB

ASSET_TYPES = {
    "images": {
        "webp": "image/webp",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
    },
    "videos": {
        "mp4": "video/mp4",
        "webm": "video/webm",
    },
    "audio": {
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "ogg": "audio/ogg",
    },
    "captions": {
        "vtt": "text/vtt",
    },
    "downloads": {
        "pdf": "application/pdf",
        "txt": "text/plain",
        "py": "text/x-python",
        "csv": "text/csv",
        "json": "application/json",
    },
}

FILE_LIMITS = {
    "lessons": 1 * MIB,
    "images": 16 * MIB,
    "videos": 128 * MIB,
    "audio": 32 * MIB,
    "captions": 1 * MIB,
    "downloads": 32 * MIB,
}

CONTAINER_TYPES = (
    "challenge",
    "collapsible",
    "columns",
)


class SemanticValidationError(ValueError):
    """Curriculum content violates a semantic requirement."""


def require(condition, message):
    if not condition:
        raise SemanticValidationError(message)


def require_unique(items, field, scope):
    seen = set()

    for item in items:
        value = item[field]

        require(
            value not in seen,
            f"{scope}: duplicate {field} {value!r}",
        )

        seen.add(value)


def version_key(value):
    """Return a numeric ordering key for stable versions."""

    pattern = (
        r"(?:0|[1-9][0-9]*)"
        r"(?:\.(?:0|[1-9][0-9]*)){2}"
    )

    require(
        isinstance(value, str)
        and re.fullmatch(pattern, value) is not None,
        f"Invalid version: {value!r}",
    )

    return tuple(
        (len(part), part)
        for part in value.split(".")
    )


def lesson_path(course_id, unit_id, lesson_id):
    return (
        f"courses/{course_id}/units/"
        f"{unit_id}/lessons/{lesson_id}.json"
    )


def iter_lessons(curriculum):
    for course in curriculum["courses"]:
        for unit in course["units"]:
            for lesson in unit["lessons"]:
                yield course, unit, lesson


def validate_compatibility(
    compatibility,
    *,
    platform_id=PLATFORM_ID,
    sdk_version=None,
):
    require(
        compatibility["platform_id"] == platform_id,
        "Curriculum targets a different platform.",
    )

    minimum = version_key(
        compatibility["minimum_sdk_version"]
    )

    maximum_value = compatibility.get(
        "maximum_sdk_version_exclusive"
    )

    maximum = (
        version_key(maximum_value)
        if maximum_value is not None
        else None
    )

    if maximum is not None:
        require(
            maximum > minimum,
            "Maximum SDK version must exceed minimum.",
        )

    if sdk_version is not None:
        current = version_key(sdk_version)

        require(
            current >= minimum,
            f"SDK {sdk_version} is below the minimum.",
        )

        if maximum is not None:
            require(
                current < maximum,
                f"SDK {sdk_version} exceeds the supported range.",
            )


def validate_hierarchy(curriculum):
    courses = curriculum["courses"]

    require_unique(courses, "id", "Curriculum courses")
    require_unique(courses, "slug", "Curriculum courses")

    for course in courses:
        units = course["units"]
        scope = f"Course {course['id']}"

        require_unique(units, "id", scope)
        require_unique(units, "slug", scope)

        for unit in units:
            lessons = unit["lessons"]
            scope = f"Unit {course['id']}/{unit['id']}"

            require_unique(lessons, "id", scope)
            require_unique(lessons, "slug", scope)


def validate_assets(assets):
    require_unique(assets, "id", "Curriculum assets")
    require_unique(assets, "path", "Curriculum assets")

    result = {}

    for asset in assets:
        path = asset["path"]
        _, category, filename = path.split("/")

        extension = filename.rsplit(".", 1)[1]

        expected_type = ASSET_TYPES.get(
            category, {}
        ).get(extension)

        require(
            expected_type is not None,
            f"Invalid asset category or extension: {path}",
        )

        require(
            asset["media_type"] == expected_type,
            f"Asset media type mismatch: {path}",
        )

        expected_path = (
            f"assets/{category}/"
            f"{asset['id']}.{extension}"
        )

        require(
            path == expected_path,
            f"Noncanonical asset path: {path}",
        )

        result[asset["id"]] = asset

    return result


def validate_manifest_semantics(
    manifest,
    *,
    platform_id=PLATFORM_ID,
    sdk_version=None,
):
    """Validate manifest structure and internal relationships."""

    validate_manifest_schema(manifest)

    validate_compatibility(
        manifest["compatibility"],
        platform_id=platform_id,
        sdk_version=sdk_version,
    )

    curriculum = manifest["curriculum"]

    validate_hierarchy(curriculum)

    assets = validate_assets(manifest["assets"])

    expected_files = {}

    for course, unit, lesson in iter_lessons(curriculum):
        path = lesson_path(
            course["id"],
            unit["id"],
            lesson["id"],
        )

        expected_files[path] = FILE_LIMITS["lessons"]

    for asset in assets.values():
        path = asset["path"]
        category = path.split("/")[1]

        expected_files[path] = FILE_LIMITS[category]

    require_unique(
        manifest["files"],
        "path",
        "File inventory",
    )

    inventory = {
        entry["path"]: entry
        for entry in manifest["files"]
    }

    missing = set(expected_files) - set(inventory)
    unexpected = set(inventory) - set(expected_files)

    require(
        not missing,
        f"Missing inventory files: {sorted(missing)}",
    )

    require(
        not unexpected,
        f"Unexpected inventory files: {sorted(unexpected)}",
    )

    total_bytes = 0

    for path, entry in inventory.items():
        size = entry["size_bytes"]
        limit = expected_files[path]

        require(
            size <= limit,
            f"File exceeds size limit: {path}",
        )

        total_bytes += size

    require(
        total_bytes <= MAX_PAYLOAD_BYTES,
        "Curriculum payload exceeds total size limit.",
    )

    return assets


def walk_blocks(document):
    """Bounded iterative traversal before schema validation."""

    require(
        isinstance(document, dict),
        "Lesson must be an object.",
    )

    root = document.get("blocks")

    require(
        isinstance(root, list),
        "Lesson blocks must be an array.",
    )

    require(
        len(root) <= MAX_TOP_LEVEL_BLOCKS,
        "Too many top-level blocks.",
    )

    stack = [(block, 0) for block in reversed(root)]
    count = 0

    while stack:
        block, depth = stack.pop()

        count += 1

        require(
            count <= MAX_BLOCKS_PER_LESSON,
            "Lesson exceeds total block count limit.",
        )

        require(
            isinstance(block, dict),
            "Every block must be an object.",
        )

        kind = block.get("type")

        yield block

        if kind not in CONTAINER_TYPES:
            continue

        require(
            depth < MAX_CONTAINER_DEPTH,
            "Maximum container nesting exceeded.",
        )

        child_arrays = []

        if kind == "columns":
            columns = block.get("columns")

            require(
                isinstance(columns, list)
                and len(columns) <= 3,
                "Invalid columns array.",
            )

            for column in columns:
                require(
                    isinstance(column, dict),
                    "Column must be an object.",
                )

                child_arrays.append(
                    column.get("blocks")
                )

        elif "blocks" in block:
            child_arrays.append(block["blocks"])

        for children in reversed(child_arrays):
            require(
                isinstance(children, list),
                "Nested blocks must be an array.",
            )

            require(
                len(children) <= MAX_TOP_LEVEL_BLOCKS,
                "Too many blocks in a container.",
            )

            stack.extend(
                (child, depth + 1)
                for child in reversed(children)
            )


def require_asset(assets, asset_id, category, block_id):
    require(
        asset_id in assets,
        f"Block {block_id}: unknown asset {asset_id!r}",
    )

    asset = assets[asset_id]
    actual_category = asset["path"].split("/")[1]

    require(
        actual_category == category,
        (
            f"Block {block_id}: asset {asset_id!r} "
            f"must belong to {category!r}."
        ),
    )


def validate_lesson_semantics(
    document,
    *,
    assets,
    expected_id=None,
):
    """Validate a lesson against a validated asset registry."""

    blocks = list(walk_blocks(document))

    validate_lesson_schema(document)

    if expected_id is not None:
        require(
            document["id"] == expected_id,
            f"Lesson ID mismatch: expected {expected_id!r}",
        )

    require_unique(
        blocks,
        "id",
        f"Lesson {document['id']}",
    )

    asset_categories = {
        "image": "images",
        "video": "videos",
        "audio": "audio",
        "download": "downloads",
    }

    for block in blocks:
        kind = block["type"]
        block_id = block["id"]

        if kind == "table":
            width = len(block["headers"])

            for index, row in enumerate(
                block["rows"], 1
            ):
                require(
                    len(row) == width,
                    (
                        f"Block {block_id}: "
                        f"table row {index} has "
                        f"{len(row)} cells; expected {width}."
                    ),
                )

        elif kind == "checklist":
            require_unique(
                block["items"],
                "id",
                f"Checklist {block_id}",
            )

        elif kind == "quiz":
            require_unique(
                block["choices"],
                "id",
                f"Quiz {block_id}",
            )

        elif kind == "python":
            try:
                size = len(
                    block["source"].encode("utf-8")
                )
            except UnicodeEncodeError as exc:
                raise SemanticValidationError(
                    f"Block {block_id}: invalid Unicode source."
                ) from exc

            require(
                size <= MAX_SOURCE_BYTES,
                (
                    f"Block {block_id}: Python source "
                    "exceeds the UTF-8 byte limit."
                ),
            )

        if kind in asset_categories:
            require_asset(
                assets,
                block["asset_id"],
                asset_categories[kind],
                block_id,
            )

        if kind == "video":
            if "poster_asset_id" in block:
                require_asset(
                    assets,
                    block["poster_asset_id"],
                    "images",
                    block_id,
                )

            if "captions_asset_id" in block:
                require_asset(
                    assets,
                    block["captions_asset_id"],
                    "captions",
                    block_id,
                )


def validate_curriculum_documents(
    manifest,
    lessons,
    *,
    platform_id=PLATFORM_ID,
    sdk_version=None,
):
    """Validate a manifest and its complete lesson collection."""

    assets = validate_manifest_semantics(
        manifest,
        platform_id=platform_id,
        sdk_version=sdk_version,
    )

    expected = {}

    for course, unit, lesson in iter_lessons(
        manifest["curriculum"]
    ):
        path = lesson_path(
            course["id"],
            unit["id"],
            lesson["id"],
        )

        expected[path] = lesson["id"]

    missing = set(expected) - set(lessons)
    unexpected = set(lessons) - set(expected)

    require(
        not missing,
        f"Missing lesson documents: {sorted(missing)}",
    )

    require(
        not unexpected,
        f"Unexpected lesson documents: {sorted(unexpected)}",
    )

    for path, expected_id in expected.items():
        validate_lesson_semantics(
            lessons[path],
            assets=assets,
            expected_id=expected_id,
        )
