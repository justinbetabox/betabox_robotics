"""Bounded validation and extraction of student curriculum packages."""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import stat
import struct
import zipfile
import zlib
from pathlib import Path

from jsonschema import ValidationError

from .semantic_validation import (
    iter_lessons, lesson_path, validate_manifest_semantics,
    validate_lesson_semantics,
)
from .storage import validate_identifier, validate_version

MIB = 1024 * 1024
MAX_ARCHIVE = 256 * MIB
MAX_EXTRACTED = 512 * MIB
MAX_ENTRIES = 2000
MAX_MANIFEST = 2 * MIB
MAX_CENTRAL_DIRECTORY = 8 * MIB
CHUNK = 256 * 1024
RESERVE = 16 * MIB


class PackageError(ValueError):
    """The package cannot be accepted."""


def require(condition, message):
    if not condition:
        raise PackageError(message)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def reject_constant(value):
    raise PackageError(f"Invalid JSON constant: {value}")


def finite_float(value):
    number = float(value)
    require(math.isfinite(number), "Nonfinite JSON number")
    return number


def parse_json(data):
    try:
        result = json.loads(data.decode("utf-8"),
                            object_pairs_hook=unique_pairs,
                            parse_constant=reject_constant,
                            parse_float=finite_float)
        # Reject escaped lone surrogates, not just invalid input bytes.
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return result
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise PackageError(f"Invalid JSON: {exc}") from exc


def open_package(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode), "Package must be a regular file")
        require(0 < info.st_size <= MAX_ARCHIVE, "Invalid archive size")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def preflight_zip(stream):
    """Bound central-directory allocation before ZipFile parses entries.

    Only ordinary single-disk ZIPs are needed within the platform limits.
    ZIP64 end records, self-extracting prefixes and oversized directory
    metadata are deliberately not accepted by this initial importer.
    """
    size = os.fstat(stream.fileno()).st_size
    stream.seek(max(0, size - 65557))
    tail = stream.read(65557)
    offset = tail.rfind(b"PK\x05\x06")
    require(offset >= 0 and len(tail) - offset >= 22, "Missing ZIP end record")
    _, disk, cd_disk, disk_count, count, cd_size, cd_offset, comment = (
        struct.unpack_from("<4s4H2IH", tail, offset)
    )
    require(offset + 22 + comment == len(tail), "Invalid ZIP end record")
    require(disk == cd_disk == 0 and disk_count == count, "Multi-disk ZIP")
    require(0 < count <= MAX_ENTRIES, "Invalid ZIP entry count")
    require(0 < cd_size <= MAX_CENTRAL_DIRECTORY, "ZIP directory too large")
    end_offset = size - len(tail) + offset
    require(cd_offset + cd_size == end_offset, "Unsupported ZIP layout")
    stream.seek(cd_offset)
    central = stream.read(cd_size)
    require(len(central) == cd_size, "Truncated ZIP directory")
    position = 0
    actual = 0
    while position < cd_size:
        require(position + 46 <= cd_size and
                central[position:position + 4] == b"PK\x01\x02",
                "Invalid central directory entry")
        name_len, extra_len, comment_len, disk_start = struct.unpack_from(
            "<4H", central, position + 28)
        require(0 < name_len <= 512 and disk_start == 0,
                "Invalid ZIP entry name or disk")
        position += 46 + name_len + extra_len + comment_len
        actual += 1
        require(actual <= MAX_ENTRIES, "Too many ZIP entries")
    require(position == cd_size and actual == count, "ZIP entry count mismatch")
    stream.seek(0)


def inventory_for(archive):
    inventory = {}
    total = 0
    for entry in archive.infolist():
        name = entry.filename
        require(name == entry.orig_filename and len(name) <= 512 and
                name.isascii() and "\\" not in name and
                all(part not in ("", ".", "..") for part in name.split("/"))
                and all(32 < ord(c) < 127 for c in name),
                f"Unsafe archive path: {name!r}")
        require(name not in inventory, f"Duplicate archive entry: {name}")
        mode = stat.S_IFMT(entry.external_attr >> 16)
        require(not entry.is_dir() and not entry.external_attr & 0x10 and
                mode in (0, stat.S_IFREG), f"Not a regular file: {name}")
        require(entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                f"Unsupported compression: {name}")
        require(not entry.flag_bits & 1, f"Encrypted entry: {name}")
        total += entry.file_size
        require(total <= MAX_EXTRACTED, "Extracted size limit exceeded")
        inventory[name] = entry
    require(len(inventory) <= MAX_ENTRIES, "Too many archive entries")
    require("manifest.json" in inventory, "Manifest is missing")
    return inventory, total


def read_manifest(archive, entry):
    require(entry.file_size <= MAX_MANIFEST, "Manifest is too large")
    with archive.open(entry) as stream:
        data = stream.read(MAX_MANIFEST + 1)
    require(len(data) == entry.file_size <= MAX_MANIFEST, "Manifest size mismatch")
    return data


def write_private(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(data)


def extract_file(archive, entry, record, destination):
    expected = record["size_bytes"]
    require(entry.file_size == expected, f"Declared size mismatch: {entry.filename}")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # All intermediate directories are inside a caller-owned private tree.
    digest = hashlib.sha256()
    size = 0
    with archive.open(entry) as source, os.fdopen(os.open(
        destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as target:
        while True:
            data = source.read(CHUNK)
            if not data:
                break
            size += len(data)
            require(size <= expected, f"File exceeds declared size: {entry.filename}")
            digest.update(data)
            target.write(data)
    require(size == expected, f"File size mismatch: {entry.filename}")
    require(digest.hexdigest() == record["sha256"], f"SHA-256 mismatch: {entry.filename}")


def validate_asset_content(path, media_type):
    """Conservative format sniffing, not full decoding or malware scanning."""
    with path.open("rb") as stream:
        header = stream.read(4096)
    if media_type == "image/png":
        valid = header.startswith(b"\x89PNG\r\n\x1a\n") and header[12:16] == b"IHDR"
    elif media_type == "image/jpeg":
        valid = header.startswith(b"\xff\xd8\xff")
    elif media_type == "image/webp":
        valid = header[:4] == b"RIFF" and header[8:12] == b"WEBP" and header[12:16] in (b"VP8 ", b"VP8L", b"VP8X")
    elif media_type == "video/mp4":
        valid = header[4:8] == b"ftyp" and len(header) >= 16
    elif media_type == "video/webm":
        valid = header.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in header
    elif media_type == "audio/mpeg":
        valid = (header.startswith(b"ID3") and len(header) >= 10) or (
            len(header) >= 4 and header[0] == 0xff and header[1] & 0xe0 == 0xe0)
    elif media_type == "audio/wav":
        valid = header[:4] == b"RIFF" and header[8:12] == b"WAVE"
    elif media_type == "audio/ogg":
        valid = header.startswith(b"OggS") and (b"OpusHead" in header or b"\x01vorbis" in header or b"Speex   " in header or b"\x7fFLAC" in header)
    elif media_type == "application/pdf":
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 4096))
            ending = stream.read(4096)
        valid = header.startswith(b"%PDF-") and b"%%EOF" in ending
    elif media_type == "application/json":
        parse_json(path.read_bytes())
        valid = True
    elif media_type in ("text/plain", "text/x-python", "text/csv", "text/vtt"):
        # Bounded streaming UTF-8 validation; do not execute Python resources.
        import codecs
        decoder = codecs.getincrementaldecoder("utf-8")()
        with path.open("rb") as stream:
            while chunk := stream.read(CHUNK):
                text = decoder.decode(chunk)
                require(not any(ord(c) < 32 and c not in "\t\r\n\f" for c in text),
                        f"Unexpected control characters: {path.name}")
            decoder.decode(b"", final=True)
        valid = True
        if media_type == "text/vtt":
            first = header.removeprefix(b"\xef\xbb\xbf").split(b"\n", 1)[0].rstrip(b"\r")
            valid = first == b"WEBVTT" or first.startswith((b"WEBVTT ", b"WEBVTT\t"))
    else:
        valid = False
    require(valid, f"Asset content does not match {media_type}: {path.name}")


def extract_validated_package(source, destination, *, sdk_version):
    """Validate into an existing empty private directory owned by the caller.

    The caller must discard the entire directory on any failure. No release
    is published or activated here. This is not a public upload endpoint.
    """
    destination = Path(destination)
    try:
        info = destination.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and
                stat.S_IMODE(info.st_mode) == 0o700 and not any(destination.iterdir()),
                "Extraction requires an empty private directory")
        with open_package(source) as stream:
            preflight_zip(stream)
            with zipfile.ZipFile(stream) as archive:
                inventory, total = inventory_for(archive)
                manifest_data = read_manifest(archive, inventory["manifest.json"])
                manifest = parse_json(manifest_data)
                assets = validate_manifest_semantics(manifest, sdk_version=sdk_version)
                validate_identifier(manifest["curriculum"]["id"])
                validate_version(manifest["curriculum_version"])
                records = {record["path"]: record for record in manifest["files"]}
                require(set(inventory) == {"manifest.json", *records},
                        "Archive inventory does not match manifest")
                require(shutil.disk_usage(destination).free >= total + RESERVE,
                        "Insufficient storage for extraction")
                lessons = {lesson_path(c["id"], u["id"], l["id"]): l["id"]
                           for c, u, l in iter_lessons(manifest["curriculum"])}
                asset_paths = {asset["path"]: asset["media_type"] for asset in assets.values()}
                for name, record in records.items():
                    path = destination / name
                    extract_file(archive, inventory[name], record, path)
                    if name in lessons:
                        validate_lesson_semantics(parse_json(path.read_bytes()),
                                                  assets=assets, expected_id=lessons[name])
                    else:
                        validate_asset_content(path, asset_paths[name])
                write_private(destination / "manifest.json", manifest_data)
                # mkdir(parents=True) may use the process umask on ancestors.
                for root, directories, _ in os.walk(destination):
                    for name in directories:
                        (Path(root) / name).chmod(0o700)
                return manifest
    except PackageError:
        raise
    except (OSError, ValueError, ValidationError, RuntimeError, EOFError, RecursionError, zipfile.BadZipFile, zlib.error, struct.error, NotImplementedError) as exc:
        raise PackageError(f"Invalid curriculum package: {exc}") from exc
