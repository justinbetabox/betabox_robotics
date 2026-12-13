"""Build a deterministic, validated .betabox package from structured sources."""
from __future__ import annotations

import argparse
import hashlib
import json
import stat
import tempfile
import zipfile
from pathlib import Path

from .archive import (CHUNK, MAX_ARCHIVE, MAX_EXTRACTED, MAX_MANIFEST,
                      extract_validated_package, parse_json)
from .semantic_validation import FILE_LIMITS, iter_lessons, lesson_path, validate_manifest_semantics
from .storage import validate_version


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')


def metadata(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_MANIFEST:
        raise ValueError(f'Invalid source metadata: {path}')
    return parse_json(path.read_bytes())


def safe_payload(source, name):
    if (not isinstance(name, str) or not name.isascii() or '\\' in name or
            any(part in ('', '.', '..') for part in name.split('/'))):
        raise ValueError(f'Unsafe payload path: {name!r}')
    path = source
    for part in name.split('/'):
        path = path / part
        if path.is_symlink():
            raise ValueError(f'Symlink in package source: {path}')
    if not path.is_file():
        raise ValueError(f'Missing regular payload: {path}')
    return path


def info(name):
    entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = (stat.S_IFREG | 0o644) << 16
    entry.compress_type = zipfile.ZIP_DEFLATED
    return entry


def build_package(source, output, *, version, minimum_sdk_version, sdk_version):
    source, output = Path(source), Path(output)
    if source.is_symlink() or not source.is_dir():
        raise ValueError(f'Invalid source directory: {source}')
    if output.suffix != '.betabox' or output.exists() or output.is_symlink():
        raise ValueError(f'Output must be a new .betabox file: {output}')
    validate_version(version)
    hierarchy = metadata(source / 'hierarchy.json')
    assets = metadata(source / 'assets.json')
    names = {lesson_path(c['id'], u['id'], l['id']): FILE_LIMITS['lessons']
             for c, u, l in iter_lessons(hierarchy)}
    for asset in assets:
        path = asset['path']
        if path in names:
            raise ValueError(f'Duplicate payload: {path}')
        names[path] = FILE_LIMITS[path.split('/')[1]]
    # The source directory is the complete release, not a partial update.
    actual = set()
    for path in source.rglob('*'):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f'Unsupported source entry: {path}')
        if path.is_file():
            actual.add(path.relative_to(source).as_posix())
    if actual != {'hierarchy.json', 'assets.json', *names}:
        raise ValueError(f'Unexpected or missing source files: {sorted(actual ^ {"hierarchy.json", "assets.json", *names})}')
    records = []
    total = 0
    for name, limit in sorted(names.items()):
        path = safe_payload(source, name)
        digest = hashlib.sha256()
        size = 0
        with path.open('rb') as stream:
            while chunk := stream.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise ValueError(f'Payload exceeds size limit: {name}')
                digest.update(chunk)
        total += size
        if total > MAX_EXTRACTED:
            raise ValueError('Payload exceeds total limit')
        records.append(dict(path=name, size_bytes=size, sha256=digest.hexdigest()))
    manifest = dict(format_version='1.0.0', curriculum_version=version,
                    package_type='student-curriculum',
                    compatibility=dict(platform_id='betabox-robotics', minimum_sdk_version=minimum_sdk_version),
                    curriculum=hierarchy, assets=assets, files=records)
    validate_manifest_semantics(manifest, sdk_version=sdk_version)
    manifest_data = json_bytes(manifest)
    if len(manifest_data) > MAX_MANIFEST or total + len(manifest_data) > MAX_EXTRACTED:
        raise ValueError('Manifest or total extracted size exceeds limit')
    # Validate with exactly the same archive reader used for installation.
    # Publish without overwriting an existing file, even if another build wins.
    with tempfile.TemporaryDirectory(prefix='.betabox-build-', dir=output.parent) as work:
        work = Path(work)
        temporary = work / 'package.betabox'
        with zipfile.ZipFile(temporary, 'w', allowZip64=False) as archive:
            archive.writestr(info('manifest.json'), manifest_data)
            for record in records:
                path = safe_payload(source, record['path'])
                size = 0
                with path.open('rb') as stream, archive.open(info(record['path']), 'w') as target:
                    while chunk := stream.read(CHUNK):
                        size += len(chunk)
                        if size > record['size_bytes']:
                            raise ValueError(f'Source changed during build: {path}')
                        target.write(chunk)
        if temporary.stat().st_size > MAX_ARCHIVE:
            raise ValueError('Package exceeds archive limit')
        extracted = work / 'validation'
        extracted.mkdir(mode=0o700)
        extracted.chmod(0o700)
        extract_validated_package(temporary, extracted, sdk_version=sdk_version)
        # Hard link is an atomic no-replace publication on the same filesystem.
        output.hardlink_to(temporary)
    print(f'BUILD OK: {hierarchy["id"]} {version}; {len(records)} payload files; {output.stat().st_size:,} bytes')
    return manifest


def main(argv=None):
    from betabox_robotics import __version__
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--version', required=True)
    parser.add_argument('--minimum-sdk-version', required=True)
    args = parser.parse_args(argv)
    build_package(args.source, args.output, version=args.version,
                  minimum_sdk_version=args.minimum_sdk_version, sdk_version=__version__)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
