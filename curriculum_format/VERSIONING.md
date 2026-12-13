# Curriculum Identifiers and Versioning

Status: Draft
Format version: 1.0.0

## 1. Identifiers

Every curriculum, course, unit, lesson, content block,
and asset must have a stable identifier.

Identifiers must:

- Contain between 1 and 80 ASCII characters.
- Use lowercase letters, digits, and single hyphens.
- Begin and end with a lowercase letter or digit.
- Be unique within their respective parent scope.
- Remain unchanged after publication.
- Never be reused for unrelated content.

The identifier pattern is:

    ^[a-z0-9]+(?:-[a-z0-9]+)*$

The length restriction applies in addition to the pattern.

## 2. Identifier scopes

Curriculum identifiers identify published curricula.

Course identifiers must be unique within a curriculum.

Unit identifiers must be unique within a course.

Lesson identifiers must be unique within a unit.

Block identifiers must be unique throughout a lesson,
including blocks nested inside other blocks.

Asset identifiers must be unique throughout a curriculum
package.

## 3. Identity and presentation

Identifiers are independent of presentation.

Changing a title, description, or display order must not
change an existing identifier.

Human-readable URL slugs are separate from permanent
identifiers.

Slugs must follow the identifier character and length rules
and must be unique within their navigation scope.

Changing a published slug requires compatibility handling
for existing URLs.

## 4. Ordering

Courses, units, lessons, and blocks are ordered by their
position within their respective arrays.

Display numbering is derived from array position.

Reordering content must preserve its identifiers.

## 5. Student data identity

Future student data may be associated with the following
identity components:

- Curriculum identifier
- Course identifier
- Unit identifier
- Lesson identifier
- Block identifier

Titles, slugs, display numbers, and curriculum release
versions must not serve as permanent student data keys.

Moving content between parent scopes changes its scoped
identity and may require an explicit migration of student data.

Student data migration behavior will be defined separately.

## 6. Format version

The format_version property identifies the version of
the curriculum interchange specification.

Format versions use semantic versioning.

MAJOR: Incompatible format changes.
MINOR: Backward-compatible format additions.
PATCH: Corrections and clarifications.

Consumers must explicitly determine whether a format
version is supported before importing a package.

Unknown required structures and unsupported block types
must not be silently ignored.

## 7. Curriculum version

The curriculum_version property identifies a published
revision of curriculum content.

Curriculum versions use semantic versioning.

MAJOR: Substantial or incompatible curriculum revisions.
MINOR: New lessons or backward-compatible content additions.
PATCH: Corrections to existing instructional content.

Published curriculum releases should be immutable.

A changed published package must receive a new version.

Curriculum versions are independent of format versions.

## 8. Platform compatibility

A curriculum package must declare its intended platform
and applicable version compatibility requirements.

Format compatibility does not guarantee platform
compatibility.

A structurally valid curriculum may require SDK functions,
hardware capabilities, or interactive features that are
unavailable on a particular platform.

The consuming platform must validate its compatibility
before activating imported curriculum.

The precise compatibility structure is defined by the
curriculum manifest specification.

## 9. Private instructor content

Private instructor materials may reference public
curriculum identifiers.

Private content must not be included in public student
curriculum packages.

Instructor materials are versioned separately.

## 10. Publication and updates

The authoring system must preserve published identifiers
when exporting later revisions of existing content.

Duplicating an existing object to create a new independent
object requires assigning new identifiers wherever
necessary to avoid collisions.

Importing a newer curriculum version must not automatically
delete student work.

Update, rollback, and student data migration policies are
defined separately.
