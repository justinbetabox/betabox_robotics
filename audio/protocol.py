from __future__ import annotations

import json
from dataclasses import dataclass, field

from betabox_robotics.config.audio import (
    AUDIO_MAX_REQUEST_BYTES,
    AUDIO_MAX_RESPONSE_BYTES,
    AUDIO_PROTOCOL_VERSION,
)

AUDIO_COMMANDS = frozenset(
    {
        "ping",
        "status",
        "say",
        "play",
        "play_note",
        "play_melody",
        "stop",
        "is_playing",
    }
)


@dataclass(frozen=True, slots=True)
class AudioRequest:
    command: str
    params: dict[str, object] = field(
        default_factory=dict,
    )
    version: int = AUDIO_PROTOCOL_VERSION


@dataclass(frozen=True, slots=True)
class AudioResponse:
    ok: bool
    result: object | None = None
    error: str | None = None
    version: int = AUDIO_PROTOCOL_VERSION


def _reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON numeric constant: {value}")


def _reject_duplicate_keys(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}

    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")

        result[key] = value

    return result


def _decode_message(
    data: bytes,
    *,
    max_bytes: int,
) -> dict[str, object]:
    if not data:
        raise ValueError("Empty audio message")

    if len(data) > max_bytes:
        raise ValueError("Audio message exceeds size limit")

    if not data.endswith(b"\n"):
        raise ValueError("Audio message is not newline terminated")

    if b"\n" in data[:-1]:
        raise ValueError("Expected a single audio message")

    try:
        value = json.loads(
            data.decode("utf-8"),
            parse_constant=_reject_constant,
            object_pairs_hook=_reject_duplicate_keys,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid audio message") from exc

    if not isinstance(value, dict):
        raise ValueError("Audio message must be an object")

    version = value.get("version")

    if type(version) is not int:
        raise ValueError("Invalid audio protocol version")

    if version != AUDIO_PROTOCOL_VERSION:
        raise ValueError(f"Unsupported audio protocol version: {version}")

    return value


def _encode_message(
    value: dict[str, object],
    *,
    max_bytes: int,
) -> bytes:
    data = (
        json.dumps(
            value,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")

    if len(data) > max_bytes:
        raise ValueError("Audio message exceeds size limit")

    return data


def decode_request(data: bytes) -> AudioRequest:
    value = _decode_message(
        data,
        max_bytes=AUDIO_MAX_REQUEST_BYTES,
    )

    if set(value) != {"version", "command", "params"}:
        raise ValueError("Invalid audio request fields")

    command = value["command"]
    params = value["params"]

    if not isinstance(command, str) or command not in AUDIO_COMMANDS:
        raise ValueError("Unknown audio command")

    if not isinstance(params, dict):
        raise ValueError("Audio params must be an object")

    return AudioRequest(
        command=command,
        params=params,
    )


def encode_request(request: AudioRequest) -> bytes:
    data = _encode_message(
        {
            "version": request.version,
            "command": request.command,
            "params": request.params,
        },
        max_bytes=AUDIO_MAX_REQUEST_BYTES,
    )

    decode_request(data)

    return data


def decode_response(data: bytes) -> AudioResponse:
    value = _decode_message(
        data,
        max_bytes=AUDIO_MAX_RESPONSE_BYTES,
    )

    if set(value) != {"version", "ok", "result", "error"}:
        raise ValueError("Invalid audio response fields")

    ok = value["ok"]
    result = value["result"]
    error = value["error"]

    if not isinstance(ok, bool):
        raise ValueError("Audio response ok must be boolean")

    if ok:
        if error is not None:
            raise ValueError("Successful response cannot contain an error")
    else:
        if not isinstance(error, str) or not error.strip():
            raise ValueError("Failed response must contain an error")

        if result is not None:
            raise ValueError("Failed response cannot contain a result")

    return AudioResponse(
        ok=ok,
        result=result,
        error=error,
    )


def encode_response(response: AudioResponse) -> bytes:
    data = _encode_message(
        {
            "version": response.version,
            "ok": response.ok,
            "result": response.result,
            "error": response.error,
        },
        max_bytes=AUDIO_MAX_RESPONSE_BYTES,
    )

    decode_response(data)

    return data
