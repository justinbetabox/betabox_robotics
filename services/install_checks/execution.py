from __future__ import annotations

import grp
import os
import pwd
import re
import stat
import subprocess
from pathlib import Path

from betabox_robotics.services.accounts import (
    BETABOX_SHARED_GROUP,
    EXECUTION_USERNAMES,
)

from .models import CheckResult


def check_execution_socket(
    username: str,
    service_user: str,
    *,
    runtime_root: str | Path = "/run",
) -> CheckResult:
    """Verify execution socket type, ownership, and permissions."""

    if username not in EXECUTION_USERNAMES:
        raise ValueError(f"Unsupported execution account: {username}")

    name = f"execution-socket-security:{username}"

    path = Path(runtime_root) / f"betabox-execution-{username}.sock"

    try:
        owner = pwd.getpwnam(service_user)
        info = path.lstat()

    except (KeyError, OSError) as exc:
        return CheckResult(
            name=name,
            ok=False,
            message=str(exc),
        )

    problems = []

    if not stat.S_ISSOCK(info.st_mode):
        problems.append("not a Unix socket")

    if info.st_uid != owner.pw_uid:
        problems.append(f"incorrect owner UID: {info.st_uid}")

    if info.st_gid != owner.pw_gid:
        problems.append(f"incorrect group GID: {info.st_gid}")

    mode = stat.S_IMODE(info.st_mode)

    if mode != 0o600:
        problems.append(f"incorrect permissions: {mode:04o}")

    return CheckResult(
        name=name,
        ok=not problems,
        message=(
            "; ".join(problems)
            if problems
            else f"{path}: correct type, ownership and mode 0600"
        ),
    )


def check_execution_account_groups(
    username: str,
) -> CheckResult:
    """Verify that execution accounts have only authorized groups."""

    if username not in EXECUTION_USERNAMES:
        raise ValueError(f"Unsupported execution account: {username}")

    name = f"execution-account-groups:{username}"

    try:
        account = pwd.getpwnam(username)

        primary_group = grp.getgrnam(username)
        shared_group = grp.getgrnam(BETABOX_SHARED_GROUP)

        expected = {
            primary_group.gr_gid,
            shared_group.gr_gid,
        }

        actual = set(
            os.getgrouplist(
                username,
                account.pw_gid,
            )
        )

        actual_names = sorted(grp.getgrgid(gid).gr_name for gid in actual)

    except (KeyError, OSError) as exc:
        return CheckResult(
            name=name,
            ok=False,
            message=str(exc),
        )

    problems = []

    if account.pw_uid == 0:
        problems.append("account has root UID")

    if account.pw_gid == 0:
        problems.append("account has root primary GID")

    if account.pw_gid != primary_group.gr_gid:
        problems.append("incorrect primary group")

    if actual != expected:
        problems.append("unexpected group membership: " + ", ".join(actual_names))

    return CheckResult(
        name=name,
        ok=not problems,
        message=(
            "; ".join(problems)
            if problems
            else "Authorized groups: " + ", ".join(actual_names)
        ),
    )


def check_execution_account_sudo(
    username: str,
    *,
    timeout: int = 5,
) -> CheckResult:
    """Verify that an execution account has no sudo privileges."""

    if username not in EXECUTION_USERNAMES:
        raise ValueError(f"Unsupported execution account: {username}")

    name = f"execution-account-sudo:{username}"

    if os.geteuid() != 0:
        return CheckResult(
            name=name,
            ok=False,
            message="Root privileges required to inspect sudo policy",
        )

    try:
        result = subprocess.run(
            [
                "/usr/bin/sudo",
                "-n",
                "-l",
                "-U",
                username,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            env={
                "PATH": "/usr/bin:/bin",
                "LC_ALL": "C",
            },
        )

    except (OSError, subprocess.TimeoutExpired) as exc:
        return CheckResult(
            name=name,
            ok=False,
            message=str(exc),
        )

    output = "\n".join(
        (
            result.stdout.strip(),
            result.stderr.strip(),
        )
    ).strip()

    denial_pattern = (
        rf"User {re.escape(username)} "
        rf"is not allowed to run sudo on "
        rf"\S+\."
    )

    if result.returncode in (0, 1) and re.fullmatch(denial_pattern, output) is not None:
        return CheckResult(
            name=name,
            ok=True,
            message="No sudo privileges",
        )

    return CheckResult(
        name=name,
        ok=False,
        message=(
            "Unexpected sudo privileges or policy error: "
            + (output or "No diagnostic output")
        ),
    )


def check_obsolete_audio_sudoers(
    *,
    path: str | Path = "/etc/sudoers.d/betabox-audio",
) -> CheckResult:
    """Verify that obsolete direct Audio privileges are absent."""

    name = "execution-security:obsolete-audio-sudoers"
    policy = Path(path)

    try:
        policy.lstat()

    except FileNotFoundError:
        return CheckResult(
            name=name,
            ok=True,
            message="Obsolete Audio sudoers policy absent",
        )

    except OSError as exc:
        return CheckResult(
            name=name,
            ok=False,
            message=str(exc),
        )

    return CheckResult(
        name=name,
        ok=False,
        message=f"Obsolete Audio sudoers policy exists: {policy}",
    )


def check_execution_memory_controller(
    *,
    path: str | Path = "/sys/fs/cgroup/cgroup.controllers",
) -> CheckResult:
    """Verify that the execution sandbox can enforce memory limits."""

    name = "execution-security:memory-controller"

    try:
        controllers = Path(path).read_text().split()

    except OSError as exc:
        return CheckResult(
            name=name,
            ok=False,
            message=f"Unable to read cgroup controllers: {exc}",
        )

    if "memory" not in controllers:
        return CheckResult(
            name=name,
            ok=False,
            message=(
                "Memory controller unavailable. "
                "Run the Betabox installer and reboot."
            ),
        )

    return CheckResult(
        name=name,
        ok=True,
        message="Cgroup v2 memory controller available",
    )


def check_execution_memory_pending(
    *,
    controllers_path: str | Path = "/sys/fs/cgroup/cgroup.controllers",
    boot_path: str | Path = "/boot/firmware/cmdline.txt",
    running_path: str | Path = "/proc/cmdline",
) -> CheckResult:
    """Verify that memory activation is safely pending reboot."""

    name = "execution-security:memory-reboot-pending"

    required = {
        "cgroup_enable=memory",
        "cgroup_memory=1",
    }

    try:
        controllers = Path(controllers_path).read_text().split()
        boot = Path(boot_path)

        if not stat.S_ISREG(boot.lstat().st_mode):
            raise ValueError("Invalid boot command line file")

        lines = boot.read_text().splitlines()
        running = Path(running_path).read_text().split()

        if len(lines) != 1 or not lines[0].strip():
            raise ValueError("Invalid boot command line")

        parameters = lines[0].split()

        if "memory" in controllers:
            raise ValueError("Memory controller is already available")

        if "--" in parameters:
            raise ValueError("Unsupported kernel argument separator")

        if not required.issubset(parameters):
            raise ValueError("Required boot parameters are missing")

        for parameter in parameters:
            if parameter.startswith("cgroup_disable="):
                disabled = parameter.split("=", 1)[1].split(",")

                if "memory" in disabled or "all" in disabled:
                    raise ValueError("Memory cgroups explicitly disabled")

            if (
                parameter.startswith("cgroup_memory=")
                and parameter != "cgroup_memory=1"
            ):
                raise ValueError("Conflicting memory configuration")

        if required.issubset(running):
            raise ValueError(
                "Required parameters already active but controller missing"
            )

    except (OSError, ValueError) as exc:
        return CheckResult(
            name=name,
            ok=False,
            message=str(exc),
        )

    return CheckResult(
        name=name,
        ok=True,
        message="Boot parameters configured; activation pending reboot",
    )


def check_execution_socket_inactive(
    username: str,
    *,
    runtime_root: str | Path = "/run",
    timeout: int = 5,
) -> CheckResult:
    """Verify that a staged execution socket cannot accept connections."""

    if username not in EXECUTION_USERNAMES:
        raise ValueError(f"Unsupported execution account: {username}")

    name = f"execution-socket-inactive:{username}"
    unit = f"betabox-execution-{username}.socket"
    path = Path(runtime_root) / unit.replace(".socket", ".sock")

    try:
        result = subprocess.run(
            [
                "/usr/bin/systemctl",
                "show",
                "--property=LoadState",
                "--property=ActiveState",
                unit,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )

        properties = set(result.stdout.splitlines())

        if (
            result.returncode != 0
            or "LoadState=loaded" not in properties
            or "ActiveState=inactive" not in properties
        ):
            return CheckResult(
                name=name,
                ok=False,
                message="Execution socket is not safely inactive",
            )

        try:
            path.lstat()
        except FileNotFoundError:
            pass
        else:
            return CheckResult(
                name=name,
                ok=False,
                message=f"Unexpected runtime socket path: {path}",
            )

    except (OSError, subprocess.TimeoutExpired) as exc:
        return CheckResult(
            name=name,
            ok=False,
            message=str(exc),
        )

    return CheckResult(
        name=name,
        ok=True,
        message="Execution socket inactive; startup pending reboot",
    )
