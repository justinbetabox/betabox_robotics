from __future__ import annotations

from dataclasses import replace

from betabox_robotics.audio.client import AudioClient
from betabox_robotics.audio.exceptions import (
    AudioClientError,
    AudioError,
)
from betabox_robotics.config import (
    DEFAULT_PLATFORM_CONFIG,
    PlatformConfig,
)
from betabox_robotics.services.command import run

from .models import AudioStatus


def _validate_config(
    value: object,
) -> PlatformConfig:
    if not isinstance(
        value,
        PlatformConfig,
    ):
        raise TypeError("config must be a PlatformConfig")

    return value


def _collect_audio_device_status(
    config: PlatformConfig,
) -> AudioStatus:
    """Collect physical audio-device availability."""

    result = run(
        [
            "aplay",
            "-l",
        ],
        timeout=(config.verification.command_timeout_seconds),
    )

    if result is None:
        return AudioStatus(
            available=False,
            device=None,
            error="could not run aplay",
        )

    output = result.stdout + result.stderr

    if result.returncode != 0:
        return AudioStatus(
            available=False,
            device=None,
            error=(output.strip() or "aplay failed"),
        )

    detected = any(
        identifier in output
        for identifier in (config.verification.hifiberry_identifiers)
    )

    if detected:
        return AudioStatus(
            available=True,
            device="HifiBerry DAC",
        )

    return AudioStatus(
        available=False,
        device=None,
        error=("HifiBerry audio device was not detected"),
    )


def collect_audio_status(
    config: PlatformConfig = DEFAULT_PLATFORM_CONFIG,
) -> AudioStatus:
    """
    Collect both physical audio-device availability
    and Audio service readiness.

    This check does not initialize hardware or
    produce any audible output.
    """

    config_value = _validate_config(config)

    hardware = _collect_audio_device_status(config_value)

    try:
        with AudioClient() as audio:
            status = audio.service_status()

        if status.get("accepting_requests") is not True:
            raise AudioClientError("Audio service is not accepting requests")

        if status.get("closed") is not False:
            raise AudioClientError("Audio hardware is closed or status is invalid")

        backend = status.get("backend")
        playing = status.get("playing")

        if not isinstance(backend, str) or not backend.strip():
            raise AudioClientError("Invalid Audio service backend")

        if type(playing) is not bool:
            raise AudioClientError("Invalid Audio service playback state")

    except (
        AudioError,
        OSError,
        ValueError,
        TypeError,
    ) as exc:
        return replace(
            hardware,
            service_available=False,
            service_error=str(exc),
        )

    return replace(
        hardware,
        service_available=True,
        service_backend=backend,
        service_playing=playing,
        service_error=None,
    )
