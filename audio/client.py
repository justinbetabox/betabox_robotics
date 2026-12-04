from __future__ import annotations

import math
import socket
import sys
from array import array
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import Self

from betabox_robotics.audio.audio import AudioStatus
from betabox_robotics.audio.exceptions import (
    AudioClientError,
    PlaybackBusy,
    PlaybackCancelled,
    PlaybackError,
    PlaybackOwnershipError,
)
from betabox_robotics.audio.media import (
    prepare_sound,
    validate_pcm,
)
from betabox_robotics.audio.protocol import (
    AudioRequest,
    decode_response,
    encode_request,
)
from betabox_robotics.audio.tones import (
    MelodyNote,
    NoteValue,
)
from betabox_robotics.audio.transfer import (
    encode_pcm_request,
)
from betabox_robotics.config.audio import (
    AUDIO_MAX_RESPONSE_BYTES,
    AUDIO_PLAYBACK_TIMEOUT,
    AUDIO_REQUEST_TIMEOUT,
    AUDIO_SOCKET_PATH,
    AUDIO_TRANSFER_TIMEOUT,
)


class AudioClient:
    """Client for the dedicated Betabox Audio service."""

    def __init__(
        self,
        socket_path: str | Path = AUDIO_SOCKET_PATH,
        *,
        timeout: float = AUDIO_REQUEST_TIMEOUT,
        playback_timeout: float = AUDIO_PLAYBACK_TIMEOUT,
    ) -> None:
        self.socket_path = Path(socket_path)

        if not self.socket_path.is_absolute():
            raise ValueError("Audio socket path must be absolute")

        for name, value in (
            ("timeout", timeout),
            ("playback_timeout", playback_timeout),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{name} must be positive and finite")

        self.timeout = float(timeout)
        self.playback_timeout = float(playback_timeout)
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def _require_open(self) -> None:
        if self._closed:
            raise AudioClientError("Audio client is closed")

    @staticmethod
    def _remaining(deadline: float) -> float:
        remaining = deadline - monotonic()

        if remaining <= 0:
            raise TimeoutError("Audio request deadline exceeded")

        return remaining

    def _request(
        self,
        command: str,
        params: dict[str, object] | None = None,
        *,
        playback: bool = False,
        pcm: bytes | None = None,
    ) -> object:
        self._require_open()

        if command == "play":
            if pcm is None:
                raise ValueError("Missing PCM payload")

            if params:
                raise ValueError("Unexpected PCM request parameters")

            data, pcm = encode_pcm_request(pcm)
            playback = True

        else:
            if pcm is not None:
                raise ValueError("Unexpected PCM payload")

            request = AudioRequest(
                command=command,
                params=params or {},
            )

            data = encode_request(request)

        timeout = self.playback_timeout if playback else self.timeout

        deadline = monotonic() + timeout

        try:
            with socket.socket(
                socket.AF_UNIX,
                socket.SOCK_STREAM,
            ) as connection:
                connection.settimeout(
                    min(
                        self.timeout,
                        self._remaining(deadline),
                    )
                )

                connection.connect(str(self.socket_path))

                connection.settimeout(self._remaining(deadline))

                connection.sendall(data)

                if pcm is not None:
                    connection.settimeout(
                        min(
                            AUDIO_TRANSFER_TIMEOUT,
                            self._remaining(deadline),
                        )
                    )

                    try:
                        connection.sendall(pcm)

                    except (
                        BrokenPipeError,
                        ConnectionResetError,
                    ):
                        # The server may have rejected the
                        # request before receiving the payload.
                        # Attempt to read its error response.
                        pass

                # Do not shut down the write side.
                # The server interprets EOF as cancellation.

                response_data = bytearray()

                while True:
                    remaining_bytes = AUDIO_MAX_RESPONSE_BYTES - len(response_data)

                    if remaining_bytes <= 0:
                        raise AudioClientError("Audio response exceeds size limit")

                    connection.settimeout(self._remaining(deadline))

                    chunk = connection.recv(min(4096, remaining_bytes))

                    if not chunk:
                        raise AudioClientError("Incomplete audio response")

                    response_data.extend(chunk)

                    if b"\n" in response_data:
                        break

        except TimeoutError as exc:
            raise AudioClientError("Audio service request timed out") from exc

        except OSError as exc:
            raise AudioClientError(
                "Unable to communicate with the Audio service"
            ) from exc

        try:
            response = decode_response(bytes(response_data))

        except (ValueError, RecursionError) as exc:
            raise AudioClientError("Invalid response from Audio service") from exc

        if not response.ok:
            self._raise_remote_error(response.error)

        return response.result

    @staticmethod
    def _raise_remote_error(
        error: str | None,
    ) -> None:
        message = error or "Audio operation failed"

        if message == "Audio service is busy":
            raise PlaybackBusy(message)

        if message == "Audio belongs to another account":
            raise PlaybackOwnershipError(message)

        if message == "Audio operation cancelled":
            raise PlaybackCancelled(message)

        raise PlaybackError(message)

    @staticmethod
    def _require_boolean(
        value: object,
    ) -> bool:
        if type(value) is not bool:
            raise AudioClientError("Invalid boolean audio response")

        return value

    def ping(self) -> bool:
        return self._require_boolean(self._request("ping"))

    def say(
        self,
        text: str,
    ) -> None:
        self._request(
            "say",
            {"text": text},
            playback=True,
        )

    def play(
        self,
        sound: str | Path,
    ) -> None:
        self.play_sound(sound)

    def play_sound(
        self,
        sound: str | Path,
    ) -> None:
        self._require_open()

        pcm = prepare_sound(sound)

        self._request(
            "play",
            playback=True,
            pcm=pcm,
        )

    def play_wav(
        self,
        sound: str | Path,
        *,
        volume: float = 1.0,
    ) -> None:
        self._require_open()

        if (
            isinstance(volume, bool)
            or not isinstance(volume, (int, float))
            or not 0.0 <= volume <= 3.0
            or not math.isfinite(volume)
        ):
            raise ValueError("Volume must be between 0.0 and 3.0")

        pcm = prepare_sound(sound)

        if volume != 1.0:
            pcm = self._scale_pcm_volume(
                pcm,
                float(volume),
            )

        self._request(
            "play",
            playback=True,
            pcm=pcm,
        )

    @staticmethod
    def _scale_pcm_volume(
        pcm: bytes,
        volume: float,
    ) -> bytes:
        pcm = validate_pcm(pcm)

        if volume == 1.0:
            return pcm

        samples = array("h")
        samples.frombytes(pcm)

        if sys.byteorder != "little":
            samples.byteswap()

        for index, sample in enumerate(samples):
            scaled = int(sample * volume)

            samples[index] = max(
                -32768,
                min(32767, scaled),
            )

        if sys.byteorder != "little":
            samples.byteswap()

        return samples.tobytes()

    def play_note(
        self,
        note_or_frequency: NoteValue,
        duration: float,
    ) -> None:
        self._request(
            "play_note",
            {
                "note_or_frequency": note_or_frequency,
                "duration": duration,
            },
            playback=True,
        )

    def play_melody(
        self,
        notes: Sequence[MelodyNote],
        *,
        gap: float = 0.0,
    ) -> None:
        self._request(
            "play_melody",
            {
                "notes": [[note, duration] for note, duration in notes],
                "gap": gap,
            },
            playback=True,
        )

    def stop(self) -> None:
        self._require_boolean(self._request("stop"))

    def is_playing(self) -> bool:
        return self._require_boolean(self._request("is_playing"))

    def service_status(
        self,
    ) -> dict[str, object]:
        result = self._request("status")

        if not isinstance(result, dict):
            raise AudioClientError("Invalid audio status response")

        return result

    def status(self) -> AudioStatus:
        result = self.service_status()

        try:
            backend = result["backend"]
            backends = result["available_backends"]
            device_index = result["output_device_index"]
            sample_rate = result["sample_rate"]

            if not isinstance(backend, str):
                raise ValueError("Invalid backend")

            if not isinstance(backends, list) or not all(
                isinstance(item, str) for item in backends
            ):
                raise ValueError("Invalid backend list")

            if device_index is not None and type(device_index) is not int:
                raise ValueError("Invalid output device")

            if type(sample_rate) is not int or sample_rate <= 0:
                raise ValueError("Invalid sample rate")

            return AudioStatus(
                backend=backend,
                available_backends=list(backends),
                output_device_index=device_index,
                sample_rate=sample_rate,
                auto_amp=self._require_boolean(result["auto_amp"]),
                keep_amp_enabled=self._require_boolean(result["keep_amp_enabled"]),
                playing=self._require_boolean(result["playing"]),
                closed=self._require_boolean(result["closed"]),
            )

        except (KeyError, TypeError, ValueError) as exc:
            raise AudioClientError("Invalid audio status response") from exc

    @property
    def speech_backend_name(self) -> str:
        return self.status().backend

    def available_speech_backends(
        self,
    ) -> list[str]:
        return self.status().available_backends

    def close(self) -> None:
        self._closed = True

    def deinit(self) -> None:
        self.close()

    def __enter__(self) -> Self:
        self._require_open()
        return self

    def __exit__(
        self,
        exc_type: object,
        exc_value: object,
        traceback: object,
    ) -> None:
        self.close()
