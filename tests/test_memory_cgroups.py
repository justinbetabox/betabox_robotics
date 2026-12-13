from __future__ import annotations

import contextlib
import io
import os
import runpy
import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from betabox_robotics.services.install_checks import (
    check_execution_memory_controller,
)


HELPER = (
    Path(__file__).resolve().parents[1]
    / "deployment"
    / "configure_memory_cgroups.py"
)

REQUIRED = "cgroup_enable=memory cgroup_memory=1"


class MemoryControllerCheckTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.path = Path(temporary.name) / "controllers"

    def test_memory_available(self):
        self.path.write_text("cpuset cpu io memory pids\n")

        self.assertTrue(
            check_execution_memory_controller(
                path=self.path
            ).ok
        )

    def test_memory_unavailable(self):
        self.path.write_text("cpuset cpu io pids\n")

        self.assertFalse(
            check_execution_memory_controller(
                path=self.path
            ).ok
        )

    def test_missing_controller_file(self):
        self.assertFalse(
            check_execution_memory_controller(
                path=self.path
            ).ok
        )

    def test_empty_controller_file(self):
        self.path.write_text("")

        self.assertFalse(
            check_execution_memory_controller(
                path=self.path
            ).ok
        )

    def test_exact_controller_name(self):
        self.path.write_text("cpu memory_disabled pids")

        self.assertFalse(
            check_execution_memory_controller(
                path=self.path
            ).ok
        )


class BootConfigurationTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.boot = self.root / "cmdline.txt"
        self.running = self.root / "running-cmdline"

        self.backup = (
            self.root / "cmdline.txt.betabox-original"
        )

        self.original = (
            b"console=tty1 root=PARTUUID=test "
            b"rootfstype=ext4 rootwait quiet"
        )

        self.boot.write_bytes(self.original)

        self.running.write_text(
            "cgroup_disable=memory console=tty1"
        )

    def configure(self):
        output = io.StringIO()

        arguments = [
            str(HELPER),
            str(self.boot),
            str(self.running),
        ]

        with (
            patch.object(sys, "argv", arguments),
            patch.object(os, "sync"),
            contextlib.redirect_stdout(output),
        ):
            try:
                runpy.run_path(
                    str(HELPER),
                    run_name="__main__",
                )

            except SystemExit as exc:
                if exc.code not in (None, 0):
                    raise

        return output.getvalue()

    def test_add_required_parameters(self):
        self.configure()

        expected = (
            self.original
            + b" "
            + REQUIRED.encode()
            + b"\n"
        )

        self.assertEqual(
            self.boot.read_bytes(),
            expected,
        )

    def test_original_configuration_backed_up(self):
        self.configure()

        self.assertEqual(
            self.backup.read_bytes(),
            self.original,
        )

    def test_idempotent_configuration(self):
        self.configure()

        configured = self.boot.read_bytes()
        original_backup = self.backup.read_bytes()

        self.configure()

        self.assertEqual(
            self.boot.read_bytes(),
            configured,
        )

        self.assertEqual(
            self.backup.read_bytes(),
            original_backup,
        )

        for parameter in REQUIRED.split():
            self.assertEqual(
                self.boot.read_text().split().count(
                    parameter
                ),
                1,
            )

    def test_partial_configuration(self):
        self.boot.write_bytes(
            self.original + b" cgroup_enable=memory"
        )

        self.configure()

        for parameter in REQUIRED.split():
            self.assertEqual(
                self.boot.read_text().split().count(
                    parameter
                ),
                1,
            )

    def test_existing_backup_preserved(self):
        self.backup.write_bytes(b"original backup")

        self.configure()

        self.assertEqual(
            self.backup.read_bytes(),
            b"original backup",
        )

    def test_reboot_pending(self):
        self.configure()

        configured = self.boot.read_bytes()

        output = self.configure()

        self.assertIn(
            "already configured",
            output,
        )

        self.assertEqual(
            self.boot.read_bytes(),
            configured,
        )

    def test_parameters_active_but_controller_missing(self):
        self.configure()

        self.running.write_text(REQUIRED)

        configured = self.boot.read_bytes()

        with self.assertRaises(SystemExit):
            self.configure()

        self.assertEqual(
            self.boot.read_bytes(),
            configured,
        )

    def test_explicit_memory_disable_rejected(self):
        self.assert_rejected(
            self.original + b" cgroup_disable=memory"
        )

    def test_multiple_disabled_controllers_rejected(self):
        self.assert_rejected(
            self.original + b" cgroup_disable=cpu,memory"
        )

    def test_conflicting_memory_setting_rejected(self):
        self.assert_rejected(
            self.original + b" cgroup_memory=0"
        )

    def test_multiline_configuration_rejected(self):
        self.assert_rejected(
            self.original + b"\nadditional parameters\n"
        )

    def test_empty_configuration_rejected(self):
        self.assert_rejected(b"")

    def test_kernel_argument_separator_rejected(self):
        self.assert_rejected(
            self.original + b" -- init-argument"
        )

    def assert_rejected(self, content):
        self.boot.write_bytes(content)

        with self.assertRaises(SystemExit):
            self.configure()

        self.assertEqual(
            self.boot.read_bytes(),
            content,
        )

        self.assertFalse(self.backup.exists())


if __name__ == "__main__":
    unittest.main()
