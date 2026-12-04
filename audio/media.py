from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from betabox_robotics.audio.exceptions import (
    PlaybackError,
)
from betabox_robotics.config.audio import (
    AUDIO_MAX_PCM_BYTES,
    AUDIO_MAX_PLAYBACK_SECONDS,
    AUDIO_MAX_SOUND_BYTES,
    AUDIO_PCM_CHANNELS,
    AUDIO_PCM_SAMPLE_RATE,
    AUDIO_PCM_SAMPLE_WIDTH,
    AUDIO_SOUND_CONVERSION_TIMEOUT,
)

SOUND_FORMATS = {
    ".wav": "wav",
    ".mp3": "mp3",
    ".ogg": "ogg",
    ".m4a": "mov",
    ".flac": "flac",
}


def resolve_sound_path(
    sound: str | Path,
) -> Path:
    if not isinstance(sound, (str, Path)):
        raise TypeError("Sound must be a string or Path")

    if isinstance(sound, str) and not sound.strip():
        raise ValueError("Sound cannot be empty")

    raw_path = Path(sound).expanduser()
    candidates = [raw_path]

    if not raw_path.suffix:
        candidates.extend(Path(f"{raw_path}{suffix}") for suffix in SOUND_FORMATS)

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    if not raw_path.is_absolute():
        search_directories = (
            Path.cwd(),
            Path.home() / "media" / "sounds",
            Path(__file__).resolve().parent / "sounds",
        )

        for directory in search_directories:
            for candidate in candidates:
                path = directory / candidate.name

                if path.is_file():
                    return path

    raise PlaybackError(f"Sound file does not exist: {sound}")


def read_sound_file(
    path: Path,
) -> bytes:
    try:
        fd = os.open(
            path,
            os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC,
        )

        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())

            if not stat.S_ISREG(info.st_mode):
                raise PlaybackError("Sound must be a regular file")

            if info.st_size > AUDIO_MAX_SOUND_BYTES:
                raise PlaybackError("Sound file exceeds size limit")

            data = source.read(AUDIO_MAX_SOUND_BYTES + 1)

    except OSError as exc:
        raise PlaybackError("Unable to read sound file") from exc

    if not data:
        raise PlaybackError("Sound file is empty")

    if len(data) > AUDIO_MAX_SOUND_BYTES:
        raise PlaybackError("Sound file exceeds size limit")

    return data


def validate_pcm(
    data: bytes,
) -> bytes:
    if not isinstance(data, bytes):
        raise PlaybackError("PCM payload must contain bytes")

    if not data:
        raise PlaybackError("PCM payload is empty")

    if len(data) > AUDIO_MAX_PCM_BYTES:
        raise PlaybackError("Audio exceeds maximum playback duration")

    frame_size = AUDIO_PCM_CHANNELS * AUDIO_PCM_SAMPLE_WIDTH

    if len(data) % frame_size != 0:
        raise PlaybackError("Invalid PCM frame alignment")

    return data


def prepare_sound(
    sound: str | Path,
) -> bytes:
    """Convert a locally accessible sound into bounded PCM."""

    path = resolve_sound_path(sound)

    input_format = SOUND_FORMATS.get(path.suffix.lower())

    if input_format is None:
        raise PlaybackError("Unsupported sound file format")

    data = read_sound_file(path)

    ffmpeg = shutil.which("ffmpeg")

    if ffmpeg is None:
        raise PlaybackError("FFmpeg is required for sound preparation")

    # Decode slightly beyond the allowed duration so an
    # oversized sound is rejected rather than silently cut.
    decode_duration = AUDIO_MAX_PLAYBACK_SECONDS + 0.1

    with tempfile.TemporaryDirectory(prefix="betabox-sound-") as directory:
        root = Path(directory)

        source_path = root / "source"
        output_path = root / "audio.pcm"

        source_path.write_bytes(data)

        command = [
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-xerror",
            "-y",
            "-protocol_whitelist",
            "file,pipe",
            "-threads",
            "1",
            "-f",
            input_format,
            "-i",
            str(source_path),
            "-map",
            "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-t",
            str(decode_duration),
            "-ac",
            str(AUDIO_PCM_CHANNELS),
            "-ar",
            str(AUDIO_PCM_SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            "-f",
            "s16le",
            str(output_path),
        ]

        try:
            subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=AUDIO_SOUND_CONVERSION_TIMEOUT,
            )

            with output_path.open("rb") as output:
                pcm = output.read(AUDIO_MAX_PCM_BYTES + 1)

        except subprocess.TimeoutExpired as exc:
            raise PlaybackError("Sound conversion timed out") from exc

        except subprocess.CalledProcessError as exc:
            raise PlaybackError("Sound conversion failed") from exc

        except OSError as exc:
            raise PlaybackError("Unable to prepare sound") from exc

        return validate_pcm(pcm)
