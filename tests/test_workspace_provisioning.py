import os
import pwd
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from betabox_robotics.services.workspace import (
    ensure_directory,
    install_directory,
)


@unittest.skipUnless(
    os.geteuid() == 0,
    "Workspace integration tests require root",
)
class WorkspaceProvisioningTests(unittest.TestCase):
    def setUp(self):
        account = pwd.getpwnam("nobody")

        self.uid = account.pw_uid
        self.gid = account.pw_gid

        self.temporary = tempfile.TemporaryDirectory(
            prefix="betabox-workspace-security-",
            dir="/var/tmp",
        )

        self.addCleanup(self.temporary.cleanup)

        self.root = Path(self.temporary.name)
        self.root.chmod(0o755)

        self.home = self.root / "workspace"
        self.home.mkdir()
        os.chown(self.home, self.uid, self.gid)
        self.home.chmod(0o750)

        self.source = self.root / "source"
        self.source.mkdir(mode=0o755)

        self.asset = self.source / "sound.wav"
        self.asset.write_bytes(b"Original audio")
        self.asset.chmod(0o644)

        self.destination = self.home / "sounds"

        self.ensure(self.destination)

        self.protected = self.root / "protected"
        self.protected.mkdir(mode=0o755)

        self.sentinel = self.protected / "sentinel.txt"
        self.sentinel.write_text("Do not modify")
        self.sentinel.chmod(0o644)

    def ensure(self, path):
        ensure_directory(
            path,
            uid=self.uid,
            gid=self.gid,
        )

    def install(self):
        install_directory(
            self.source,
            self.destination,
            uid=self.uid,
            gid=self.gid,
        )

    def assert_rejected(self, operation):
        with self.assertRaises((subprocess.CalledProcessError, RuntimeError)):
            operation()

    def test_valid_directory(self):
        info = self.destination.stat()

        self.assertEqual(info.st_uid, self.uid)
        self.assertEqual(info.st_gid, self.gid)
        self.assertEqual(
            stat.S_IMODE(info.st_mode),
            0o2770,
        )

    def test_root_owned_directory(self):
        target = self.home / "root-owned"
        target.mkdir(mode=0o755)
        target.chmod(0o755)

        self.assert_rejected(lambda: self.ensure(target))

        self.assertEqual(target.stat().st_uid, 0)
        self.assertEqual(
            stat.S_IMODE(target.stat().st_mode),
            0o755,
        )

    def test_incorrect_group(self):
        target = self.home / "wrong-group"
        target.mkdir()

        os.chown(target, self.uid, 0)
        target.chmod(0o750)

        self.assert_rejected(lambda: self.ensure(target))

        self.assertEqual(target.stat().st_gid, 0)

    def test_directory_symlink(self):
        target = self.home / "linked-directory"
        target.symlink_to(
            self.protected,
            target_is_directory=True,
        )

        self.assert_rejected(lambda: self.ensure(target))

        self.assertTrue(target.is_symlink())

    def test_parent_symlink(self):
        target = self.home / "linked-parent"
        target.symlink_to(
            self.protected,
            target_is_directory=True,
        )

        self.assert_rejected(lambda: self.ensure(target / "child"))

        self.assertFalse((self.protected / "child").exists())

    def test_source_symlink(self):
        target = self.source / "linked.wav"
        target.symlink_to(self.sentinel)

        self.assert_rejected(self.install)

        self.assertFalse((self.destination / target.name).exists())

    def test_destination_symlink(self):
        target = self.destination / self.asset.name
        target.symlink_to(self.sentinel)

        self.assert_rejected(self.install)

        self.assertTrue(target.is_symlink())
        self.assertEqual(
            self.sentinel.read_text(),
            "Do not modify",
        )

    def test_directory_conflict(self):
        target = self.home / "not-a-directory"
        target.write_text("Existing file")

        self.assert_rejected(lambda: self.ensure(target))

        self.assertEqual(
            target.read_text(),
            "Existing file",
        )

    def test_media_file_conflict(self):
        target = self.destination / self.asset.name
        self.ensure(target)

        self.assert_rejected(self.install)

        self.assertTrue(target.is_dir())

    def test_existing_media_preserved(self):
        self.install()

        target = self.destination / self.asset.name

        self.assertEqual(
            target.read_bytes(),
            b"Original audio",
        )

        self.asset.write_bytes(b"Changed source")

        self.install()

        self.assertEqual(
            target.read_bytes(),
            b"Original audio",
        )

    def test_root_identity_rejected(self):
        for uid, gid in (
            (0, self.gid),
            (self.uid, 0),
            (0, 0),
        ):
            with self.subTest(uid=uid, gid=gid):
                self.assert_rejected(
                    lambda: ensure_directory(
                        self.destination,
                        uid=uid,
                        gid=gid,
                    )
                )

    def tearDown(self):
        self.assertEqual(
            self.sentinel.read_text(),
            "Do not modify",
        )


if __name__ == "__main__":
    unittest.main()
