from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import stat
from pathlib import Path

from betabox_robotics.audio import Audio
from betabox_robotics.audio.amplifier import (
    disable_speaker,
)
from betabox_robotics.audio.controller import (
    AudioController,
)
from betabox_robotics.audio.server import (
    AudioServer,
)
from betabox_robotics.config.audio import (
    AUDIO_SOCKET_PATH,
    AUDIO_WATCHDOG_INTERVAL,
)
from betabox_robotics.robots.config import (
    AudioConfig,
)

logger = logging.getLogger(__name__)


def validate_socket_directory(
    socket_path: Path,
) -> None:
    if not socket_path.is_absolute():
        raise ValueError("Audio socket path must be absolute")

    directory = socket_path.parent
    info = directory.lstat()

    if not stat.S_ISDIR(info.st_mode):
        raise RuntimeError("Audio runtime path must be a directory")

    if info.st_uid != os.geteuid():
        raise RuntimeError("Audio runtime directory has incorrect ownership")

    if info.st_mode & 0o022:
        raise RuntimeError(
            "Audio runtime directory must not be group- or world-writable"
        )


def abort_stalled_service(reason: str) -> None:
    """
    Terminate the service when a hardware worker
    cannot be stopped safely.

    Systemd is responsible for final process cleanup,
    amplifier shutdown, and service recovery.
    """

    logger.critical(
        "Emergency Audio service termination: %s",
        reason,
    )

    os._exit(1)


async def serve_audio(
    *,
    socket_path: Path = AUDIO_SOCKET_PATH,
) -> None:
    if os.geteuid() == 0:
        raise RuntimeError("Audio service must not run as root")

    validate_socket_directory(socket_path)

    # The Audio service has direct hardware permissions.
    # It must never invoke sudo.
    os.environ["BETABOX_AUDIO_SUDO"] = "0"

    loop = asyncio.get_running_loop()
    shutdown_event = asyncio.Event()

    signals = (
        signal.SIGINT,
        signal.SIGTERM,
    )

    audio: Audio | None = None
    server: AudioServer | None = None

    for signum in signals:
        loop.add_signal_handler(
            signum,
            shutdown_event.set,
        )

    try:
        logger.info("Initializing Betabox Audio service")

        if not disable_speaker():
            raise RuntimeError("Unable to disable speaker amplifier")

        audio = Audio.default(AudioConfig())

        status = audio.status()

        logger.info(
            "Audio backend: %s",
            status.backend,
        )

        logger.info(
            "Audio output device: %s",
            status.output_device_index,
        )

        logger.info(
            "Audio sample rate: %s",
            status.sample_rate,
        )

        controller = AudioController(audio)

        server = AudioServer(
            controller,
            socket_path=socket_path,
        )

        await server.start()

        logger.info("Betabox Audio service ready")

        while not shutdown_event.is_set():
            stalled = controller.check_playback_watchdog()

            if stalled is not None:
                abort_stalled_service(stalled)

            fault = controller.fault

            if fault is not None:
                raise RuntimeError(f"Audio controller fault: {fault}")

            try:
                await asyncio.wait_for(
                    shutdown_event.wait(),
                    timeout=AUDIO_WATCHDOG_INTERVAL,
                )

            except TimeoutError:
                pass

        logger.info("Audio shutdown requested")

    finally:
        try:
            if server is not None:
                finished = await server.close()

                if not finished:
                    abort_stalled_service(
                        "Audio operations did not finish during shutdown"
                    )

            # Only close the hardware after all playback
            # workers have finished.
            if audio is not None:
                try:
                    audio.close()

                finally:
                    if not disable_speaker():
                        raise RuntimeError(
                            "Unable to disable speaker amplifier during shutdown"
                        )

            logger.info("Betabox Audio service stopped")

        finally:
            for signum in signals:
                loop.remove_signal_handler(signum)


def main() -> int:
    parser = argparse.ArgumentParser(description="Betabox Audio service")

    parser.add_argument(
        "--socket",
        type=Path,
        default=AUDIO_SOCKET_PATH,
        help="Absolute Unix socket path",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    try:
        asyncio.run(
            serve_audio(
                socket_path=args.socket,
            )
        )

    except KeyboardInterrupt:
        return 130

    except Exception:
        logger.exception("Betabox Audio service failed")

        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
