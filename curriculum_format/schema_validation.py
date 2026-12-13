"""Local structural validation for Betabox curriculum documents."""

import json

from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


SCHEMA_DIRECTORY = Path(__file__).resolve().parent / "schemas"

SCHEMA_PREFIX = "urn:betabox:curriculum:1.0.0:"


@lru_cache(maxsize=1)
def load_schemas():
    schemas = {}
    registry = Registry()

    for path in sorted(
        SCHEMA_DIRECTORY.glob("*.schema.json")
    ):
        schema = json.loads(
            path.read_text(encoding="utf-8")
        )

        Draft202012Validator.check_schema(schema)

        schema_id = schema["$id"]

        if schema_id in schemas:
            raise ValueError(
                f"Duplicate schema identifier: {schema_id}"
            )

        schemas[schema_id] = schema

        registry = registry.with_resource(
            schema_id,
            Resource.from_contents(schema),
        )

    if not schemas:
        raise RuntimeError("No curriculum schemas found.")

    return schemas, registry


def get_validator(name):
    """Return a validator for a registered curriculum schema."""

    schemas, registry = load_schemas()

    schema_id = f"{SCHEMA_PREFIX}{name}"

    if schema_id not in schemas:
        raise ValueError(
            f"Unknown curriculum schema: {name}"
        )

    return Draft202012Validator(
        schemas[schema_id],
        registry=registry,
    )


def validate_document(name, document):
    """Raise a validation error if a document is invalid."""

    get_validator(name).validate(document)


def validate_manifest(document):
    validate_document("manifest", document)


def validate_lesson(document):
    validate_document("lesson", document)


def validate_block(document):
    validate_document("blocks", document)
