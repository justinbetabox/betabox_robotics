from __future__ import annotations

import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from betabox_robotics.services.install_checks import (
    check_execution_memory_pending,
    check_execution_socket_inactive,
)


REQUIRED = "cgroup_enable=memory cgroup_memory=1"


class PendingMemoryTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.controllers = self.root / "controllers"
        self.boot = self.root / "cmdline.txt"
        self.running = self.root / "running-cmdline"

        self.controllers.write_text("cpuset cpu io pids")

        self.boot.write_text(
            f"console=tty1 rootwait {REQUIRED}\n"
        )

        self.running.write_text(
            "console=tty1 rootwait cgroup_disable=memory"
        )

    def check(self):
        return check_execution_memory_pending(
            controllers_path=self.controllers,
            boot_path=self.boot,
            running_path=self.running,
        )

    def test_valid_pending_reboot(self):
        result = self.check()

        self.assertTrue(result.ok, result.message)

    def test_controller_already_available(self):
        self.controllers.write_text("cpu memory pids")

        self.assertFalse(self.check().ok)

    def test_controller_file_missing(self):
        self.controllers.unlink()

        self.assertFalse(self.check().ok)

    def test_missing_boot_parameters(self):
        for parameters in (
            "",
            "cgroup_enable=memory",
            "cgroup_memory=1",
        ):
            with self.subTest(parameters=parameters):
                self.boot.write_text(
                    f"console=tty1 {parameters}"
                )

                self.assertFalse(self.check().ok)

    def test_conflicting_boot_parameters(self):
        for parameter in (
            "cgroup_disable=memory",
            "cgroup_disable=cpu,memory",
            "cgroup_disable=all",
            "cgroup_memory=0",
        ):
            with self.subTest(parameter=parameter):
                self.boot.write_text(
                    f"{REQUIRED} {parameter}"
                )

                self.assertFalse(self.check().ok)

    def test_parameters_already_active(self):
        self.running.write_text(REQUIRED)

        self.assertFalse(self.check().ok)

    def test_invalid_boot_configuration(self):
        for content in (
            "",
            f"{REQUIRED}\nrootwait\n",
            f"console=tty1 -- {REQUIRED}",
        ):
            with self.subTest(content=content):
                self.boot.write_text(content)

                self.assertFalse(self.check().ok)

    def test_missing_boot_configuration(self):
        self.boot.unlink()

        self.assertFalse(self.check().ok)

    def test_boot_symbolic_link(self):
        original = self.root / "original"

        self.boot.rename(original)
        self.boot.symlink_to(original)

        self.assertFalse(self.check().ok)


class InactiveSocketTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.path = (
            self.root
            / "betabox-execution-student1.sock"
        )

    def check(
        self,
        *,
        state="inactive",
        load="loaded",
        returncode=0,
    ):
        response = subprocess.CompletedProcess(
            args=[],
            returncode=returncode,
            stdout=(
                f"LoadState={load}\n"
                f"ActiveState={state}\n"
            ),
            stderr="",
        )

        with patch(
            "betabox_robotics.services."
            "install_checks.execution.subprocess.run",
            return_value=response,
        ):
            return check_execution_socket_inactive(
                "student1",
                runtime_root=self.root,
            )

    def test_loaded_inactive_socket(self):
        result = self.check()

        self.assertTrue(result.ok, result.message)

    def test_unsafe_socket_states(self):
        for state in (
            "active",
            "activating",
            "deactivating",
            "failed",
            "reloading",
        ):
            with self.subTest(state=state):
                self.assertFalse(
                    self.check(state=state).ok
                )

    def test_missing_socket_unit(self):
        self.assertFalse(
            self.check(load="not-found").ok
        )

    def test_systemctl_failure(self):
        self.assertFalse(
            self.check(returncode=1).ok
        )

    def test_runtime_path_exists(self):
        self.path.touch()

        self.assertFalse(self.check().ok)

    def test_runtime_path_symbolic_link(self):
        self.path.symlink_to(
            self.root / "missing"
        )

        self.assertFalse(self.check().ok)

    def test_systemctl_timeout(self):
        with patch(
            "betabox_robotics.services."
            "install_checks.execution.subprocess.run",
            side_effect=subprocess.TimeoutExpired(
                cmd="systemctl",
                timeout=5,
            ),
        ):
            result = check_execution_socket_inactive(
                "student1",
                runtime_root=self.root,
            )

            self.assertFalse(result.ok)


if __name__ == "__main__":
    unittest.main()
