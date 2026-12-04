from __future__ import annotations

import subprocess
import tempfile
from contextvars import ContextVar
from threading import Event
from time import monotonic

from betabox_robotics.audio.exceptions import (
    PlaybackCancelled,
)

PROCESS_POLL_INTERVAL = 0.05
PROCESS_CLEANUP_TIMEOUT = 2.0
MAX_ERROR_BYTES = 4096


current_cancel_event: ContextVar[Event | None] = ContextVar(
    "audio_cancel_event",
    default=None,
)


def check_cancelled() -> None:
    event = current_cancel_event.get()

    if event is not None and event.is_set():
        raise PlaybackCancelled("Audio operation cancelled")


def run_audio_process(
    command: list[str],
    *,
    timeout: float,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run an audio subprocess with cancellation and a deadline."""

    check_cancelled()

    deadline = monotonic() + timeout

    with tempfile.TemporaryFile(mode="w+b") as stderr_file:
        process = subprocess.Popen(
            command,
            stdin=(subprocess.PIPE if input_text is not None else subprocess.DEVNULL),
            stdout=subprocess.DEVNULL,
            stderr=stderr_file,
            text=True,
        )

        try:
            pending_input = input_text

            while True:
                check_cancelled()

                remaining = deadline - monotonic()

                if remaining <= 0:
                    raise subprocess.TimeoutExpired(
                        command,
                        timeout,
                    )

                try:
                    process.communicate(
                        input=pending_input,
                        timeout=min(
                            PROCESS_POLL_INTERVAL,
                            remaining,
                        ),
                    )

                except subprocess.TimeoutExpired:
                    # communicate() retains its input buffer
                    # when retried after a timeout.
                    pending_input = None
                    continue

                break

            check_cancelled()

            stderr_file.seek(0)

            stderr = stderr_file.read(MAX_ERROR_BYTES).decode(
                "utf-8",
                errors="replace",
            )

            result = subprocess.CompletedProcess(
                args=command,
                returncode=process.returncode,
                stdout=None,
                stderr=stderr,
            )

            result.check_returncode()

            return result

        finally:
            if process.poll() is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

                process.wait(
                    timeout=PROCESS_CLEANUP_TIMEOUT,
                )

            if process.stdin is not None:
                process.stdin.close()
