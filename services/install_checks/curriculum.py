from __future__ import annotations

import os
from pathlib import Path

from betabox_robotics.services.curriculum import (
    validate_curriculum_sources,
)

from .models import CheckResult


def check_private_curriculum(
    *,
    repository_root: str | Path | None = None,
) -> CheckResult:
    """Verify required templates and optional teacher curriculum."""

    name = "curriculum:source"

    if os.geteuid() != 0:
        return CheckResult(
            name=name,
            ok=False,
            message="Root privileges required to verify curriculum",
        )

    root = (
        Path(__file__).resolve().parents[2]
        if repository_root is None
        else Path(repository_root)
    )

    try:
        teacher_available = validate_curriculum_sources(root)

    except (RuntimeError, OSError) as exc:
        return CheckResult(
            name=name,
            ok=False,
            message=str(exc),
        )

    if not teacher_available:
        return CheckResult(
            name=name,
            ok=True,
            message=(
                "Student curriculum verified. "
                "Optional teacher curriculum not installed."
            ),
        )

    return CheckResult(
        name=name,
        ok=True,
        message=(
            "Student and teacher curriculum verified. "
            "Private source ownership and permissions correct."
        ),
    )
