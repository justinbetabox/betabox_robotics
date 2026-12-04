from __future__ import annotations

import asyncio
import grp
import logging
import os
import pwd
import socket
import struct
from pathlib import Path
from threading import Event

from betabox_robotics.audio.controller import (
    AudioController,
)
from betabox_robotics.audio.exceptions import (
    AudioError,
    PlaybackBusy,
    PlaybackCancelled,
    PlaybackOwnershipError,
)
from betabox_robotics.audio.protocol import (
    AudioRequest,
    AudioResponse,
    decode_request,
    encode_response,
)
from betabox_robotics.audio.transfer import (
    read_pcm_payload,
    validate_pcm_header,
)
from betabox_robotics.config.audio import (
    AUDIO_MAX_CONNECTIONS,
    AUDIO_MAX_CONNECTIONS_PER_UID,
    AUDIO_MAX_REQUEST_BYTES,
    AUDIO_REQUEST_TIMEOUT,
    AUDIO_RESPONSE_TIMEOUT,
    AUDIO_SHUTDOWN_TIMEOUT,
    AUDIO_SOCKET_GROUP,
    AUDIO_SOCKET_MODE,
    AUDIO_SOCKET_PATH,
)
from betabox_robotics.services.accounts import (
    STUDENT_USERNAMES,
)

logger = logging.getLogger(__name__)


AUTHORIZED_ACCOUNTS = STUDENT_USERNAMES | frozenset({"system", "admin", "guest"})

PLAYBACK_COMMANDS = frozenset(
    {
        "say",
        "play",
        "play_note",
        "play_melody",
    }
)


def peer_credentials(
    writer: asyncio.StreamWriter,
) -> tuple[int, int, int]:
    peer_socket = writer.get_extra_info("socket")

    if peer_socket is None:
        raise PermissionError("Missing peer socket")

    if peer_socket.family != socket.AF_UNIX:
        raise PermissionError("Unix socket required")

    credentials = peer_socket.getsockopt(
        socket.SOL_SOCKET,
        socket.SO_PEERCRED,
        struct.calcsize("iII"),
    )

    return struct.unpack(
        "iII",
        credentials,
    )


def authorize_peer(uid: int) -> str:
    if uid == 0:
        raise PermissionError("Unauthorized audio account")

    try:
        username = pwd.getpwuid(uid).pw_name

    except KeyError as exc:
        raise PermissionError("Unknown audio account") from exc

    if username not in AUTHORIZED_ACCOUNTS:
        raise PermissionError("Unauthorized audio account")

    return username


class AudioServer:
    """Unix socket interface for the Audio controller."""

    def __init__(
        self,
        controller: AudioController,
        *,
        socket_path: Path = AUDIO_SOCKET_PATH,
    ) -> None:
        self._controller = controller
        self.socket_path = Path(socket_path)

        if not self.socket_path.is_absolute():
            raise ValueError("Audio socket path must be absolute")

        self._server: asyncio.AbstractServer | None = None

        self._handlers: set[asyncio.Task[None]] = set()

        self._socket_identity: tuple[int, int] | None = None

        self._closing = False

        self._transfer_lock = asyncio.Lock()
        self._connections_by_uid: dict[int, int] = {}

    async def start(self) -> None:
        if self._server is not None or self._closing:
            raise RuntimeError("Audio server cannot be started")

        listener = socket.socket(
            socket.AF_UNIX,
            socket.SOCK_STREAM,
        )

        try:
            # Never blindly remove an existing socket.
            listener.bind(str(self.socket_path))

            info = self.socket_path.lstat()

            self._socket_identity = (
                info.st_dev,
                info.st_ino,
            )

            group_id = grp.getgrnam(AUDIO_SOCKET_GROUP).gr_gid

            os.chown(
                self.socket_path,
                -1,
                group_id,
            )

            os.chmod(
                self.socket_path,
                AUDIO_SOCKET_MODE,
            )

            self._server = await asyncio.start_unix_server(
                self._accept,
                sock=listener,
                limit=AUDIO_MAX_REQUEST_BYTES,
                backlog=AUDIO_MAX_CONNECTIONS,
            )

        except BaseException:
            listener.close()
            self._remove_socket()
            raise

        logger.info(
            "Audio server listening on %s",
            self.socket_path,
        )

    def _accept(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        if self._closing:
            writer.close()
            return

        try:
            _, uid, _ = peer_credentials(writer)

            authorize_peer(uid)

        except PermissionError:
            try:
                writer.write(
                    encode_response(
                        AudioResponse(
                            ok=False,
                            error="Unauthorized audio account",
                        )
                    )
                )

            except OSError:
                pass

            finally:
                writer.close()

            return

        except OSError:
            writer.close()
            return

        if len(self._handlers) >= AUDIO_MAX_CONNECTIONS:
            writer.close()
            return

        connections = self._connections_by_uid.get(
            uid,
            0,
        )

        if connections >= AUDIO_MAX_CONNECTIONS_PER_UID:
            writer.close()
            return

        task = asyncio.create_task(
            self._handle_connection(
                reader,
                writer,
            )
        )

        self._handlers.add(task)

        self._connections_by_uid[uid] = connections + 1

        task.add_done_callback(
            lambda finished: self._connection_finished(
                finished,
                uid,
            )
        )

    def _connection_finished(
        self,
        task: asyncio.Task,
        uid: int,
    ) -> None:
        self._handlers.discard(task)

        remaining = self._connections_by_uid.get(uid, 0) - 1

        if remaining > 0:
            self._connections_by_uid[uid] = remaining

        else:
            self._connections_by_uid.pop(
                uid,
                None,
            )

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        response: AudioResponse | None = None

        try:
            _, uid, _ = peer_credentials(writer)

            authorize_peer(uid)

            data = await asyncio.wait_for(
                reader.readuntil(b"\n"),
                timeout=AUDIO_REQUEST_TIMEOUT,
            )

            request = decode_request(data)

            if request.command == "play":
                validate_pcm_header(request)

                if self._transfer_lock.locked():
                    raise PlaybackBusy("Audio service is busy")

                async with self._transfer_lock:
                    pcm = await read_pcm_payload(
                        reader,
                        request,
                    )

                    response = await self._handle_playback(
                        request,
                        reader,
                        peer_uid=uid,
                        pcm=pcm,
                    )

            elif request.command in PLAYBACK_COMMANDS:
                response = await self._handle_playback(
                    request,
                    reader,
                    peer_uid=uid,
                )

            else:
                result = self._controller.handle(
                    request,
                    peer_uid=uid,
                )

                response = AudioResponse(
                    ok=True,
                    result=result,
                )

        except PermissionError:
            response = AudioResponse(
                ok=False,
                error="Unauthorized audio account",
            )

        except PlaybackBusy:
            response = AudioResponse(
                ok=False,
                error="Audio service is busy",
            )

        except PlaybackOwnershipError:
            response = AudioResponse(
                ok=False,
                error="Audio belongs to another account",
            )

        except PlaybackCancelled:
            response = AudioResponse(
                ok=False,
                error="Audio operation cancelled",
            )

        except (
            TimeoutError,
            ValueError,
            TypeError,
            RecursionError,
            asyncio.LimitOverrunError,
            asyncio.IncompleteReadError,
        ):
            response = AudioResponse(
                ok=False,
                error="Invalid or incomplete audio request",
            )

        except AudioError:
            logger.exception("Audio operation failed")

            response = AudioResponse(
                ok=False,
                error="Audio operation failed",
            )

        except OSError:
            # The connection may already be gone.
            response = None

        except Exception:
            logger.exception("Unexpected audio server error")

            response = AudioResponse(
                ok=False,
                error="Internal audio service error",
            )

        finally:
            try:
                if response is not None:
                    writer.write(encode_response(response))

                    await asyncio.wait_for(
                        writer.drain(),
                        timeout=AUDIO_RESPONSE_TIMEOUT,
                    )

            except (TimeoutError, OSError):
                pass

            finally:
                writer.close()

                try:
                    await asyncio.wait_for(
                        writer.wait_closed(),
                        timeout=AUDIO_RESPONSE_TIMEOUT,
                    )

                except (TimeoutError, OSError):
                    pass

    async def _handle_playback(
        self,
        request: AudioRequest,
        reader: asyncio.StreamReader,
        *,
        peer_uid: int,
        pcm: bytes | None = None,
    ) -> AudioResponse | None:
        cancel_event = Event()

        worker = asyncio.create_task(
            asyncio.to_thread(
                self._controller.handle,
                request,
                peer_uid=peer_uid,
                cancel_event=cancel_event,
                pcm=pcm,
            )
        )

        # A playback client must keep its connection open
        # without sending additional data until completion.
        disconnect = asyncio.create_task(reader.read(1))

        try:
            done, _ = await asyncio.wait(
                {worker, disconnect},
                return_when=asyncio.FIRST_COMPLETED,
            )

            if disconnect in done:
                cancel_event.set()

                await asyncio.gather(
                    worker,
                    return_exceptions=True,
                )

                return None

            result = await asyncio.shield(worker)

            return AudioResponse(
                ok=True,
                result=result,
            )

        finally:
            disconnect.cancel()

            await asyncio.gather(
                disconnect,
                return_exceptions=True,
            )

            if not worker.done():
                cancel_event.set()

                await asyncio.gather(
                    worker,
                    return_exceptions=True,
                )

    def _remove_socket(self) -> None:
        identity = self._socket_identity

        if identity is None:
            return

        try:
            info = self.socket_path.lstat()

            if (
                info.st_dev,
                info.st_ino,
            ) == identity:
                self.socket_path.unlink()

        except FileNotFoundError:
            pass

        finally:
            self._socket_identity = None

    async def close(self) -> bool:
        self._closing = True

        server = self._server

        if server is not None:
            server.close()

        try:
            finished = await asyncio.to_thread(
                self._controller.shutdown,
                timeout=AUDIO_SHUTDOWN_TIMEOUT,
            )

            handlers = set(self._handlers)

            if handlers:
                _, pending = await asyncio.wait(
                    handlers,
                    timeout=AUDIO_SHUTDOWN_TIMEOUT,
                )

                if pending:
                    return False

            if server is not None:
                await server.wait_closed()

            self._server = None

            return finished

        finally:
            self._remove_socket()
