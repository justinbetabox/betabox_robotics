"""Installed curriculum discovery, release integrity and rollback tests."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from betabox_robotics import __version__
from betabox_robotics.curriculum_format import archive, installer, registry
from betabox_robotics.curriculum_format.storage import CurriculumStorage
from test_curriculum_import import CURRICULUM_ID, make_package


class RegistryAuthorizationTests(unittest.TestCase):
    def test_activation_requires_root(self):
        with patch.object(registry.os, "geteuid", return_value=1000):
            with self.assertRaisesRegex(archive.PackageError, "requires root"):
                registry.activate_release(CURRICULUM_ID, "1.0.0", sdk_version=__version__)


@unittest.skipUnless(os.geteuid() == 0, "Registry filesystem tests require root")
class RegistryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="betabox-registry-test-", dir="/var/lib")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.storage = CurriculumStorage(self.root / "storage")
        self.source = self.root / "test.betabox"

    def install(self, version="1.0.0", curriculum_id=CURRICULUM_ID):
        make_package(self.source, version=version, curriculum_id=curriculum_id)
        return installer.install_package(self.source, storage=self.storage, sdk_version=__version__)

    def discover(self):
        return registry.discover_active(self.storage, sdk_version=__version__)

    def resolve(self, curriculum_id=CURRICULUM_ID):
        return registry.resolve_active(self.storage, curriculum_id, sdk_version=__version__)

    def versions(self):
        return registry.list_versions(self.storage, CURRICULUM_ID, sdk_version=__version__)

    def activate(self, version):
        return registry.activate_release(CURRICULUM_ID, version, storage=self.storage,
                                         sdk_version=__version__)

    def test_absent_storage(self):
        result = self.discover()
        self.assertEqual(result.releases, ())
        self.assertEqual(result.issues, ())
        self.assertFalse(self.storage.root.exists())

    def test_multiple_curricula(self):
        self.install()
        self.install(curriculum_id="second-curriculum")
        result = self.discover()
        self.assertEqual([r.curriculum_id for r in result.releases], [CURRICULUM_ID, "second-curriculum"])
        self.assertEqual(result.issues, ())
        self.assertEqual(self.resolve().version, "1.0.0")

    def test_numeric_order_and_active_selection(self):
        self.install("1.2.0")
        self.install("1.10.0")
        result = self.versions()
        self.assertEqual([r.version for r in result.releases], ["1.2.0", "1.10.0"])
        self.assertEqual(result.issues, ())
        self.assertEqual([r.version for r in self.discover().releases], ["1.10.0"])

    def test_explicit_rollback_and_reactivation(self):
        self.install()
        self.install("2.0.0")
        previous = self.activate("1.0.0")
        self.assertEqual(previous.version, "1.0.0")
        self.assertEqual(self.resolve().version, "1.0.0")
        self.activate("2.0.0")
        self.assertEqual(self.resolve().version, "2.0.0")
        self.assertEqual(len(self.versions().releases), 2)

    def test_inactive_release_not_discovered(self):
        self.install()
        self.storage.active_record(CURRICULUM_ID).unlink()
        self.assertEqual(self.discover().releases, ())
        self.assertIsNone(self.resolve())
        self.assertEqual(len(self.versions().releases), 1)
        self.activate("1.0.0")
        self.assertEqual(self.resolve().version, "1.0.0")

    def test_missing_active_version_no_fallback(self):
        self.install()
        installer.write_active(self.storage, CURRICULUM_ID, "9.0.0")
        result = self.discover()
        self.assertEqual(result.releases, ())
        self.assertEqual(len(result.issues), 1)
        # A deliberately selected verified version can repair a dangling pointer.
        self.activate("1.0.0")
        self.assertEqual(self.resolve().version, "1.0.0")

    def test_malformed_active_isolated(self):
        self.install()
        self.install(curriculum_id="second-curriculum")
        self.storage.active_record(CURRICULUM_ID).write_text('{"curriculum_version":"../bad"}')
        result = self.discover()
        self.assertEqual([r.curriculum_id for r in result.releases], ["second-curriculum"])
        self.assertEqual([i.curriculum_id for i in result.issues], [CURRICULUM_ID])
        with self.assertRaises(ValueError):
            self.activate("1.0.0")

    def test_unsafe_root_rejected(self):
        self.install()
        self.storage.root.chmod(0o777)
        with self.assertRaisesRegex(archive.PackageError, "Unsafe storage object"):
            self.discover()

    def test_active_symlink_rejected(self):
        self.install()
        path = self.storage.active_record(CURRICULUM_ID)
        other = self.root / "other.json"
        path.rename(other)
        path.symlink_to(other)
        self.assertEqual(self.discover().releases, ())
        self.assertEqual(len(self.discover().issues), 1)
        with self.assertRaisesRegex(archive.PackageError, "Unsafe storage object"):
            self.activate("1.0.0")

    def test_release_identity_mismatch(self):
        self.install()
        path = self.storage.manifest_path(CURRICULUM_ID, "1.0.0")
        manifest = json.loads(path.read_bytes())
        manifest["curriculum"]["id"] = "other-curriculum"
        path.write_text(json.dumps(manifest))
        result = self.discover()
        self.assertEqual(result.releases, ())
        self.assertIn("identity mismatch", result.issues[0].message)

    def test_discovery_does_not_read_assets(self):
        self.install()
        with patch.object(registry, "verify_release", side_effect=AssertionError("Full verification called")):
            self.assertEqual(len(self.discover().releases), 1)
        release = self.resolve()
        name = release.manifest["assets"][0]["path"]
        self.assertTrue(release.payload_path(name).is_file())
        with self.assertRaisesRegex(archive.PackageError, "Undeclared payload"):
            release.payload_path("../manifest.json")

    def test_corrupt_payload_prevents_rollback(self):
        self.install()
        self.install("2.0.0")
        old = registry.read_release(self.storage, CURRICULUM_ID, "1.0.0", sdk_version=__version__)
        path = old.payload_path(old.manifest["assets"][0]["path"])
        with path.open("r+b") as stream:
            first = stream.read(1)
            stream.seek(0)
            stream.write(bytes([first[0] ^ 1]))
        with self.assertRaisesRegex(archive.PackageError, "SHA-256 mismatch"):
            self.activate("1.0.0")
        self.assertEqual(self.resolve().version, "2.0.0")

    def test_unexpected_release_entry_prevents_rollback(self):
        self.install()
        self.install("2.0.0")
        target = self.storage.version_directory(CURRICULUM_ID, "1.0.0") / "extra.txt"
        target.write_text("unexpected")
        target.chmod(0o644)
        with self.assertRaisesRegex(archive.PackageError, "Unexpected release file"):
            self.activate("1.0.0")
        self.assertEqual(self.resolve().version, "2.0.0")

    def test_symlink_payload_prevents_rollback(self):
        self.install()
        self.install("2.0.0")
        old = registry.read_release(self.storage, CURRICULUM_ID, "1.0.0", sdk_version=__version__)
        name = old.manifest["assets"][0]["path"]
        path = old.payload_path(name)
        other = self.root / "other-asset"
        path.rename(other)
        path.symlink_to(other)
        with self.assertRaisesRegex(archive.PackageError, "Unsafe storage object"):
            old.payload_path(name)
        with self.assertRaisesRegex(archive.PackageError, "Unsafe storage object"):
            self.activate("1.0.0")
        self.assertEqual(self.resolve().version, "2.0.0")

    def test_failed_activation_preserves_previous_pointer(self):
        self.install()
        self.install("2.0.0")
        with patch.object(registry, "write_active", side_effect=OSError("Simulated failure")):
            with self.assertRaises(OSError):
                self.activate("1.0.0")
        self.assertEqual(self.resolve().version, "2.0.0")

    def test_missing_version_does_not_change_pointer(self):
        self.install()
        with self.assertRaises(FileNotFoundError):
            self.activate("9.0.0")
        self.assertEqual(self.resolve().version, "1.0.0")


if __name__ == "__main__":
    unittest.main()
