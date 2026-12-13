"""Administrative storage and removal regression tests."""
import os
import pwd
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from betabox_robotics import __version__
from betabox_robotics.curriculum_format import admin, archive, installer, registry
from betabox_robotics.curriculum_format.storage import CurriculumStorage
from test_curriculum_import import make_package, CURRICULUM_ID


class AdminAuthorizationTests(unittest.TestCase):
    def test_remove_requires_root(self):
        with patch.object(admin.os, "geteuid", return_value=1000):
            with self.assertRaisesRegex(archive.PackageError, "requires root"):
                admin.remove_curriculum(CURRICULUM_ID)

    def test_remove_requires_confirmation(self):
        with self.assertRaises(SystemExit) as result:
            admin.main(["remove", CURRICULUM_ID])
        self.assertEqual(result.exception.code, 2)

    def test_validate_forwards_arguments(self):
        with patch.object(installer, "main", return_value=None) as handler:
            self.assertEqual(admin.main(["validate", "example.betabox"]), 0)
            handler.assert_called_once_with(["validate", "example.betabox"])

    def test_activate_forwards_arguments(self):
        with patch.object(registry, "main", return_value=None) as handler:
            self.assertEqual(admin.main(["activate", CURRICULUM_ID, "1.0.0"]), 0)
            handler.assert_called_once_with(["activate", CURRICULUM_ID, "1.0.0"])


@unittest.skipUnless(os.geteuid() == 0, "Admin filesystem tests require root")
class AdminFilesystemTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="betabox-admin-test-", dir="/var/lib")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.storage = CurriculumStorage(self.root / "store")
        self.source = self.root / "package.betabox"

    def install(self, version="1.0.0", curriculum_id=CURRICULUM_ID):
        make_package(self.source, version=version, curriculum_id=curriculum_id)
        installer.install_package(self.source, storage=self.storage, sdk_version=__version__)

    def test_storage_initialization_is_idempotent(self):
        installer.initialize_storage(self.storage)
        installer.initialize_storage(self.storage)
        self.assertEqual(admin.check_storage(self.storage, sdk_version=__version__).releases, ())
        self.assertEqual(self.storage.staging.stat().st_mode & 0o777, 0o700)

    def test_check_detects_invalid_active_record(self):
        self.install()
        self.storage.active_record(CURRICULUM_ID).write_text("{}")
        with self.assertRaises(archive.PackageError):
            admin.check_storage(self.storage, sdk_version=__version__)

    def test_remove_all_versions_preserves_other_curriculum_and_work(self):
        self.install()
        self.install("2.0.0")
        self.install(curriculum_id="other-curriculum")
        workspace = self.root / "workspace"
        workspace.mkdir()
        work = workspace / "student.py"
        work.write_text("print(123)")
        admin.remove_curriculum(CURRICULUM_ID, storage=self.storage)
        self.assertFalse(self.storage.curriculum_directory(CURRICULUM_ID).exists())
        self.assertEqual(work.read_text(), "print(123)")
        result = admin.check_storage(self.storage, sdk_version=__version__)
        self.assertEqual([r.curriculum_id for r in result.releases], ["other-curriculum"])
        self.assertEqual(list(self.storage.staging.glob("removed-*")), [])

    def test_remove_refuses_symlink(self):
        self.install()
        external = self.root / "external"
        external.write_text("preserve me")
        link = self.storage.curriculum_directory(CURRICULUM_ID) / "link"
        link.symlink_to(external)
        with self.assertRaises(archive.PackageError):
            admin.remove_curriculum(CURRICULUM_ID, storage=self.storage)
        self.assertEqual(external.read_text(), "preserve me")
        self.assertTrue(self.storage.active_record(CURRICULUM_ID).exists())

    def test_remove_rejects_traversal(self):
        installer.initialize_storage(self.storage)
        with self.assertRaises(ValueError):
            admin.remove_curriculum("../outside", storage=self.storage)

    def test_unprivileged_reader_cannot_write_or_read_private_staging(self):
        self.install()
        self.root.chmod(0o755)
        account = pwd.getpwnam("nobody")
        manifest = self.storage.manifest_path(CURRICULUM_ID, "1.0.0")
        result = subprocess.run(
            [sys.executable, "-I", "-c", """
import pathlib, sys
manifest, staging = map(pathlib.Path, sys.argv[1:])
assert manifest.read_bytes()
for operation in (lambda: manifest.open('ab'),
                  lambda: (manifest.parent / 'extra').touch(),
                  lambda: list(staging.iterdir())):
    try:
        operation()
    except PermissionError:
        pass
    else:
        raise AssertionError('Unexpected unprivileged access')
""", str(manifest), str(self.storage.staging)],
            user=account.pw_uid, group=account.pw_gid, extra_groups=[],
            cwd="/", capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_remove_corrupt_manifest(self):
        self.install()
        self.storage.manifest_path(CURRICULUM_ID, "1.0.0").write_text("invalid")
        admin.remove_curriculum(CURRICULUM_ID, storage=self.storage)
        self.assertFalse(self.storage.curriculum_directory(CURRICULUM_ID).exists())


if __name__ == "__main__":
    unittest.main()
