# Curriculum Content Block Reference

Status: Draft
Format version: 1.0.0

## 1. Common properties

Every content block requires:

- id: Stable identifier unique throughout the lesson.
- type: Supported content block type.

Block order determines rendering order.

Additional properties are defined by each block type.

Unknown block types and unsupported properties must
be rejected during validation.

The consuming platform controls visual presentation,
accessibility, responsive layout, and execution security.

## 2. Formatted text

Formatted text uses a restricted Markdown subset.

Initial supported formatting:

- Paragraphs
- Bold
- Italic
- Inline code
- Escaped characters

Raw HTML is not supported.

Headings, lists, media, tables, and executable code
are represented using their dedicated block types.

Markdown must be rendered safely. Unsupported syntax
must not introduce executable markup or external
resource loading.

## 3. Heading block

Type: heading

Required properties:

- level: Integer between 2 and 4.
- content: Plain heading text.

The platform reserves the primary heading for the
lesson title.

## 4. Text block

Type: text

Required properties:

- content: Restricted Markdown text.

## 5. List block

Type: list

Required properties:

- ordered: Boolean indicating numbered or bulleted list.
- items: Nonempty array of formatted text strings.

List item order follows array order.

## 6. Divider block

Type: divider

No additional properties are required.

The platform determines the appearance of the divider.

## 7. Callout block

Type: callout

Required properties:

- variant: note, tip, warning, or important.
- content: Restricted Markdown text.

Optional properties:

- title: Plain text heading.

Callout variants communicate instructional meaning
rather than author-selected colors.

## 8. Read-only code block

Type: code

Required properties:

- language: Supported language identifier.
- source: Source code displayed as literal text.

Initial supported languages:

- python
- text

The block provides no execution capability.

## 9. Interactive Python block

Type: python

Required properties:

- source: Initial Python source code.

An empty source string is permitted for exercises.

Optional properties:

- title: Activity title.
- instructions: Restricted Markdown instructions.
- editable: Boolean, default true.
- runnable: Boolean, default true.
- show_line_numbers: Boolean, default true.
- min_lines: Integer from 3 to 40, default 5.

Each editor represents an independent Python program.

Student modifications must not alter the published
curriculum source.

Execution requires explicit student interaction.

The platform may provide a reset action that restores
the original source.

Execution timeouts, memory limits, permissions, and
hardware access are controlled by the platform.

Python source must not exceed the platform execution
request size limit.

Schema defaults are descriptive. Consumers must apply
the defaults when optional properties are absent.

## 10. Media and resource references

Media and resource blocks reference assets by their
permanent asset identifiers.

Asset identifiers are resolved through the curriculum
package manifest.

Blocks must not contain:

- External media URLs.
- Absolute filesystem paths.
- Arbitrary relative filesystem paths.
- Embedded base64 media.
- Executable markup.

The package validator must verify that every referenced
asset exists and has an appropriate media type.

## 11. Image block

Type: image

Required properties:

- asset_id: Identifier of an image asset.
- alt: Alternative text describing the image.

Optional properties:

- caption: Restricted Markdown caption.
- size: small, medium, or full. Default full.

An empty alt string is permitted for purely decorative
images. Instructional images should have meaningful
alternative text.

Images maintain their original aspect ratio.

The consuming platform determines responsive sizing.

## 12. Video block

Type: video

Required properties:

- asset_id: Identifier of a video asset.

Optional properties:

- title: Plain text media title.
- caption: Restricted Markdown caption.
- poster_asset_id: Identifier of an image asset.
- captions_asset_id: Identifier of a WebVTT caption asset.
- transcript: Restricted Markdown transcript.

Video playback must use locally available assets.

The platform provides accessible playback controls.

Videos must not autoplay.

Instructional videos containing speech should provide
captions or an equivalent accessible transcript.

## 13. Audio block

Type: audio

Required properties:

- asset_id: Identifier of an audio asset.

Optional properties:

- title: Plain text media title.
- caption: Restricted Markdown caption.
- transcript: Restricted Markdown transcript.

Audio playback must use locally available assets.

The platform provides accessible playback controls.

Audio must not autoplay.

Instructional audio containing speech should provide
an equivalent transcript.

## 14. Download block

Type: download

Required properties:

- asset_id: Identifier of a downloadable asset.
- label: Plain text download link label.

Optional properties:

- description: Restricted Markdown description.

Downloads require explicit student interaction.

Downloaded resources must not automatically execute.

Python files are treated as downloadable source text,
not as executable curriculum activities.

## 15. Table block

Type: table

Required properties:

- headers: Ordered array of column headings.
- rows: Ordered array of table rows.

Optional properties:

- caption: Restricted Markdown caption.

Headers and cells contain restricted inline Markdown.

Tables support between 1 and 12 columns.

Every row must contain the same number of cells
as the headers array.

The package validator verifies matching row lengths.

## 16. Checklist block

Type: checklist

Required properties:

- items: Nonempty ordered array of checklist items.

Optional properties:

- title: Plain text activity title.

Each checklist item contains:

- id: Stable identifier unique within the checklist.
- content: Restricted Markdown instructions.

Items are initially unchecked.

Students may change the checked state.

Checklist state must not modify published curriculum.

Persistent completion tracking is defined separately.

## 17. Challenge block

Type: challenge

Required properties:

- title: Plain text challenge title.
- instructions: Restricted Markdown instructions.

Optional properties:

- blocks: Ordered array of nested content blocks.

Challenges may contain programming activities,
images, checklists, and other supported blocks.

Private solutions must not be included in public
challenge content.

## 18. Question block

Type: question

Required properties:

- prompt: Restricted Markdown question.

Optional properties:

- response: none, short, or long. Default long.

The response property determines whether the platform
displays no input, a short text input, or a multiline
text input.

Student responses do not modify published curriculum.

Persistent response storage and assessment are defined
separately.

## 19. Collapsible block

Type: collapsible

Required properties:

- title: Plain text section title.
- blocks: Nonempty ordered array of nested content blocks.

Optional properties:

- initially_open: Boolean, default false.

Students may expand or collapse the section.

Collapsible content is not private or access-controlled.
It must not contain restricted instructor solutions.

## 20. Columns block

Type: columns

Required properties:

- columns: Array containing two or three columns.

Each column contains:

- blocks: Nonempty ordered array of content blocks.

Columns initially use equal widths.

The consuming platform determines spacing and
responsive layout.

On narrow screens, columns stack vertically in
their original array order.

Authors cannot provide arbitrary CSS or dimensions.

## 21. Quiz block

Type: quiz

Required properties:

- prompt: Restricted Markdown question.
- choices: Ordered array of two to eight choices.

Optional properties:

- selection: single or multiple. Default single.

Each choice contains:

- id: Stable identifier unique within the quiz.
- content: Restricted Markdown choice text.

Choices are initially unselected.

The consuming platform provides appropriate selection
controls.

Correct answers, scores, and automatic grading are
not supported in version 1.0.0.

Private answer keys are distributed separately.

Persistent quiz responses are defined separately.

## 22. Nested content

Challenge, collapsible, and columns blocks support
nested content.

Nested blocks follow the same schema as top-level blocks.

A maximum of three nested container levels is permitted.

Block identifiers must be unique throughout the entire
lesson, including nested content.

Checklist item identifiers and quiz choice identifiers
must be unique within their respective parent blocks.

The package validator enforces identifier uniqueness
and maximum nesting depth.

## 23. Interactive activity state

Checklist, question, and quiz blocks may maintain
temporary student interaction state.

The initial platform implementation does not require
persistent student responses.

Published curriculum content must remain unchanged
when students interact with activities.

Future persistence implementations should associate
student responses with stable curriculum identifiers.

No activity may override platform security or
automatically execute programming source.
