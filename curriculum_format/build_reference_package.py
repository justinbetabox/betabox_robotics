"""Generate the Betabox curriculum format reference package."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import zipfile

from pathlib import Path

from .semantic_validation import (
    iter_lessons,
    lesson_path,
    validate_curriculum_documents,
)


ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"

DEFAULT_OUTPUT = EXAMPLES / "reference-curriculum.betabox"


def example(name):
    return json.loads(
        (EXAMPLES / name).read_text(encoding="utf-8")
    )


def json_bytes(document):
    return (
        json.dumps(
            document,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        ) + "\n"
    ).encode("utf-8")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def run_ffmpeg(*arguments):
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel", "error",
            "-y",
            *map(str, arguments),
        ],
        check=True,
    )


def generate_media(directory):
    directory.mkdir(parents=True, exist_ok=True)

    webp = directory / "test-image.webp"
    png = directory / "test-image.png"
    mp4 = directory / "test-video.mp4"
    mp3 = directory / "test-audio.mp3"

    run_ffmpeg(
        "-f", "lavfi",
        "-i", "testsrc2=size=640x360:rate=1",
        "-frames:v", "1",
        "-c:v", "libwebp",
        "-threads", "1",
        webp,
    )

    run_ffmpeg(
        "-f", "lavfi",
        "-i", "testsrc=size=320x240:rate=1",
        "-frames:v", "1",
        "-c:v", "png",
        "-threads", "1",
        png,
    )

    run_ffmpeg(
        "-f", "lavfi",
        "-i", "testsrc2=size=640x360:rate=24",
        "-t", "3",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-threads", "1",
        "-movflags", "+faststart",
        "-an",
        mp4,
    )

    run_ffmpeg(
        "-f", "lavfi",
        "-i", "sine=frequency=440:sample_rate=44100",
        "-t", "2",
        "-af", "volume=0.25",
        "-c:a", "libmp3lame",
        "-b:a", "96k",
        mp3,
    )

    captions = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:03.000\n"
        "[Synthetic video test pattern]\n"
    ).encode("utf-8")

    starter_code = (
        "# Betabox curriculum reference resource\n"
        "# This program does not move the robot.\n\n"
        "print('Hello, Betabox!')\n"
    ).encode("utf-8")

    specifications = [
        (
            "car-top-view",
            "images",
            "webp",
            "image/webp",
            webp.read_bytes(),
        ),
        (
            "ultrasonic-sensor",
            "images",
            "png",
            "image/png",
            png.read_bytes(),
        ),
        (
            "driving-demonstration",
            "videos",
            "mp4",
            "video/mp4",
            mp4.read_bytes(),
        ),
        (
            "driving-captions",
            "captions",
            "vtt",
            "text/vtt",
            captions,
        ),
        (
            "robot-greeting",
            "audio",
            "mp3",
            "audio/mpeg",
            mp3.read_bytes(),
        ),
        (
            "driving-starter-code",
            "downloads",
            "py",
            "text/x-python",
            starter_code,
        ),
    ]

    assets = []
    payload = {}

    for asset_id, category, extension, media_type, data in specifications:
        path = (
            f"assets/{category}/"
            f"{asset_id}.{extension}"
        )

        assets.append({
            "id": asset_id,
            "path": path,
            "media_type": media_type,
        })

        payload[path] = data

        print(f"Generated asset: {path}")

    return assets, payload


def build_lessons(hierarchy):
    lessons = {}

    reference = example("lesson.json")
    media = example("media-blocks.json")
    activities = example("activity-blocks.json")

    # These media files are synthetic fixtures, not
    # photographs or recordings of an actual robot.

    for block in media:
        kind = block["type"]

        if kind == "image":
            block["alt"] = "Synthetic image test pattern."
            block["caption"] = "Reference image for rendering tests."

        elif kind == "video":
            block["title"] = "Video Playback Test"
            block["caption"] = "Three-second synthetic test video."

        elif kind == "audio":
            block["title"] = "Audio Playback Test"
            block["transcript"] = "Two-second test tone. No speech."

        elif kind == "download":
            block["label"] = "Download reference Python file"
            block["description"] = "A simple downloadable source file."

    reference["blocks"].extend(media)
    reference["blocks"].extend(activities)

    for course, unit, lesson in iter_lessons(hierarchy):
        path = lesson_path(
            course["id"],
            unit["id"],
            lesson["id"],
        )

        if lesson["id"] == reference["id"]:
            document = reference

        elif lesson["id"] == "renderer-test-lab":
            document = example("renderer-test-lab.json")

        else:
            document = {
                "id": lesson["id"],
                "blocks": [
                    {
                        "id": "fixture-notice",
                        "type": "callout",
                        "variant": "note",
                        "content": (
                            "This is a curriculum format "
                            "reference lesson, not the "
                            "final classroom lesson."
                        ),
                    },
                    {
                        "id": "example-editor",
                        "type": "python",
                        "source": "print('Hello, Betabox!')",
                    },
                ],
            }

        if lesson["id"] == "variables-and-values":
            document["blocks"].extend([
                {
                    "id": "editor-configuration-test",
                    "type": "heading",
                    "level": 2,
                    "content": "Editor Configuration Tests",
                },
                {
                    "id": "editable-runnable",
                    "type": "python",
                    "title": "Editable and Runnable",
                    "source": "print('Editable and runnable')",
                    "editable": True,
                    "runnable": True,
                    "show_line_numbers": True,
                    "min_lines": 5,
                },
                {
                    "id": "readonly-runnable",
                    "type": "python",
                    "title": "Read-only and Runnable",
                    "source": "print('Read-only demonstration')",
                    "editable": False,
                    "runnable": True,
                    "show_line_numbers": True,
                    "min_lines": 3,
                },
                {
                    "id": "editable-not-runnable",
                    "type": "python",
                    "title": "Editable Without Execution",
                    "source": "# Practice writing Python here.",
                    "editable": True,
                    "runnable": False,
                    "show_line_numbers": False,
                    "min_lines": 10,
                },
                {
                    "id": "readonly-not-runnable",
                    "type": "python",
                    "title": "Read-only Without Execution",
                    "source": "print('Read-only example')",
                    "editable": False,
                    "runnable": False,
                    "show_line_numbers": False,
                    "min_lines": 3,
                },
            ])

        lessons[path] = document

        print(f"Generated lesson: {path}")

    return lessons


def build_package(output, minimum_sdk_version):
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("FFmpeg is required.")

    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    hierarchy = example("hierarchy.json")

    # Append a development-only renderer verification lesson.
    python_unit = next(
        unit
        for course in hierarchy["courses"]
        for unit in course["units"]
        if unit["id"] == "python-fundamentals"
    )

    python_unit["lessons"].append({
        "id": "renderer-test-lab",
        "slug": "renderer-test-lab",
        "title": "Renderer Test Lab",
        "description": (
            "Development tests for responsive layouts, "
            "nested activities, editors, media, and themes."
        ),
    })

    hierarchy["id"] = "betabox-format-reference"
    hierarchy["title"] = "Betabox Curriculum Format Reference"
    hierarchy["description"] = (
        "Development fixture demonstrating the curriculum "
        "interchange format. Not for classroom use."
    )

    with tempfile.TemporaryDirectory(
        prefix="betabox-reference-",
        dir=output.parent,
    ) as temporary:
        temporary = Path(temporary)

        assets, payload = generate_media(
            temporary / "media"
        )

        lessons = build_lessons(hierarchy)

        for path, document in lessons.items():
            payload[path] = json_bytes(document)

        manifest = {
            "format_version": "1.0.0",
            "curriculum_version": "1.0.0",
            "package_type": "student-curriculum",
            "compatibility": {
                "platform_id": "betabox-robotics",
                "minimum_sdk_version": minimum_sdk_version,
            },
            "curriculum": hierarchy,
            "assets": assets,
            "files": [
                {
                    "path": path,
                    "size_bytes": len(data),
                    "sha256": sha256(data),
                }
                for path, data in sorted(payload.items())
            ],
        }

        validate_curriculum_documents(
            manifest,
            lessons,
            sdk_version=minimum_sdk_version,
        )

        print("PASS: Structural and semantic validation")

        archive_path = temporary / output.name

        with zipfile.ZipFile(
            archive_path,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
        ) as archive:
            archive.writestr(
                "manifest.json",
                json_bytes(manifest),
            )

            for path, data in sorted(payload.items()):
                archive.writestr(path, data)

        # Verify the archive we generated before publishing
        # it to its final output location.

        with zipfile.ZipFile(archive_path) as archive:
            expected = {"manifest.json", *payload}
            names = archive.namelist()

            if len(names) != len(expected):
                raise RuntimeError("Unexpected archive entry count.")

            if set(names) != expected:
                raise RuntimeError("Archive inventory mismatch.")

            if archive.testzip() is not None:
                raise RuntimeError("ZIP integrity check failed.")

            stored_manifest = json.loads(
                archive.read("manifest.json")
            )

            if stored_manifest != manifest:
                raise RuntimeError("Manifest mismatch.")

            for entry in stored_manifest["files"]:
                data = archive.read(entry["path"])

                if len(data) != entry["size_bytes"]:
                    raise RuntimeError(
                        f"Size mismatch: {entry['path']}"
                    )

                if sha256(data) != entry["sha256"]:
                    raise RuntimeError(
                        f"Checksum mismatch: {entry['path']}"
                    )

        print("PASS: Generated archive integrity")

        archive_path.replace(output)

    print()
    print("Reference curriculum package created.")
    print(f"Output: {output}")
    print(f"Lessons: {len(lessons)}")
    print(f"Assets: {len(assets)}")
    print(f"Payload files: {len(payload)}")
    print(f"Archive entries: {len(payload) + 1}")
    print(f"Archive size: {output.stat().st_size:,} bytes")
    print(f"SHA-256: {sha256(output.read_bytes())}")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )

    parser.add_argument(
        "--minimum-sdk-version",
        required=True,
        help="Stable numeric SDK version required by the fixture.",
    )

    args = parser.parse_args()

    build_package(
        args.output,
        args.minimum_sdk_version,
    )


if __name__ == "__main__":
    main()
