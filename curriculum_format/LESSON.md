# Curriculum Lesson Documents

Status: Draft
Format version: 1.0.0

## 1. Document structure

Each lesson document contains:

- id: Permanent lesson identifier.
- blocks: Ordered array of content blocks.

No additional top-level properties are permitted.

Lesson titles, descriptions, slugs, and ordering are
defined by the curriculum hierarchy in the manifest.

## 2. Document identity

The lesson identifier must match the corresponding
lesson metadata entry in the manifest.

The document must be stored at its canonical
package-relative path.

## 3. Content blocks

A lesson must contain between 1 and 200 top-level
content blocks.

Every block must follow the content block schema.

Block identifiers must be unique throughout the lesson,
including nested content.

Content blocks are rendered in array order.

Container nesting limits and total block count limits
are enforced through semantic validation.

## 4. Programming activities

Interactive Python blocks contain initial source code.

Each editor represents an independent program.

Programs must not execute automatically when a lesson
is loaded or displayed.

Student modifications must not change the published
lesson document.

## 5. Resources

Media and downloadable resources must reference assets
declared in the curriculum manifest.

Lesson documents must not depend on external resources.

## 6. Validation

Lesson documents must pass both structural and
semantic validation before installation.

Structural validation checks the JSON schema.

Semantic validation checks relationships and constraints
that cannot be expressed by the schema alone.

