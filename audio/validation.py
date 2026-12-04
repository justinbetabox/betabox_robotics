from __future__ import annotations

import math

from betabox_robotics.audio.protocol import AudioRequest
from betabox_robotics.audio.tones import note_frequency
from betabox_robotics.audio.transfer import (
    validate_pcm_header,
)
from betabox_robotics.config.audio import (
    AUDIO_MAX_FREQUENCY_HZ,
    AUDIO_MAX_MELODY_NOTES,
    AUDIO_MAX_PLAYBACK_SECONDS,
    AUDIO_MAX_SPEECH_CHARACTERS,
)


def _validate_fields(
    params: dict[str, object],
    *,
    required: set[str],
    optional: set[str] | None = None,
) -> None:
    supplied = set(params)
    allowed = required | (optional or set())

    missing = required - supplied
    unexpected = supplied - allowed

    if missing:
        raise ValueError("Missing required audio parameters")

    if unexpected:
        raise ValueError("Unexpected audio parameters")


def _number(
    value: object,
    *,
    name: str,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")

    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} is too large") from exc

    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")

    return result


def _duration(value: object) -> float:
    duration = _number(
        value,
        name="duration",
    )

    if not 0 < duration <= AUDIO_MAX_PLAYBACK_SECONDS:
        raise ValueError("Invalid audio playback duration")

    return duration


def _frequency(value: object) -> float:
    if isinstance(value, str):
        if len(value) > 16:
            raise ValueError("Invalid musical note")

        frequency = note_frequency(value)

    else:
        frequency = note_frequency(_number(value, name="frequency"))

    if not 0 < frequency <= AUDIO_MAX_FREQUENCY_HZ:
        raise ValueError("Audio frequency outside allowed range")

    return frequency


def _speech_text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Speech text must be a string")

    if len(value) > AUDIO_MAX_SPEECH_CHARACTERS:
        raise ValueError("Speech text exceeds length limit")

    text = value.strip()

    if not text:
        raise ValueError("Speech text cannot be empty")

    if "\x00" in text:
        raise ValueError("Speech text contains a null character")

    # Existing speech backends pass text as a command-line
    # argument. Reject possible option-like input until
    # backend-specific argument handling is hardened.
    if text.startswith("-"):
        raise ValueError("Speech text cannot begin with a hyphen")

    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Invalid speech text encoding") from exc

    return text


def _melody(
    params: dict[str, object],
) -> dict[str, object]:
    _validate_fields(
        params,
        required={"notes"},
        optional={"gap"},
    )

    notes = params["notes"]

    if not isinstance(notes, list):
        raise ValueError("Melody notes must be a list")

    if len(notes) > AUDIO_MAX_MELODY_NOTES:
        raise ValueError("Melody exceeds note limit")

    gap = _number(
        params.get("gap", 0.0),
        name="gap",
    )

    if not 0 <= gap <= AUDIO_MAX_PLAYBACK_SECONDS:
        raise ValueError("Invalid melody gap")

    validated_notes: list[list[float]] = []
    total_duration = 0.0

    for note in notes:
        if not isinstance(note, list) or len(note) != 2:
            raise ValueError("Each melody note requires a note and duration")

        frequency = _frequency(note[0])
        duration = _duration(note[1])

        total_duration += duration + gap

        if total_duration > AUDIO_MAX_PLAYBACK_SECONDS:
            raise ValueError("Melody exceeds maximum playback duration")

        validated_notes.append([frequency, duration])

    return {
        "notes": validated_notes,
        "gap": gap,
    }


def validate_request(
    request: AudioRequest,
) -> AudioRequest:
    """Validate and normalize a decoded audio request."""

    command = request.command
    params = request.params

    if not isinstance(params, dict):
        raise ValueError("Audio parameters must be an object")

    validated: dict[str, object]

    if command in {
        "ping",
        "status",
        "stop",
        "is_playing",
    }:
        _validate_fields(
            params,
            required=set(),
        )

        validated = {}

    elif command == "say":
        _validate_fields(
            params,
            required={"text"},
        )

        validated = {
            "text": _speech_text(params["text"]),
        }

    elif command == "play_note":
        _validate_fields(
            params,
            required={
                "note_or_frequency",
                "duration",
            },
        )

        validated = {
            "note_or_frequency": _frequency(params["note_or_frequency"]),
            "duration": _duration(params["duration"]),
        }

    elif command == "play_melody":
        validated = _melody(params)

    elif command == "play":
        validated = {
            "pcm_bytes": validate_pcm_header(request),
        }

    else:
        raise ValueError("Unknown audio command")

    return AudioRequest(
        version=request.version,
        command=command,
        params=validated,
    )
