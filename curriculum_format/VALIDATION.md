# Curriculum Validation Requirements

Status: Draft
Format version: 1.0.0

## 1. Validation layers

Curriculum validation consists of three layers:

1. Structural JSON Schema validation.
2. Semantic document validation.
3. Archive and file integrity validation.

All three layers must pass before a package is activated.

## 2. Identity and hierarchy

Course identifiers and slugs must be unique within
a curriculum.

Unit identifiers and slugs must be unique within
their course.

Lesson identifiers and slugs must be unique within
their unit.

Block identifiers must be unique throughout a lesson,
including nested blocks.

Checklist item identifiers and quiz choice identifiers
must be unique within their respective parent blocks.

## 3. Lesson complexity

Initial platform limits:

- Maximum top-level blocks: 200.
- Maximum total blocks per lesson: 500.
- Maximum container nesting: three levels.
- Maximum blocks in any container array: 200.

Total block counts include container blocks.

Challenge, collapsible, and columns blocks each
contribute one container level.

A non-container block may appear inside the third
container level.

A fourth container level is prohibited.

Block counts and nesting must be checked before
recursive schema validation.

## 4. Tables

Every table row must have exactly the same number
of cells as the headers array.

## 5. Python source

Interactive Python source must not exceed
65536 UTF-8 bytes.

JSON Schema string length restrictions alone are
insufficient to enforce byte-based limits.

Validation does not execute or compile student code.

Incomplete source and programming mistakes are valid
instructional content.

## 6. Assets

Asset identifiers and paths must be unique.

Asset paths must be derived from their permanent
identifiers.

Asset categories, filename extensions, and declared
media types must agree.

Every asset reference must resolve to an appropriate
declared asset.

Video posters must reference images.

Video captions must reference caption assets.

Download blocks must reference downloadable resources.

## 7. File inventory

The manifest inventory must describe exactly the
lesson documents and assets declared by the curriculum.

Duplicate, missing, or unexpected inventory entries
are prohibited.

Declared file sizes must respect category limits.

Actual file sizes, content types, archive limits,
and hashes must be checked during package validation.

The manifest itself is included in the final archive
size accounting but not in the payload inventory.

## 8. Platform compatibility

The platform identifier must match the target platform.

SDK versions are compared numerically.

An optional exclusive upper version bound must be
greater than the minimum version.

Authoring tools may validate documents without
an installed SDK.

Importers must supply the actual installed SDK version
before activating a curriculum.

## 9. Document completeness

Every declared lesson must have a corresponding
lesson document.

Lesson document identifiers must match manifest entries.

Undeclared lesson documents are prohibited.

## 10. Security boundaries

Semantic validation does not establish that arbitrary
content is safe to render or execute.

Renderers must safely handle formatted text, code,
media, and student responses.

Archive validators must inspect actual payload files,
enforce resource limits, and verify file integrity.

Python execution remains subject to platform security
policies and explicit student interaction.
