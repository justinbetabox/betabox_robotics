"""Provision curriculum copies without replacing existing notebooks."""

from __future__ import annotations

import base64
import json
import os
import stat
import subprocess
from collections.abc import Iterable
from pathlib import Path

from betabox_robotics.services.accounts import (
    BETABOX_ACCOUNTS,
    ProvisionedAccount,
)
from betabox_robotics.services.workspace import account_ids

TEACHER_ROOT = Path("/var/lib/betabox/curriculum/teacher")

UNITS = {
    "unit01_python_foundations": 8,
    "unit02_programming_your_car": 11,
}


# Run copying as the recipient, not as root.
_COPY = r"""
import base64
import json
import os
import sys
import tempfile
from pathlib import Path

payload = json.load(sys.stdin)
root = Path(payload["destination"])

for relative, encoded in payload["files"].items():
    target = root / relative

    for directory in target.parents:
        if directory.is_symlink():
            raise RuntimeError(f"Unexpected symlink: {directory}")

    target.parent.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    if target.is_symlink():
        raise RuntimeError(f"Unexpected notebook symlink: {target}")

    if target.exists():
        if not target.is_file():
            raise RuntimeError(f"Not a regular notebook: {target}")
        continue

    # Publish completed files atomically without replacing existing files.
    with tempfile.NamedTemporaryFile(
        dir=target.parent,
        delete=False,
    ) as temp:
        temporary = Path(temp.name)

        try:
            temp.write(base64.b64decode(encoded))
            temp.flush()
            os.fsync(temp.fileno())
            os.fchmod(temp.fileno(), 0o600)

        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    try:
        try:
            os.link(
                temporary,
                target,
                follow_symlinks=False,
            )

        except FileExistsError:
            if target.is_symlink() or not target.is_file():
                raise RuntimeError(
                    f"Unsafe existing notebook: {target}"
                )

    finally:
        temporary.unlink(missing_ok=True)
"""


def _load_notebooks(root: Path) -> dict[str, str]:
    """Read lesson notebooks from the known curriculum units."""

    if root.is_symlink() or not root.is_dir():
        raise RuntimeError(f"Missing or unsafe curriculum directory: {root}")

    result: dict[str, str] = {}

    for unit, minimum in UNITS.items():
        directory = root / unit

        if directory.is_symlink() or not directory.is_dir():
            raise RuntimeError(f"Missing or unsafe curriculum unit: {directory}")

        paths = sorted(directory.glob("lesson*.ipynb"))

        if len(paths) < minimum:
            raise RuntimeError(f"{directory}: expected at least {minimum} lessons")

        for path in paths:
            if path.is_symlink() or not path.is_file():
                raise RuntimeError(f"Unsafe notebook source: {path}")

            result[f"{unit}/{path.name}"] = base64.b64encode(path.read_bytes()).decode(
                "ascii"
            )

    return result


def _check_teacher_source() -> bool:
    """Validate the optional private instructor assets."""

    for directory in TEACHER_ROOT.parents:
        if directory.is_symlink():
            raise RuntimeError(f"Unexpected symlink in teacher source: {directory}")

    try:
        TEACHER_ROOT.lstat()

    except FileNotFoundError:
        return False

    def check_private_path(
        path: Path,
        *,
        directory: bool,
    ) -> None:
        try:
            info = path.lstat()

        except FileNotFoundError as exc:
            raise RuntimeError(f"Missing private curriculum asset: {path}") from exc

        expected_mode = 0o700 if directory else 0o600

        correct_type = (
            stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
        )

        if not correct_type:
            raise RuntimeError(f"Unexpected private curriculum asset type: {path}")

        if info.st_uid != 0 or info.st_gid != 0:
            raise RuntimeError(f"Private curriculum asset must be root:root: {path}")

        if stat.S_IMODE(info.st_mode) != expected_mode:
            raise RuntimeError(
                f"Private curriculum asset must have mode {expected_mode:04o}: {path}"
            )

    for directory in (
        TEACHER_ROOT.parent.parent,
        TEACHER_ROOT.parent,
        TEACHER_ROOT,
    ):
        check_private_path(
            directory,
            directory=True,
        )

    for unit in UNITS:
        directory = TEACHER_ROOT / unit

        check_private_path(
            directory,
            directory=True,
        )

        for path in directory.glob("lesson*.ipynb"):
            check_private_path(
                path,
                directory=False,
            )

    return True


def _load_teacher_notebooks(
    templates: dict[str, str],
) -> dict[str, str] | None:
    """Load completed lessons when the optional package exists."""

    if not _check_teacher_source():
        return None

    teacher = _load_notebooks(TEACHER_ROOT)

    if teacher.keys() != templates.keys():
        raise RuntimeError("Teacher and student lesson filenames must match exactly.")

    return teacher


def _copy_for_account(
    account: ProvisionedAccount,
    destination: Path,
    notebooks: dict[str, str],
) -> None:
    """Copy notebooks using the recipient's Linux identity."""

    uid, gid = account_ids(account.username)

    if uid == 0 or gid == 0:
        raise RuntimeError(
            f"Refusing to copy curriculum as a privileged account: {account.username}"
        )

    subprocess.run(
        [
            "/usr/bin/python3",
            "-I",
            "-c",
            _COPY,
        ],
        input=json.dumps(
            {
                "destination": str(destination),
                "files": notebooks,
            }
        ),
        text=True,
        check=True,
        user=uid,
        group=gid,
        extra_groups=[],
        cwd="/",
        umask=0o077,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(account.home),
        },
    )


def populate_curriculum(
    repository_root: str | Path,
    *,
    accounts: Iterable[ProvisionedAccount] = BETABOX_ACCOUNTS,
) -> None:
    """Install templates and optional completed admin lessons.

    The private teacher package is optional.
    Guest-only provisioning never reads the teacher package.
    Existing notebooks are preserved on installer reruns.
    """

    if os.geteuid() != 0:
        raise PermissionError("Curriculum provisioning requires root.")

    managed = tuple(accounts)

    allowed = {account.username: account.home for account in BETABOX_ACCOUNTS}

    for account in managed:
        if allowed.get(account.username) != account.home:
            raise RuntimeError(f"Unexpected managed account: {account.username}")

    templates = _load_notebooks(Path(repository_root) / "curriculum")

    teacher = None

    if any(account.username == "admin" for account in managed):
        teacher = _load_teacher_notebooks(templates)

        if teacher is None:
            print(
                "Optional teacher curriculum not installed. "
                "Skipping completed admin notebooks."
            )

    for account in managed:
        destination = account.home / "curriculum"

        if account.username == "admin":
            _copy_for_account(
                account,
                destination / "templates",
                templates,
            )

            if teacher is not None:
                _copy_for_account(
                    account,
                    destination / "completed",
                    teacher,
                )

        else:
            _copy_for_account(
                account,
                destination,
                templates,
            )

        print(
            f"Curriculum provisioned: {account.username} (existing notebooks preserved)"
        )


def validate_curriculum_sources(
    repository_root: str | Path,
) -> bool:
    """Validate required templates and optional teacher lessons.

    Returns True when the private teacher package is installed.
    Returns False when the optional package is absent.
    Raises an exception when a curriculum source is invalid.
    """

    templates = _load_notebooks(Path(repository_root) / "curriculum")

    teacher = _load_teacher_notebooks(templates)

    return teacher is not None
