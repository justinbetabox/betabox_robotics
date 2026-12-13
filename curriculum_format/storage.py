"""Filesystem layout for installed Betabox curriculum packages."""

from __future__ import annotations

import re

from dataclasses import dataclass
from pathlib import Path

from .semantic_validation import version_key


CURRICULUM_ROOT = Path("/var/lib/betabox-curriculum")

PUBLIC_DIRECTORY_MODE = 0o755
PUBLIC_FILE_MODE = 0o644
PRIVATE_DIRECTORY_MODE = 0o700
PRIVATE_FILE_MODE = 0o600

ACTIVE_FILENAME = "active.json"
MANIFEST_FILENAME = "manifest.json"

IDENTIFIER_PATTERN = re.compile(
    r"[a-z0-9]+(?:-[a-z0-9]+)*"
)

MAX_IDENTIFIER_LENGTH = 80
MAX_VERSION_LENGTH = 255


def validate_identifier(value: str) -> str:
    """Validate a permanent curriculum identifier."""

    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= MAX_IDENTIFIER_LENGTH
        or IDENTIFIER_PATTERN.fullmatch(value) is None
    ):
        raise ValueError(
            f"Invalid curriculum identifier: {value!r}"
        )

    return value


def validate_version(value: str) -> str:
    """Validate a version used as a directory name."""

    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= MAX_VERSION_LENGTH
    ):
        raise ValueError(
            f"Invalid curriculum version: {value!r}"
        )

    version_key(value)

    return value


@dataclass(frozen=True, slots=True)
class CurriculumStorage:
    """Canonical paths for production curriculum storage.

    This class constructs paths only. It does not create,
    inspect, modify, or grant access to filesystem objects.

    Callers performing filesystem operations must verify
    ownership, permissions, file types, and symlink safety.
    """

    root: Path = CURRICULUM_ROOT

    def __post_init__(self):
        root = Path(self.root)

        if not root.is_absolute():
            raise ValueError(
                "Curriculum storage root must be absolute."
            )

        if ".." in root.parts:
            raise ValueError(
                "Curriculum storage root cannot contain traversal."
            )

        object.__setattr__(self, "root", root)

    @property
    def installed(self) -> Path:
        return self.root / "installed"

    @property
    def staging(self) -> Path:
        return self.root / "staging"

    @property
    def installation_lock(self) -> Path:
        return self.staging / "installation.lock"

    def curriculum_directory(
        self,
        curriculum_id: str,
    ) -> Path:
        return self.installed / validate_identifier(
            curriculum_id
        )

    def versions_directory(
        self,
        curriculum_id: str,
    ) -> Path:
        return (
            self.curriculum_directory(curriculum_id)
            / "versions"
        )

    def version_directory(
        self,
        curriculum_id: str,
        version: str,
    ) -> Path:
        return (
            self.versions_directory(curriculum_id)
            / validate_version(version)
        )

    def active_record(
        self,
        curriculum_id: str,
    ) -> Path:
        return (
            self.curriculum_directory(curriculum_id)
            / ACTIVE_FILENAME
        )

    def manifest_path(
        self,
        curriculum_id: str,
        version: str,
    ) -> Path:
        return (
            self.version_directory(
                curriculum_id,
                version,
            )
            / MANIFEST_FILENAME
        )
