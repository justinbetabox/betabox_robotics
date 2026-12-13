"""Administrative installation of validated student curriculum releases."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .archive import (CHUNK, MAX_ARCHIVE, RESERVE, PackageError,
                      extract_validated_package, open_package, parse_json, require)
from .semantic_validation import version_key
from .storage import CurriculumStorage, validate_version

REFERENCE_ID = "betabox-format-reference"


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def trusted_ancestors(path):
    for parent in reversed(path.parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and
                not info.st_mode & 0o022, f"Unsafe storage ancestor: {parent}")


def check_owned(path, mode, *, directory):
    info = path.lstat()
    correct = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    require(correct and (info.st_uid, info.st_gid) == (0, 0) and
            stat.S_IMODE(info.st_mode) == mode and
            (directory or info.st_nlink == 1), f"Unsafe storage object: {path}")
    return info


def ensure_directory(path, mode):
    try:
        path.mkdir(mode=mode)
    except FileExistsError:
        pass
    else:
        os.chown(path, 0, 0)
        path.chmod(mode)
        sync_directory(path.parent)
    check_owned(path, mode, directory=True)


def initialize_storage(storage):
    require(os.geteuid() == 0, "Installation requires root")
    trusted_ancestors(storage.root)
    ensure_directory(storage.root, 0o755)
    ensure_directory(storage.installed, 0o755)
    ensure_directory(storage.staging, 0o700)
    require(storage.installed.stat().st_dev == storage.staging.stat().st_dev,
            "Staging and installed directories must be on the same filesystem")


@contextmanager
def installation_lock(storage):
    fd = os.open(storage.installation_lock,
                 os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        check_owned(storage.installation_lock, 0o600, directory=False)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def snapshot_package(source, destination):
    with open_package(source) as stream:
        size = os.fstat(stream.fileno()).st_size
        require(shutil.disk_usage(destination.parent).free >= size + RESERVE,
                "Insufficient storage for package snapshot")
        with os.fdopen(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as target:
            count = 0
            while chunk := stream.read(CHUNK):
                count += len(chunk)
                require(count <= size <= MAX_ARCHIVE, "Package changed during copying")
                target.write(chunk)
            require(count == size, "Package changed during copying")


def read_active(storage, curriculum_id):
    path = storage.active_record(curriculum_id)
    try:
        info = check_owned(path, 0o644, directory=False)
    except FileNotFoundError:
        return None
    require(info.st_size <= 1024, "Active record is too large")
    record = parse_json(path.read_bytes())
    require(isinstance(record, dict) and set(record) == {"curriculum_version"},
            "Invalid active record")
    return validate_version(record["curriculum_version"])


def prepare_release(directory):
    for root, directories, files in os.walk(directory, topdown=False):
        root = Path(root)
        for name in files:
            path = root / name
            with path.open("rb") as stream:
                os.fchown(stream.fileno(), 0, 0)
                os.fchmod(stream.fileno(), 0o644)
                os.fsync(stream.fileno())
        os.chown(root, 0, 0)
        root.chmod(0o755)
        sync_directory(root)


def write_active(storage, curriculum_id, version):
    path = storage.active_record(curriculum_id)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".active-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write((json.dumps({"curriculum_version": version}) + "\n").encode("utf-8"))
            stream.flush()
            os.fchown(stream.fileno(), 0, 0)
            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        # Atomic replacement is the commit point. An fsync failure afterward
        # leaves the durability outcome uncertain, not a guaranteed rollback.
        sync_directory(path.parent)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def install_package(source, *, sdk_version, storage=None):
    """Publish and activate a new version; never overwrite a release."""
    storage = storage or CurriculumStorage()
    initialize_storage(storage)
    with installation_lock(storage):
        with tempfile.TemporaryDirectory(prefix="import-", dir=storage.staging) as name:
            work = Path(name)
            snapshot = work / "source.betabox"
            snapshot_package(source, snapshot)
            release = work / "release"
            release.mkdir(mode=0o700)
            manifest = extract_validated_package(snapshot, release, sdk_version=sdk_version)
            curriculum_id = manifest["curriculum"]["id"]
            version = manifest["curriculum_version"]
            require(curriculum_id != REFERENCE_ID, "Development reference is not a production curriculum")
            parent = storage.curriculum_directory(curriculum_id)
            versions = storage.versions_directory(curriculum_id)
            ensure_directory(parent, 0o755)
            ensure_directory(versions, 0o755)
            require(versions.stat().st_dev == release.stat().st_dev,
                    "Release destination is on a different filesystem")
            target = storage.version_directory(curriculum_id, version)
            require(not os.path.lexists(target), "Curriculum version already exists")
            active = read_active(storage, curriculum_id)
            if active is not None:
                require(version_key(version) > version_key(active),
                        "New release must be newer than active version")
                check_owned(storage.version_directory(curriculum_id, active), 0o755, directory=True)
            prepare_release(release)
            # All destination ancestors are checked root-owned directories.
            # Cooperating installers are serialized by the private lock.
            release.rename(target)
            sync_directory(versions)
            sync_directory(work)
            write_active(storage, curriculum_id, version)
            return manifest


def main(argv=None):
    from betabox_robotics import __version__
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "install"))
    parser.add_argument("package", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            with tempfile.TemporaryDirectory(prefix="betabox-validate-") as directory:
                work = Path(directory)
                snapshot = work / "source.betabox"
                snapshot_package(args.package, snapshot)
                release = work / "release"
                release.mkdir(mode=0o700)
                manifest = extract_validated_package(snapshot, release, sdk_version=__version__)
        else:
            manifest = install_package(args.package, sdk_version=__version__)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Curriculum operation failed: {exc}\n")
    print(f"{args.command.upper()} OK: {manifest['curriculum']['id']} {manifest['curriculum_version']}")


if __name__ == "__main__":
    main()
