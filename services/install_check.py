from __future__ import annotations

import argparse
import os
import pwd
import sys
from pathlib import Path
from typing import cast

from betabox_robotics.config import (
    DEFAULT_PLATFORM_CONFIG,
    PlatformConfig,
)
from betabox_robotics.services.accounts import (
    BETABOX_ACCOUNTS,
    EXECUTION_USERNAMES,
)
from betabox_robotics.services.install_checks import (
    CheckResult,
    check_account_workspace,
    check_ap_profile,
    check_avahi_override,
    check_clock_helper,
    check_clock_sudoers,
    check_command,
    check_config_line,
    check_executable,
    check_execution_account_groups,
    check_execution_account_sudo,
    check_execution_memory_controller,
    check_execution_memory_pending,
    check_execution_socket_inactive,
    check_execution_socket,
    check_import,
    check_nginx_site,
    check_obsolete_audio_sudoers,
    check_offline_dns,
    check_private_curriculum,
    check_public_curriculum,
    check_runtime_media,
    check_service_enabled,
    check_service_installed,
)
from betabox_robotics.services.install_checks.validation import (
    validate_checks,
    validate_config,
    validate_optional_string,
    validate_string,
)


def resolve_service_user(
    requested_user: str | None = None,
) -> str:
    requested_user_value = validate_optional_string(
        requested_user,
        name="requested_user",
    )

    if requested_user_value is not None:
        return requested_user_value

    sudo_user = os.environ.get("SUDO_USER")

    if sudo_user is not None:
        sudo_user_value = sudo_user.strip()

        if sudo_user_value:
            return validate_string(
                sudo_user_value,
                name="SUDO_USER",
            )

    user = pwd.getpwuid(os.getuid())

    return validate_string(
        user.pw_name,
        name="service user",
    )


def collect_checks(
    config: PlatformConfig = DEFAULT_PLATFORM_CONFIG,
    *,
    service_user: str,
    pending_memory_reboot: bool = False,
) -> tuple[CheckResult, ...]:
    config_value = validate_config(config)
    service_user_value = validate_string(
        service_user,
        name="service_user",
    )

    betabox_command = str(Path(sys.executable).parent / "betabox")

    checks: list[CheckResult] = []
    verification = config_value.verification

    # Python dependencies.
    for module in verification.required_python_modules:
        checks.append(check_import(module))

    # Betabox command-line interface.
    checks.append(
        check_command(
            [
                betabox_command,
                "--help",
            ],
            "cli:betabox",
            timeout=verification.command_timeout_seconds,
        )
    )

    checks.append(
        check_command(
            [
                betabox_command,
                "launchpad",
                "--help",
            ],
            "cli:betabox-launchpad",
            timeout=verification.command_timeout_seconds,
        )
    )

    checks.append(
        check_command(
            [
                betabox_command,
                "urls",
            ],
            "cli:betabox-urls",
            timeout=verification.command_timeout_seconds,
        )
    )

    # Raspberry Pi boot configuration.
    for line in verification.required_boot_config_lines:
        checks.append(
            check_config_line(
                line,
                config_value,
            )
        )

    # Managed account workspaces.
    for account in BETABOX_ACCOUNTS:
        checks.append(
            check_account_workspace(
                account.username,
                account.home,
            )
        )

    checks.append(check_runtime_media(service_user_value))

    # Required templates and optional teacher curriculum.
    checks.append(check_private_curriculum())
    checks.append(check_public_curriculum())

    # Offline clock recovery installation checks.
    checks.append(check_executable("fake-hwclock"))

    checks.append(check_service_enabled("fake-hwclock.service"))

    checks.append(check_service_enabled("systemd-timesyncd.service"))

    checks.append(check_clock_helper())

    checks.append(check_clock_sudoers(service_user_value))

    # Required system executables.
    for executable in verification.required_executables:
        checks.append(check_executable(executable))

    # Nginx configuration.
    checks.append(
        check_command(
            ["nginx", "-t"],
            "nginx:configuration",
            timeout=verification.command_timeout_seconds,
        )
    )

    checks.append(
        check_service_enabled(
            "nginx.service",
            timeout=verification.command_timeout_seconds,
        )
    )

    # Core platform services.
    for unit in config_value.services.all_units:
        checks.append(check_service_installed(unit))

        checks.append(
            check_service_enabled(
                unit,
                timeout=verification.command_timeout_seconds,
            )
        )

    # Global execution security checks.
    checks.append(
        check_command(
            ["/usr/sbin/visudo", "--check"],
            "execution-security:sudoers-valid",
            timeout=verification.command_timeout_seconds,
        )
    )

    checks.append(check_obsolete_audio_sudoers())
    if pending_memory_reboot:
        checks.append(check_execution_memory_pending())
    else:
        checks.append(check_execution_memory_controller())

    # Python execution sandbox installation.
    for username in sorted(EXECUTION_USERNAMES):
        unit = f"betabox-execution-{username}"

        socket_unit = f"{unit}.socket"
        service_template = f"{unit}@.service"

        checks.append(check_service_installed(socket_unit))

        checks.append(check_service_installed(service_template))

        checks.append(
            check_service_enabled(
                socket_unit,
                timeout=verification.command_timeout_seconds,
            )
        )

        if pending_memory_reboot:
            checks.append(
                check_execution_socket_inactive(
                    username,
                    timeout=verification.command_timeout_seconds,
                )
            )
        else:
            checks.append(
                check_command(
                    [
                        "systemctl",
                        "is-active",
                        socket_unit,
                    ],
                    f"execution-socket-active:{username}",
                    timeout=verification.command_timeout_seconds,
                )
            )

            checks.append(
                check_execution_socket(
                    username,
                    service_user_value,
                )
            )

        checks.append(check_execution_account_groups(username))

        checks.append(
            check_execution_account_sudo(
                username,
                timeout=verification.command_timeout_seconds,
            )
        )

    # Network configuration.
    checks.append(check_avahi_override())

    checks.append(check_nginx_site())

    checks.append(check_offline_dns(config_value))

    checks.append(check_ap_profile(config_value))

    return tuple(checks)


def print_results(
    checks: tuple[CheckResult, ...],
    *,
    pending_memory_reboot: bool = False,
) -> bool:
    checks_value = validate_checks(checks)

    print()
    print("Betabox Install Check")
    print("=====================")
    print()

    all_ok = True

    for check in checks_value:
        status = "OK" if check.ok else "FAIL"

        print(f"[{status}] {check.name}")

        if check.message:
            print(f"     {check.message}")

        if not check.ok:
            all_ok = False

    print()

    if all_ok:
        if pending_memory_reboot:
            print("Betabox staged installation checks passed.")
            print("Runtime verification pending reboot.")
        else:
            print("Betabox installation check passed.")
        print()
        print("A reboot is required before hardware verification.")
        print()
        print("After reboot:")
        print("  source /opt/betabox/venv/bin/activate")
        print("  betabox verify")
        print("  betabox doctor")
    else:
        print("Betabox installation check failed.")

    return all_ok


def parse_args(
    argv: list[str] | None = None,
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=("Verify the Betabox software installation."),
    )

    _ = parser.add_argument(
        "--service-user",
        help=(
            "Linux account used by Betabox services. "
            "Defaults to SUDO_USER when run through sudo."
        ),
    )

    parser.add_argument(
        "--pending-memory-reboot",
        action="store_true",
        help="Verify staged installation before memory controller activation",
    )

    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
) -> int:
    args = parse_args(argv)

    try:
        requested_user = cast(
            object,
            args.service_user,
        )

        service_user = resolve_service_user(
            None
            if requested_user is None
            else validate_string(
                requested_user,
                name="service_user",
            )
        )

        checks = collect_checks(
            DEFAULT_PLATFORM_CONFIG,
            service_user=service_user,
            pending_memory_reboot=args.pending_memory_reboot,
        )

    except (
        TypeError,
        ValueError,
        KeyError,
        OSError,
    ) as exc:
        print(str(exc))
        return 1

    return 0 if print_results(
        checks,
        pending_memory_reboot=args.pending_memory_reboot,
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
