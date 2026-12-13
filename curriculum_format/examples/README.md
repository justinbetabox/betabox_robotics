# Curriculum Format Examples

These files demonstrate the Betabox curriculum
interchange format.

They are development fixtures, not published
student curriculum.

## JSON examples

- hierarchy.json: Curriculum organization.
- lesson.json: Foundational and programming blocks.
- media-blocks.json: Media and resource blocks.
- activity-blocks.json: Layout and activity blocks.

## Reference curriculum package

reference-curriculum.betabox demonstrates a complete
student curriculum archive.

It includes all supported content block types,
generated media files, downloadable source code,
and a complete file inventory.

Media files are synthetic test fixtures.

The package can be generated using:

    python -m curriculum_format.build_reference_package \
        --minimum-sdk-version VERSION

The generator requires FFmpeg with WebP, PNG,
H.264, and MP3 encoding support.

The package is validated structurally and
semantically before it is written.

The generated archive is also checked against
its file inventory and SHA-256 checksums.

This generation-time verification is not a
replacement for the production package importer.

The reference package is not a published release.
Regeneration may produce different archive bytes.
