from __future__ import annotations

import grp
import os
import pwd
import subprocess
from collections.abc import Iterable
from pathlib import Path

from betabox_robotics.services.accounts import (
    BETABOX_ACCOUNTS,
    ProvisionedAccount,
)

WORKSPACE_MODE = 0o2770

_WORKSPACE_DIRECTORY_SETUP = r"""
import os
import stat
import subprocess
import sys
from pathlib import Path

directory = Path(sys.argv[1])
mode = int(sys.argv[2], 8)
configure_acl = sys.argv[3] == "1"

if not directory.is_absolute() or ".." in directory.parts:
    raise RuntimeError(f"Invalid workspace path: {directory}")

for path in (*directory.parents, directory):
    if path.is_symlink():
        raise RuntimeError(
            f"Workspace path cannot be a symbolic link: {path}"
        )

if configure_acl:
    directory.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

flags = (
    os.O_RDONLY
    | os.O_DIRECTORY
    | os.O_NOFOLLOW
    | os.O_CLOEXEC
)

fd = os.open(directory, flags)

try:
    info = os.fstat(fd)

    if not stat.S_ISDIR(info.st_mode):
        raise RuntimeError(
            f"Not a workspace directory: {directory}"
        )

    if info.st_uid != os.getuid():
        raise RuntimeError(
            f"Unexpected workspace owner: {directory}"
        )

    if info.st_gid != os.getgid():
        raise RuntimeError(
            f"Unexpected workspace group: {directory}"
        )

    os.fchmod(fd, mode)

    if configure_acl:
        subprocess.run(
            [
                "/usr/bin/setfacl",
                "-m",
                "d:u::rwx,d:g::rwx,d:m::rwx,d:o::---",
                f"/proc/self/fd/{fd}",
            ],
            pass_fds=(fd,),
            check=True,
        )

finally:
    os.close(fd)
"""

_WORKSPACE_MEDIA_INSTALL = r"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

source = Path(sys.argv[1])
destination = Path(sys.argv[2])


def validate_directory(directory):
    if not directory.is_absolute() or ".." in directory.parts:
        raise RuntimeError(f"Invalid directory: {directory}")

    for path in (*directory.parents, directory):
        if path.is_symlink():
            raise RuntimeError(f"Unexpected symbolic link: {path}")

    if not directory.is_dir():
        raise RuntimeError(f"Missing directory: {directory}")


def validate_destination(directory):
    validate_directory(directory)

    info = directory.stat()

    if info.st_uid != os.getuid():
        raise RuntimeError(f"Unexpected directory owner: {directory}")

    if info.st_gid != os.getgid():
        raise RuntimeError(f"Unexpected directory group: {directory}")


def copy_file(item, target):
    if target.is_symlink():
        raise RuntimeError(f"Unexpected symbolic link: {target}")

    if target.exists():
        if not target.is_file():
            raise RuntimeError(f"Unexpected destination: {target}")
        return

    with item.open("rb") as original:
        with tempfile.NamedTemporaryFile(
            dir=target.parent,
            delete=False,
        ) as copied:
            temporary = Path(copied.name)

            try:
                shutil.copyfileobj(original, copied)
                copied.flush()
                os.fchmod(copied.fileno(), 0o660)
                os.fsync(copied.fileno())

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
                    f"Unexpected destination: {target}"
                )

    finally:
        temporary.unlink(missing_ok=True)


def copy_directory(source, destination):
    validate_directory(source)
    validate_destination(destination)

    for item in sorted(source.iterdir()):
        if item.is_symlink():
            raise RuntimeError(
                f"Unexpected source symbolic link: {item}"
            )

        target = destination / item.name

        if target.is_symlink():
            raise RuntimeError(
                f"Unexpected destination symbolic link: {target}"
            )

        if item.is_dir():
            if not target.exists():
                target.mkdir(mode=0o770)
                target.chmod(0o2770)

            copy_directory(item, target)

        elif item.is_file():
            copy_file(item, target)

        else:
            raise RuntimeError(
                f"Unsupported asset type: {item}"
            )


copy_directory(source, destination)
"""


def _validate_string(
    value: object,
    *,
    name: str,
) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")

    result = value.strip()

    if not result:
        raise ValueError(f"{name} cannot be empty")

    return result


def _validate_path(
    value: object,
    *,
    name: str,
) -> Path:
    if isinstance(value, bool) or not isinstance(
        value,
        str | Path,
    ):
        raise TypeError(f"{name} must be a string or Path")

    return Path(value).expanduser()


def _validate_id(
    value: object,
    *,
    name: str,
) -> int:
    if isinstance(value, bool) or not isinstance(
        value,
        int,
    ):
        raise TypeError(f"{name} must be an integer")

    if value < 0:
        raise ValueError(f"{name} cannot be negative")

    return value


def account_ids(
    username: str,
) -> tuple[int, int]:
    """Return the UID and primary GID for an account."""

    username_value = _validate_string(
        username,
        name="username",
    )

    try:
        account = pwd.getpwnam(username_value)
    except KeyError as exc:
        raise RuntimeError(f"Linux account does not exist: {username_value}") from exc

    return (
        account.pw_uid,
        account.pw_gid,
    )


def group_id(
    group_name: str,
) -> int:
    """Return the GID for a Linux group."""

    group_value = _validate_string(
        group_name,
        name="group_name",
    )

    try:
        group = grp.getgrnam(group_value)
    except KeyError as exc:
        raise RuntimeError(f"Linux group does not exist: {group_value}") from exc

    return group.gr_gid


def workspace_directories(
    account: ProvisionedAccount,
) -> tuple[Path, ...]:
    """Return all directories in an account workspace."""
    media = account.home / "media"
    betabox_config = account.home / ".config" / "betabox"

    return (
        account.home / "curriculum",
        media,
        media / "pictures",
        media / "videos",
        media / "sounds",
        account.home / ".config",
        betabox_config,
        betabox_config / "preferences",
    )


def _run_as_workspace_owner(
    script: str,
    *arguments: str,
    uid: int,
    gid: int,
) -> None:
    """Run filesystem provisioning as the recipient."""

    uid_value = _validate_id(uid, name="uid")
    gid_value = _validate_id(gid, name="gid")

    if os.geteuid() != 0:
        raise PermissionError("Workspace provisioning requires root.")

    if uid_value == 0 or gid_value == 0:
        raise RuntimeError("Refusing to provision a workspace as root.")

    subprocess.run(
        [
            "/usr/bin/python3",
            "-I",
            "-B",
            "-c",
            script,
            *arguments,
        ],
        user=uid_value,
        group=gid_value,
        extra_groups=[],
        cwd="/",
        umask=0o077,
        env={
            "PATH": "/usr/bin:/bin",
        },
        check=True,
    )


def ensure_directory(
    directory: str | Path,
    *,
    uid: int,
    gid: int,
) -> None:
    """Create and configure one workspace directory."""

    directory_path = _validate_path(
        directory,
        name="directory",
    )

    _run_as_workspace_owner(
        _WORKSPACE_DIRECTORY_SETUP,
        str(directory_path),
        "2770",
        "1",
        uid=uid,
        gid=gid,
    )


def create_runtime_media(
    service_user: str,
    repository_root: str | Path,
) -> None:
    """Create the runtime media tree for the Betabox service account."""

    service_user_value = _validate_string(
        service_user,
        name="service_user",
    )
    repository_path = _validate_path(
        repository_root,
        name="repository_root",
    )

    try:
        account = pwd.getpwnam(service_user_value)
    except KeyError as exc:
        raise RuntimeError(
            f"Linux account does not exist: {service_user_value}"
        ) from exc

    home = Path(account.pw_dir)
    media = home / "media"
    sounds = media / "sounds"

    for directory in (
        media,
        media / "pictures",
        media / "videos",
        sounds,
    ):
        ensure_directory(
            directory,
            uid=account.pw_uid,
            gid=account.pw_gid,
        )

    assets = repository_path / "deployment" / "assets" / "sounds"

    install_directory(
        assets,
        sounds,
        uid=account.pw_uid,
        gid=account.pw_gid,
    )


def create_workspace(
    account: ProvisionedAccount,
) -> None:
    """Create the workspace for a managed account."""

    expected_home = Path("/home") / account.username

    if account.home != expected_home:
        raise RuntimeError(f"Unexpected account home: {account.home}")

    uid, gid = account_ids(account.username)

    _run_as_workspace_owner(
        _WORKSPACE_DIRECTORY_SETUP,
        str(account.home),
        "0750",
        "0",
        uid=uid,
        gid=gid,
    )

    for directory in workspace_directories(account):
        ensure_directory(
            directory,
            uid=uid,
            gid=gid,
        )


def install_directory(
    source: str | Path,
    destination: str | Path,
    *,
    uid: int,
    gid: int,
) -> None:
    """Install missing assets as the workspace owner."""

    source_path = _validate_path(
        source,
        name="source",
    )

    destination_path = _validate_path(
        destination,
        name="destination",
    )

    _run_as_workspace_owner(
        _WORKSPACE_MEDIA_INSTALL,
        str(source_path),
        str(destination_path),
        uid=uid,
        gid=gid,
    )


def populate_media(
    repository_root: str | Path,
    *,
    accounts: Iterable[ProvisionedAccount] = BETABOX_ACCOUNTS,
) -> None:
    """Install starter media for managed accounts."""

    repository_path = _validate_path(
        repository_root,
        name="repository_root",
    )

    try:
        account_values = tuple(accounts)
    except TypeError as exc:
        raise TypeError("accounts must be iterable") from exc

    assets = repository_path / "deployment" / "assets" / "sounds"

    for account in account_values:
        if not account.install_media:
            continue

        uid, gid = account_ids(account.username)

        install_directory(
            assets,
            account.home / "media" / "sounds",
            uid=uid,
            gid=gid,
        )
