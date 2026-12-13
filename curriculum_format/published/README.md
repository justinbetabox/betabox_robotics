# Published curriculum source

The `betabox-robotics/` directory is the canonical, editable source for
our published robotics curriculum. It contains hierarchy.json, assets.json,
canonical lesson JSON documents and (when required) declared asset files.

## Unit 1 migration

The seven integrated Launchpad Python lessons are the source for this
migration. They already combine instructional prose and notebook activities.
The older eight-lesson Jupyter-based instructional drafts remain historical
reference material; do not reintroduce their notebook/kernel instructions.
Lists and Collections precedes Imports and Libraries in the integrated course.

Run the one-time migration from the SDK repository:

    python -m betabox_robotics.curriculum_format.convert_unit1

It refuses to overwrite the published source. It verifies the expected
inventory of 82 Python editors, 134 static examples, 18 tables and 39 lists,
including exact editor IDs, initial Python source, order and row counts.
The existing HTML templates are not modified.

The native lesson banner replaces the redundant source lesson heading and
eyebrow. Adjacent paragraphs are grouped while preserving their separation.
Activities containing lists or tables use native challenge containers.
Reflection questions retain their existing prose; no response persistence
or new answer key is added. Static samples are labeled as text because the
source includes both Python and expected output without language metadata.
Native styling replaces old presentation-only table alignment and controls.

After migration, edit the JSON source, not the HTML templates. Keep all
published curriculum, course, unit, lesson and block identifiers stable.
The initial generated non-editor block IDs must not be renumbered on revision.

## Package generation

Use the generic builder (substitute the intended minimum SDK version):

    python -m betabox_robotics.curriculum_format.build_package \
        curriculum_format/published/betabox-robotics \
        /tmp/betabox-robotics-1.0.0.betabox \
        --version 1.0.0 --minimum-sdk-version <version>

The builder produces a complete package with canonical paths, a manifest,
file inventory and SHA-256 hashes. The normal production archive validator
checks the result before publication. Output files are never overwritten.
Future releases must receive a new curriculum version. Unit 2 will be added
to the same source tree and shipped as part of a complete later release.
