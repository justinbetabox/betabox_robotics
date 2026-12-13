"""Administrative operations for published curriculum storage."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

from jsonschema import ValidationError

from . import installer, registry
from .archive import require
from .storage import CurriculumStorage, validate_identifier


def check_storage(storage=None, *, sdk_version):
    """Check the initialized storage and active release metadata."""
    storage = storage or CurriculumStorage()
    require(registry.check_installed_root(storage), "Curriculum storage not initialized")
    if os.geteuid() == 0:
        installer.check_owned(storage.staging, 0o700, directory=True)
        require(storage.staging.stat().st_dev == storage.installed.stat().st_dev,
                "Staging and installed storage must share a filesystem")
    result = registry.discover_active(storage, sdk_version=sdk_version)
    require(not result.issues, "; ".join(
        f"{issue.curriculum_id}: {issue.message}" for issue in result.issues))
    return result


def remove_curriculum(curriculum_id, *, storage=None):
    """Remove one entire curriculum and its retained versions, never workspaces.

    First move the complete tree out of public storage under the installation
    lock. No public partial removal is exposed. A cleanup error after the move
    can leave a private quarantine, but cannot reactivate the curriculum.
    """
    require(os.geteuid() == 0, "Removal requires root")
    validate_identifier(curriculum_id)
    require(curriculum_id != installer.REFERENCE_ID, "Reference is not installed curriculum")
    storage = storage or CurriculumStorage()
    require(registry.check_installed_root(storage), "Curriculum storage not initialized")
    installer.check_owned(storage.staging, 0o700, directory=True)
    with installer.installation_lock(storage):
        source = storage.curriculum_directory(curriculum_id)
        info = installer.check_owned(source, 0o755, directory=True)
        require(info.st_dev == storage.staging.stat().st_dev,
                "Removal requires one filesystem")
        # Reject unsafe trees, including links and mount points. This operation
        # does not need a valid manifest: corrupted releases can be removed.
        def fail_walk(exc):
            raise exc
        for root, directories, files in os.walk(source, followlinks=False, onerror=fail_walk):
            root = Path(root)
            for name, directory in [(n, True) for n in directories] + [(n, False) for n in files]:
                path = root / name
                entry = installer.check_owned(path, 0o755 if directory else 0o644,
                                               directory=directory)
                require(entry.st_dev == info.st_dev and not path.is_mount(),
                        f"Unexpected mount: {path}")
        require(not source.is_mount(), "Curriculum directory is a mount point")
        quarantine = Path(tempfile.mkdtemp(prefix="removed-", dir=storage.staging))
        target = quarantine / "curriculum"
        try:
            source.rename(target)
            installer.sync_directory(storage.installed)
            installer.sync_directory(quarantine)
            shutil.rmtree(target)
            quarantine.rmdir()
            installer.sync_directory(storage.staging)
        except OSError as exc:
            # Do not move partially deleted content back into public storage.
            if not target.exists():
                try:
                    quarantine.rmdir()
                except OSError:
                    pass
            raise RuntimeError(f"Removal interrupted; inspect private staging {quarantine}: {exc}") from exc


def main(argv=None):
    from betabox_robotics import __version__
    parser = argparse.ArgumentParser(prog="betabox curriculum", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "install"):
        p = sub.add_parser(command)
        p.add_argument("package", type=Path)
    sub.add_parser("list")
    sub.add_parser("init", help="Initialize protected storage (root)")
    sub.add_parser("check", help="Check initialized storage and active metadata")
    for command in ("versions", "activate", "verify", "remove"):
        p = sub.add_parser(command)
        p.add_argument("curriculum_id")
        if command in ("activate", "verify"):
            p.add_argument("version")
        if command == "remove":
            p.add_argument("--yes", action="store_true", required=True,
                           help="Confirm removal of every release of this curriculum")
    args = parser.parse_args(argv)
    command = args.command
    try:
        if command in ("validate", "install"):
            return installer.main([command, str(args.package)]) or 0
        if command in ("list", "versions", "activate"):
            forwarded = [command]
            if command != "list":
                forwarded.append(args.curriculum_id)
            if command == "activate":
                forwarded.append(args.version)
            return registry.main(forwarded) or 0
        storage = CurriculumStorage()
        if command == "init":
            installer.initialize_storage(storage)
            print("Curriculum storage initialized.")
        elif command == "check":
            result = check_storage(storage, sdk_version=__version__)
            print(f"CHECK OK: {len(result.releases)} active curricula")
        elif command == "verify":
            release = registry.read_release(storage, args.curriculum_id, args.version,
                                            sdk_version=__version__)
            registry.verify_release(release, sdk_version=__version__)
            print(f"VERIFY OK: {release.curriculum_id} {release.version}")
        elif command == "remove":
            remove_curriculum(args.curriculum_id, storage=storage)
            print(f"REMOVE OK: {args.curriculum_id}")
        return 0
    except (OSError, ValueError, ValidationError, RuntimeError, RecursionError) as exc:
        print(f"Curriculum operation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
