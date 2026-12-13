"""Production archive and atomic installation regression tests."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from betabox_robotics import __version__
from betabox_robotics.curriculum_format import archive, installer
from betabox_robotics.curriculum_format.storage import CurriculumStorage

REFERENCE = (Path(__file__).resolve().parents[1] / "curriculum_format" /
             "examples" / "reference-curriculum.betabox")
CURRICULUM_ID = "import-test-curriculum"


def make_package(path, *, version="1.0.0", transform=None, extra=None,
                 curriculum_id=CURRICULUM_ID):
    with zipfile.ZipFile(REFERENCE) as original:
        manifest = json.loads(original.read("manifest.json"))
        files = {name: original.read(name) for name in original.namelist()
                 if name != "manifest.json"}
    manifest["curriculum"]["id"] = curriculum_id
    manifest["curriculum_version"] = version
    if transform is not None:
        transform(manifest, files)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as target:
        target.writestr("manifest.json", json.dumps(manifest))
        for name, data in files.items():
            target.writestr(name, data)
        if extra is not None:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                target.writestr(*extra)
    return path


def replace_payload(manifest, files, name, data, *, update_hash=True):
    files[name] = data
    for record in manifest["files"]:
        if record["path"] == name:
            record["size_bytes"] = len(data)
            if update_hash:
                record["sha256"] = hashlib.sha256(data).hexdigest()
            return
    raise AssertionError(name)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "test.betabox"

    def extract(self, source=None):
        with tempfile.TemporaryDirectory(dir=self.root) as destination:
            return archive.extract_validated_package(
                source or self.source, Path(destination), sdk_version=__version__)

    def test_valid_package(self):
        make_package(self.source)
        with tempfile.TemporaryDirectory(dir=self.root) as destination:
            destination = Path(destination)
            manifest = archive.extract_validated_package(
                self.source, destination, sdk_version=__version__)
            self.assertEqual(manifest["curriculum"]["id"], CURRICULUM_ID)
            for record in manifest["files"]:
                data = (destination / record["path"]).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), record["sha256"])
            self.assertEqual(stat.S_IMODE((destination / "manifest.json").stat().st_mode), 0o600)

    def test_traversal_and_invalid_names(self):
        for name in ("../escape", "/absolute", "assets//file", "assets\\file", "assets/./file"):
            with self.subTest(name=name):
                make_package(self.source, extra=(name, b"bad"))
                with self.assertRaisesRegex(archive.PackageError, "Unsafe archive path"):
                    self.extract()
        self.assertFalse((self.root / "escape").exists())

    def test_duplicate_entry(self):
        make_package(self.source, extra=("manifest.json", b"{}"))
        with self.assertRaisesRegex(archive.PackageError, "Duplicate archive entry"):
            self.extract()

    def test_symlink_and_special_file(self):
        for mode in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFCHR):
            with self.subTest(mode=mode):
                entry = zipfile.ZipInfo("assets/unsafe")
                entry.create_system = 3
                entry.external_attr = (mode | 0o777) << 16
                make_package(self.source, extra=(entry, b"bad"))
                with self.assertRaisesRegex(archive.PackageError, "Not a regular file"):
                    self.extract()

    def test_unknown_file(self):
        make_package(self.source, extra=("extra.txt", b"bad"))
        with self.assertRaisesRegex(archive.PackageError, "inventory"):
            self.extract()

    def test_bad_checksum(self):
        def modify(manifest, files):
            name = "assets/images/car-top-view.webp"
            data = files[name]
            replace_payload(manifest, files, name, bytes([data[0] ^ 1]) + data[1:], update_hash=False)
        make_package(self.source, transform=modify)
        with self.assertRaisesRegex(archive.PackageError, "SHA-256 mismatch"):
            self.extract()

    def test_mislabeled_media_with_valid_checksum(self):
        def modify(manifest, files):
            replace_payload(manifest, files, "assets/images/car-top-view.webp", b"not a WebP file")
        make_package(self.source, transform=modify)
        with self.assertRaisesRegex(archive.PackageError, "Asset content does not match"):
            self.extract()

    def test_invalid_lesson_with_valid_checksum(self):
        def modify(manifest, files):
            name = next(name for name in files if name.startswith("courses/"))
            document = json.loads(files[name])
            document["id"] = "wrong-lesson"
            replace_payload(manifest, files, name, json.dumps(document).encode())
        make_package(self.source, transform=modify)
        with self.assertRaisesRegex(archive.PackageError, "Lesson ID mismatch"):
            self.extract()

    def test_size_limits(self):
        make_package(self.source)
        for name, value in (("MAX_ARCHIVE", 1), ("MAX_EXTRACTED", 1),
                            ("MAX_ENTRIES", 1), ("MAX_MANIFEST", 1),
                            ("MAX_CENTRAL_DIRECTORY", 1)):
            with self.subTest(limit=name), patch.object(archive, name, value):
                with self.assertRaises(archive.PackageError):
                    self.extract()

    def test_invalid_json(self):
        for value in (b'{"x": 1, "x": 2}', b'{"x": NaN}', b'{"x": 1e999}',
                      b'{"x": "\\ud800"}', b'\xef\xbb\xbf{}'):
            with self.subTest(value=value), self.assertRaises(archive.PackageError):
                archive.parse_json(value)

    def test_incompatible_sdk(self):
        def modify(manifest, files):
            manifest["compatibility"]["minimum_sdk_version"] = "9999.0.0"
            manifest["compatibility"].pop("maximum_sdk_version_exclusive", None)
        make_package(self.source, transform=modify)
        with self.assertRaises(archive.PackageError):
            self.extract()

    def test_source_symlink(self):
        make_package(self.source)
        link = self.root / "link.betabox"
        link.symlink_to(self.source)
        with self.assertRaises(archive.PackageError):
            self.extract(link)

    def test_corrupted_zip(self):
        self.source.write_bytes(b"not a zip archive")
        with self.assertRaises(archive.PackageError):
            self.extract()

    def test_nonempty_extraction_directory(self):
        make_package(self.source)
        with tempfile.TemporaryDirectory(dir=self.root) as destination:
            destination = Path(destination)
            (destination / "existing").write_text("keep me")
            with self.assertRaisesRegex(archive.PackageError, "empty private directory"):
                archive.extract_validated_package(self.source, destination, sdk_version=__version__)
            self.assertEqual((destination / "existing").read_text(), "keep me")


@unittest.skipUnless(os.geteuid() == 0, "Installation tests require root")
class InstallationTests(unittest.TestCase):
    def setUp(self):
        # /var/lib is a trusted parent, unlike the world-writable /tmp.
        temp = tempfile.TemporaryDirectory(prefix="betabox-import-test-", dir="/var/lib")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.storage = CurriculumStorage(self.root / "storage")
        self.source = self.root / "test.betabox"

    def install(self, version="1.0.0", **options):
        make_package(self.source, version=version, **options)
        return installer.install_package(self.source, storage=self.storage, sdk_version=__version__)

    def active(self):
        return installer.read_active(self.storage, CURRICULUM_ID)

    def assert_clean_staging(self):
        self.assertEqual(list(self.storage.staging.iterdir()), [self.storage.installation_lock])

    def test_install_and_permissions(self):
        manifest = self.install()
        self.assertEqual(self.active(), "1.0.0")
        release = self.storage.version_directory(CURRICULUM_ID, "1.0.0")
        self.assertEqual(json.loads((release / "manifest.json").read_bytes()), manifest)
        for path in (release, *release.rglob("*"), self.storage.active_record(CURRICULUM_ID)):
            info = path.lstat()
            self.assertEqual((info.st_uid, info.st_gid), (0, 0))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o755 if path.is_dir() else 0o644)
        self.assert_clean_staging()

    def test_upgrade_preserves_previous_release(self):
        self.install()
        previous = self.storage.version_directory(CURRICULUM_ID, "1.0.0")
        original = (previous / "manifest.json").read_bytes()
        self.install("1.1.0")
        self.assertEqual(self.active(), "1.1.0")
        self.assertEqual((previous / "manifest.json").read_bytes(), original)
        self.assert_clean_staging()

    def test_failed_validation_preserves_active_release(self):
        self.install()
        def modify(manifest, files):
            replace_payload(manifest, files, "assets/images/car-top-view.webp", b"bad")
        with self.assertRaises(archive.PackageError):
            self.install("1.1.0", transform=modify)
        self.assertEqual(self.active(), "1.0.0")
        self.assertFalse(self.storage.version_directory(CURRICULUM_ID, "1.1.0").exists())
        self.assert_clean_staging()

    def test_failed_activation_preserves_active_release(self):
        self.install()
        with patch.object(installer, "write_active", side_effect=OSError("Simulated failure")):
            with self.assertRaises(OSError):
                self.install("1.1.0")
        self.assertEqual(self.active(), "1.0.0")
        # Completed but inactive releases may remain after an interrupted import.
        self.assertTrue(self.storage.version_directory(CURRICULUM_ID, "1.1.0").is_dir())
        self.assert_clean_staging()

    def test_duplicate_version_rejected(self):
        self.install()
        with self.assertRaisesRegex(archive.PackageError, "already exists"):
            self.install()
        self.assertEqual(self.active(), "1.0.0")

    def test_implicit_downgrade_rejected(self):
        self.install("2.0.0")
        with self.assertRaisesRegex(archive.PackageError, "newer than active"):
            self.install("1.0.0")
        self.assertEqual(self.active(), "2.0.0")

    def test_reference_fixture_not_installed(self):
        with self.assertRaisesRegex(archive.PackageError, "Development reference"):
            self.install(curriculum_id="betabox-format-reference")
        self.assertEqual(list(self.storage.installed.iterdir()), [])
        self.assert_clean_staging()

    def test_unsafe_root_permissions_rejected(self):
        self.storage.root.mkdir(mode=0o777)
        self.storage.root.chmod(0o777)
        with self.assertRaisesRegex(archive.PackageError, "Unsafe storage object"):
            self.install()
        self.assertEqual(stat.S_IMODE(self.storage.root.stat().st_mode), 0o777)

    def test_symlink_root_rejected(self):
        target = self.root / "target"
        target.mkdir()
        self.storage.root.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(archive.PackageError, "Unsafe storage object"):
            self.install()
        self.assertEqual(list(target.iterdir()), [])

    def test_active_record_symlink_rejected(self):
        self.install()
        active = self.storage.active_record(CURRICULUM_ID)
        other = self.root / "other.json"
        active.rename(other)
        active.symlink_to(other)
        with self.assertRaisesRegex(archive.PackageError, "Unsafe storage object"):
            self.install("1.1.0")
        self.assertTrue(active.is_symlink())


if __name__ == "__main__":
    unittest.main()
