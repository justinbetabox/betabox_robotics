# Curriculum Hierarchy

Status: Draft
Format version: 1.0.0

## 1. Organization

A curriculum contains one or more courses.

A course contains one or more units.

A unit contains one or more lessons.

A lesson contains an ordered collection of content blocks.

The curriculum hierarchy is declared in the package manifest.
Individual lesson documents contain instructional content.

## 2. Curriculum metadata

Required properties:

- id: Permanent curriculum identifier.
- title: Display title.
- description: Short curriculum description.
- courses: Ordered array of course definitions.

## 3. Course metadata

Required properties:

- id: Permanent course identifier.
- slug: Human-readable navigation identifier.
- title: Display title.
- description: Short course description.
- units: Ordered array of unit definitions.

## 4. Unit metadata

Required properties:

- id: Permanent unit identifier.
- slug: Human-readable navigation identifier.
- title: Display title.
- description: Short unit description.
- lessons: Ordered array of lesson metadata definitions.

## 5. Lesson metadata

Required properties:

- id: Permanent lesson identifier.
- slug: Human-readable navigation identifier.
- title: Display title.
- description: Short lesson description.

Lesson metadata belongs to the curriculum hierarchy.

The lesson document contains its identifier and instructional
content blocks. Its identifier must match the corresponding
lesson metadata entry.

## 6. Lesson document locations

Lesson document paths are derived from permanent identifiers.

The canonical path is:

    courses/<course-id>/units/<unit-id>/lessons/<lesson-id>.json

Paths must not depend on titles, slugs, or display numbers.

Changing a title or reordering a lesson does not change its
document path.

Every declared lesson must have exactly one corresponding
lesson document.

## 7. Ordering

Array order determines display order.

Course, unit, and lesson numbering is derived from position.

Separate display number properties are not required.

## 8. Uniqueness

Identifiers and slugs must be unique within their applicable
parent scopes.

A lesson identifier may appear in different units.

A unit identifier may appear in different courses.

Consumers must validate scoped uniqueness separately from
structural JSON Schema validation.

## 9. Navigation

Navigation is generated from the curriculum hierarchy.

The consuming platform controls its URL structure.

Existing published URLs may be preserved through aliases
or compatibility routes.

Previous and next lesson navigation follows array order
within the current unit.

## 10. Publication

Published packages must contain all declared lessons.

Incomplete drafts remain within the authoring system.

A published package must not depend on unpublished website
content or external network resources.

Private instructor materials are not part of the public
curriculum hierarchy.

