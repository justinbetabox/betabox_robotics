from __future__ import annotations

import asyncio

from betabox_robotics.audio.media import validate_pcm
from betabox_robotics.audio.protocol import (
    AudioRequest,
    encode_request,
)
from betabox_robotics.config.audio import (
    AUDIO_MAX_PCM_BYTES,
    AUDIO_PCM_CHANNELS,
    AUDIO_PCM_SAMPLE_WIDTH,
    AUDIO_TRANSFER_TIMEOUT,
)


def validate_pcm_header(
    request: AudioRequest,
) -> int:
    """Validate a binary PCM playback request."""

    if request.command != "play":
        raise ValueError("Expected PCM playback request")

    params = request.params

    if not isinstance(params, dict) or set(params) != {"pcm_bytes"}:
        raise ValueError("Invalid PCM request parameters")

    size = params["pcm_bytes"]

    if type(size) is not int:
        raise ValueError("PCM size must be an integer")

    if not 0 < size <= AUDIO_MAX_PCM_BYTES:
        raise ValueError("PCM size outside allowed range")

    frame_size = AUDIO_PCM_CHANNELS * AUDIO_PCM_SAMPLE_WIDTH

    if size % frame_size != 0:
        raise ValueError("PCM size is not frame aligned")

    return size


def encode_pcm_request(
    pcm: bytes,
) -> tuple[bytes, bytes]:
    """Prepare a JSON header and raw PCM payload."""

    pcm = validate_pcm(pcm)

    request = AudioRequest(
        command="play",
        params={
            "pcm_bytes": len(pcm),
        },
    )

    validate_pcm_header(request)

    return encode_request(request), pcm


async def read_pcm_payload(
    reader: asyncio.StreamReader,
    request: AudioRequest,
) -> bytes:
    """Read exactly the declared PCM payload."""

    size = validate_pcm_header(request)

    try:
        pcm = await asyncio.wait_for(
            reader.readexactly(size),
            timeout=AUDIO_TRANSFER_TIMEOUT,
        )

    except TimeoutError as exc:
        raise ValueError("PCM transfer timed out") from exc

    except asyncio.IncompleteReadError as exc:
        raise ValueError("Incomplete PCM transfer") from exc

    return validate_pcm(pcm)
