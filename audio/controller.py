from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event, Lock, Timer
from time import monotonic
from typing import cast

from betabox_robotics.audio.audio import Audio
from betabox_robotics.audio.exceptions import (
    AmplifierError,
    PlaybackBusy,
    PlaybackCancelled,
    PlaybackError,
    PlaybackOwnershipError,
)
from betabox_robotics.audio.media import validate_pcm
from betabox_robotics.audio.protocol import AudioRequest
from betabox_robotics.audio.validation import validate_request
from betabox_robotics.config.audio import (
    AUDIO_CANCELLATION_GRACE,
    AUDIO_OPERATION_TIMEOUT,
    AUDIO_SHUTDOWN_TIMEOUT,
)


@dataclass(slots=True)
class ActivePlayback:
    uid: int
    command: str

    cancel_event: Event = field(
        default_factory=Event,
    )

    finished: Event = field(
        default_factory=Event,
    )


class AudioController:
    """Coordinate exclusive access to the Audio subsystem."""

    def __init__(
        self,
        audio: Audio,
    ) -> None:
        self._audio = audio
        self._lock = Lock()

        self._active: ActivePlayback | None = None
        self._closing = False

        self._fault: str | None = None

        self._watchdog_operation: ActivePlayback | None = None
        self._watchdog_started_at: float | None = None
        self._watchdog_cancelled_at: float | None = None

        # Cache hardware information so status requests do
        # not need to access PyAudio during active playback.
        self._base_status = audio.status().to_dict()

    @property
    def fault(self) -> str | None:
        with self._lock:
            return self._fault

    def check_playback_watchdog(self) -> str | None:
        """
        Check whether an active playback operation has
        exceeded its cancellation grace period.

        Return a fault message when the service must
        terminate and recover.
        """

        with self._lock:
            operation = self._active

            if operation is None:
                self._watchdog_operation = None
                self._watchdog_started_at = None
                self._watchdog_cancelled_at = None

                return None

            now = monotonic()

            if self._watchdog_operation is not operation:
                self._watchdog_operation = operation
                self._watchdog_started_at = now
                self._watchdog_cancelled_at = None

            started_at = self._watchdog_started_at

            # Independent fallback to the existing
            # operation timeout timer.
            if started_at is not None and now - started_at >= AUDIO_OPERATION_TIMEOUT:
                operation.cancel_event.set()

            if not operation.cancel_event.is_set():
                return None

            if self._watchdog_cancelled_at is None:
                self._watchdog_cancelled_at = now

                return None

            elapsed = now - self._watchdog_cancelled_at

            if elapsed < AUDIO_CANCELLATION_GRACE:
                return None

            self._fault = (
                "Audio playback worker failed to stop "
                f"after {elapsed:.1f} seconds of cancellation "
                f"({operation.command})"
            )

            self._closing = True

            return self._fault

    def ping(self) -> bool:
        with self._lock:
            return not self._closing

    def is_playing(self) -> bool:
        with self._lock:
            return self._active is not None

    def status(self) -> dict[str, object]:
        with self._lock:
            active = self._active

            return {
                **self._base_status,
                "playing": active is not None,
                "active_command": (active.command if active is not None else None),
                "cancellation_requested": (
                    active.cancel_event.is_set() if active is not None else False
                ),
                "accepting_requests": not self._closing,
                "fault": self._fault,
            }

    def stop(
        self,
        peer_uid: int,
    ) -> bool:
        with self._lock:
            active = self._active

            if active is None:
                return False

            if active.uid != peer_uid:
                raise PlaybackOwnershipError(
                    "Audio playback belongs to another account"
                )

            active.cancel_event.set()

            return True

    def handle(
        self,
        request: AudioRequest,
        *,
        peer_uid: int,
        cancel_event: Event | None = None,
        pcm: bytes | None = None,
    ) -> object:
        request = validate_request(request)
        if request.command == "play":
            if pcm is None:
                raise PlaybackError("Missing PCM payload")

            pcm = validate_pcm(pcm)

            if len(pcm) != request.params["pcm_bytes"]:
                raise PlaybackError("PCM payload size mismatch")

        elif pcm is not None:
            raise PlaybackError("Unexpected PCM payload")

        command = request.command

        if command == "ping":
            return self.ping()

        if command == "status":
            return self.status()

        if command == "is_playing":
            return self.is_playing()

        if command == "stop":
            return self.stop(peer_uid)

        self._execute(
            request,
            peer_uid=peer_uid,
            cancel_event=cancel_event,
            pcm=pcm,
        )

        return None

    def _execute(
        self,
        request: AudioRequest,
        *,
        peer_uid: int,
        cancel_event: Event | None = None,
        pcm: bytes | None = None,
    ) -> None:
        event = cancel_event if cancel_event is not None else Event()

        operation = ActivePlayback(
            uid=peer_uid,
            command=request.command,
            cancel_event=event,
        )

        timer = Timer(
            AUDIO_OPERATION_TIMEOUT,
            event.set,
        )
        timer.daemon = True

        with self._lock:
            if self._closing:
                raise PlaybackError("Audio service is shutting down")

            if self._active is not None:
                raise PlaybackBusy("Audio service is busy")

            if event.is_set():
                raise PlaybackCancelled("Audio operation cancelled")

            self._active = operation

        try:
            timer.start()

            with self._audio.playback_cancellation(operation.cancel_event):
                self._dispatch(
                    request,
                    pcm=pcm,
                )

        except AmplifierError as exc:
            with self._lock:
                self._fault = str(exc)
                self._closing = True

            raise

        finally:
            timer.cancel()

            with self._lock:
                self._active = None
                operation.finished.set()

        if event.is_set():
            raise PlaybackCancelled("Audio operation cancelled")

        if event.is_set():
            raise PlaybackCancelled("Audio operation cancelled")

    def _dispatch(
        self,
        request: AudioRequest,
        *,
        pcm: bytes | None = None,
    ) -> None:
        command = request.command
        params = request.params

        if command == "say":
            self._audio.say(cast(str, params["text"]))

        elif command == "play_note":
            self._audio.play_note(
                cast(float, params["note_or_frequency"]),
                cast(float, params["duration"]),
            )

        elif command == "play_melody":
            notes = cast(
                list[list[float]],
                params["notes"],
            )

            self._audio.play_melody(
                [(frequency, duration) for frequency, duration in notes],
                gap=cast(float, params["gap"]),
            )

        elif command == "play":
            if pcm is None:
                raise PlaybackError("Missing PCM payload")

            self._audio.play_pcm(pcm)

        else:
            raise PlaybackError("Unsupported playback operation")

    def shutdown(
        self,
        *,
        timeout: float = AUDIO_SHUTDOWN_TIMEOUT,
    ) -> bool:
        """
        Stop accepting playback and cancel the active operation.

        Return True when playback has finished cleaning up.
        The service remains responsible for closing Audio.
        """

        with self._lock:
            self._closing = True
            active = self._active

            if active is None:
                return True

            active.cancel_event.set()

        return active.finished.wait(
            timeout=timeout,
        )
