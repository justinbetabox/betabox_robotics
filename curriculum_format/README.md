# Betabox Curriculum Format

The Betabox Curriculum Format defines a portable, versioned
representation of educational content.

It provides a shared interchange standard between the Betabox
website lesson creator and offline educational platforms.

## Goals

- Support multiple educational products and courses.
- Separate instructional content from presentation.
- Support interactive programming activities.
- Enable fully offline lesson consumption.
- Allow curriculum updates independently of platform updates.
- Maintain stable identifiers for future student progress tracking.
- Keep private instructor materials separate from student content.
- Validate exported content before installation.

## Responsibilities

The website lesson creator is responsible for authoring,
organizing, editing, and exporting curriculum.

The offline platform is responsible for validating, importing,
storing, rendering, and executing supported curriculum activities.

Neither implementation should depend on the internal architecture
of the other.

## Curriculum hierarchy

Curriculum
    Course
        Unit
            Lesson
                Content block

## Design requirements

- Content is represented using structured JSON.
- Exported packages contain all required offline assets.
- Presentation is controlled by the consuming platform.
- Arbitrary HTML, JavaScript, and executable templates are prohibited.
- Programming examples are stored as source text.
- Python execution requires explicit student interaction.
- Every interactive Python editor is independent.
- Execution security policies are controlled by the platform.
- Stable identifiers are preserved across content revisions.
- Private instructor content is distributed separately.

## Specification status

Draft - under development.

The interchange format is not yet considered stable.

## Planned documentation

- SPECIFICATION.md
- BLOCK_REFERENCE.md
- DEVELOPER_HANDOFF.md
- SECURITY.md
- VERSIONING.md

## Supporting directories

- schemas/: Machine-readable JSON schemas.
- examples/: Reference curriculum packages and lesson examples.
- tests/: Format conformance and validation tests.

