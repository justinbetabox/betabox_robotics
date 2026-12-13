"""Discover published curriculum releases and explicitly activate versions."""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from jsonschema import ValidationError

from .archive import (
    CHUNK, MAX_MANIFEST, PackageError, parse_json, require,
    validate_asset_content,
)
from .installer import (
    REFERENCE_ID, check_owned, installation_lock, read_active,
    trusted_ancestors, write_active,
)
from .semantic_validation import (
    iter_lessons, lesson_path, validate_lesson_semantics,
    validate_manifest_semantics, version_key,
)
from .storage import CurriculumStorage, validate_identifier, validate_version


@dataclass(frozen=True, slots=True)
class InstalledRelease:
    """Metadata for one published release, with no in-memory asset payload."""

    curriculum_id: str
    version: str
    directory: Path
    manifest: dict

    @property
    def title(self):
        return self.manifest["curriculum"]["title"]

    def payload_path(self, relative):
        """Resolve a declared payload, checking every traversed directory."""
        require(any(item["path"] == relative for item in self.manifest["files"]),
                f"Undeclared payload: {relative!r}")
        return checked_payload(self.directory, relative)


@dataclass(frozen=True, slots=True)
class DiscoveryIssue:
    curriculum_id: str
    message: str


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    releases: tuple[InstalledRelease, ...]
    issues: tuple[DiscoveryIssue, ...]


def check_installed_root(storage):
    """Return False for an absent store, never for an unsafe existing store."""
    # Check the root before the descendants; no symlink resolution.
    trusted_ancestors(storage.root)
    try:
        check_owned(storage.root, 0o755, directory=True)
    except FileNotFoundError:
        return False
    check_owned(storage.installed, 0o755, directory=True)
    return True


def checked_payload(directory, relative):
    """Resolve a canonical relative path inside a trusted release."""
    require(isinstance(relative, str) and "\\" not in relative and
            all(part not in ("", ".", "..") for part in relative.split("/")),
            f"Unsafe payload path: {relative!r}")
    check_owned(directory, 0o755, directory=True)
    parts = relative.split("/")
    path = directory
    for part in parts[:-1]:
        path = path / part
        check_owned(path, 0o755, directory=True)
    path = path / parts[-1]
    check_owned(path, 0o644, directory=False)
    return path


def read_release(storage, curriculum_id, version, *, sdk_version):
    """Read and validate manifest metadata, not the complete payload."""
    validate_identifier(curriculum_id)
    validate_version(version)
    require(curriculum_id != REFERENCE_ID, "Development reference is not installed curriculum")
    require(check_installed_root(storage), "Curriculum storage is not installed")
    check_owned(storage.curriculum_directory(curriculum_id), 0o755, directory=True)
    check_owned(storage.versions_directory(curriculum_id), 0o755, directory=True)
    directory = storage.version_directory(curriculum_id, version)
    check_owned(directory, 0o755, directory=True)
    path = directory / "manifest.json"
    info = check_owned(path, 0o644, directory=False)
    require(info.st_size <= MAX_MANIFEST, "Installed manifest is too large")
    with path.open("rb") as stream:
        data = stream.read(MAX_MANIFEST + 1)
    require(len(data) == info.st_size <= MAX_MANIFEST, "Installed manifest size mismatch")
    manifest = parse_json(data)
    validate_manifest_semantics(manifest, sdk_version=sdk_version)
    require(manifest["curriculum"]["id"] == curriculum_id,
            "Installed curriculum identity mismatch")
    require(manifest["curriculum_version"] == version,
            "Installed curriculum version mismatch")
    return InstalledRelease(curriculum_id, version, directory, manifest)


def resolve_active(storage, curriculum_id, *, sdk_version):
    """Resolve the explicitly active version; never fall back to another."""
    validate_identifier(curriculum_id)
    require(check_installed_root(storage), "Curriculum storage is not installed")
    check_owned(storage.curriculum_directory(curriculum_id), 0o755, directory=True)
    version = read_active(storage, curriculum_id)
    if version is None:
        return None
    return read_release(storage, curriculum_id, version, sdk_version=sdk_version)


def discover_active(storage=None, *, sdk_version):
    """Find active releases; isolate corrupt individual curriculum records.

    A missing storage root is an empty installation. An unsafe store is an
    error. Inactive releases (including interrupted imports) are not selected.
    """
    storage = storage or CurriculumStorage()
    if not check_installed_root(storage):
        return DiscoveryResult((), ())
    releases, issues = [], []
    for path in sorted(storage.installed.iterdir(), key=lambda p: p.name):
        try:
            release = resolve_active(storage, path.name, sdk_version=sdk_version)
            if release is not None:
                releases.append(release)
        except (OSError, ValueError, ValidationError, RecursionError) as exc:
            issues.append(DiscoveryIssue(path.name, str(exc)))
    return DiscoveryResult(tuple(releases), tuple(issues))


def list_versions(storage, curriculum_id, *, sdk_version):
    """List releases in numeric version order, including inactive releases.

    Metadata is validated against the supplied SDK. Incompatible or malformed
    releases are reported as issues instead of preventing other versions from
    being listed. The active pointer is not changed.
    """
    validate_identifier(curriculum_id)
    require(check_installed_root(storage), "Curriculum storage is not installed")
    check_owned(storage.curriculum_directory(curriculum_id), 0o755, directory=True)
    directory = storage.versions_directory(curriculum_id)
    check_owned(directory, 0o755, directory=True)
    releases, issues = [], []
    for path in sorted(directory.iterdir(), key=lambda p: p.name):
        try:
            releases.append(read_release(storage, curriculum_id, path.name,
                                         sdk_version=sdk_version))
        except (OSError, ValueError, ValidationError, RecursionError) as exc:
            issues.append(DiscoveryIssue(path.name, str(exc)))
    releases.sort(key=lambda release: version_key(release.version))
    return DiscoveryResult(tuple(releases), tuple(issues))


def verify_release(release, *, sdk_version):
    """Revalidate all files before an explicit activation or rollback."""
    manifest = release.manifest
    assets = validate_manifest_semantics(manifest, sdk_version=sdk_version)
    require(manifest["curriculum"]["id"] == release.curriculum_id and
            manifest["curriculum_version"] == release.version,
            "Release identity mismatch")
    lessons = {lesson_path(c["id"], u["id"], l["id"]): l["id"]
               for c, u, l in iter_lessons(manifest["curriculum"])}
    asset_paths = {asset["path"]: asset["media_type"] for asset in assets.values()}
    records = {item["path"]: item for item in manifest["files"]}
    expected = {"manifest.json", *records}
    expected_dirs = {str(parent) for name in expected
                     for parent in Path(name).parents if parent != Path(".")}
    # Reject unexpected entries, unsafe directories and special files; never
    # follow symlinks while walking an installed tree.
    found_files, found_dirs = set(), set()
    def fail_walk(exc):
        raise exc
    for root, directories, files in os.walk(release.directory, followlinks=False,
                                             onerror=fail_walk):
        root = Path(root)
        check_owned(root, 0o755, directory=True)
        for name in directories:
            path = root / name
            relative = path.relative_to(release.directory).as_posix()
            require(relative in expected_dirs, f"Unexpected release directory: {relative}")
            check_owned(path, 0o755, directory=True)
            found_dirs.add(relative)
        for name in files:
            path = root / name
            relative = path.relative_to(release.directory).as_posix()
            require(relative in expected, f"Unexpected release file: {relative}")
            check_owned(path, 0o644, directory=False)
            found_files.add(relative)
    require(found_files == expected and found_dirs == expected_dirs,
            "Installed release inventory mismatch")
    for name, record in records.items():
        path = checked_payload(release.directory, name)
        require(path.stat().st_size == record["size_bytes"], f"Installed size mismatch: {name}")
        digest, count = hashlib.sha256(), 0
        with path.open("rb") as stream:
            while chunk := stream.read(CHUNK):
                count += len(chunk)
                require(count <= record["size_bytes"], f"Installed size mismatch: {name}")
                digest.update(chunk)
        require(count == record["size_bytes"], f"Installed size mismatch: {name}")
        require(digest.hexdigest() == record["sha256"], f"SHA-256 mismatch: {name}")
        if name in lessons:
            validate_lesson_semantics(parse_json(path.read_bytes()), assets=assets,
                                      expected_id=lessons[name])
        else:
            validate_asset_content(path, asset_paths[name])
    return release


def activate_release(curriculum_id, version, *, sdk_version, storage=None):
    """Explicitly select an already-installed release, including a downgrade.

    The current release remains selected if validation fails. The previous
    release is retained. No code is executed and no student data is modified.
    """
    require(os.geteuid() == 0, "Activation requires root")
    storage = storage or CurriculumStorage()
    validate_identifier(curriculum_id)
    validate_version(version)
    require(check_installed_root(storage), "Curriculum storage is not installed")
    check_owned(storage.staging, 0o700, directory=True)
    with installation_lock(storage):
        release = read_release(storage, curriculum_id, version, sdk_version=sdk_version)
        # Reject an unsafe or malformed current record rather than overwriting it.
        # A missing record is allowed for recovery of a completed inactive release.
        read_active(storage, curriculum_id)
        verify_release(release, sdk_version=sdk_version)
        write_active(storage, curriculum_id, version)
        return release


def main(argv=None):
    from betabox_robotics import __version__
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="List active installed curricula")
    versions = sub.add_parser("versions", help="List installed versions")
    versions.add_argument("curriculum_id")
    activate = sub.add_parser("activate", help="Explicitly select an installed version (including rollback)")
    activate.add_argument("curriculum_id")
    activate.add_argument("version")
    args = parser.parse_args(argv)
    storage = CurriculumStorage()
    try:
        if args.command == "activate":
            release = activate_release(args.curriculum_id, args.version,
                                       sdk_version=__version__, storage=storage)
            print(f"ACTIVATE OK: {release.curriculum_id} {release.version}")
            return
        if args.command == "list":
            result = discover_active(storage, sdk_version=__version__)
            active = None
        else:
            result = list_versions(storage, args.curriculum_id, sdk_version=__version__)
            active = read_active(storage, args.curriculum_id)
        if not result.releases:
            print("No compatible active curricula." if args.command == "list"
                  else "No compatible installed releases.")
        for release in result.releases:
            marker = " [active]" if args.command == "versions" and release.version == active else ""
            print(f"{release.curriculum_id} {release.version}{marker} — {release.title}")
        if args.command == "versions" and active is not None and not any(r.version == active for r in result.releases):
            print(f"Active version {active} is unavailable or incompatible.", file=sys.stderr)
            raise SystemExit(1)
        if result.issues:
            for issue in result.issues:
                print(f"Unavailable {issue.curriculum_id}: {issue.message}", file=sys.stderr)
            raise SystemExit(1)
    except (OSError, ValueError, ValidationError, RecursionError) as exc:
        parser.exit(1, f"Curriculum registry operation failed: {exc}\n")


if __name__ == "__main__":
    main()
