# Production Curriculum Storage

Status: Platform implementation specification
Interchange format: 1.0.0

## 1. Storage root

Published curriculum is installed under:

    /var/lib/betabox-curriculum/

The storage root is independent of the SDK repository
and individual student workspaces.

The existing private instructor curriculum directory
remains unchanged:

    /var/lib/betabox/curriculum/teacher/

## 2. Directory layout

    installed/<curriculum-id>/active.json
    installed/<curriculum-id>/versions/<version>/manifest.json
    installed/<curriculum-id>/versions/<version>/courses/
    installed/<curriculum-id>/versions/<version>/assets/
    staging/

Curriculum identifiers and versions must be validated
before being used as filesystem path components.

Installed releases preserve the canonical package
payload layout.

The local filesystem additionally limits version
directory names to 255 ASCII characters.

## 3. Ownership and permissions

Published directories:

    root:root 0755

Published regular files:

    root:root 0644

Private staging directories:

    root:root 0700

Private staging files:

    root:root 0600

Archive ownership and permission metadata must never
be applied to installed files.

Symbolic links and special files are prohibited
within installed curriculum storage.

Filesystem operations must verify trusted directory
ownership and reject unsafe paths.

## 4. Active release

Each installed curriculum has an active.json record.

Example:

    {
        "curriculum_version": "1.0.0"
    }

The record identifies an installed, validated release.

Activation must verify curriculum identity, version,
and compatibility with the installed SDK.

The active record must be replaced atomically.

Launchpad must not silently select another release
if the active record is invalid.

## 5. Installation lifecycle

An authorized administrative importer must:

1. Acquire the installation lock.
2. Validate the archive and manifest.
3. Verify resource limits and available storage.
4. Extract into a unique private staging directory.
5. Verify payload sizes and SHA-256 checksums.
6. Validate lesson documents and asset contents.
7. Apply platform-controlled ownership and permissions.
8. Publish the complete release directory.
9. Atomically activate the selected release.
10. Remove temporary installation data.

Staging and installed storage must reside on the
same filesystem for atomic release publication.

Installation must not expose partially installed content.

Failed installation must leave the previously active
release unchanged.

Files and relevant directories must be synchronized
appropriately for durable publication.

Interrupted installations may leave an inactive
release or private staging data. Neither may be
automatically activated.

## 6. Release immutability

An installed curriculum version is immutable.

Importing different content under an existing
curriculum identifier and version must be rejected.

Reimporting identical content may be treated as
an idempotent operation.

Previous installed releases are retained until an
explicit administrative removal operation.

Rollback must select a validated, compatible release.

## 7. Runtime access

Launchpad must operate without root privileges.

The runtime must only discover published curriculum
through validated installed release records.

Lesson and media requests must resolve against the
selected curriculum release.

Media URLs must identify their curriculum and release
version to avoid mixing assets across updates.

Large media files must be served from disk without
loading the entire curriculum payload into memory.

The reference curriculum remains a separate
development and regression-testing fixture.

## 8. Student and instructor separation

Published student curriculum is shared read-only content.

Student activity data and workspaces remain separate
from published releases.

Installing or replacing curriculum must not delete
or modify existing student work.

Private instructor content must not be installed into
published student curriculum storage.

## 9. Administrative interface

The initial installation interface is a root-operated
command-line utility.

Launchpad must not perform privileged installation
operations directly.

Web-based curriculum management and authenticated
distribution may be implemented separately.


## 10. Administrative commands

    betabox curriculum list
    betabox curriculum versions <id>
    betabox curriculum validate <package>
    sudo betabox curriculum install <package>
    sudo betabox curriculum activate <id> <version>
    betabox curriculum verify <id> <version>
    sudo betabox curriculum init
    sudo betabox curriculum check
    sudo betabox curriculum remove <id> --yes

Provisioning initializes published storage but does not
install a development or classroom package implicitly.
Legacy notebook provisioning remains until migration.

Removal explicitly deletes every retained version of the
named curriculum, without touching any other curriculum,
private teacher files or student workspaces. It first
moves the curriculum into protected staging atomically.
An interrupted cleanup must not republish deleted content.

Only administrators may run privileged commands. No new
sudoers permissions are added for guest or student accounts.
Validation is not a malware scanner or publisher signature
check. Binary media checks currently inspect format signatures;
full decoding and stricter media validation remain future work.
