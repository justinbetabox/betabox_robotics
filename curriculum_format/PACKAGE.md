# Curriculum Package Specification

Status: Draft
Format version: 1.0.0

## 1. Container format

A Betabox curriculum package is a ZIP archive using
the .betabox filename extension.

The archive must contain manifest.json at its root.

Version 1.0.0 defines complete student curriculum
packages. Partial updates and standalone lesson
imports are reserved for future versions.

Packages must be completely self-contained.

All JSON documents must use UTF-8 encoding without
a byte order mark.

Duplicate JSON object keys are prohibited.

## 2. Manifest

The manifest contains:

- format_version: Interchange format version.
- curriculum_version: Published curriculum version.
- package_type: student-curriculum.
- compatibility: Platform compatibility requirements.
- curriculum: Complete curriculum hierarchy.
- assets: Array of asset definitions.
- files: Inventory of all payload files.

The curriculum property follows the hierarchy schema.

Private instructor materials must not be included.

## 3. Compatibility

Compatibility properties:

- platform_id: Target platform identifier.
- minimum_sdk_version: Minimum supported SDK version.
- maximum_sdk_version_exclusive: Optional upper bound.

The initial platform identifier is betabox-robotics.

SDK version comparisons must be numeric rather than
lexicographical.

When supplied, the maximum version must be greater
than the minimum version.

The platform must reject unsupported format versions
and incompatible SDK requirements.

## 4. Lesson files

Lesson files must use their canonical paths:

    courses/<course-id>/units/<unit-id>/lessons/<lesson-id>.json

Every declared lesson must have exactly one corresponding
lesson document.

Every lesson document must be present in the file inventory.

Undeclared lesson documents are prohibited.

## 5. Assets

Every asset definition contains:

- id: Permanent asset identifier.
- path: Canonical package-relative file path.
- media_type: Supported media type.

Asset identifiers must be unique throughout the package.

Asset paths must also be unique.

Canonical asset paths use the following structure:

    assets/<category>/<asset-id>.<extension>

Supported categories:

- images
- videos
- audio
- captions
- downloads

The asset category, file extension, and media type
must agree.

Lessons reference assets by identifier, not file path.

Every asset reference must resolve to a declared asset
with an appropriate media type.

The platform controls how assets are served.

Downloadable files must not automatically execute.

## 6. Supported asset types

images:
    .webp  image/webp
    .png   image/png
    .jpg   image/jpeg
    .jpeg  image/jpeg

videos:
    .mp4   video/mp4
    .webm  video/webm

audio:
    .mp3   audio/mpeg
    .wav   audio/wav
    .ogg   audio/ogg

captions:
    .vtt   text/vtt

downloads:
    .pdf   application/pdf
    .txt   text/plain
    .py    text/x-python
    .csv   text/csv
    .json  application/json

Raw HTML, SVG, JavaScript, executable binaries,
and installation scripts are prohibited.

Python resources are downloadable source text.
They are not installation scripts and must never
execute automatically.

File extensions and declared media types alone
are insufficient to establish safe file contents.

## 7. File inventory

Each payload file record contains:

- path: Canonical package-relative file path.
- size_bytes: Exact uncompressed file size.
- sha256: Lowercase hexadecimal SHA-256 checksum.

The inventory must include every payload file.

The manifest itself is excluded from the inventory.

Every inventory path must be unique.

Unexpected or undeclared payload files are prohibited.

The importer must verify actual file sizes and hashes.

Checksums provide integrity checking, not publisher
authentication.

## 8. Archive restrictions

Only unencrypted regular files are supported.

Archive compression must use ZIP stored or deflate.

Explicit directory entries are unnecessary and must
be omitted by the exporter.

The importer must reject:

- Absolute paths.
- Parent directory traversal.
- Backslash path separators.
- Empty or invalid path components.
- Duplicate archive entries.
- Symbolic links and special files.
- Encrypted entries.
- Unsupported compression methods.
- Unexpected files.
- Paths outside the canonical package structure.

Archive contents must not be extracted directly
into the active curriculum directory.

Archive permissions and ownership metadata must
not be applied to installed files.

## 9. Initial platform resource limits

One MiB equals 1048576 bytes.

- Maximum archive size: 256 MiB.
- Maximum total extracted size: 512 MiB.
- Maximum archive entries: 2000.
- Maximum manifest size: 2 MiB.
- Maximum lesson document size: 1 MiB.
- Maximum image size: 16 MiB.
- Maximum video size: 128 MiB.
- Maximum audio size: 32 MiB.
- Maximum caption file size: 1 MiB.
- Maximum downloadable resource size: 32 MiB.
- Maximum declared assets: 1000.

Limits must be enforced before and during extraction.

Archive metadata alone must not be trusted when
enforcing resource limits.

The importer must also verify sufficient available
storage before installation.

These are initial consuming platform limits.

## 10. Installation

Only authorized administrative operations may
install or replace curriculum packages.

Packages must be validated before activation.

Validation includes:

- Archive structure and resource limits.
- JSON syntax and schema compliance.
- Format and platform compatibility.
- Identifier uniqueness.
- Lesson document completeness.
- Content block semantic constraints.
- Asset references and media types.
- File sizes and SHA-256 checksums.

Installation must use a separate staging directory.

The active curriculum must remain unchanged if
validation or installation fails.

Activation must not expose a partially installed
curriculum to students.

Curriculum installation must not modify student
workspaces, execution policies, SDK code, services,
or operating system configuration.

Rollback and student data migration policies will
be defined separately.

## 11. Offline operation

All required content and assets must be local.

Curriculum rendering must not require remote
schemas, fonts, scripts, images, or media services.

The consuming platform provides its own trusted
renderer and programming execution environment.

## 12. Private instructor packages

Student curriculum packages must not contain
private instructor materials or answer keys.

A separate private instructor package format
will be defined independently.

## 13. Publisher authentication

Version 1.0.0 does not define digital signatures.

Packages must be obtained from trusted sources
and installed by an authorized administrator.

Future distribution systems may introduce
cryptographic publisher authentication.
