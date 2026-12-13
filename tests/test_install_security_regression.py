from __future__ import annotations

import os
import pwd
import socket
import subprocess
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from betabox_robotics.services import curriculum
from betabox_robotics.services.install_checks import (
    execution as execution_checks,
)
from betabox_robotics.services.install_checks import (
    check_execution_socket,
    check_execution_account_groups,
    check_execution_account_sudo,
    check_obsolete_audio_sudoers,
    check_private_curriculum,
)


class ExecutionSocketTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.path = (
            self.root / "betabox-execution-student1.sock"
        )

        self.service_user = pwd.getpwuid(
            os.getuid()
        ).pw_name

    def check(self):
        return check_execution_socket(
            "student1",
            self.service_user,
            runtime_root=self.root,
        )

    def create_socket(self):
        server = socket.socket(
            socket.AF_UNIX,
            socket.SOCK_STREAM,
        )

        self.addCleanup(server.close)

        server.bind(str(self.path))
        server.listen(1)

        self.path.chmod(0o600)

    def test_missing_socket(self):
        self.assertFalse(self.check().ok)

    def test_regular_file(self):
        self.path.touch()
        self.path.chmod(0o600)

        self.assertFalse(self.check().ok)

    def test_valid_socket(self):
        self.create_socket()

        self.assertTrue(self.check().ok)

    def test_incorrect_socket_permissions(self):
        self.create_socket()

        for mode in (0o644, 0o660, 0o666, 0o700):
            with self.subTest(mode=mode):
                self.path.chmod(mode)
                self.assertFalse(self.check().ok)

    def test_incorrect_socket_ownership(self):
        self.create_socket()

        for uid, gid in (
            (os.getuid() + 1, os.getgid()),
            (os.getuid(), os.getgid() + 1),
        ):
            with self.subTest(uid=uid, gid=gid):
                owner = SimpleNamespace(
                    pw_uid=uid,
                    pw_gid=gid,
                )

                with patch.object(
                    execution_checks.pwd,
                    "getpwnam",
                    return_value=owner,
                ):
                    self.assertFalse(self.check().ok)

    def test_symbolic_link(self):
        self.create_socket()

        actual = self.root / "actual.sock"

        self.path.rename(actual)
        self.path.symlink_to(actual)

        self.assertFalse(self.check().ok)


class ExecutionAccountTests(unittest.TestCase):

    def test_group_restrictions(self):
        account = SimpleNamespace(
            pw_uid=1004,
            pw_gid=1005,
        )

        groups = {
            "student1": SimpleNamespace(
                gr_gid=1005,
                gr_name="student1",
            ),
            "betabox": SimpleNamespace(
                gr_gid=1001,
                gr_name="betabox",
            ),
            "gpio": SimpleNamespace(
                gr_gid=997,
                gr_name="gpio",
            ),
        }

        groups_by_id = {
            group.gr_gid: group
            for group in groups.values()
        }

        with (
            patch.object(
                execution_checks.pwd,
                "getpwnam",
                return_value=account,
            ),
            patch.object(
                execution_checks.grp,
                "getgrnam",
                side_effect=groups.__getitem__,
            ),
            patch.object(
                execution_checks.grp,
                "getgrgid",
                side_effect=groups_by_id.__getitem__,
            ),
        ):
            for memberships, expected in (
                ([1005, 1001], True),
                ([1005], False),
                ([1005, 1001, 997], False),
            ):
                with self.subTest(groups=memberships):
                    with patch.object(
                        execution_checks.os,
                        "getgrouplist",
                        return_value=memberships,
                    ):
                        result = (
                            check_execution_account_groups(
                                "student1"
                            )
                        )

                        self.assertEqual(
                            result.ok,
                            expected,
                            result.message,
                        )

    def test_sudo_denial(self):
        denial = (
            "User student1 is not allowed "
            "to run sudo on Betabox-322b.\n"
        )

        for returncode in (0, 1):
            with self.subTest(returncode=returncode):
                response = subprocess.CompletedProcess(
                    args=[],
                    returncode=returncode,
                    stdout=denial,
                    stderr="",
                )

                with (
                    patch.object(
                        execution_checks.os,
                        "geteuid",
                        return_value=0,
                    ),
                    patch.object(
                        execution_checks.subprocess,
                        "run",
                        return_value=response,
                    ),
                ):
                    result = check_execution_account_sudo(
                        "student1"
                    )

                    self.assertTrue(
                        result.ok,
                        result.message,
                    )

    def test_sudo_privileges_and_errors(self):
        cases = (
            (0, "(ALL) NOPASSWD: ALL", ""),
            (0, "(root) /usr/bin/systemctl", ""),
            (1, "", "sudo: a password is required"),
            (1, "", "sudo: invalid sudoers configuration"),
            (1, "", ""),
            (
                0,
                "User student2 is not allowed "
                "to run sudo on Betabox-322b.",
                "",
            ),
            (
                0,
                "User student1 is not allowed "
                "to run sudo on Betabox-322b.",
                "Unexpected policy error",
            ),
        )

        for returncode, stdout, stderr in cases:
            with self.subTest(
                stdout=stdout,
                stderr=stderr,
            ):
                response = subprocess.CompletedProcess(
                    args=[],
                    returncode=returncode,
                    stdout=stdout,
                    stderr=stderr,
                )

                with (
                    patch.object(
                        execution_checks.os,
                        "geteuid",
                        return_value=0,
                    ),
                    patch.object(
                        execution_checks.subprocess,
                        "run",
                        return_value=response,
                    ),
                ):
                    result = check_execution_account_sudo(
                        "student1"
                    )

                    self.assertFalse(result.ok)

    def test_sudo_timeout(self):
        with (
            patch.object(
                execution_checks.os,
                "geteuid",
                return_value=0,
            ),
            patch.object(
                execution_checks.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired(
                    cmd="sudo",
                    timeout=5,
                ),
            ),
        ):
            self.assertFalse(
                check_execution_account_sudo(
                    "student1"
                ).ok
            )

    def test_obsolete_audio_policy(self):
        with tempfile.TemporaryDirectory() as temporary:
            policy = Path(temporary) / "betabox-audio"

            self.assertTrue(
                check_obsolete_audio_sudoers(
                    path=policy
                ).ok
            )

            policy.touch()

            self.assertFalse(
                check_obsolete_audio_sudoers(
                    path=policy
                ).ok
            )

            policy.unlink()
            policy.symlink_to(
                Path(temporary) / "missing"
            )

            self.assertFalse(
                check_obsolete_audio_sudoers(
                    path=policy
                ).ok
            )


@unittest.skipUnless(
    os.geteuid() == 0,
    "Private curriculum tests require root",
)
class CurriculumInstallationTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.repository = self.root / "repository"

        self.teacher = (
            self.root
            / "betabox"
            / "curriculum"
            / "teacher"
        )

        for unit, minimum in curriculum.UNITS.items():
            directory = (
                self.repository / "curriculum" / unit
            )

            directory.mkdir(parents=True)

            for index in range(minimum):
                path = directory / f"lesson{index:02}.ipynb"
                path.write_text("{}")

        override = patch.object(
            curriculum,
            "TEACHER_ROOT",
            self.teacher,
        )

        override.start()
        self.addCleanup(override.stop)

    def check(self):
        return check_private_curriculum(
            repository_root=self.repository,
        )

    def create_teacher(self):
        for directory in (
            self.teacher.parent.parent,
            self.teacher.parent,
            self.teacher,
        ):
            directory.mkdir(mode=0o700)
            directory.chmod(0o700)

        for unit, minimum in curriculum.UNITS.items():
            directory = self.teacher / unit

            directory.mkdir(mode=0o700)
            directory.chmod(0o700)

            for index in range(minimum):
                path = directory / f"lesson{index:02}.ipynb"
                path.write_text("{}")
                path.chmod(0o600)

    def test_missing_teacher_allowed(self):
        self.assertTrue(self.check().ok)

    def test_valid_teacher_allowed(self):
        self.create_teacher()

        result = self.check()

        self.assertTrue(
            result.ok,
            result.message,
        )

    def test_invalid_teacher_permissions(self):
        self.create_teacher()

        self.teacher.chmod(0o755)

        self.assertFalse(self.check().ok)

    def test_invalid_notebook_permissions(self):
        self.create_teacher()

        path = next(
            self.teacher.rglob("*.ipynb")
        )

        path.chmod(0o644)

        self.assertFalse(self.check().ok)

    def test_incomplete_teacher_package(self):
        self.create_teacher()

        path = next(
            self.teacher.rglob("*.ipynb")
        )

        path.unlink()

        self.assertFalse(self.check().ok)

    def test_teacher_filename_mismatch(self):
        self.create_teacher()

        path = next(
            self.teacher.rglob("*.ipynb")
        )

        path.rename(
            path.with_name("lesson999.ipynb")
        )

        self.assertFalse(self.check().ok)

    def test_teacher_symbolic_link(self):
        self.create_teacher()

        path = next(
            self.teacher.rglob("*.ipynb")
        )

        path.unlink()
        path.symlink_to("/etc/passwd")

        self.assertFalse(self.check().ok)

    def test_missing_student_curriculum(self):
        path = next(
            self.repository.rglob("*.ipynb")
        )

        path.unlink()

        self.assertFalse(self.check().ok)


if __name__ == "__main__":
    unittest.main()
