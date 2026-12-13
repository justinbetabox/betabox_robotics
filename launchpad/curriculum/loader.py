"""Load trusted reference curriculum for development."""

from __future__ import annotations

import hashlib
import json
import zipfile

from pathlib import Path

from ...curriculum_format.semantic_validation import (
    iter_lessons,
    lesson_path,
    validate_manifest_semantics,
    validate_lesson_semantics,
)

from .models import Curriculum


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

REFERENCE_PACKAGE = (
    REPOSITORY_ROOT
    / "curriculum_format"
    / "examples"
    / "reference-curriculum.betabox"
)

REFERENCE_CURRICULUM_ID = "betabox-format-reference"

MIB = 1024 * 1024

# Deliberately smaller limits for the development fixture.
# Production package limits are defined separately.
MAX_REFERENCE_ARCHIVE = 8 * MIB
MAX_REFERENCE_PAYLOAD = 16 * MIB
MAX_REFERENCE_ENTRIES = 2000
MAX_MANIFEST_BYTES = 2 * MIB


class CurriculumLoadError(ValueError):
    """A reference curriculum could not be loaded."""


def require(condition, message):
    if not condition:
        raise CurriculumLoadError(message)


def reject_duplicate_keys(pairs):
    result = {}

    for key, value in pairs:
        require(
            key not in result,
            f"Duplicate JSON property: {key!r}",
        )

        result[key] = value

    return result


def reject_constant(value):
    raise CurriculumLoadError(
        f"Unsupported JSON constant: {value}"
    )


def parse_json(data):
    return json.loads(
        data.decode("utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_constant,
    )


def read_entry(archive, entry, maximum):
    require(
        entry.file_size <= maximum,
        f"File exceeds reference limit: {entry.filename}",
    )

    with archive.open(entry) as stream:
        data = stream.read(maximum + 1)

    require(
        len(data) <= maximum,
        f"File exceeds read limit: {entry.filename}",
    )

    require(
        len(data) == entry.file_size,
        f"Archive size mismatch: {entry.filename}",
    )

    return data


def load_reference_curriculum(
    *,
    sdk_version,
    path=REFERENCE_PACKAGE,
):
    """Load a trusted development fixture without extraction.

    This is not the production curriculum importer.
    Never pass a path supplied by an HTTP client.
    """

    path = Path(path)

    require(
        path.stat().st_size <= MAX_REFERENCE_ARCHIVE,
        "Reference archive is too large.",
    )

    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()

        require(
            len(entries) <= MAX_REFERENCE_ENTRIES,
            "Too many reference archive entries.",
        )

        require(
            sum(entry.file_size for entry in entries)
            <= MAX_REFERENCE_PAYLOAD,
            "Reference archive exceeds payload limit.",
        )

        inventory = {}

        for entry in entries:
            name = entry.filename

            require(
                name not in inventory,
                f"Duplicate archive entry: {name}",
            )

            require(
                not entry.is_dir(),
                f"Unexpected directory entry: {name}",
            )

            require(
                entry.compress_type in (
                    zipfile.ZIP_STORED,
                    zipfile.ZIP_DEFLATED,
                ),
                f"Unsupported compression: {name}",
            )

            require(
                not entry.flag_bits & 1,
                f"Encrypted archive entry: {name}",
            )

            inventory[name] = entry

        require(
            "manifest.json" in inventory,
            "Reference manifest is missing.",
        )

        manifest = parse_json(
            read_entry(
                archive,
                inventory["manifest.json"],
                MAX_MANIFEST_BYTES,
            )
        )

        assets = validate_manifest_semantics(
            manifest,
            sdk_version=sdk_version,
        )

        require(
            manifest["curriculum"]["id"]
            == REFERENCE_CURRICULUM_ID,
            "Only the development reference curriculum is supported.",
        )

        expected_files = {
            entry["path"]: entry
            for entry in manifest["files"]
        }

        require(
            set(inventory)
            == {"manifest.json", *expected_files},
            "Archive inventory does not match the manifest.",
        )

        expected_lessons = {}

        for course, unit, lesson in iter_lessons(
            manifest["curriculum"]
        ):
            name = lesson_path(
                course["id"],
                unit["id"],
                lesson["id"],
            )

            expected_lessons[name] = lesson["id"]

        documents = {}
        asset_payload = {}

        for name, record in expected_files.items():
            entry = inventory[name]

            require(
                entry.file_size == record["size_bytes"],
                f"Declared file size mismatch: {name}",
            )

            data = read_entry(
                archive,
                entry,
                record["size_bytes"],
            )

            digest = hashlib.sha256(data).hexdigest()

            require(
                digest == record["sha256"],
                f"SHA-256 mismatch: {name}",
            )

            if name in expected_lessons:
                document = parse_json(data)

                validate_lesson_semantics(
                    document,
                    assets=assets,
                    expected_id=expected_lessons[name],
                )

                documents[name] = document
            else:
                asset_payload[name] = data

    return Curriculum(
        manifest=manifest,
        documents=documents,
        asset_payload=asset_payload,
    )
